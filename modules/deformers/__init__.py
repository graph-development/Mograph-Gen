# SPDX-License-Identifier: GPL-2.0-or-later
"""Deformers. The Blender modifier stack owns all animation."""

import math
from contextlib import contextmanager

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy.types import Operator

from .. import later
from ..procedural_cloner import draw_input, get_input, set_input
from . import nodes

KINDS = (
    ("BEND", "Bend", "Bend each selected object into an arc"),
    ("TWIST", "Twist", "Twist each selected object around an axis"),
    ("TAPER", "Taper", "Narrow one end of each selected object"),
    ("WAVE", "Wave", "Send a travelling wave through each selected object"),
)
ICONS = {"BEND": "MOD_SIMPLEDEFORM", "TWIST": "MOD_SCREW", "TAPER": "CONE", "WAVE": "MOD_WAVE"}
NODE_KINDS = {"BEND", "WAVE"}     # Blender's own Bend cannot act along Y or curl a flat plane
CUTS = "MF Subdivide"              # the fixed subdivision of files made before Auto Subdivide
AUTO = "MF Auto Subdivide"


def _supported(obj):
    return obj is not None and obj.type in {"MESH", "CURVE", "FONT"} and getattr(obj, "is_editable", not obj.library)


def _kind(mod):
    if mod.type == "NODES" and mod.node_group:
        kind = mod.node_group.get("mf_deformer")
        return "CUTS" if kind == "SUBDIVIDE" else kind
    if mod.type == "SIMPLE_DEFORM" and mod.name.startswith("MF "):
        return mod.deform_method
    if mod.type == "SUBSURF" and mod.name.startswith(CUTS):
        return "CUTS"
    return None


def _stack(obj):
    return [m for m in obj.modifiers if _kind(m) in {"BEND", "TWIST", "TAPER", "WAVE"}]


def _move(obj, mod, index):
    mods = obj.modifiers
    if hasattr(mods, "move"):
        mods.move(mods.find(mod.name), index)
    else:
        with bpy.context.temp_override(active_object=obj, object=obj):
            if "FINISHED" not in bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=index):
                raise RuntimeError("Blender cannot move this modifier here")


def cuts_modifier(obj):
    """The layer that cuts the mesh finer: Auto Subdivide, or the fixed one of older files."""
    return next((m for m in obj.modifiers if _kind(m) == "CUTS"), None)


@contextmanager
def _full_size(obj):
    """Measure the clones without In and Out: at the first frame of a Pop they have no size yet."""
    waiting = [m for m in obj.modifiers if m.type == "NODES" and m.node_group and m.node_group.get("mf_in_out") and m.show_viewport]
    for m in waiting:
        m.show_viewport = False
    try:
        yield
    finally:
        for m in waiting:
            m.show_viewport = True


def _sparse(obj):
    """Too few cuts to bend well? Looks at what really reaches the first deformer, clones included."""
    if obj.type == "CURVE" or cuts_modifier(obj):
        return False
    stack = _stack(obj)
    first = obj.modifiers.find(stack[0].name) if stack else len(obj.modifiers)
    after = [m for m in list(obj.modifiers)[first:] if m.show_viewport]
    for m in after:
        m.show_viewport = False
    try:
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = ev.to_mesh()
        try:
            if mesh is None or not mesh.edges:
                return False
            co = [v.co for v in mesh.vertices]
            size = max(max(c[k] for c in co) - min(c[k] for c in co) for k in range(3))
            longest = max((co[e.vertices[0]] - co[e.vertices[1]]).length for e in mesh.edges)
            return size > 0 and longest * nodes.DETAIL / size > 1.02
        finally:
            ev.to_mesh_clear()
    finally:
        for m in after:
            m.show_viewport = True


def add_cuts(obj):
    """Put Auto Subdivide in front of the first deformer."""
    mods = obj.modifiers
    stack = _stack(obj)
    sub = mods.new(AUTO, "NODES")
    try:
        sub.node_group = nodes.group("SUBDIVIDE")
        sub.show_expanded = False
        if stack:
            _move(obj, sub, mods.find(stack[0].name))
    except Exception:
        mods.remove(sub)
        raise
    return sub


