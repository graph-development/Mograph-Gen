# SPDX-License-Identifier: GPL-2.0-or-later
"""Auto Motion: objects wiggle, go back and forth, pulse or keep turning, without keyframes.

Blender's own F-Curve modifiers on the delta channels do the moving, so it adds to the keyframes of the
object and of In and Out, and it plays and renders without this add-on. The clones of a Cloner move with
the Auto Motion effector instead."""

import math
import random
import uuid
from contextlib import contextmanager

import bpy
from bpy.props import EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from .. import keys, later
from ..in_out import is_cloner
from ..procedural_cloner.motion import WAVES, WIGGLE_BEATS

NAME = "Auto Motion"
KINDS = (
    ("WIGGLE", "Wiggle", "Small random moves, as if it floats", "RNDCURVE", 0),
    ("SWING", "Back and Forth", "To one side and to the other", "ARROW_LEFTRIGHT", 1),
    ("PULSE", "Pulse", "Grow and shrink", "FULLSCREEN_ENTER", 2),
    ("TURN", "Keep Turning", "Turn all the time", "FILE_REFRESH", 3),
)
SPEED = {"WIGGLE": 0.5, "SWING": 0.5, "PULSE": 1.0, "TURN": 0.25}
CHANNELS = ("delta_location", "delta_rotation_euler", "delta_scale")
WITHOUT_ANGLES = {"QUATERNION", "AXIS_ANGLE"}
SHARED = ("kind", "speed", "move", "turn", "size", "spin", "offset", "seed")
_busy = False


def supported(obj):
    return (obj is not None and getattr(obj, "is_editable", not obj.library)
            and not getattr(getattr(obj, "mograph_trail", None), "kind", ""))


def active(obj):
    s = getattr(obj, "mograph_motion", None)
    return s is not None and s.group != ""


def members(obj):
    group = obj.mograph_motion.group
    return [o for o in bpy.data.objects if group and o.mograph_motion.group == group and o.users_scene] or [obj]


# ---------------------------------------------------------------- the waves

def _ours(fc):
    return [m for m in fc.modifiers if m.name.startswith(NAME)]


def only_ours(fc):
    """A curve that is only there for Auto Motion: it has no keyframes."""
    return not len(fc.keyframe_points) and len(fc.modifiers) and len(_ours(fc)) == len(fc.modifiers)


def _curve(obj, path, index):
    found = next((fc for fc in keys.curves(obj) if fc.data_path == path and fc.array_index == index), None)
    if found is None:
        obj.keyframe_insert(path, index=index, frame=0)
        found = next(fc for fc in keys.curves(obj) if fc.data_path == path and fc.array_index == index)
        found.keyframe_points.clear()
    return found


def _limit(obj, mod, path, hides):
    """An object that is still hidden by In and Out has no size, and must not get one from a Pulse."""
    s = getattr(obj, "mograph_in_out", None)
    if path != "delta_scale" or not hides or s is None or not s.group or not (s.use_in or s.use_out):
        return
    from ..in_out import times
    a, b, c, d = times(obj)
    mod.use_restricted_range = True
    mod.frame_start, mod.frame_end = b if s.use_in else -1e5, c if s.use_out else 1e6
    mod.blend_in, mod.blend_out = (5 if s.use_in else 0), (5 if s.use_out else 0)


def _wave(obj, path, index, base, waves, beat, start):
    """waves: (beats, size, phase in turns). beat: turns per frame."""
    fc = _curve(obj, path, index)
    free = not len(fc.keyframe_points) and not len(fc.modifiers)
    for i, (rate, size, phase) in enumerate(waves):
        mod = fc.modifiers.new("FNGENERATOR")
        mod.name = f"{NAME} {i + 1}"
        mod.function_type, mod.use_additive = "SIN", True
        mod.amplitude, mod.phase_multiplier = size, math.tau * rate * beat
        mod.phase_offset = math.tau * (phase - rate * beat * start)
        mod.value_offset = base if free and not i else 0.0
        _limit(obj, mod, path, hides=len(fc.keyframe_points) > 0)
    fc.update()


def _spin(obj, index, base, per_frame, start):
    fc = _curve(obj, "delta_rotation_euler", index)
    free = not len(fc.keyframe_points) and not len(fc.modifiers)
    mod = fc.modifiers.new("GENERATOR")
    mod.name, mod.use_additive, mod.poly_order = NAME, True, 1
    mod.coefficients = ((base if free else 0.0) - per_frame * start, per_frame)
    fc.update()


