# SPDX-License-Identifier: GPL-2.0-or-later
"""Per-clone color and visibility, evaluated before realization."""

import bpy

ATTR_COLOR = "cloner_color"
DRIVERS = (
    ("INDEX", "Order", "From the first clone to the last", 0),
    ("FALLOFF", "Fields", "Where the fields are strong", 1),
    ("RANDOM", "Random", "Use a repeatable random value for each clone", 2),
)


def _material():
    """Read the same RGB attribute on instances and on applied geometry."""
    for mat in bpy.data.materials:
        if mat.get("mf_cloner_color") and not mat.library:
            return mat
    mat = bpy.data.materials.new("Cloner Color")
    try:
        if not mat.node_tree and hasattr(mat, "use_nodes"):
            mat.use_nodes = True
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = next((n for n in nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if bsdf is None:
            bsdf = nodes.new("ShaderNodeBsdfPrincipled")
            output = next((n for n in nodes if n.bl_idname == "ShaderNodeOutputMaterial"), None)
            output = output or nodes.new("ShaderNodeOutputMaterial")
            output.location = (300, 0)
            links.new(bsdf.outputs[0], output.inputs["Surface"])
        rgb = nodes.new("ShaderNodeVectorMath")
        rgb.operation = "MAXIMUM"
        rgb.location = (-480, 200)
        for i, source in enumerate(("INSTANCER", "GEOMETRY")):
            attr = nodes.new("ShaderNodeAttribute")
            attr.attribute_type = source
            attr.attribute_name = ATTR_COLOR
            attr.location = (-740, 300 - i * 260)
            links.new(attr.outputs["Color"], rgb.inputs[i])
        links.new(rgb.outputs["Vector"], bsdf.inputs["Base Color"])
        mat["mf_cloner_color"] = True
        return mat
    except Exception:
        bpy.data.materials.remove(mat)
        raise


def paint(b, I, geometry):
    # This override lives in the node tree. Muting it restores the original slots.
    active = b.boolean("AND", I("Color Enable"), I("Color Material"), (1600, 1200))
    paint = b.node("GeometryNodeSetMaterial", (1800, 1200))
    b.feed(paint.inputs["Geometry"], geometry)
    paint.inputs["Material"].default_value = _material()
    return b.switch("GEOMETRY", active, geometry, paint.outputs["Geometry"], (2000, 1200))


def build(b, I, clones, weight):
    from . import ATTR_INDEX, _active_input, _active_output

    def driver(prefix, x):
        rnd = b.node("FunctionNodeRandomValue", (x, -300), data_type="FLOAT")
        _active_input(rnd, "Min").default_value = 0.0
        _active_input(rnd, "Max").default_value = 1.0
        b.feed(rnd.inputs["Seed"], I(prefix + " Seed"))
        b.feed(rnd.inputs["ID"], b.index((x - 200, -300)))
        return b.index_switch("FLOAT", I(prefix + " Driver"),
                              [b.read(ATTR_INDEX, "FLOAT", (x, 0)), weight, _active_output(rnd, "Value")],
                              (x + 200, 0))

    value = driver("Color", 14000)
    factor = b.math("MULTIPLY", value, I("Color Strength"), (14400, 0), clamp=True)
    mix = b.node("ShaderNodeMix", (14600, 0), data_type="RGBA")
    b.feed(_active_input(mix, "Factor"), factor)
    b.feed(_active_input(mix, "A"), I("Color A"))
    b.feed(_active_input(mix, "B"), I("Color B"))
    colored = b.store(clones, ATTR_COLOR, "FLOAT_COLOR", "INSTANCE", _active_output(mix, "Result"), (14800, 300))
    clones = b.switch("GEOMETRY", I("Color Enable"), clones, colored, (15000, 300))

    # Delete whole instances after motion so the survivors keep their index,
    # color and simulation history even when the threshold is animated.
    value = driver("Visibility", 15200)
    below = b.compare("FLOAT", "LESS_THAN", value, I("Visibility Threshold"), (15600, 0))
    hide = b.boolean("XOR", below, I("Visibility Invert"), (15800, 0))
    delete = b.node("GeometryNodeDeleteGeometry", (16000, 300), domain="INSTANCE")
    b.feed(delete.inputs["Geometry"], clones)
    b.feed(delete.inputs["Selection"], hide)
    return b.switch("GEOMETRY", I("Visibility Enable"), clones, delete.outputs["Geometry"], (16200, 300))


def _draw_driver(layout, obj, mod, prefix):
    from . import draw_input, fields
    prop = prefix.lower() + "_driver"
    cfg = obj.procedural_cloner
    layout.prop(cfg, prop, text="By")
    if getattr(cfg, prop) == "RANDOM":
        draw_input(layout, mod, prefix + " Seed", text="Seed")
    elif getattr(cfg, prop) == "FALLOFF" and not fields.shown(obj, mod):
        layout.label(text="Add a field below", icon="INFO")


def draw_color(layout, obj, mod):
    from . import draw_input
    _draw_driver(layout, obj, mod, "Color")
    row = layout.row(align=True)
    for key in ("A", "B"):
        draw_input(row, mod, "Color " + key, text=key)
    draw_input(layout, mod, "Color Strength", text="Strength")
    draw_input(layout, mod, "Color Material", text="Use Color Material")
    layout.label(text="View in Material Preview", icon="INFO")


def draw_visibility(layout, obj, mod):
    from . import draw_input, get_input
    _draw_driver(layout, obj, mod, "Visibility")
    draw_input(layout, mod, "Visibility Threshold", text="Threshold")
    draw_input(layout, mod, "Visibility Invert", text="Invert")
    layout.label(text="Keep lower values" if get_input(mod, "Visibility Invert") else "Hide lower values")
