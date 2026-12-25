# SPDX-License-Identifier: GPL-2.0-or-later
"""Perfect Loop: the animation starts again with no jump.

The last frame of the scene leads into the first one. Every animated object gets a looped copy
of its action, so the original keyframes are safe and come back with Remove."""

import hashlib
import math
from contextlib import contextmanager

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from .. import keys, later
from ..procedural_cloner import _ident, get_input, set_input
from ..procedural_cloner.motion import WIGGLE_BEATS
from ..trails import cloner_of
from . import curve

STYLES = (
    ("SMOOTH", "Smooth Return", "Keep the animation. Its last part leads back to the start", "LOOP_FORWARDS", 0),
    ("BACK", "Back and Forth", "Play forwards, then backwards. It moves twice as fast, so the length stays the same", "ARROW_LEFTRIGHT", 1),
)
TURN = 2 * math.pi


class MOGRAPH_PG_LoopRecord(PropertyGroup):
    """One data-block whose action was swapped for a looped copy."""
    who: PointerProperty(type=bpy.types.ID)
    nodes: BoolProperty()                                  # the action is on the node tree of `who`
    original: PointerProperty(type=bpy.types.Action)
    looped: PointerProperty(type=bpy.types.Action)
    slot: StringProperty()
    mark: StringProperty()                                 # to see if the looped keys were edited by hand


class MOGRAPH_PG_LoopValue(PropertyGroup):
    """One speed that was rounded to whole turns."""
    obj: PointerProperty(type=bpy.types.Object)
    modifier: StringProperty()
    name: StringProperty()
    old: FloatVectorProperty()
    new: FloatVectorProperty()


class MOGRAPH_PG_LoopObject(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)


class MOGRAPH_PG_Loop(PropertyGroup):
    active: BoolProperty(options={"HIDDEN"})
    waiting: BoolProperty(options={"HIDDEN"})              # a slider is moving: make the loop again when it rests
    whole: BoolProperty(options={"HIDDEN"})
    start: IntProperty(options={"HIDDEN"})
    end: IntProperty(options={"HIDDEN"})
    message: StringProperty(options={"HIDDEN"})
    good: BoolProperty(options={"HIDDEN"})
    records: CollectionProperty(type=MOGRAPH_PG_LoopRecord)
    values: CollectionProperty(type=MOGRAPH_PG_LoopValue)
    objects: CollectionProperty(type=MOGRAPH_PG_LoopObject)
    style: EnumProperty(name="Style", items=STYLES, options=set(), update=lambda self, context: _again(context))
    back: IntProperty(name="Return Over", default=0, min=0, soft_max=250, options=set(), update=lambda self, context: _again(context, slider=True),
                      description="Frames the way back to the start takes. 0 uses a quarter of the animation")


# ---------------------------------------------------------------- what belongs to the loop

def _related(obj, found):
    """The object and everything that moves it: parents, targets, controllers, falloff shapes."""
    if obj is None or obj in found:
        return
    found.append(obj)
    _related(obj.parent, found)
    for con in obj.constraints:
        _related(getattr(con, "target", None), found)
    for mod in obj.modifiers:
        if mod.type == "NODES" and mod.node_group:
            for item in mod.node_group.interface.items_tree:
                if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.socket_type == "NodeSocketObject":
                    _related(get_input(mod, item.name), found)
        else:
            for name in ("object", "origin", "target", "mirror_object", "offset_object"):
                other = getattr(mod, name, None)
                if isinstance(other, bpy.types.Object):
                    _related(other, found)


def _owners(objs, scene=None):
    """(data-block, is its node tree) of everything that can hold keyframes."""
    out = []

    def add(block, nodes=False):
        if block is not None and (block, nodes) not in out:
            out.append((block, nodes))
    for obj in objs:
        add(obj)
        add(obj.data)
        add(getattr(obj.data, "shape_keys", None))
        for block in [s.material for s in obj.material_slots] + ([obj.data] if obj.type == "LIGHT" else []):
            add(block)
            if block is not None and block.node_tree:
                add(block, True)
    if scene is not None:
        add(scene)
        add(scene.world)
        if scene.world and scene.world.node_tree:
            add(scene.world, True)
    return out


