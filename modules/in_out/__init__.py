# SPDX-License-Identifier: GPL-2.0-or-later
"""In and Out animations: one click makes objects or clones appear and leave.

Objects get normal keyframes on their Delta Location and Delta Scale. Their own keyframes are
never touched, and the result plays and renders without this add-on. A Cloner gets a modifier
that brings its clones in one after another.
"""

import random
import uuid

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy.types import Operator, PropertyGroup
from mathutils import Matrix, Vector

from .. import keys, later
from . import nodes

STYLES = (
    ("POP", "Pop", "Grow from nothing, a little too big at first", "FULLSCREEN_ENTER", 0),
    ("SLIDE", "Slide", "Move in from one side and slow down", "FORWARD", 1),
    ("BOUNCE", "Bounce", "Fall in and bounce until it rests", "SORT_ASC", 2),
    ("SCALE", "Scale", "Grow smoothly from nothing", "ZOOM_IN", 3),
)
SECONDS = {"POP": 0.7, "SLIDE": 0.8, "BOUNCE": 1.2, "SCALE": 0.6}
GROWS = {"POP", "SCALE"}
CURVE = {"POP": "BACK", "SLIDE": "QUART", "BOUNCE": "BOUNCE", "SCALE": "CUBIC"}
SIDES = (
    ("LEFT", "Left", "From the left (-X)", 0), ("RIGHT", "Right", "From the right (+X)", 1),
    ("TOP", "Top", "From above (+Z)", 2), ("BOTTOM", "Bottom", "From below (-Z)", 3),
    ("FRONT", "Front", "From the front (-Y)", 4), ("BACK", "Back", "From behind (+Y)", 5),
)
WAY = {"LEFT": (-1, 0, 0), "RIGHT": (1, 0, 0), "TOP": (0, 0, 1), "BOTTOM": (0, 0, -1), "FRONT": (0, -1, 0), "BACK": (0, 1, 0)}
ORDERS = (
    ("INDEX", "One by One", "In the order of their names, or of the clones", 0),
    ("X", "Left to Right", "The one on the left comes first", 1),
    ("Z", "Bottom to Top", "The lowest one comes first", 2),
    ("CENTER", "From the Center", "The middle comes first, the outside last", 3),
    ("RANDOM", "Random", "A random order", 4),
)
# Everything that objects animated together have in common.
SHARED = ("use_in", "in_style", "in_start", "in_length", "in_side", "use_out", "out_style", "out_end", "out_length", "out_side",
          "distance", "overshoot", "pivot", "hide", "stagger", "order", "reverse", "seed")
CHANNELS = ("delta_location", "delta_scale")
TYPES = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "VOLUME", "EMPTY", "LIGHT", "GREASEPENCIL", "ARMATURE",
         "LATTICE"}

_busy = False


def supported(obj):
    return (obj is not None and obj.type in TYPES and getattr(obj, "is_editable", not obj.library)
            and not getattr(getattr(obj, "mograph_trail", None), "kind", ""))


def is_cloner(obj):
    return bool(getattr(getattr(obj, "procedural_cloner", None), "is_cloner", False))


def active(obj):
    return obj is not None and obj.mograph_in_out.group != ""


def members(obj):
    """All objects that were animated together with this one."""
    group = obj.mograph_in_out.group
    return [o for o in bpy.data.objects if group and o.mograph_in_out.group == group and o.users_scene] or [obj]


# ---------------------------------------------------------------- the clones of a Cloner

def modifier(obj):
    return next((m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get("mf_in_out")), None)