def _strip(obj):
    """Take our waves off and put the object back where it was."""
    keys.own(obj)
    s, found = obj.mograph_motion, keys.curves(obj)
    for fc in list(found):
        mine = _ours(fc)
        if fc.data_path not in CHANNELS or not mine:
            continue
        for mod in mine:
            fc.modifiers.remove(mod)
        if not len(fc.keyframe_points) and not len(fc.modifiers):
            path, index = fc.data_path, fc.array_index
            found.remove(fc)
            base = {"delta_location": s.base_location, "delta_rotation_euler": s.base_turn, "delta_scale": s.base_scale}[path]
            getattr(obj, path)[index] = base[index]
    ad = obj.animation_data
    if ad and ad.action and ad.action.name.startswith(NAME) and not len(keys.curves(obj)):
        action, ad.action = ad.action, None
        if not action.users:
            bpy.data.actions.remove(action)


def _write(obj, number, count):
    s, scene = obj.mograph_motion, bpy.context.scene
    _strip(obj)
    had = obj.animation_data and obj.animation_data.action
    beat = s.loop_speed or s.speed
    beat /= scene.render.fps / scene.render.fps_base
    start = scene.frame_start
    turns = [angle * beat for angle in s.spin]             # per frame
    if s.loop_speed:                                       # in a Perfect Loop every axis makes whole turns of its own
        length = scene.frame_end - scene.frame_start + 1
        turns = [whole("TURN", t / math.tau, length) * math.tau for t in turns]
    late = -s.offset * number / count                       # the last one is almost back at the first: a wave without a seam
    if s.kind == "TURN":
        for k in range(3):
            if s.spin[k]:
                _spin(obj, k, s.base_turn[k], turns[k], start)
    else:
        rnd = random.Random(f"{s.seed} {number}")
        jobs = [("delta_location", s.base_location, s.move), ("delta_rotation_euler", s.base_turn, s.turn)]
        if s.kind == "PULSE":
            jobs = [("delta_scale", s.base_scale, tuple(s.size * v for v in s.base_scale))]
        for path, base, amounts in jobs:
            for k in range(3):
                phases = [rnd.random() for _w in WAVES]
                if not amounts[k]:
                    continue
                if s.kind == "WIGGLE":
                    waves = [(rate, amounts[k] * size / 1.7, phase) for (rate, size), phase in zip(WAVES, phases)]
                else:
                    waves = [(1.0, amounts[k], late)]
                _wave(obj, path, k, base[k], waves, beat, start)
    if not had and obj.animation_data and obj.animation_data.action:
        obj.animation_data.action.name = f"{NAME} {obj.name}"
    keys.refresh(obj)


def build(objs):
    from .. import perfect_loop, trails
    objs = [o for o in objs if active(o)]
    if not objs:
        return
    with perfect_loop.paused(objs):
        for i, obj in enumerate(sorted(objs, key=lambda o: o.name)):
            _write(obj, i, len(objs))
    trails.follow(objs)


@contextmanager
def lifted(objs):
    """Take the waves away while another tool writes to the same channels, then put them back."""
    moving = [o for o in objs if active(o)]
    for obj in moving:
        _strip(obj)
    try:
        yield
    finally:
        done = set()
        for obj in moving:
            if obj.mograph_motion.group not in done:
                done.add(obj.mograph_motion.group)
                for i, o in enumerate(group := sorted(members(obj), key=lambda o: o.name)):
                    s = o.mograph_motion
                    if o in moving:
                        for path, own in (("delta_location", "base_location"), ("delta_scale", "base_scale")):
                            if not any(fc.data_path == path for fc in keys.curves(o)):
                                setattr(s, own, getattr(o, path))
                        _write(o, i, len(group))


def clear(obj):
    from .. import perfect_loop
    if not active(obj):
        return
    with perfect_loop.paused([obj]):
        _strip(obj)
        obj.mograph_motion.group = ""
        keys.refresh(obj)


def set_loop(objs, seconds):
    """Perfect Loop asks for a whole number of moves. None: the user's own speed again."""
    changed = False
    for obj in objs:
        if not active(obj):
            continue
        s = obj.mograph_motion
        new = 0.0 if seconds is None else whole(s.kind, s.speed, seconds, max(abs(v) for v in s.spin))
        if abs(new - s.loop_speed) > 1e-9:
            s.loop_speed = new
            changed = True
            group = sorted(members(obj), key=lambda o: o.name)
            _write(obj, group.index(obj), len(group))
    return changed


def whole(kind, speed, seconds, angle=math.tau):
    """The nearest speed that is back at the start after this time."""
    beats = WIGGLE_BEATS if kind == "WIGGLE" else math.tau / angle if kind == "TURN" and angle > 1e-6 else 1
    turns = speed * seconds / beats
    return 0.0 if abs(turns) < 1e-6 else math.copysign(max(1, round(abs(turns))), turns) * beats / seconds


