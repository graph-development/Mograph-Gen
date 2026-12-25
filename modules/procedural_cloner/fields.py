# SPDX-License-Identifier: GPL-2.0-or-later
"""Up to four fields, blended one after the other. They decide where effectors work."""

import bpy
from bpy.props import EnumProperty, IntProperty
from bpy.types import Menu, Operator
from mathutils import Vector

SHAPES = (
    ("SPHERE", "Sphere", "Strongest in the middle, fades out to the edge", "SPHERE", 0),
    ("PLANE", "Plane", "Everything behind the arrow. Good for a sweep", "EMPTY_SINGLE_ARROW", 1),
    ("NOISE", "Noise", "A cloudy pattern that moves by itself", "FORCE_TURBULENCE", 2),
    ("BOX", "Box", "Fades out to the six sides", "MESH_CUBE", 3),
    ("CYLINDER", "Cylinder", "A tube with flat ends", "MESH_CYLINDER", 4),
    ("CONE", "Cone", "Wide at the bottom, a point at the top", "MESH_CONE", 5),
    ("RING", "Ring", "Only a ring, empty in the middle", "MESH_TORUS", 6),
)
BLENDS = (
    ("ADD", "Add", "Both fields work together", 0),
    ("SUBTRACT", "Subtract", "Cuts this field out of the ones above", 1),
    ("MULTIPLY", "Multiply", "Only where both fields are", 2),
    ("MINIMUM", "Min", "The smaller value of both", 3),
    ("MAXIMUM", "Max", "The larger value of both", 4),
)
DISPLAY = {"BOX": "CUBE", "RING": "CIRCLE", "CYLINDER": "CIRCLE", "CONE": "CONE",
           "SPHERE": "SPHERE", "PLANE": "SINGLE_ARROW", "NOISE": "PLAIN_AXES"}

# One entry per field. The first names are from the time when there was only one.
SLOTS = ("", "Field 2 ", "Field 3 ", "Field 4 ")                                    # what its inputs begin with
SWITCH = ("Field 1 Enable", "Field 2 Enable", "Field 3 Enable", "Field 4 Enable")
BLEND = (None, "Field Blend", "Field 3 Blend", "Field 4 Blend")
SHAPE_PROPS = ("falloff_shape", "second_shape", "third_shape", "fourth_shape")
BLEND_PROPS = (None, "field_blend", "third_blend", "fourth_blend")


def _solid_distance(b, I, gz, rel, y):
    """Distances in controller space. A distance of one is the outer boundary."""
    from . import _active_input
    rot = b.node("ShaderNodeVectorRotate", (-100, y), rotation_type="EULER_XYZ", invert=True)
    b.feed(rot.inputs["Vector"], rel)
    b.feed(_active_input(rot, "Rotation"), gz.outputs["Rotation"])
    local = b.vmath("DIVIDE", rot.outputs["Vector"], gz.outputs["Scale"], (100, y))
    unit = b.vmath("SCALE", local, scale=b.math("DIVIDE", 1.0, I("Falloff Radius"), (100, y-200)),
                   loc=(300, y))
    xyz = b.separate(unit, (500, y))
    x, y_abs, z = b.separate(b.vmath("ABSOLUTE", unit, loc=(500, y-250)), (700, y-250))
    r = b.vmath("LENGTH", b.combine(x, y_abs, loc=(900, y-250)), loc=(1100, y-250))
    box = b.math("MAXIMUM", b.math("MAXIMUM", x, y_abs, (900, y)), z, (1300, y))
    cylinder = b.math("MAXIMUM", r, z, (1300, y-200))
    # At height z the cone spans radius (1-z)/2. The base is at -1.
    side = b.math("ADD", b.math("MULTIPLY", r, 2.0, (1300, y-400)), xyz["Z"], (1500, y-400))
    cone = b.math("MAXIMUM", side, b.math("MULTIPLY", xyz["Z"], -1.0, (1300, y-600)), (1700, y-400))
    tube = b.combine(b.math("SUBTRACT", r, 1.0, (1300, y-850)), z, loc=(1500, y-850))
    ring = b.math("DIVIDE", b.vmath("LENGTH", tube, loc=(1700, y-850)), I("Ring Width"), (1900, y-850))
    index = b.math("MAXIMUM", 0.0, b.math("SUBTRACT", I("Falloff Shape"), 3.0, (1700, y)), (1900, y))
    return b.index_switch("FLOAT", index, [box, cylinder, cone, ring], (2100, y))