def _build_clones(obj):
    from ..procedural_cloner import MODIFIER_NAME, set_input
    from ..procedural_cloner.formula import get_modifier
    s = obj.mograph_in_out
    mod = modifier(obj)
    if mod is None:
        mod = obj.modifiers.new(nodes.NAME, "NODES")
        mod.show_expanded = False
        mod.node_group = nodes.group()
    elif mod.node_group.get("mf_in_out") != nodes.VERSION or mod.node_group.library:
        _update_file()
        if mod.node_group.library:
            mod.node_group = nodes.group()
    # Right behind the cloner, in front of the deformers.
    formula = get_modifier(obj)
    front = obj.modifiers.find(formula.name if formula else MODIFIER_NAME)
    here = obj.modifiers.find(mod.name)
    if front >= 0 and here != front + 1:
        obj.modifiers.move(here, front + 1 if here > front else front)
    turn = obj.matrix_world.to_3x3()
    turn = turn.inverted() if abs(turn.determinant()) > 1e-9 else Matrix.Identity(3)
    values = {
        "Use In": s.use_in, "In Style": _number("in_style", s), "In Start": s.in_start, "In Length": s.in_length,
        "In Move": tuple(turn @ (Vector(WAY[s.in_side]) * s.distance)),
        "Use Out": s.use_out, "Out Style": _number("out_style", s), "Out End": s.out_end, "Out Length": s.out_length,
        "Out Move": tuple(turn @ (Vector(WAY[s.out_side]) * s.distance)),
        "Spread": 0.0, "Delay Each": s.stagger, "Order": _number("order", s), "Reverse": s.reverse, "Seed": s.seed,
        "Overshoot": s.overshoot, "Hide": s.hide,
    }
    for name, value in values.items():
        set_input(mod, name, float(value) if name in {"In Start", "In Length", "Out End", "Out Length"} else value)


def _update_file(*_args):
    """Version 1 kept the delay of all clones together. Where that is still what the panel says, keep the delay of each."""
    from ..procedural_cloner import get_input, set_input
    old = nodes.upgrade()
    for obj in bpy.data.objects if old else ():
        mod = modifier(obj) if active(obj) and is_cloner(obj) else None
        if mod is None or mod.node_group not in old:
            continue
        s, count = obj.mograph_in_out, clone_count(obj)
        if count > 1 and abs(get_input(mod, "Spread") - s.stagger * (count - 1)) < 1e-3:
            set_input(mod, "Spread", 0.0)
            set_input(mod, "Delay Each", s.stagger)


def clone_count(obj):
    return len(keys.clones_of(bpy.context.evaluated_depsgraph_get(), obj))


def _number(prop, s):
    return s.bl_rna.properties[prop].enum_items[getattr(s, prop)].value


# ---------------------------------------------------------------- keyframes of an object

def _local(obj):
    """Rotation and scale of the object without what this tool adds."""
    if obj.rotation_mode == "QUATERNION":
        turn = obj.delta_rotation_quaternion.to_matrix() @ obj.rotation_quaternion.to_matrix()
    elif obj.rotation_mode == "AXIS_ANGLE":
        angle, *axis = obj.rotation_axis_angle
        turn = Matrix.Rotation(angle, 3, Vector(axis) if any(axis) else Vector((0, 0, 1)))
    else:
        turn = obj.delta_rotation_euler.to_matrix() @ obj.rotation_euler.to_matrix()
    size = Vector(a * b for a, b in zip(obj.scale, obj.mograph_in_out.base_scale))
    return turn, size


def _shift(obj):
    """How far the object has to move to grow from its middle or its bottom, not from its origin."""
    s = obj.mograph_in_out
    if s.pivot == "ORIGIN" or obj.type in {"EMPTY", "LIGHT"}:
        return Vector()
    corners = [Vector(c) for c in obj.bound_box]
    low = Vector(min(c[k] for c in corners) for k in range(3))
    high = Vector(max(c[k] for c in corners) for k in range(3))
    turn, size = _local(obj)
    point = (low + high) / 2
    if s.pivot == "BOTTOM":
        placed = [turn @ Vector(a * b for a, b in zip(c, size)) for c in corners]
        middle = turn @ Vector(a * b for a, b in zip(point, size))
        return Vector((middle.x, middle.y, min(p.z for p in placed)))
    return turn @ Vector(a * b for a, b in zip(point, size))


