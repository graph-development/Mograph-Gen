# SPDX-License-Identifier: GPL-2.0-or-later
"""Tracer (a line behind what moves) and Echo Trail (copies that follow)."""

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup
from mathutils import Vector

from .. import keys, later
from ..procedural_cloner import draw_input, get_cloner_modifier, get_input, set_input
from . import nodes

KINDS = (
    ("TRACER", "Tracer", "Draw a line behind each selected object, or behind every clone of a Cloner", "CURVE_PATH", 0),
    ("ECHO", "Echo Trail", "Let see-through copies follow each selected object, or every clone of a Cloner", "GHOST_ENABLED", 1),
)
TYPES = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "VOLUME", "EMPTY", "LIGHT", "CAMERA", "GREASEPENCIL",
         "ARMATURE"}
SHAPES = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD"}
COLOR = {"TRACER": (0.16, 0.42, 1.0), "ECHO": (0.35, 0.6, 1.0)}
MODIFIER = "Trail"

_baking = False


class MOGRAPH_PG_TrailTarget(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)


class MOGRAPH_PG_Trail(PropertyGroup):
    kind: StringProperty(options={"HIDDEN"})
    targets: CollectionProperty(type=MOGRAPH_PG_TrailTarget)
    start: IntProperty(options={"HIDDEN"})
    end: IntProperty(options={"HIDDEN"})
    waiting: BoolProperty(options={"HIDDEN"})              # a slider is moving: record it when the slider rests


def is_trail(obj):
    return getattr(getattr(obj, "mograph_trail", None), "kind", "") != ""


def cloner_of(obj):
    return get_cloner_modifier(obj) if getattr(obj, "procedural_cloner", None) else None


def targets(trail):
    return [t.obj for t in trail.mograph_trail.targets if t.obj]


def trails_of(obj, scene=None):
    """The trails that follow this object, or the trail itself."""
    if is_trail(obj):
        return [obj]
    scene = scene or bpy.context.scene
    return [o for o in scene.objects if is_trail(o) and obj in targets(o)]


# ---------------------------------------------------------------- recording the path

def _spot(obj, dg, kind):
    """Where the object is now. A Tracer starts in its middle, an Echo needs its full transform."""
    ev = obj.evaluated_get(dg)
    m = ev.matrix_world.copy()
    if kind == "TRACER" and obj.type in SHAPES:
        corners = [Vector(c) for c in ev.bound_box]
        m.translation = m @ (sum(corners, Vector()) / 8)
    return m


def record(context, trail_objs):
    """Walk through the animation once and store the path of every target."""
    global _baking
    scene = context.scene
    if _baking or not trail_objs:
        return
    first, last = scene.frame_start, scene.frame_end + 1          # one more, so the end meets the start of a loop
    keep = scene.frame_current, scene.frame_subframe
    paths = {t.name: {} for t in trail_objs}                       # trail -> (target number, clone) -> {frame: matrix}
    _baking = True
    context.window_manager.progress_begin(first, last)
    try:
        for frame in range(first, last + 1):
            scene.frame_set(frame)
            context.window_manager.progress_update(frame)
            dg = context.evaluated_depsgraph_get()
            seen = {}
            for trail in trail_objs:
                kind = trail.mograph_trail.kind
                for i, obj in enumerate(targets(trail)):
                    if cloner_of(obj):
                        if obj.name not in seen:
                            seen[obj.name] = keys.clones_of(dg, obj)
                        spots = seen[obj.name]
                    else:
                        spots = {0: _spot(obj, dg, kind)}
                    for k, m in spots.items():
                        paths[trail.name].setdefault((i, k), {})[frame] = m
    finally:
        context.window_manager.progress_end()
        scene.frame_set(keep[0], subframe=keep[1])
        _baking = False
    for trail in trail_objs:
        trail.mograph_trail.waiting = False
        _store(trail, paths[trail.name], first, last)
        _look_like_target(trail)