def _field(b, I):
    """One field: its strength at every clone, and whether it is there at all."""
    from . import _active_input, _active_output
    y = 0
    gz = b.object_info(I("Effector Object"), (-600, y))
    gz_scale = b.vmath("DOT_PRODUCT", b.vmath("ABSOLUTE", gz.outputs["Scale"], loc=(-400, y - 300)),
                       (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0), (-250, y - 300))
    # An empty gizmo slot reports zero scale; Sphere/Plane then do nothing.
    has_gizmo = b.compare("FLOAT", "GREATER_THAN", gz_scale, 1e-6, (-100, y - 300))

    radius = b.math("MULTIPLY", I("Falloff Radius"), gz_scale, (-100, y - 450))
    soft = b.math("MAXIMUM", I("Falloff Softness"), 0.001, (-250, y - 600))
    inner = b.math("MULTIPLY", radius, b.math("SUBTRACT", 1.0, soft, (-100, y - 600)), (50, y - 550))

    pos = b.position((-400, y))
    rel = b.vmath("SUBTRACT", pos, gz.outputs["Location"], (-250, y))

    w_sphere = b.map_range(b.vmath("LENGTH", rel, loc=(-100, y)), inner, radius, 1.0, 0.0, (200, y))

    plane_n = b.node("ShaderNodeVectorRotate", (-100, y - 150), rotation_type="EULER_XYZ")
    plane_n.inputs["Vector"].default_value = (0.0, 0.0, 1.0)
    b.feed(_active_input(plane_n, "Rotation"), gz.outputs["Rotation"])
    w_plane = b.map_range(b.vmath("DOT_PRODUCT", rel, plane_n.outputs["Vector"], (50, y - 150)),
                          inner, radius, 1.0, 0.0, (200, y - 150))

    scene_time = b.node("GeometryNodeInputSceneTime", (-400, y - 800))
    w_time = b.math("ADD", b.math("MULTIPLY", scene_time.outputs["Seconds"], I("Noise Speed"), (-250, y - 800)),
                    b.math("MULTIPLY", I("Noise Seed"), 7.31, (-250, y - 950)), (-100, y - 850))
    noise = b.node("ShaderNodeTexNoise", (50, y - 800), noise_dimensions="4D")
    b.feed(noise.inputs["Vector"], rel)
    b.feed(_active_input(noise, "W"), w_time)
    b.feed(_active_input(noise, "Scale"), I("Noise Scale"))
    noise_fac = _active_output(noise, "Factor", "Fac")
    w_noise = b.math("ADD", b.math("MULTIPLY", b.math("SUBTRACT", noise_fac, 0.5, (200, y - 800)),
                                   I("Noise Contrast"), (350, y - 800)), 0.5, (500, y - 800), clamp=True)

    distance = _solid_distance(b, I, gz, rel, y - 1300)
    solid = b.map_range(distance, b.math("SUBTRACT", 1.0, soft, (2300, y-1500)), 1.0,
                        1.0, 0.0, (2500, y-1300))
    w_shape = b.index_switch("FLOAT", I("Falloff Shape"), [w_sphere, w_plane, w_noise] + [solid]*4, (2700, y))
    w_inv = b.switch("FLOAT", I("Falloff Invert"), w_shape,
                     b.math("SUBTRACT", 1.0, w_shape, (800, y - 350)), (950, y - 200))
    is_noise = b.compare("INT", "EQUAL", I("Falloff Shape"), 2, (800, y - 500))
    gate = b.boolean("OR", has_gizmo, is_noise, (950, y - 450))
    return b.math("MULTIPLY", w_inv, gate, (2900, y-250)), gate


def build(b, I):
    from . import parts
    weight = have = None
    for i, prefix in enumerate(SLOTS):
        y = -1500 * i
        own, ready = parts.add(b, lambda name, p=prefix: I(p + name), "Field", _field, (2800, y))
        on = b.boolean("AND", I(SWITCH[i]), ready, (3300, y - 1200))
        if weight is None:
            weight, have = b.switch("FLOAT", on, 0.0, own, (3500, y)), on
            continue
        values = [b.math(op, weight, own, (3100, y - 180 * k), clamp=True) for k, (op, *_) in enumerate(BLENDS)]
        mixed = b.index_switch("FLOAT", I(BLEND[i]), values, (3300, y))
        mixed = b.switch("FLOAT", have, own, mixed, (3400, y))          # the first field that is on: nothing to blend with
        weight = b.switch("FLOAT", on, weight, mixed, (3500, y))
        have = b.boolean("OR", have, on, (3500, y - 1200))
    return weight


# ---------------------------------------------------------------------------
# The list of fields
# ---------------------------------------------------------------------------

def handle(mod, i):
    from . import get_input
    return get_input(mod, SLOTS[i] + "Effector Object")


def shown(obj, mod):
    """The numbers of the fields in the list."""
    from . import get_input
    cfg = obj.procedural_cloner
    return [i for i in range(len(SLOTS)) if handle(mod, i) or getattr(cfg, SHAPE_PROPS[i]) == "NOISE"
            or i and get_input(mod, SWITCH[i])]