def _away(obj, side):
    move = Vector(WAY[side]) * obj.mograph_in_out.distance
    if obj.parent:
        m = (obj.parent.matrix_world @ obj.matrix_parent_inverse).to_3x3()
        if abs(m.determinant()) > 1e-9:
            move = m.inverted() @ move
    return move


def times(obj):
    """First and last frame of the In and of the Out part, this object's own delay included."""
    s = obj.mograph_in_out
    a = s.in_start + round(s.delay)
    b = a + s.in_length
    d = s.out_end - round(s.delay_all - s.delay)
    c = d - s.out_length
    if s.use_in and s.use_out and c < b:
        c = b
        d = max(d, c + 1)
    return a, b, c, d


def _build_keys(obj):
    s = obj.mograph_in_out
    a, b, c, d = times(obj)
    base_loc, base_scale = Vector(s.base_location), Vector(s.base_scale)
    shift = _shift(obj)
    loc, size = [], []                       # (frame, value, interpolation, easing)
    if s.use_in:
        kind = CURVE[s.in_style]
        if s.in_style in GROWS:
            size += [(a, Vector(), kind, "EASE_OUT"), (b, base_scale, "LINEAR", "AUTO")]
            loc += [(a, base_loc + shift, kind, "EASE_OUT"), (b, base_loc, "LINEAR", "AUTO")]
        else:
            if s.hide:
                size += [(a - 1, Vector(), "CONSTANT", "AUTO"), (a, base_scale, "LINEAR", "AUTO")]
            loc += [(a, base_loc + _away(obj, s.in_side), kind, "EASE_OUT"), (b, base_loc, "LINEAR", "AUTO")]
    if s.use_out:
        kind = CURVE[s.out_style]
        if s.out_style in GROWS:
            size += [(c, base_scale, kind, "EASE_IN"), (d, Vector(), "LINEAR", "AUTO")]
            loc += [(c, base_loc, kind, "EASE_IN"), (d, base_loc + shift, "LINEAR", "AUTO")]
        else:
            if s.hide:
                size += [(d - 1, base_scale, "CONSTANT", "AUTO"), (d, Vector(), "LINEAR", "AUTO")]
            loc += [(c, base_loc, kind, "EASE_IN"), (d, base_loc + _away(obj, s.out_side), "LINEAR", "AUTO")]
    keys.own(obj)
    keys.drop(obj, *CHANNELS)
    obj.delta_location, obj.delta_scale = base_loc, base_scale
    for path, points in (("delta_location", loc), ("delta_scale", size)):
        clean = {}
        for frame, value, kind, easing in points:
            clean[frame] = (value, kind, easing)          # an Out that starts where the In ends wins that key
        if len({tuple(v[0]) for v in clean.values()}) < 2:
            continue
        for k in range(3):
            keys.write(obj, path, k, [(f, v[k], kind, easing, s.overshoot) for f, (v, kind, easing) in sorted(clean.items())])
    keys.refresh(obj)


# ---------------------------------------------------------------- objects together

def _resting(obj):
    """Where the object stands without In and Out."""
    s = obj.mograph_in_out
    spot = obj.location + Vector(s.base_location)
    return (obj.parent.matrix_world @ obj.matrix_parent_inverse) @ spot if obj.parent else spot


def _delays(objs):
    s = objs[0].mograph_in_out
    n = len(objs)
    ranked = sorted(objs, key=lambda o: o.name)
    if s.order in {"X", "Z"}:
        ranked.sort(key=lambda o: round(_resting(o)["XYZ".index(s.order)], 4))
    elif s.order == "CENTER":
        spots = [_resting(o) for o in ranked]
        middle = Vector((min(p[k] for p in spots) + max(p[k] for p in spots)) / 2 for k in range(3))
        ranked.sort(key=lambda o: round((_resting(o) - middle).length, 4))
    elif s.order == "RANDOM":
        random.Random(s.seed).shuffle(ranked)
    if s.reverse:
        ranked.reverse()
    for i, obj in enumerate(ranked):
        obj.mograph_in_out.delay = i * s.stagger
        obj.mograph_in_out.delay_all = (n - 1) * s.stagger