def _periods(block):
    """Paths whose value means the same again after this amount: turns, wave phases, closed paths."""
    out = {}
    if isinstance(block, bpy.types.Object):
        for mod in block.modifiers:
            if mod.type == "NODES" and mod.node_group and mod.node_group.get("mf_deformer") == "WAVE":
                ident = _ident(mod.node_group, "Phase")
                for path in (f'modifiers["{mod.name}"]["{ident}"]', f'modifiers["{mod.name}"].properties.inputs.{ident}.value'):
                    out[path] = 1.0
        for con in block.constraints:
            if con.type == "FOLLOW_PATH" and con.target and _closed(con.target.data):
                out[f'constraints["{con.name}"].offset_factor'] = 1.0
    elif isinstance(block, bpy.types.Curve) and _closed(block):
        out["eval_time"] = float(block.path_duration)
    return out


def _closed(data):
    return bool(getattr(data, "splines", None)) and all(s.use_cyclic_u for s in data.splines)


# ---------------------------------------------------------------- keyframes

def _discrete(block, fc):
    try:
        value = block.path_resolve(fc.data_path)
        value = value[fc.array_index] if hasattr(value, "__getitem__") and not isinstance(value, str) else value
    except (ValueError, IndexError, TypeError):
        return False
    return isinstance(value, (bool, int, str, set))


def _loop_curves(block, start, end, style, back):
    """Rewrites the curves of one data-block, from the first frame to the one after the last."""
    from .. import auto_motion
    found = list(keys.curves(block))
    periods = _periods(block)
    flipped = set()
    for path in {fc.data_path for fc in found if fc.data_path.endswith("rotation_quaternion")}:
        four = [fc for fc in found if fc.data_path == path]
        if sum(fc.evaluate(start) * fc.evaluate(end) for fc in four) < 0:
            flipped.add(path)                              # q and -q are the same rotation
    for fc in found:
        if fc.mute or not len(fc.keyframe_points) and not len(fc.modifiers) or auto_motion.only_ours(fc):
            continue                                       # Auto Motion already makes a whole number of moves
        frames = range(start, end + 1)
        base = [fc.evaluate(f) for f in frames]
        if max(base) - min(base) < 1e-7:
            continue
        cache = dict(zip(frames, base))
        points = curve.read(fc)
        free = [m for m in fc.modifiers if not m.mute]

        def value(x, fc=fc, cache=cache):
            return cache[x] if x in cache else fc.evaluate(x)
        # evaluate() needs the untouched curve, so nothing is written before all values are known
        if style == "BACK":
            if free:
                half = (end - start) / 2
                part = (end - 1 - start) / half
                new = [curve.Key(f, fc.evaluate(start + (half - abs(f - start - half)) * part), "LINEAR") for f in frames]
            else:
                kept = curve.cut(points, value, start, end - 1)
                new = curve.mirrored(kept, start, (start + end) / 2, end)
            curve.write(fc, new)
            continue
        if _discrete(block, fc):
            kept = curve.cut(points, value, start, end)
            kept[-1].co = (end, base[0])
            if len(kept) > 1:
                kept[-2].kind = "CONSTANT"
            curve.write(fc, kept)
            continue
        period = TURN if fc.data_path.endswith("rotation_euler") else periods.get(fc.data_path, 0.0)
        turns = math.floor((base[-1] - base[0]) / period + 0.5 - 1e-4) if period else 0
        goal = base[0] + turns * period
        if fc.data_path in flipped:
            goal = -base[0]
        near = max(1e-4, (max(base) - min(base)) * 1e-3)
        if free:
            length = end - start
            new = []
            for f in frames:
                t = max(0.0, (f - (end - back)) / back)
                t = t * t * (3 - 2 * t)
                new.append(curve.Key(f, base[f - start] * (1 - t) + (fc.evaluate(f - length) + goal - base[0]) * t, "LINEAR"))
            new[-1].co = (end, goal)
        elif points and abs(points[-1].co[0] - (end - 1)) < 1e-3 and len(points) > 1 and abs(points[-1].co[1] - goal) < near:
            new = curve.stretch_last(curve.cut(points, value, start, end - 1), end, goal)
        elif abs(base[-1] - goal) < near:
            new = curve.cut(points, value, start, end)
            new[-1].co = (end, goal)
        else:
            new = curve.smooth(points, value, start, end, back, goal, min(base), max(base))
        curve.write(fc, new, offset=bool(turns))


