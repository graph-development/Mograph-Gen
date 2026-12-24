# SPDX-License-Identifier: GPL-2.0-or-later
"""Volume sampling and per-point selection from a collection."""

LAYOUTS = (
    ("LINEAR", "Linear", "Along a line", 0),
    ("GRID", "Grid", "On a grid", 1),
    ("RADIAL", "Radial", "Around a circle", 2),
    ("SPLINE", "Spline", "Along a curve", 3),
    ("SURFACE", "Surface", "On a mesh", 4),
    ("HONEYCOMB", "Honeycomb", "On staggered rows", 5),
    ("VOLUME", "Volume", "Inside a closed mesh", 6),
)


def volume(b, I):
    """Bounded rejection sampling avoids voxel resolution and surface leakage."""
    from . import _active_input, _active_output
    x, y = -2400, -6800
    info = b.object_info(I("Fill Object"), (x, y))
    real = b.node("GeometryNodeRealizeInstances", (x + 200, y))
    b.feed(real.inputs["Geometry"], info.outputs["Geometry"])
    mesh = real.outputs["Geometry"]
    bounds = b.node("GeometryNodeBoundBox", (x + 400, y))
    b.feed(bounds.inputs["Geometry"], mesh)
    rnd = b.node("FunctionNodeRandomValue", (x + 600, y), data_type="FLOAT_VECTOR")
    for key in ("Min", "Max"):
        b.feed(_active_input(rnd, key), bounds.outputs[key])
    b.feed(rnd.inputs["ID"], b.index((x + 400, y - 300)))
    b.feed(rnd.inputs["Seed"], I("Fill Seed"))
    candidates = b.node("GeometryNodePoints", (x + 800, y))
    count = b.math("MULTIPLY", I("Fill Count"), I("Fill Attempts"), (x + 600, y + 200))
    b.feed(candidates.inputs["Count"], count)
    b.feed(candidates.inputs["Position"], _active_output(rnd, "Value"))

    # On an outward-facing closed mesh, the first crossing from inside is an exit.
    direction = (0.312, 0.567, 0.762)
    ray = b.node("GeometryNodeRaycast", (x + 800, y - 400))
    b.feed(ray.inputs["Target Geometry"], mesh)
    b.feed(_active_input(ray, "Ray Direction"), direction)
    diagonal = b.vmath("DISTANCE", bounds.outputs["Min"], bounds.outputs["Max"], (x + 600, y - 400))
    b.feed(_active_input(ray, "Ray Length"), diagonal)
    dot = b.vmath("DOT_PRODUCT", _active_output(ray, "Hit Normal"), direction, (x + 1000, y - 400))
    exit_face = b.compare("FLOAT", "GREATER_THAN", dot, 0.0, (x + 1200, y - 400))
    inside = b.boolean("AND", _active_output(ray, "Is Hit"), exit_face, (x + 1400, y - 400))
    outside = b.boolean("NOT", inside, loc=(x + 1600, y - 400))
    keep = b.node("GeometryNodeDeleteGeometry", (x + 1600, y), domain="POINT")
    b.feed(keep.inputs["Geometry"], candidates.outputs["Points"])
    b.feed(keep.inputs["Selection"], outside)
    trim = b.node("GeometryNodeDeleteGeometry", (x + 1800, y), domain="POINT")
    b.feed(trim.inputs["Geometry"], keep.outputs["Geometry"])
    b.feed(trim.inputs["Selection"], b.compare("INT", "GREATER_EQUAL", b.index((x + 1400, y - 200)),
                                              I("Fill Count"), (x + 1600, y - 200)))
    return trim.outputs["Geometry"]


def collection(b, I):
    from . import _active_input, _active_output
    info = b.node("GeometryNodeCollectionInfo", (300, 2200))
    b.feed(info.inputs["Collection"], I("Source Collection"))
    info.inputs["Separate Children"].default_value = True
    info.inputs["Reset Children"].default_value = True
    children = _active_output(info, "Instances", "Geometry")
    size = b.node("GeometryNodeAttributeDomainSize", (500, 2200), component="INSTANCES")
    b.feed(size.inputs["Geometry"], children)
    last = b.math("SUBTRACT", _active_output(size, "Instance Count"), 1, (700, 2200))
    rnd = b.node("FunctionNodeRandomValue", (1100, 2200), data_type="INT")
    _active_input(rnd, "Min").default_value = 0
    b.feed(_active_input(rnd, "Max"), b.math("MAXIMUM", last, 0, (900, 2200)))
    b.feed(rnd.inputs["ID"], b.index((900, 2000)))
    b.feed(rnd.inputs["Seed"], I("Collection Seed"))
    one_by_one = b.math("FLOORED_MODULO", b.index((900, 1850)), b.math("MAXIMUM", _active_output(size, "Instance Count"), 1.0, (900, 1700)), (1100, 1850))
    return children, b.index_switch("INT", I("Collection Order"), [_active_output(rnd, "Value"), one_by_one], (1300, 2100))


def collection_error(obj, collection):
    if not collection or not collection.all_objects:
        return "Pick a nonempty collection"
    if obj.name in collection.all_objects:
        return "Keep the cloner outside it"
    return None


def draw_volume(layout, mod):
    from . import draw_input, get_input
    draw_input(layout, mod, "Fill Object", text="Mesh")
    target = get_input(mod, "Fill Object")
    if not target or target.type != "MESH" or target == mod.id_data:
        layout.label(text="Pick another closed mesh", icon="ERROR")
    else:
        layout.label(text="Use outward normals", icon="INFO")
    draw_input(layout, mod, "Fill Count", text="Max Count")
    draw_input(layout, mod, "Fill Seed", text="Seed")
    draw_input(layout, mod, "Fill Attempts", text="Tries per Clone")
    layout.label(text="Thin shapes need more tries")