def build(objs):
    """Write the animation of objects that belong together."""
    from .. import auto_motion, perfect_loop, trails
    objs = [o for o in objs if supported(o)]
    if not objs:
        return
    with perfect_loop.paused(objs), auto_motion.lifted(objs):
        singles = [o for o in objs if not is_cloner(o)]
        if singles:
            _delays(singles)
        for obj in objs:
            if is_cloner(obj):
                _build_clones(obj)
            else:
                _build_keys(obj)
    trails.follow(objs)


def _changed(self, _context):
    global _busy
    if _busy or not self.group:
        return
    _busy = True
    try:
        objs = members(self.id_data)
        for obj in objs:
            other = obj.mograph_in_out
            if other != self:
                for name in SHARED:
                    if getattr(other, name) != getattr(self, name):
                        setattr(other, name, getattr(self, name))
        with later.slider():
            build(objs)
    finally:
        _busy = False


def clear(obj):
    """Take In and Out away and leave the object as it was."""
    s = obj.mograph_in_out
    if not s.group:
        return
    from .. import auto_motion, perfect_loop
    with perfect_loop.paused([obj]), auto_motion.lifted([obj]):
        mod = modifier(obj)
        if mod:
            obj.modifiers.remove(mod)
        if not is_cloner(obj):
            keys.own(obj)
            keys.drop(obj, *CHANNELS)
            obj.delta_location, obj.delta_scale = s.base_location, s.base_scale
        s.group = ""
        s.use_in = s.use_out = False
        keys.refresh(obj)


# ---------------------------------------------------------------- settings

def _own(kind, **k):
    return kind(update=_changed, options=set(), **k)


class MOGRAPH_PG_InOut(PropertyGroup):
    group: StringProperty(options={"HIDDEN"})
    delay: FloatProperty(options={"HIDDEN"})
    delay_all: FloatProperty(options={"HIDDEN"})
    base_location: FloatVectorProperty(options={"HIDDEN"}, subtype="TRANSLATION")
    base_scale: FloatVectorProperty(options={"HIDDEN"}, default=(1, 1, 1))

    use_in: _own(BoolProperty, name="In", description="Animate how it appears", default=False)
    in_style: _own(EnumProperty, name="In Style", items=[i for i in STYLES], description="How it appears")
    in_start: _own(IntProperty, name="Start", description="Frame where the first one starts to appear", default=1)
    in_length: _own(IntProperty, name="Length", description="Frames each one takes to appear", default=20, min=1, soft_max=200)
    in_side: _own(EnumProperty, name="From", items=SIDES, default="LEFT", description="Side it comes from")
    use_out: _own(BoolProperty, name="Out", description="Animate how it leaves", default=False)
    out_style: _own(EnumProperty, name="Out Style", items=[i for i in STYLES], description="How it leaves")
    out_end: _own(IntProperty, name="End", description="Frame where the last one is gone", default=100)
    out_length: _own(IntProperty, name="Length", description="Frames each one takes to leave", default=20, min=1, soft_max=200)
    out_side: _own(EnumProperty, name="To", items=SIDES, default="RIGHT", description="Side it leaves to")
    distance: _own(FloatProperty, name="Distance", subtype="DISTANCE", default=4.0, min=0.0, soft_max=100.0,
                   description="How far away Slide and Bounce start or end")
    overshoot: _own(FloatProperty, name="Overshoot", default=1.7, min=0.0, max=10.0, description="How much too big Pop gets")
    pivot: _own(EnumProperty, name="Grow From", default="CENTER", items=(
        ("CENTER", "Middle", "Grow from the middle of the object", 0), ("BOTTOM", "Bottom", "Grow from the ground up", 1),
        ("ORIGIN", "Origin", "Grow from the object's origin point", 2)), description="The point Pop and Scale grow from")
    hide: _own(BoolProperty, name="Hide Before and After", default=True, description="Slide and Bounce stay invisible while they wait")
    stagger: _own(FloatProperty, name="Delay Each", default=0.0, min=0.0, soft_max=20.0, precision=2, step=50,
                  description="Frames between one object or clone and the next")
    order: _own(EnumProperty, name="Order", items=ORDERS, description="Which one comes first")
    reverse: _own(BoolProperty, name="Reverse", default=False, description="Turn the order around")
    seed: _own(IntProperty, name="Seed", default=0, description="Another random order")