def _source(cloner, mod):
    """The one object that a Cloner repeats, or None: then an Echo Trail cannot show its clones."""
    from ..procedural_cloner import uses_collection
    cfg = cloner.procedural_cloner
    return None if cfg.mode == "TEXT" or uses_collection(cfg, mod) else get_input(mod, "Source Object")


def _look_like_target(trail):
    """The copies behind a clone have the size and the turn of its source, the way its Cloner uses them."""
    mod, found = trail.modifiers.get(MODIFIER), targets(trail)
    if trail.mograph_trail.kind != "ECHO" or mod is None or not found:
        return
    cloner = cloner_of(found[0])
    source = _source(found[0], cloner) if cloner else None
    if source is None:
        return
    placed = found[0].procedural_cloner.mode == "MIRROR" or get_input(cloner, "Follow Source")
    values = {"Object": source, "Cloner": found[0], "Shape": 2 if placed else 1}
    if any(get_input(mod, name) != value for name, value in values.items()):
        for name, value in values.items():
            set_input(mod, name, value)
        mod.node_group = mod.node_group                    # or Blender does not see that it needs these objects now


def _store(trail, paths, first, last):
    spots, turns, sizes = [], [], []
    for _key, found in sorted(paths.items()):
        m = found[min(found)]
        before = None
        for frame in range(first, last + 1):
            m = found.get(frame, m)                                # a clone that is missing for a while waits where it was
            loc, rot, size = m.decompose()
            if before is not None and rot.dot(before) < 0:
                rot.negate()
            before = rot.copy()
            spots.extend(loc)
            turns.extend(rot)
            sizes.extend(size)
    mesh = bpy.data.meshes.new(trail.name)
    mesh.vertices.add(len(spots) // 3)
    if spots:
        mesh.vertices.foreach_set("co", spots)
        mesh.attributes.new("trail_rotation", "QUATERNION", "POINT").data.foreach_set("value", turns)
        mesh.attributes.new("trail_scale", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", sizes)
    for mat in trail.data.materials:
        mesh.materials.append(mat)
    old, trail.data = trail.data, mesh
    if old.users == 0:
        bpy.data.meshes.remove(old)
    s, mod = trail.mograph_trail, trail.modifiers.get(MODIFIER)
    s.start, s.end = first, last
    if mod:
        set_input(mod, "Start", first)
        set_input(mod, "Frames", last - first + 1)
        set_input(mod, "Paths", max(1, len(paths)))
        set_input(mod, "Loop Length", last - first)
    trail.update_tag()


def moves(trail):
    """Does anything on this trail move at all?"""
    n = trail.mograph_trail.end - trail.mograph_trail.start + 1
    co = [0.0] * (len(trail.data.vertices) * 3)
    trail.data.vertices.foreach_get("co", co)
    turns = [0.0] * (len(co) // 3 * 4) if co else []
    if co:
        trail.data.attributes["trail_rotation"].data.foreach_get("value", turns)
    for values, size in ((co, 3), (turns, 4)):
        for i in range(0, len(values), n * size):
            if any(abs(values[k] - values[i + (k - i) % size]) > 1e-4 for k in range(i, i + n * size)):
                return True
    return False


def outdated(trail, scene):
    """Has the animation changed since the path was recorded? Only a quick look, for the panel."""
    s = trail.mograph_trail
    if (s.start, s.end) != (scene.frame_start, scene.frame_end + 1):
        return True
    frame = scene.frame_current
    if scene.frame_subframe or not s.start <= frame <= s.end or _playing():
        return False
    dg = bpy.context.evaluated_depsgraph_get()
    n = 0
    for obj in targets(trail):
        if cloner_of(obj):
            return False                                           # clones are too many to look at while drawing
        at = n * (s.end - s.start + 1) + frame - s.start
        if at >= len(trail.data.vertices) or (trail.data.vertices[at].co - _spot(obj, dg, s.kind).translation).length > 1e-3:
            return True
        n += 1
    return False


def _playing():
    return any(w.screen.is_animation_playing for w in bpy.context.window_manager.windows)


def follow(objs):
    """The animation of these objects was changed by one of our tools: record their trails again."""
    scene = bpy.context.scene
    if _baking or not hasattr(bpy.types.Object, "mograph_trail"):
        return
    found = [o for o in scene.objects if is_trail(o) and any(t in objs for t in targets(o))]
    if found and later.waits():
        for trail in found:
            trail.mograph_trail.waiting = True
        later.soon()
    else:
        record(bpy.context, found)


def finish(context):
    """The slider rests now."""
    record(context, [o for o in context.scene.objects if is_trail(o) and o.mograph_trail.waiting])


def set_loop(scene, on, objs=None):
    for o in scene.objects:
        if is_trail(o) and (objs is None or any(t in objs for t in targets(o))) and o.modifiers.get(MODIFIER):
            set_input(o.modifiers[MODIFIER], "Loop", on)


# ---------------------------------------------------------------- buttons

def add(context, kind, objs):
    """A new trail for these objects."""
    name = ("Tracer " if kind == "TRACER" else "Echo ") + objs[0].name
    trail = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    try:
        (objs[0].users_collection[0] if objs[0].users_collection else context.collection).objects.link(trail)
        s = trail.mograph_trail
        s.kind = kind
        for obj in objs:
            s.targets.add().obj = obj
        trail.hide_select = False
        trail.lock_location = trail.lock_rotation = trail.lock_scale = (True,) * 3
        mod = trail.modifiers.new(MODIFIER, "NODES")
        mod.node_group = nodes.group(kind)
        mat = nodes.material(kind, COLOR[kind])
        trail.data.materials.append(mat)
        set_input(mod, "Material", mat)
        size = max(max(o.dimensions) for o in objs)
        if kind == "TRACER":
            cloner = cloner_of(objs[0])
            source = _source(objs[0], cloner) if cloner else None
            size = max(source.dimensions) if source else size
            set_input(mod, "Thickness", max(0.005, round(size * 0.05, 3)) if size else 0.05)
        else:
            cloner = cloner_of(objs[0])
            set_input(mod, "Object", _source(objs[0], cloner) if cloner else objs[0])
        return trail
    except Exception:
        bpy.data.objects.remove(trail, do_unlink=True)
        raise


class MOGRAPH_OT_TrailAdd(Operator):
    bl_idname = "mograph_trails.add"
    bl_label = "Add Trail"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Trail", items=KINDS)

    @classmethod
    def description(cls, _context, properties):
        return next(i[2] for i in KINDS if i[0] == properties.kind)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(o.type in TYPES and not is_trail(o) for o in context.selected_objects)

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type in TYPES and not is_trail(o)]
        if self.kind == "ECHO":
            good = []
            for obj in objs:
                cloner = cloner_of(obj)
                if (cloner and _source(obj, cloner) is None) or (not cloner and obj.type not in SHAPES):
                    self.report({"WARNING"}, f"{obj.name}: an Echo Trail needs a shape, or a Cloner with one Source object")
                else:
                    good.append(obj)
            objs = good
        if not objs:
            return {"CANCELLED"}
        made = [add(context, self.kind, objs)] if self.kind == "TRACER" else [add(context, self.kind, [o]) for o in objs]
        context.view_layer.update()
        record(context, made)
        if not any(moves(t) for t in made):
            self.report({"WARNING"}, "Nothing moves yet. Animate it, then press Update")
        return {"FINISHED"}


class MOGRAPH_OT_TrailUpdate(Operator):
    bl_idname = "mograph_trails.update"
    bl_label = "Update Trails"
    bl_description = "Record the paths again after you changed the animation. Updates every trail in the scene"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(is_trail(o) for o in context.scene.objects)

    def execute(self, context):
        found = [o for o in context.scene.objects if is_trail(o) and targets(o)]
        record(context, found)
        self.report({"INFO"}, f"Updated {len(found)} trail{'s' if len(found) != 1 else ''}")
        return {"FINISHED"}


class MOGRAPH_OT_TrailRemove(Operator):
    bl_idname = "mograph_trails.remove"
    bl_label = "Remove Trail"
    bl_description = "Delete this trail. The object it follows stays"
    bl_options = {"REGISTER", "UNDO"}

    trail: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        obj = bpy.data.objects.get(self.trail)
        if not is_trail(obj):
            return {"CANCELLED"}
        mod = obj.modifiers.get(MODIFIER)
        mesh, mats = obj.data, {m for m in obj.data.materials if m}
        mats |= {get_input(mod, "Material")} if mod and get_input(mod, "Material") else set()
        mats = [m for m in mats if m.node_tree and all(m.node_tree.nodes.get(n) for n in ("Glow", "Fade", "Alpha"))]      # only ours
        found = targets(obj)
        bpy.data.objects.remove(obj, do_unlink=True)
        for block, store in [(mesh, bpy.data.meshes)] + [(m, bpy.data.materials) for m in mats]:
            if block.users == 0:
                store.remove(block)
        if context.active_object is None and found and found[0].name in context.view_layer.objects:
            context.view_layer.objects.active = found[0]
            found[0].select_set(True)
        return {"FINISHED"}


# ---------------------------------------------------------------- panel

def _look(layout, trail, mod):
    mat = get_input(mod, "Material")
    if mat is None or not mat.node_tree:
        return
    for name in ("Color", "Glow", "Opacity"):
        node = mat.node_tree.nodes.get(name)
        if node:
            layout.prop(node.outputs[0], "default_value", text=name)


def draw(layout, context, fold):
    row = layout.row(align=True)
    row.scale_y = 1.2
    for key, label, _tip, icon, _n in KINDS:
        row.operator("mograph_trails.add", text=label, icon=icon).kind = key
    obj = context.active_object
    found = trails_of(obj, context.scene) if obj else []
    if not found:
        if not context.selected_objects:
            layout.label(text="Select something that moves", icon="INFO")
        return
    old = any(not t.mograph_trail.waiting and outdated(t, context.scene) for t in found)
    row = layout.row(align=True)
    row.alert = old
    row.operator("mograph_trails.update", text="Animation Changed: Update" if old else "Update Trails", icon="FILE_REFRESH")
    for trail in found:
        mod = trail.modifiers.get(MODIFIER)
        if mod is None:
            continue
        kind = trail.mograph_trail.kind
        box = layout.box()
        row = box.row(align=True)
        row.label(text=trail.name, icon=next(i[3] for i in KINDS if i[0] == kind))
        row.prop(trail, "hide_viewport", text="", emboss=False)
        row.prop(trail, "hide_render", text="", emboss=False)
        row.operator("mograph_trails.remove", text="", icon="X", emboss=False).trail = trail.name
        col = box.column(align=True)
        if kind == "TRACER":
            sub = col.row(align=True)
            sub.active = not get_input(mod, "Whole Path")
            draw_input(sub, mod, "Length")
            for name in ("Thickness", "Taper", "Fade"):
                draw_input(col, mod, name)
            draw_input(box, mod, "Whole Path")
        else:
            for name in ("Copies", "Gap", "End Size"):
                draw_input(col, mod, name)
            sub = col.row(align=True)
            sub.active = bool(get_input(mod, "Ghost"))
            draw_input(sub, mod, "Fade")
            draw_input(box, mod, "Ghost", text="Ghost Color")
        if kind == "TRACER" or get_input(mod, "Ghost"):
            col = box.column(align=True)
            col.use_property_split, col.use_property_decorate = True, False
            _look(col, trail, mod)


CLASSES = (MOGRAPH_PG_TrailTarget, MOGRAPH_PG_Trail, MOGRAPH_OT_TrailAdd, MOGRAPH_OT_TrailUpdate, MOGRAPH_OT_TrailRemove)


def _update_file(*_args):
    nodes.upgrade()


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.mograph_trail = PointerProperty(type=MOGRAPH_PG_Trail)
    later.add_update(_update_file)


def unregister():
    later.remove_update(_update_file)
    if hasattr(bpy.types.Object, "mograph_trail"):
        del bpy.types.Object.mograph_trail
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