def _mark(block):
    h = hashlib.md5(usedforsecurity=False)
    for fc in keys.curves(block):
        h.update(f"{fc.data_path}{fc.array_index}{len(fc.modifiers)}".encode())
        for k in fc.keyframe_points:
            h.update(("%.4f %.4f %.4f %.4f %.4f %.4f " % (*k.co, *k.handle_left, *k.handle_right) + k.interpolation).encode())
    return h.hexdigest()


def _set_action(block, action, slot):
    ad = block.animation_data or block.animation_data_create()
    ad.action = action
    if action is not None and slot and hasattr(action, "slots"):
        ad.action_slot = action.slots.get(slot) or ad.action_slot


def _slot(ad):
    slot = getattr(ad, "action_slot", None)
    return slot.identifier if slot else ""


def _holder(record):
    return record.who.node_tree if record.nodes and record.who else record.who


def _in_out_done(obj):
    s = getattr(obj, "mograph_in_out", None)
    return s is not None and s.group != "" and s.use_in and s.use_out


def _clones_move(obj):
    """A Cloner that moves by itself, even when no speed had to change."""
    mod = cloner_of(obj)
    return bool(mod and (get_input(mod, "Motion Enable") or get_input(mod, "Time Enable")
                         or obj.procedural_cloner.mode == "SPLIT" and get_input(mod, "Split Motion")))


# ---------------------------------------------------------------- speeds

def _fps(scene):
    return scene.render.fps / scene.render.fps_base


def _animated(obj, mod, name):
    ident = _ident(mod.node_group, name)
    return any(f'modifiers["{mod.name}"]' in fc.data_path and f"{ident}" in fc.data_path.replace('"', ".").split(".")
               for fc in keys.curves(obj))


def _round_speeds(loop, scene, objs):
    seconds = (loop.end - loop.start + 1) / _fps(scene)

    def change(obj, mod, name, value, width):
        old = get_input(mod, name)
        old = tuple(old) if width == 3 else (old, 0, 0)
        new = tuple(value) if width == 3 else (value, 0, 0)
        if any(abs(a - b) > 1e-6 for a, b in zip(old, new)):
            item = loop.values.add()
            item.obj, item.modifier, item.name, item.old, item.new = obj, mod.name, name, old, new
            set_input(mod, name, new if width == 3 else new[0])

    def whole(turns):
        return 0.0 if abs(turns) < 1e-6 else math.copysign(max(1, round(abs(turns))), turns)
    for obj in objs:
        for mod in obj.modifiers:
            if mod.type == "NODES" and mod.node_group and mod.node_group.get("mf_deformer") == "WAVE" and not _animated(obj, mod, "Speed"):
                change(obj, mod, "Speed", whole(get_input(mod, "Speed") * seconds) / seconds, 1)
        mod = cloner_of(obj)
        if mod and get_input(mod, "Time Enable") and not _animated(obj, mod, "Time Rotation") and not _animated(obj, mod, "Time Speed"):
            span = get_input(mod, "Time Speed") * seconds
            if abs(span) > 1e-6:
                change(obj, mod, "Time Rotation", [whole(a * span / TURN) * TURN / span for a in get_input(mod, "Time Rotation")], 3)
        if mod and get_input(mod, "Motion Enable") and not _animated(obj, mod, "Motion Speed"):
            speed = get_input(mod, "Motion Speed")
            if obj.procedural_cloner.motion_type == "TURN":
                span = speed * seconds
                if abs(span) > 1e-6 and not _animated(obj, mod, "Motion Turn"):
                    change(obj, mod, "Motion Turn", [whole(a * span / TURN) * TURN / span for a in get_input(mod, "Motion Turn")], 3)
            else:
                beats = WIGGLE_BEATS if obj.procedural_cloner.motion_type == "WIGGLE" else 1
                change(obj, mod, "Motion Speed", whole(speed * seconds / beats) * beats / seconds, 1)
        if mod and obj.procedural_cloner.mode == "SPLIT" and get_input(mod, "Split Motion") and not _animated(obj, mod, "Split Speed"):
            change(obj, mod, "Split Speed", whole(get_input(mod, "Split Speed") * seconds) / seconds, 1)