# ---------------------------------------------------------------- buttons

def _reach(obj):
    """A good distance to come from: a few times the size of the object."""
    return max(2.0, round(max(obj.dimensions) * 2.5, 1)) if not active(obj) else obj.mograph_in_out.distance


class MOGRAPH_OT_InOutApply(Operator):
    bl_idname = "mograph_in_out.apply"
    bl_label = "In and Out"
    bl_options = {"REGISTER", "UNDO"}

    style: EnumProperty(name="Style", items=[i for i in STYLES])
    when: EnumProperty(name="Animate", default="IN", items=(
        ("IN", "In", "Appear, starting at the current frame"),
        ("OUT", "Out", "Leave, gone at the last frame of the scene"),
        ("BOTH", "In and Out", "Appear at the first frame and be gone at the last one")))

    @classmethod
    def description(cls, _context, properties):
        return next(i[2] for i in STYLES if i[0] == properties.style) + ". On a Cloner the clones come one after another"

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(supported(o) for o in context.selected_objects)

    def execute(self, context):
        from .. import auto_motion, perfect_loop
        objs = [o for o in context.selected_objects if supported(o)]
        with perfect_loop.paused(objs), auto_motion.lifted(objs):
            return self._apply(context)

    def _apply(self, context):
        global _busy
        scene = context.scene
        fps = scene.render.fps / scene.render.fps_base
        chosen = [o for o in context.selected_objects if supported(o)]
        cloners = [o for o in chosen if is_cloner(o)]
        singles = [o for o in chosen if not is_cloner(o)]
        skipped = [o for o in singles if not active(o) and any(fc.data_path in CHANNELS for fc in keys.curves(o))]
        singles = [o for o in singles if o not in skipped]
        if skipped:
            self.report({"WARNING"}, f"{skipped[0].name} already has its own delta keyframes, so it was left alone")
        length = max(2, round(SECONDS[self.style] * fps))
        done = 0
        for objs in [singles] * bool(singles) + [[c] for c in cloners]:
            first = context.active_object if context.active_object in objs else objs[0]
            fresh = not active(first)
            _busy = True
            try:
                s = first.mograph_in_out
                if fresh:
                    s.distance = max(_reach(o) for o in objs)
                    count = clone_count(first) if is_cloner(first) else len(objs)
                    s.stagger = 0.0 if count < 2 else max(0.05, min(3.0 if count < 15 else 2.0, round(fps * 1.25 / count, 2)))
                    s.use_in = s.use_out = False
                    s.in_side, s.out_side = "LEFT", "RIGHT"
                if self.when in {"IN", "BOTH"}:
                    s.use_in, s.in_style, s.in_length = True, self.style, length
                    s.in_start = scene.frame_start if self.when == "BOTH" else scene.frame_current
                    s.in_side = "TOP" if self.style == "BOUNCE" else "LEFT" if s.in_side == "TOP" else s.in_side
                if self.when in {"OUT", "BOTH"}:
                    s.use_out, s.out_style, s.out_length, s.out_end = True, self.style, length, scene.frame_end
                    s.out_side = "TOP" if self.style == "BOUNCE" else "RIGHT" if s.out_side == "TOP" else s.out_side
                group = uuid.uuid4().hex
                for obj in objs:
                    other = obj.mograph_in_out
                    if not other.group:
                        other.base_location, other.base_scale = obj.delta_location, obj.delta_scale
                    other.group = group
                    if other != s:
                        for name in SHARED:
                            setattr(other, name, getattr(s, name))
                build(objs)
                done += len(objs)
            except Exception as exc:
                self.report({"WARNING"}, f"Could not animate {objs[0].name}: {exc}")
            finally:
                _busy = False
        return {"FINISHED"} if done else {"CANCELLED"}