def owner_of(obj):
    """The cloner that a handle belongs to, so the panel stays while the handle is selected."""
    from . import _all_cloners, get_cloner_modifier
    if obj is None or obj.type != "EMPTY" or not obj.get("mf_field"):
        return None
    for cloner in _all_cloners():
        mod = get_cloner_modifier(cloner)
        if mod is not None and any(handle(mod, i) == obj for i in range(len(SLOTS))):
            return cloner
    return None


def _space(context, obj):
    """The middle and half size of the clones."""
    low, high = Vector((1e18,) * 3), Vector((-1e18,) * 3)
    graph = context.evaluated_depsgraph_get()
    for item in graph.object_instances:
        if item.is_instance and item.parent and item.parent.original == obj:
            at = item.matrix_world.translation
            low, high = Vector(map(min, low, at)), Vector(map(max, high, at))
    if low.x > high.x:
        ev = obj.evaluated_get(graph)
        if ev.type != "MESH" or not ev.data.vertices:
            return obj.matrix_world.translation.copy(), Vector((0, 0, 0))
        for corner in ev.bound_box:
            at = ev.matrix_world @ Vector(corner)
            low, high = Vector(map(min, low, at)), Vector(map(max, high, at))
    return (low + high) / 2, (high - low) / 2


def make_handle(context, obj, mod, i, at):
    from . import get_input, set_input
    shape = getattr(obj.procedural_cloner, SHAPE_PROPS[i])
    empty = bpy.data.objects.new(f"{shape.title()} Field", None)
    empty["mf_field"] = True
    empty.empty_display_type = DISPLAY[shape]
    empty.empty_display_size = get_input(mod, SLOTS[i] + "Falloff Radius", 1.0)
    empty.location = at
    context.collection.objects.link(empty)
    set_input(mod, SLOTS[i] + "Effector Object", empty)
    return empty


def _select(context, obj):
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def add(context, obj, mod, shape):
    from . import get_input, set_input, stack
    cfg, there = obj.procedural_cloner, shown(obj, mod)
    i = next(k for k in range(len(SLOTS)) if k not in there)
    clear(obj, mod, i)
    setattr(cfg, SHAPE_PROPS[i], shape)
    middle, half = _space(context, obj)
    if max(half) > 1e-4:
        set_input(mod, SLOTS[i] + "Falloff Radius", max(half) * (0.75 if shape != "PLANE" else 0.4))
    set_input(mod, SWITCH[i], True)
    if not there:
        stack.use_fields(obj, mod)
    if shape == "NOISE":
        return None
    if there:                                       # next to the others, so that you see both
        axis = list(half).index(max(half))
        middle[axis] += get_input(mod, SLOTS[i] + "Falloff Radius", 1.0)
    empty = make_handle(context, obj, mod, i, middle)
    if shape == "PLANE" and max(half) > 1e-4:       # its arrow points along the clones
        way = Vector((0, 0, 0))
        way[list(half).index(max(half))] = 1
        empty.rotation_euler = way.to_track_quat("Z", "Y").to_euler()
    return empty


def clear(obj, mod, i, remove=True):
    """Take a field away and put its settings back."""
    from . import FIELD_SPECS, RING_SPEC, set_input, stack
    empty = handle(mod, i)
    for name, _kind, default, *_ in (*FIELD_SPECS, RING_SPEC):
        stack._forget_keys(obj, mod, SLOTS[i] + name)
        if name != "Falloff Shape":
            set_input(mod, SLOTS[i] + name, default)
    stack._forget_keys(obj, mod, SWITCH[i])
    set_input(mod, SWITCH[i], i == 0)
    cfg = obj.procedural_cloner
    setattr(cfg, SHAPE_PROPS[i], "SPHERE")
    if i:
        setattr(cfg, BLEND_PROPS[i], "ADD")
    if not shown(obj, mod):
        stack.use_fields(obj, mod, on=False)
    if remove and empty is not None and empty.get("mf_field") and not empty.library and owner_of(empty) is None:
        bpy.data.objects.remove(empty, do_unlink=True)


def forget_deleted(obj, mod):
    """A handle that was deleted with X takes its field along."""
    for i in range(len(SLOTS)):
        empty = handle(mod, i)
        if empty is not None and empty.get("mf_field") and not empty.library and not empty.users_scene:
            clear(obj, mod, i, remove=False)            # Blender throws the empty away when it saves