# ---------------------------------------------------------------- settings

def _turns(s):
    return s.kind == "TURN" and any(s.spin) or s.kind in {"WIGGLE", "SWING"} and any(s.turn)


def _turn_keys(obj):
    """Rotation keyframes that would not work any more with another rotation mode."""
    return any("rotation" in fc.data_path and not (fc.data_path == "delta_rotation_euler" and only_ours(fc)) for fc in keys.curves(obj))


def _use_angles(obj):
    """Turning adds angles, and Blender only looks at them when the object does not rotate with quaternions."""
    if _turn_keys(obj):
        return False
    more = obj.delta_rotation_quaternion.to_euler() if obj.rotation_mode == "QUATERNION" else None
    obj.rotation_mode = "XYZ"
    if more is not None:
        obj.delta_rotation_euler = more
    return True


def _changed(self, _context):
    global _busy
    if _busy or not self.group:
        return
    _busy = True
    try:
        objs = members(self.id_data)
        for obj in objs:
            other = obj.mograph_motion
            if other != self:
                for name in SHARED:
                    setattr(other, name, getattr(self, name))
            other.loop_speed = 0.0
            if _turns(self) and obj.rotation_mode in WITHOUT_ANGLES and _use_angles(obj):
                other.base_turn = obj.delta_rotation_euler
        with later.slider():
            build(objs)
    finally:
        _busy = False


def _own(kind, **k):
    return kind(update=_changed, options=set(), **k)


class MOGRAPH_PG_Motion(PropertyGroup):
    group: StringProperty(options={"HIDDEN"})
    loop_speed: FloatProperty(options={"HIDDEN"})
    base_location: FloatVectorProperty(options={"HIDDEN"}, subtype="TRANSLATION")
    base_turn: FloatVectorProperty(options={"HIDDEN"}, subtype="EULER")
    base_scale: FloatVectorProperty(options={"HIDDEN"}, default=(1, 1, 1))

    kind: _own(EnumProperty, name="Motion", items=KINDS, description="How it moves")
    speed: _own(FloatProperty, name="Speed", default=0.5, soft_min=0.0, soft_max=5.0, step=5, description="Moves or turns per second")
    move: _own(FloatVectorProperty, name="Move", subtype="TRANSLATION", description="How far it moves to each side")
    turn: _own(FloatVectorProperty, name="Turn", subtype="EULER", description="How far it turns to each side")
    size: _own(FloatProperty, name="Size", default=0.1, soft_min=0.0, soft_max=1.0, subtype="FACTOR", description="How much it grows and shrinks")
    spin: _own(FloatVectorProperty, name="Turn", subtype="EULER", default=(0, 0, math.tau), description="The angle of one turn, for each axis")
    offset: _own(FloatProperty, name="Offset", default=1.0, soft_min=0.0, soft_max=2.0, step=5,
                 description="How far each object is behind the one before it. 0 moves all of them together")
    seed: _own(IntProperty, name="Seed", default=0, description="Other random moves")


# ---------------------------------------------------------------- buttons

def _on_clones(context, obj, kind):
    from ..procedural_cloner import get_cloner_modifier, set_input, stack
    mod, cfg = get_cloner_modifier(obj), obj.procedural_cloner
    if mod is None:
        return False
    if kind == "PULSE":
        cfg.motion_type = "SWING"
        values = {"Motion Position": (0, 0, 0), "Motion Rotation": (0, 0, 0), "Motion Scale": (.3, .3, .3)}
    else:
        cfg.motion_type = kind
        values = {"Motion Position": (0, 0, .3), "Motion Rotation": (.2, .2, .2) if kind == "WIGGLE" else (0, 0, 0), "Motion Scale": (0, 0, 0)}
    for name, value in {**values, "Motion Speed": SPEED[kind], "Motion Enable": True}.items():
        set_input(mod, name, tuple(map(float, value)) if isinstance(value, tuple) else value)
    cfg.effector_closed = ",".join(k for k in cfg.effector_closed.split(",") if k != "motion")
    stack.remember(obj)
    return True