def _bounds(obj):
    """Local size of what the deformer will act on, clones included."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    mesh = ev.to_mesh()
    try:
        points = [v.co.copy() for v in mesh.vertices] if mesh else []
    finally:
        ev.to_mesh_clear()
    if not points:
        return (0.0, 0.0, 0.0)
    return tuple(max(p[k] for p in points) - min(p[k] for p in points) for k in range(3))


def _defaults(mod, kind, size):
    """First click must look right on any shape: work along the longest side."""
    longest = max(size)
    if longest <= 0:
        return
    along = max(range(3), key=lambda k: (round(size[k] / longest, 3), k))
    thin = min((k for k in range(3) if k != along), key=lambda k: (round(size[k] / longest, 3), -k))
    if kind in NODE_KINDS:
        set_input(mod, "Axis", along)
        set_input(mod, "Direction", thin)
    if kind == "WAVE":
        set_input(mod, "Wavelength", longest / 2)
        set_input(mod, "Strength", longest * 0.06)
    elif kind != "BEND":
        mod.deform_axis = "XYZ"[along]


def _add(obj, kind):
    mods = obj.modifiers
    created = []
    try:
        # Realize after the formula without touching either Realize switch or its keys.
        if (any(m.type == "NODES" and m.node_group and m.node_group.get("cloner_tree_version")
                for m in mods) and not any(_kind(m) == "REALIZE" for m in mods)):
            adapter = mods.new("MF Realize Clones", "NODES")
            created.append(adapter)
            adapter.node_group = nodes.group("REALIZE")
        with _full_size(obj):
            size = _bounds(obj)
        mod = mods.new("MF " + kind.title(), "NODES" if kind in NODE_KINDS else "SIMPLE_DEFORM")
        created.append(mod)
        if kind in NODE_KINDS:
            mod.node_group = nodes.group(kind)
        else:
            mod.deform_method = kind
            if kind == "TAPER":
                mod.factor = 0.6
            else:
                mod.angle = math.radians(90)
        _defaults(mod, kind, size)
    except Exception:
        for item in reversed(created):
            mods.remove(item)
        raise


class DEFORMERS_OT_Add(Operator):
    bl_idname = "deformers.add"
    bl_label = "Add Deformer"
    bl_description = "Add this deformer to selected meshes, curves, text and cloners"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Deformer", items=KINDS)

    @classmethod
    def description(cls, context, properties):
        return next((tip for key, _, tip in KINDS if key == properties.kind), cls.bl_description)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(_supported(o) for o in context.selected_objects)

    def execute(self, context):
        count = 0
        auto = getattr(getattr(context.scene, "mograph_gen", None), "auto_subdivide", True)
        for obj in context.selected_objects:
            if not _supported(obj):
                continue
            try:
                _add(obj, self.kind)
                count += 1
                with _full_size(obj):
                    sparse = auto and _sparse(obj)
                if sparse:
                    add_cuts(obj)
            except Exception as exc:
                self.report({"WARNING"}, f"Could not deform {obj.name}: {exc}")
        return {"FINISHED"} if count else {"CANCELLED"}


class DEFORMERS_OT_Action(Operator):
    bl_idname = "deformers.action"
    bl_label = "Edit Deformer"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    modifier: StringProperty()
    ACTIONS = (
        ("UP", "Up", "Move before the previous deformer"),
        ("DOWN", "Down", "Move after the next deformer"),
        ("REMOVE", "Remove", "Remove this modifier"),
        ("CONTROL", "Controller", "Create an empty at the object origin to move or rotate this effect"),
        ("SUBDIVIDE", "Auto Subdivide", "Cut the mesh as fine as it needs to bend well. The shape itself does not change"),
        ("X", "X", "Act along local X"),
        ("Y", "Y", "Act along local Y"),
        ("Z", "Z", "Act along local Z"),
        ("TO_X", "X", "Push towards local X"),
        ("TO_Y", "Y", "Push towards local Y"),
        ("TO_Z", "Z", "Push towards local Z"),
    )
    action: EnumProperty(items=ACTIONS)

    @classmethod
    def description(cls, context, properties):
        return next((tip for key, _, tip in cls.ACTIONS if key == properties.action), "Edit this deformer")

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and _supported(context.active_object) and bool(_stack(context.active_object))

    def execute(self, context):
        obj = context.active_object
        mods = obj.modifiers
        stack = _stack(obj)
        mod = mods.get(self.modifier)
        action = self.action
        try:
            if action == "SUBDIVIDE":
                if obj.type == "CURVE" or cuts_modifier(obj):
                    self.report({"WARNING"}, "This object is already subdivided" if cuts_modifier(obj)
                                else "A curve needs no subdivision")
                    return {"CANCELLED"}
                add_cuts(obj)
            elif mod not in stack and not (mod and _kind(mod) == "CUTS" and action == "REMOVE"):
                self.report({"WARNING"}, "Select a deformer in the stack")
                return {"CANCELLED"}
            elif action == "REMOVE":
                mods.remove(mod)
                if not _stack(obj):
                    for item in list(mods):
                        if _kind(item) in {"REALIZE", "CUTS"}:
                            mods.remove(item)
            elif action in {"UP", "DOWN"}:
                i = stack.index(mod) + (-1 if action == "UP" else 1)
                if not 0 <= i < len(stack):
                    self.report({"INFO"}, "Already at the end of the stack")
                    return {"CANCELLED"}
                _move(obj, mod, mods.find(stack[i].name))
            elif action == "CONTROL":
                ctrl = bpy.data.objects.new(mod.name + " Control", None)
                try:
                    context.collection.objects.link(ctrl)
                    ctrl.matrix_world = obj.matrix_world.copy()
                    if _kind(mod) in NODE_KINDS:
                        set_input(mod, "Controller", ctrl)
                    else:
                        mod.origin = ctrl
                except Exception:
                    bpy.data.objects.remove(ctrl, do_unlink=True)
                    raise
            elif _kind(mod) in NODE_KINDS:
                set_input(mod, "Direction" if action.startswith("TO_") else "Axis", "XYZ".index(action[-1]))
            else:
                return {"CANCELLED"}
        except Exception as exc:
            self.report({"WARNING"}, f"Could not edit this deformer: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


def _button(row, mod, action, icon="NONE", text="", **kwargs):
    op = row.operator("deformers.action", text=text, icon=icon, **kwargs)
    op.modifier, op.action = mod.name, action


def draw_stack(layout, context, obj):
    """The deformers of one object, each in its own box."""
    stack = _stack(obj)
    if not stack:
        return
    sub = cuts_modifier(obj)
    row = layout.row(align=True)
    if sub is None:
        if obj.type != "CURVE":
            _button(row, stack[0], "SUBDIVIDE", "MOD_SUBSURF", "Auto Subdivide")
    elif sub.type == "NODES":
        draw_input(row, sub, "Detail", text="Auto Subdivide")
        draw_input(row, sub, "Smooth", text="", icon="SHADING_RENDERED", toggle=True)
        _button(row, sub, "REMOVE", "X")
    else:
        row.prop(sub, "levels", text="Cuts")
        row.prop(sub, "render_levels", text="Render")
        _button(row, sub, "REMOVE", "X")
    for i, mod in enumerate(stack):
        box = layout.box()
        row = box.row(align=True)
        row.label(text=_kind(mod).title(), icon=ICONS[_kind(mod)])
        for action, icon, enabled in (("UP", "TRIA_UP", i > 0), ("DOWN", "TRIA_DOWN", i < len(stack) - 1)):
            if len(stack) > 1:
                part = row.row(align=True)
                part.enabled = enabled
                _button(part, mod, action, icon, emboss=False)
        row.prop(mod, "show_viewport", text="", emboss=False)
        row.prop(mod, "show_render", text="", emboss=False)
        _button(row, mod, "REMOVE", "X", emboss=False)
        col = box.column(align=True)
        if _kind(mod) in NODE_KINDS:
            for name in ("Strength", "Wavelength", "Speed", "Phase") if _kind(mod) == "WAVE" else ("Angle",):
                draw_input(col, mod, name)
            col.separator(factor=0.5)
            for label, prefix in (("Axis", ""), ("Direction", "TO_")):
                split = col.split(factor=0.35, align=True)
                split.label(text=label)
                row = split.row(align=True)
                for k, axis in enumerate("XYZ"):
                    part = row.row(align=True)
                    part.enabled = not prefix or get_input(mod, "Axis") != k
                    _button(part, mod, prefix + axis, text=axis, depress=get_input(mod, label) == k)
            col.separator(factor=0.5)
            row = col.row(align=True)
            for name in ("Start", "End"):
                draw_input(row, mod, name)
            row = box.row(align=True)
            draw_input(row, mod, "Controller", text="")
            ctrl = get_input(mod, "Controller")
        else:
            col.prop(mod, "factor" if mod.deform_method == "TAPER" else "angle")
            col.separator(factor=0.5)
            split = col.split(factor=0.35, align=True)
            split.label(text="Axis")
            split.row(align=True).prop(mod, "deform_axis", expand=True)
            col.separator(factor=0.5)
            row = col.row(align=True)
            row.prop(mod, "limits", index=0, text="Start")
            row.prop(mod, "limits", index=1, text="End")
            row = box.row(align=True)
            row.prop(mod, "origin", text="")
            ctrl = mod.origin
        if not ctrl:
            _button(row, mod, "CONTROL", "EMPTY_AXIS", "Control")


def draw(layout, context, _fold=None):
    grid = layout.grid_flow(columns=2, row_major=True, even_columns=True, align=True)
    grid.scale_y = 1.2
    for kind, label, _tip in KINDS:
        grid.operator("deformers.add", text=label, icon=ICONS[kind]).kind = kind
    obj = context.active_object
    if not _supported(obj):
        layout.label(text="Select a mesh, curve or text", icon="INFO")
        return
    if _stack(obj):
        draw_stack(layout, context, obj)
    else:
        layout.prop(context.scene.mograph_gen, "auto_subdivide")


CLASSES = (DEFORMERS_OT_Add, DEFORMERS_OT_Action)


def _update_file(*_args):
    nodes.upgrade()


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    later.add_update(_update_file)


def unregister():
    later.remove_update(_update_file)
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