class MOGRAPH_OT_InOutRemove(Operator):
    bl_idname = "mograph_in_out.remove"
    bl_label = "Remove In and Out"
    bl_description = "Take In and Out away from everything that was animated together. Your own keyframes stay"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and active(context.active_object)

    def execute(self, context):
        for obj in members(context.active_object):
            clear(obj)
        return {"FINISHED"}


# ---------------------------------------------------------------- panel

def _part(layout, s, which):
    style = getattr(s, which + "_style")
    box = layout.box()
    row = box.row(align=True)
    row.prop(s, "use_" + which, text="")
    row.label(text="In" if which == "in" else "Out")
    if not getattr(s, "use_" + which):
        return
    row.prop(s, which + "_style", text="")
    row = box.row(align=True)
    row.prop(s, "in_start" if which == "in" else "out_end")
    row.prop(s, which + "_length")
    if style not in GROWS:
        box.prop(s, which + "_side")


def draw(layout, context, fold):
    settings = context.scene.mograph_gen
    layout.row(align=True).prop(settings, "in_out_when", expand=True)
    grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.scale_y = 1.2
    for key, label, _tip, icon, _n in STYLES:
        op = grid.operator("mograph_in_out.apply", text=label, icon=icon)
        op.style, op.when = key, settings.in_out_when
    obj = context.active_object
    if not active(obj):
        if not any(supported(o) for o in context.selected_objects):
            layout.label(text="Select what should move", icon="INFO")
        return
    s = obj.mograph_in_out
    count = len(members(obj))
    row = layout.row(align=True)
    row.label(text=f"{count} objects together" if count > 1 else obj.name, icon="ACTION")
    row.operator("mograph_in_out.remove", text="", icon="X", emboss=False)
    _part(layout, s, "in")
    _part(layout, s, "out")
    if count > 1 or is_cloner(obj):
        col = layout.column(align=True)
        col.prop(s, "stagger")
        row = col.row(align=True)
        row.prop(s, "order", text="")
        row.prop(s, "reverse", text="", icon="ARROW_LEFTRIGHT")
        if s.order == "RANDOM":
            col.prop(s, "seed")
        if is_cloner(obj):
            from ..procedural_cloner import get_input
            from ..procedural_cloner.formula import realize_modifier
            real = realize_modifier(obj)
            if real and get_input(real, "Realize Instances"):
                layout.label(text="Turn off Realize in Clone", icon="ERROR")
    body = fold(layout, "in_out_more", "More", "OPTIONS")
    if body:
        col = body.column()
        col.use_property_split, col.use_property_decorate = True, False
        styles = {getattr(s, w + "_style") for w in ("in", "out") if getattr(s, "use_" + w)}
        if styles - GROWS:
            col.prop(s, "distance")
            col.prop(s, "hide")
        if "POP" in styles:
            col.prop(s, "overshoot")
        if styles & GROWS and not is_cloner(obj):
            col.prop(s, "pivot")


CLASSES = (MOGRAPH_PG_InOut, MOGRAPH_OT_InOutApply, MOGRAPH_OT_InOutRemove)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.mograph_in_out = bpy.props.PointerProperty(type=MOGRAPH_PG_InOut)
    later.add_update(_update_file)


def unregister():
    later.remove_update(_update_file)
    if hasattr(bpy.types.Object, "mograph_in_out"):
        del bpy.types.Object.mograph_in_out
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