class MOGRAPH_OT_MotionApply(Operator):
    bl_idname = "mograph_motion.apply"
    bl_label = "Auto Motion"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Motion", items=KINDS)

    @classmethod
    def description(cls, _context, properties):
        return next(i[2] for i in KINDS if i[0] == properties.kind) + ". Without keyframes. On a Cloner every clone moves"

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(supported(o) for o in context.selected_objects)

    def execute(self, context):
        global _busy
        chosen = [o for o in context.selected_objects if supported(o)]
        singles = [o for o in chosen if not is_cloner(o)]
        done = sum(_on_clones(context, o, self.kind) for o in chosen if is_cloner(o))
        ready = []
        for obj in singles:
            if self.kind in {"WIGGLE", "TURN"} and obj.rotation_mode in WITHOUT_ANGLES and not _use_angles(obj):
                self.report({"WARNING"}, f"{obj.name} has quaternion keyframes. Parent it to an empty and move the empty")
                continue
            if any(d.data_path in CHANNELS for d in (obj.animation_data.drivers if obj.animation_data else ())):
                self.report({"WARNING"}, f"{obj.name} has drivers on its delta values, so it was left alone")
                continue
            ready.append(obj)
        if ready:
            first = context.active_object if context.active_object in ready else ready[0]
            _busy = True
            try:
                from .. import perfect_loop
                with perfect_loop.paused(ready):
                    s, group = first.mograph_motion, uuid.uuid4().hex
                    if not active(first) or s.kind != self.kind:
                        reach = max(max(o.dimensions) for o in ready) or 1.0
                        far = round(max(0.01, reach * (.08 if self.kind == "WIGGLE" else .5)), 3)
                        s.kind, s.speed = self.kind, SPEED[self.kind]
                        s.move = (far, far, far) if self.kind == "WIGGLE" else (0, 0, far)
                        s.turn = (math.radians(4),) * 3 if self.kind == "WIGGLE" else (0, 0, 0)
                    for obj in ready:
                        other = obj.mograph_motion
                        if other.group:
                            _strip(obj)
                        inside = getattr(obj, "mograph_in_out", None)
                        inside = inside if inside is not None and inside.group else None
                        other.base_location = inside.base_location if inside else obj.delta_location
                        other.base_scale = inside.base_scale if inside else obj.delta_scale
                        other.base_turn = obj.delta_rotation_euler
                        other.group, other.loop_speed = group, 0.0
                        if other != s:
                            for name in SHARED:
                                setattr(other, name, getattr(s, name))
                    build(ready)
            finally:
                _busy = False
        return {"FINISHED"} if done or ready else {"CANCELLED"}


class MOGRAPH_OT_MotionRemove(Operator):
    bl_idname = "mograph_motion.remove"
    bl_label = "Remove Auto Motion"
    bl_description = "Stop the motion of everything that was animated together. Your own keyframes stay"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and active(context.active_object)

    def execute(self, context):
        for obj in members(context.active_object):
            clear(obj)
        return {"FINISHED"}


# ---------------------------------------------------------------- panel

def draw(layout, context, _fold):
    grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.scale_y = 1.2
    for key, label, _tip, icon, _n in KINDS:
        grid.operator("mograph_motion.apply", text=label, icon=icon).kind = key
    obj = context.active_object
    if obj is not None and is_cloner(obj):
        from ..procedural_cloner import get_cloner_modifier, get_input, motion
        mod = get_cloner_modifier(obj)
        if mod and get_input(mod, "Motion Enable"):
            motion.draw(layout.box(), obj, mod)
            row = layout.row()
            op = row.operator("procedural_cloner.effector_action", text="Remove", icon="X")
            op.key, op.action = "motion", "REMOVE"
        return
    if not active(obj):
        if not any(supported(o) for o in context.selected_objects):
            layout.label(text="Select what should move", icon="INFO")
        return
    s, count = obj.mograph_motion, len(members(obj))
    row = layout.row(align=True)
    row.label(text=f"{count} objects together" if count > 1 else obj.name, icon="FORCE_HARMONIC")
    row.operator("mograph_motion.remove", text="", icon="X", emboss=False)
    box = layout.box()
    box.prop(s, "kind", text="")
    box.prop(s, "speed")
    if s.kind == "TURN":
        box.row().prop(s, "spin")
    elif s.kind == "PULSE":
        box.prop(s, "size", slider=True)
    else:
        box.row().prop(s, "move")
        box.row().prop(s, "turn")
    if obj.rotation_mode in WITHOUT_ANGLES and _turns(s):
        box.label(text="It cannot turn: it has quaternion keyframes", icon="ERROR")
    if s.kind == "WIGGLE":
        box.prop(s, "seed")
    elif count > 1 and s.kind != "TURN":
        box.prop(s, "offset")
    if s.loop_speed and s.kind != "TURN" and abs(s.loop_speed - s.speed) > 1e-4:
        layout.label(text=f"Perfect Loop uses speed {s.loop_speed:.2f}", icon="INFO")


CLASSES = (MOGRAPH_PG_Motion, MOGRAPH_OT_MotionApply, MOGRAPH_OT_MotionRemove)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.mograph_motion = bpy.props.PointerProperty(type=MOGRAPH_PG_Motion)


def unregister():
    if hasattr(bpy.types.Object, "mograph_motion"):
        del bpy.types.Object.mograph_motion
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