class CLONER_OT_FieldAction(Operator):
    bl_idname = "procedural_cloner.field_action"
    bl_label = "Field"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(items=[("ADD", "Add", ""), ("REMOVE", "Remove", ""), ("SELECT", "Select", ""),
                                ("HANDLE", "Add Handle", ""), ("TOGGLE", "Open/Close", "")], options={"HIDDEN"})
    shape: EnumProperty(name="Shape", items=[s[:3] for s in SHAPES], options={"HIDDEN"})
    index: IntProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, _context, props):
        return {"ADD": next(s[2] for s in SHAPES if s[0] == props.shape),
                "REMOVE": "Take this field away", "SELECT": "Select its handle in the 3D view. Then move, turn or scale it",
                "HANDLE": "Add a handle that you can move in the 3D view", "TOGGLE": "Show or hide its settings"}[props.action]

    @classmethod
    def poll(cls, context):
        from . import _find_active_cloner, get_cloner_modifier
        return context.mode == "OBJECT" and get_cloner_modifier(_find_active_cloner(context)) is not None

    def execute(self, context):
        from . import _find_active_cloner, get_cloner_modifier
        obj = _find_active_cloner(context)
        mod, cfg = get_cloner_modifier(obj), obj.procedural_cloner
        there, i = shown(obj, mod), self.index
        if self.action == "ADD":
            if len(there) == len(SLOTS):
                self.report({"WARNING"}, "A cloner can have four fields")
                return {"CANCELLED"}
            _select(context, add(context, obj, mod, self.shape) or obj)
            return {"FINISHED"}
        if i not in there:
            return {"CANCELLED"}
        if self.action == "TOGGLE":
            closed = {int(k) for k in cfg.field_closed.split(",") if k} ^ {i}
            cfg.field_closed = ",".join(map(str, sorted(closed)))
        elif self.action == "HANDLE":
            _select(context, make_handle(context, obj, mod, i, _space(context, obj)[0]))
        elif self.action == "SELECT":
            empty = handle(mod, i)
            if empty is None or context.view_layer.objects.get(empty.name) is None:
                self.report({"WARNING"}, "The handle is not in this scene")
                return {"CANCELLED"}
            empty.hide_set(False)
            _select(context, empty)
        else:
            _select(context, obj)
            clear(obj, mod, i)
        return {"FINISHED"}


class CLONER_MT_AddField(Menu):
    bl_idname = "CLONER_MT_add_field"
    bl_label = "Add Field"

    def draw(self, _context):
        for key, label, _tip, icon, _n in SHAPES:
            op = self.layout.operator("procedural_cloner.field_action", text=label, icon=icon)
            op.action, op.shape = "ADD", key


def draw(layout, obj, mod):
    cfg, there = obj.procedural_cloner, shown(obj, mod)
    row = layout.row()
    row.enabled = len(there) < len(SLOTS)
    row.menu("CLONER_MT_add_field", icon="ADD")
    if not there:
        layout.label(text="Fields choose where effectors work", icon="INFO")
    closed = cfg.field_closed.split(",")
    for i in there:
        _draw_field(layout.box(), cfg, mod, i, first=i == there[0], is_open=str(i) not in closed)


def _draw_field(box, cfg, mod, i, first, is_open):
    from . import draw_input, get_input
    prefix, shape, empty = SLOTS[i], getattr(cfg, SHAPE_PROPS[i]), handle(mod, i)

    def button(where, action, icon, **more):
        op = where.operator("procedural_cloner.field_action", icon=icon, **more)
        op.action, op.index = action, i

    row = box.row(align=True)
    button(row, "TOGGLE", "DISCLOSURE_TRI_DOWN" if is_open else "DISCLOSURE_TRI_RIGHT", text="", emboss=False)
    if empty or shape == "NOISE":
        draw_input(row, mod, SWITCH[i], text="")
    row.prop(cfg, SHAPE_PROPS[i], text="")
    if empty:
        button(row, "SELECT", "RESTRICT_SELECT_OFF", text="")
    button(row, "REMOVE", "X", text="", emboss=False)
    if not is_open:
        return
    body = box.column()
    body.active = bool(get_input(mod, SWITCH[i], True))
    if not first:
        body.prop(cfg, BLEND_PROPS[i])
    if not empty and shape != "NOISE":
        button(body, "HANDLE", "EMPTY_AXIS", text="Add Handle")
    col = body.column(align=True)
    if shape == "NOISE":
        for key in ("Scale", "Speed", "Contrast", "Seed"):
            draw_input(col, mod, prefix + "Noise " + key, text=key)
    else:
        draw_input(col, mod, prefix + "Falloff Radius", text={"PLANE": "Distance", "BOX": "Half Size"}.get(shape, "Size"))
        if shape == "RING":
            draw_input(col, mod, prefix + "Ring Width", text="Tube Width")
        draw_input(col, mod, prefix + "Falloff Softness", text="Softness")
    draw_input(body, mod, prefix + "Falloff Invert", text="Invert")


CLASSES = (CLONER_OT_FieldAction, CLONER_MT_AddField)