# ---------------------------------------------------------------- make, take away, check

def make(context, objs, whole, check=True):
    """Loop these objects, or the whole scene."""
    from .. import auto_motion, trails
    scene = context.scene
    loop = scene.mograph_loop
    remove(context, follow=False)
    loop.active, loop.whole = True, whole
    loop.start, loop.end = scene.frame_start, scene.frame_end
    loop.objects.clear()
    if not whole:
        for obj in objs:
            loop.objects.add().obj = obj
    scope = []
    for obj in (scene.objects if whole else objs):
        _related(obj, scope)
    scope = [o for o in scope if not trails.is_trail(o)]
    start, end = scene.frame_start, scene.frame_end + 1
    length = end - start
    back = max(2, min(loop.back or max(5, length // 4), length - 1))
    auto_motion.set_loop(scope, length / _fps(scene))
    copies, done = {}, set()
    for owner, in_tree in _owners(scope, scene if whole else None):
        block = owner.node_tree if in_tree else owner
        ad = block.animation_data
        action = ad.action if ad else None
        if action is None or not getattr(block, "is_editable", True) or not len(keys.curves(block)):
            continue
        if in_tree is False and isinstance(owner, bpy.types.Object) and _in_out_done(owner) and all(
                fc.data_path in {"delta_location", "delta_scale"} for fc in keys.curves(owner)):
            continue
        r = loop.records.add()
        r.who, r.nodes, r.original, r.slot = owner, in_tree, action, _slot(ad)
        if action not in copies:
            copies[action] = action.copy()
            copies[action].name = action.name + " Loop"
        r.looped = copies[action]
        _set_action(block, copies[action], r.slot)
        if (action, r.slot) not in done:
            done.add((action, r.slot))
            keep = []
            if isinstance(owner, bpy.types.Object) and _in_out_done(owner):
                keep = [fc for fc in keys.curves(block) if fc.data_path in {"delta_location", "delta_scale"} and not fc.mute]
            for fc in keep:                                 # In and Out already begin and end with nothing to see
                fc.mute = True
            _loop_curves(block, start, end, loop.style, back)
            for fc in keep:
                fc.mute = False
        r.mark = _mark(block)
    _round_speeds(loop, scene, scope)
    context.view_layer.update()
    trails.set_loop(scene, True, scope)
    trails.follow(scope)
    if check:
        bad = jumps(context, scope)
        loop.good = not bad
        if bad:
            more = f" and {len(bad) - 1} more" if len(bad) > 1 else ""
            loop.message = f"{bad[0][0]}{more}: {bad[0][1]}"
        elif not loop.records and not loop.values and not any(_in_out_done(o) or _clones_move(o) for o in scope):
            loop.good, loop.message = False, "Nothing is animated yet"
        else:
            loop.message = "Loops with no jump"
    return loop.good


def remove(context, follow=True):
    from .. import auto_motion, trails
    loop = context.scene.mograph_loop
    loop.waiting = False
    if not loop.active:
        return 0
    kept = 0
    for r in loop.records:
        block = _holder(r)
        ad = getattr(block, "animation_data", None)
        if ad is None or ad.action is None or ad.action != r.looped:
            continue                                       # deleted, or it got another action since
        if _mark(block) != r.mark:                         # edited by hand: keep those keys, only stop the repeat
            for fc in keys.curves(block):
                for mod in [m for m in fc.modifiers if m.type == "CYCLES"]:
                    fc.modifiers.remove(mod)
            kept += 1
        elif r.original:
            _set_action(block, r.original, r.slot)
    auto_motion.set_loop([o for o in bpy.data.objects if auto_motion.active(o)], None)
    actions = {r.looped for r in loop.records if r.looped}
    for v in loop.values:
        mod = v.obj.modifiers.get(v.modifier) if v.obj else None
        if mod is None or not mod.node_group:
            continue
        now = get_input(mod, v.name)
        many = hasattr(now, "__len__")
        if all(abs(a - b) < 1e-5 for a, b in zip(now if many else (now,), v.new)):
            set_input(mod, v.name, tuple(v.old) if many else v.old[0])
    loop.records.clear()
    loop.values.clear()
    for action in actions:
        if action.users == 0:
            bpy.data.actions.remove(action)
    loop.active, loop.message = False, ""
    context.view_layer.update()
    trails.set_loop(context.scene, False)
    if follow:
        trails.follow(list(context.scene.objects))
    return kept


def _state(context, objs):
    dg = context.evaluated_depsgraph_get()
    out = {}
    for obj in objs:
        ev = obj.evaluated_get(dg)
        spots = [(0, ev.matrix_world.copy())]
        if cloner_of(obj):
            spots += sorted((k + 1, m) for k, m in keys.clones_of(dg, obj).items())
        shape = None
        if obj.type in {"MESH", "CURVE", "FONT", "SURFACE", "META"}:
            mesh = ev.to_mesh()
            if mesh is not None and len(mesh.vertices) < 300000:
                shape = [0.0] * (len(mesh.vertices) * 3)
                mesh.vertices.foreach_get("co", shape)
            ev.to_mesh_clear()
        out[obj.name] = (spots, shape)
    return out


def jumps(context, objs):
    """Compare the first frame with the one after the last. [(object name, why)]"""
    scene = context.scene
    keep = scene.frame_current, scene.frame_subframe
    objs = [o for o in objs if o.name in context.view_layer.objects and not _in_out_done(o)]
    try:
        scene.frame_set(scene.frame_start)
        first = _state(context, objs)
        scene.frame_set(scene.frame_end + 1)
        last = _state(context, objs)
    finally:
        scene.frame_set(keep[0], subframe=keep[1])
    bad = []
    for obj in objs:
        (a, shape_a), (b, shape_b) = first[obj.name], last[obj.name]
        size = max(1.0, *obj.dimensions)
        same = len(a) == len(b) and all(
            (m.col[k].xyz - n.col[k].xyz).length < 2e-3 * size for (_i, m), (_j, n) in zip(a, b) for k in range(4))
        if same and shape_a is not None and shape_b is not None:
            same = len(shape_a) == len(shape_b) and max((abs(p - q) for p, q in zip(shape_a, shape_b)), default=0) < 2e-3 * size
        if not same:
            bad.append((obj.name, _why(obj)))
    return bad


def _why(obj):
    mod = cloner_of(obj)
    s = getattr(obj, "mograph_in_out", None)
    if s is not None and s.group and s.use_in != s.use_out:
        return "it only comes in, add an Out too" if s.use_in else "it only goes out, add an In too"
    if mod:
        if get_input(mod, "Time Enable") and any(abs(v) > 1e-6 for n in ("Time Position", "Time Scale") for v in get_input(mod, n)):
            return "the Time effector moves on forever, use only its rotation"
        for name, label in (("Lag Enable", "Lag"), ("Delay Enable", "Delay")):
            if get_input(mod, name):
                return f"{label} needs time to settle"
        return "its noise never repeats, set the noise speed to 0"
    if obj.rigid_body:
        return "physics cannot be looped"
    return "something else moves it"


@contextmanager
def paused(objs):
    """Tools that write keyframes work on the originals. The loop is made again afterwards."""
    context = bpy.context
    loop = getattr(context.scene, "mograph_loop", None)
    if loop is None or not (loop.active or loop.waiting):
        yield
        return
    whole = loop.whole
    chosen = [o.obj for o in loop.objects if o.obj]
    if not whole and not any(o in chosen for o in objs):
        yield
        return
    remove(context, follow=False)
    try:
        yield
    finally:
        if later.waits():
            loop.waiting = True
            later.soon()
        else:
            make(context, chosen, whole)


def _again(context, slider=False):
    loop = context.scene.mograph_loop
    if slider and loop.active and not bpy.app.background:
        loop.waiting = True
        later.soon()
    elif loop.active or loop.waiting:
        make(context, [o.obj for o in loop.objects if o.obj], loop.whole)


def finish(context):
    """The slider rests now."""
    if context.scene.mograph_loop.waiting:
        _again(context)


# ---------------------------------------------------------------- buttons and panel

class MOGRAPH_OT_LoopMake(Operator):
    bl_idname = "mograph_loop.make"
    bl_label = "Make Perfect Loop"
    bl_description = "Make the animation repeat with no jump, from the first to the last frame of the scene"
    bl_options = {"REGISTER", "UNDO"}

    scope: EnumProperty(name="Loop", items=(
        ("SCENE", "Whole Scene", "Loop everything that is animated"),
        ("SELECTED", "Selected", "Loop only the selected objects and what moves them"),
        ("AGAIN", "Again", "Loop the same objects again after a change")), options={"SKIP_SAVE"})

    @classmethod
    def description(cls, _context, properties):
        return {"SCENE": cls.bl_description, "SELECTED": "Loop only the selected objects and what moves them",
                "AGAIN": "Make the loop again after you changed the animation or the frame range"}[properties.scope]

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and context.scene.frame_end - context.scene.frame_start >= 4

    def execute(self, context):
        loop = context.scene.mograph_loop
        whole = self.scope == "SCENE" or self.scope == "AGAIN" and loop.whole
        objs = list(context.selected_objects) if self.scope == "SELECTED" else [o.obj for o in loop.objects if o.obj]
        if not whole and not objs:
            self.report({"WARNING"}, "Select what should loop")
            return {"CANCELLED"}
        good = make(context, objs, whole)
        self.report({"INFO"} if good else {"WARNING"}, loop.message)
        return {"FINISHED"}


class MOGRAPH_OT_LoopRemove(Operator):
    bl_idname = "mograph_loop.remove"
    bl_label = "Remove Loop"
    bl_description = "Bring back your original keyframes. Keys you changed in the loop are kept"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and (context.scene.mograph_loop.active or context.scene.mograph_loop.waiting)

    def execute(self, context):
        kept = remove(context)
        if kept:
            self.report({"INFO"}, f"Kept the keyframes you changed on {kept} object{'s' if kept > 1 else ''}")
        return {"FINISHED"}


def draw(layout, context, fold):
    scene, loop = context.scene, context.scene.mograph_loop
    layout.row(align=True).prop(loop, "style", expand=True)
    if loop.waiting and not loop.active:
        layout.label(text="Making the loop again", icon="SORTTIME")
        layout.operator("mograph_loop.remove", text="Remove", icon="X")
        return
    if not loop.active:
        col = layout.column(align=True)
        col.scale_y = 1.2
        col.operator("mograph_loop.make", text="Loop the Whole Scene", icon="FILE_REFRESH").scope = "SCENE"
        sub = col.row(align=True)
        sub.enabled = bool(context.selected_objects)
        sub.operator("mograph_loop.make", text="Loop Selected", icon="RESTRICT_SELECT_OFF").scope = "SELECTED"
        return
    row = layout.row()
    row.alert = not loop.good
    row.label(text=loop.message, icon="CHECKMARK" if loop.good else "ERROR")
    if loop.style == "SMOOTH":
        layout.prop(loop, "back")
    changed = (loop.start, loop.end) != (scene.frame_start, scene.frame_end)
    row = layout.row(align=True)
    sub = row.row(align=True)
    sub.alert = changed
    sub.operator("mograph_loop.make", text="Length Changed: Update" if changed else "Update", icon="FILE_REFRESH").scope = "AGAIN"
    row.operator("mograph_loop.remove", text="Remove", icon="X")


CLASSES = (MOGRAPH_PG_LoopRecord, MOGRAPH_PG_LoopValue, MOGRAPH_PG_LoopObject, MOGRAPH_PG_Loop, MOGRAPH_OT_LoopMake, MOGRAPH_OT_LoopRemove)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mograph_loop = PointerProperty(type=MOGRAPH_PG_Loop)


def unregister():
    if hasattr(bpy.types.Scene, "mograph_loop"):
        del bpy.types.Scene.mograph_loop
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
