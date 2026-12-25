# SPDX-License-Identifier: GPL-2.0-or-later
"""Node trees and materials of the Tracer and the Echo Trail.

The trail object holds one point for every frame of every path: position, rotation and scale.
The nodes read these points at the current time, so scrubbing, rendering single frames and
motion blur are always right. Nothing has to be played first."""

import bpy

from ..procedural_cloner import _Builder, _active_input, _active_output

VERSION = 2
COMMON = (
    ("Start", "Int", 1, None, None, ""), ("Frames", "Int", 1, 1, None, ""), ("Paths", "Int", 1, 1, None, ""),
    ("Loop", "Bool", False, None, None, "The trail goes on over the seam of a Perfect Loop"), ("Loop Length", "Int", 100, 1, None, ""),
)
INPUTS = {
    "TRACER": (
        ("Length", "Int", 30, 1, 10000, "How many frames of the path stay visible"),
        ("Whole Path", "Bool", False, None, None, "Keep the line from the first frame on"),
        ("Thickness", "Float", 0.05, 0.0, 100.0, "Radius of the line"),
        ("Taper", "Float", 1.0, 0.0, 1.0, "How thin the line gets towards its end"),
        ("Fade", "Float", 1.0, 0.0, 1.0, "How transparent the line gets towards its end"),
        ("Material", "Material", None, None, None, "Material of the line"),
    ),
    "ECHO": (
        ("Object", "Object", None, None, None, "The object that is repeated"),
        ("Copies", "Int", 6, 1, 500, "How many copies follow"),
        ("Gap", "Float", 3.0, 0.1, 1000.0, "Frames between one copy and the next"),
        ("End Size", "Float", 0.4, 0.0, 10.0, "Size of the last copy. 1 keeps all the same size"),
        ("Fade", "Float", 1.0, 0.0, 1.0, "How transparent the copies get towards the last one"),
        ("Ghost", "Bool", True, None, None, "See-through copies in one color. Turn off to keep the object's own material"),
        ("Material", "Material", None, None, None, "Material of the copies"),
        # new in version 2: the copies of a clone look like the clone, not like its source
        ("Cloner", "Object", None, None, None, "The Cloner this trail follows"),
        ("Shape", "Int", 0, 0, 2, "0 the object, 1 with its own turn and size, 2 as the Cloner sees it"),
    ),
}


def _sampler(b, I, geo, path, back):
    """Reads the stored points `back` frames ago. Returns read(value, kind) and a test for "already started"."""
    now = b.node("GeometryNodeInputSceneTime", (-1800, 0)).outputs["Frame"]
    since = b.math("SUBTRACT", b.math("SUBTRACT", now, I["Start"], (-1600, 0)), back, (-1400, 0))
    turned = b.math("FLOORED_MODULO", since, I["Loop Length"], (-1200, -150))
    last = b.math("SUBTRACT", I["Frames"], 1, (-1400, -300))
    t = b.math("MINIMUM", b.math("MAXIMUM", b.switch("FLOAT", I["Loop"], since, turned, (-1000, 0)), 0, (-800, 0)), last, (-650, 0))
    low = b.math("FLOOR", t, loc=(-500, 0))
    high = b.math("MINIMUM", b.math("ADD", low, 1, (-350, -100)), last, (-200, -100))
    part = b.math("SUBTRACT", t, low, (-350, 100))
    first = b.math("MULTIPLY", path, I["Frames"], (-350, -300))
    ids = [b.math("ADD", first, n, (0, -100 * k)) for k, n in enumerate((low, high))]

    def read(value, kind, y):
        ends = []
        for k, i in enumerate(ids):
            n = b.node("GeometryNodeSampleIndex", (200, y - 220 * k), data_type=kind, domain="POINT", clamp=True)
            b.feed(n.inputs["Geometry"], geo)
            b.feed(_active_input(n, "Value"), value)
            b.feed(n.inputs["Index"], i)
            ends.append(_active_output(n, "Value"))
        mix = b.node("ShaderNodeMix", (400, y), data_type={"FLOAT_VECTOR": "VECTOR", "QUATERNION": "ROTATION"}[kind])
        b.feed(_active_input(mix, "Factor"), part)
        b.feed(_active_input(mix, "A"), ends[0])
        b.feed(_active_input(mix, "B"), ends[1])
        return _active_output(mix, "Result")

    started = b.boolean("OR", I["Loop"], b.compare("FLOAT", "GREATER_EQUAL", since, -1e-3, (-1200, 200)), (-1000, 200))
    return read, started


def _tracer(b, I, geo):
    longest = b.math("SUBTRACT", b.switch("FLOAT", I["Loop"], I["Frames"], I["Loop Length"], (-3000, -200)), 1, (-2850, -200))
    steps = b.math("MAXIMUM", b.math("MINIMUM", b.switch("FLOAT", I["Whole Path"], I["Length"], 1e6, (-3000, 0)), longest, (-2700, 0)),
                   1, (-2550, 0))
    row = b.math("ADD", steps, 1, (-2400, 0))
    line = b.node("GeometryNodeMeshLine", (-2100, 500))
    b.feed(line.inputs["Count"], b.math("MULTIPLY", row, I["Paths"], (-2250, 400)))
    index = b.index((-2400, -200))
    path = b.math("FLOOR", b.math("DIVIDE", b.math("ADD", index, 0.5, (-2250, -200)), row, (-2100, -200)), loc=(-1950, -200))
    back = b.math("SUBTRACT", index, b.math("MULTIPLY", path, row, (-1950, -400)), (-1800, -400))
    read, started = _sampler(b, I, geo, path, back)
    place = b.node("GeometryNodeSetPosition", (700, 500))
    b.feed(place.inputs["Geometry"], line.outputs[0])
    b.feed(place.inputs["Position"], read(b.position((0, 600)), "FLOAT_VECTOR", 300))
    age = b.math("DIVIDE", back, steps, (600, -100))
    geo = b.store(place.outputs[0], "trail_age", "FLOAT", "POINT", age, (900, 500))
    # Cut the line between two paths, and what lies before the first frame.
    ends = b.node("GeometryNodeInputMeshEdgeVertices", (900, 0))
    whole = [b.math("FLOOR", b.math("DIVIDE", b.math("ADD", ends.outputs[f"Vertex Index {k}"], 0.5, (1050, -100 * k)), row,
                                    (1200, -100 * k)), loc=(1350, -100 * k)) for k in (1, 2)]
    seam = b.node("GeometryNodeDeleteGeometry", (1500, 500), domain="EDGE", mode="EDGE_FACE")
    b.feed(seam.inputs["Geometry"], geo)
    b.feed(seam.inputs["Selection"], b.boolean("NOT", b.compare("FLOAT", "EQUAL", whole[0], whole[1], (1500, 0)), loc=(1650, 0)))
    early = b.node("GeometryNodeDeleteGeometry", (1700, 500), domain="POINT", mode="ALL")
    b.feed(early.inputs["Geometry"], seam.outputs[0])
    b.feed(early.inputs["Selection"], b.boolean("NOT", started, loc=(1650, 200)))
    curve = b.node("GeometryNodeMeshToCurve", (1900, 500))
    b.feed(curve.inputs[0], early.outputs[0])
    soft = b.node("GeometryNodeCurveSplineType", (2100, 500), spline_type="CATMULL_ROM")
    b.feed(soft.inputs[0], curve.outputs[0])
    fine = b.node("GeometryNodeSetSplineResolution", (2300, 500))
    b.feed(fine.inputs[0], soft.outputs[0])
    fine.inputs["Resolution"].default_value = 4
    age = b.read("trail_age", "FLOAT", (2100, 100))
    width = b.math("MULTIPLY", I["Thickness"], b.math("SUBTRACT", 1, b.math("MULTIPLY", age, I["Taper"], (2250, 100)), (2400, 100)),
                   (2550, 100))
    geo = b.store(fine.outputs[0], "trail_fade", "FLOAT", "POINT",
                  b.math("SUBTRACT", 1, b.math("MULTIPLY", age, I["Fade"], (2250, -100)), (2400, -100)), (2500, 500))
    wide = b.node("GeometryNodeSetCurveRadius", (2700, 500))
    b.feed(wide.inputs[0], geo)
    b.feed(wide.inputs["Radius"], width)
    ring = b.node("GeometryNodeCurvePrimitiveCircle", (2700, 200))
    ring.inputs["Resolution"].default_value = 10
    _active_input(ring, "Radius").default_value = 1.0
    tube = b.node("GeometryNodeCurveToMesh", (2900, 500))
    b.feed(tube.inputs["Curve"], wide.outputs[0])
    b.feed(tube.inputs["Profile Curve"], ring.outputs[0])
    if "Scale" in tube.inputs:                         # Blender 5: the radius has to be passed on
        b.feed(tube.inputs["Scale"], b.node("GeometryNodeInputRadius", (2700, 0)).outputs[0])
    tube.inputs["Fill Caps"].default_value = True
    smooth = b.node("GeometryNodeSetShadeSmooth", (3100, 500))
    b.feed(smooth.inputs[0], tube.outputs[0])
    paint = b.node("GeometryNodeSetMaterial", (3300, 500))
    b.feed(paint.inputs["Geometry"], smooth.outputs[0])
    b.feed(paint.inputs["Material"], I["Material"])
    return paint.outputs[0]


def _shapes(b, I, info):
    """The object itself, with its own turn and size, and as the Cloner sees it (Mirror and Follow Source)."""
    turned = b.node("GeometryNodeTransform", (650, 0))
    for name in ("Geometry", "Rotation", "Scale"):
        b.feed(turned.inputs[name], info.outputs[name])
    source, cloner = b.object_info(I["Object"], (0, 0)), b.object_info(I["Cloner"], (0, -250))
    back = b.node("FunctionNodeInvertMatrix", (200, -250))
    b.feed(back.inputs[0], cloner.outputs["Transform"])
    both = b.node("FunctionNodeMatrixMultiply", (400, -150))
    b.feed(both.inputs[0], back.outputs[0])
    b.feed(both.inputs[1], source.outputs["Transform"])
    placed = b.node("GeometryNodeTransform", (650, -200))
    if "Mode" in placed.inputs:                        # Blender 5: a menu input
        placed.inputs["Mode"].default_value = "Matrix"
    else:
        placed.mode = "MATRIX"
    b.feed(placed.inputs["Geometry"], info.outputs["Geometry"])
    b.feed(placed.inputs["Transform"], both.outputs[0])
    return [info.outputs["Geometry"], turned.outputs[0], placed.outputs[0]]


def _echo(b, I, geo):
    line = b.node("GeometryNodeMeshLine", (-2100, 500))
    b.feed(line.inputs["Count"], b.math("MULTIPLY", I["Copies"], I["Paths"], (-2250, 400)))
    index = b.index((-2400, -200))
    path = b.math("FLOOR", b.math("DIVIDE", b.math("ADD", index, 0.5, (-2250, -200)), I["Copies"], (-2100, -200)), loc=(-1950, -200))
    number = b.math("ADD", b.math("SUBTRACT", index, b.math("MULTIPLY", path, I["Copies"], (-2100, -400)), (-1950, -400)), 1, (-1800, -400))
    read, started = _sampler(b, I, geo, path, b.math("MULTIPLY", number, I["Gap"], (-1650, -400)))
    at_now, _s = _sampler(b, I, geo, path, 0.0)
    values = [(b.position((0, 900)), "FLOAT_VECTOR"), (b.read("trail_rotation", "QUATERNION", (0, 750)), "QUATERNION"),
              (b.read("trail_scale", "FLOAT_VECTOR", (0, 600)), "FLOAT_VECTOR")]
    place, turn, size = (read(v, kind, 500 - 500 * i) for i, (v, kind) in enumerate(values))
    now = [at_now(v, kind, -1100 - 500 * i) for i, (v, kind) in enumerate(values)]
    # A copy that would sit exactly inside the object is left out.
    marks = []
    for k, (p, r, s) in enumerate(((place, turn, size), now)):
        spin = b.node("FunctionNodeRotateVector", (650, -600 - 200 * k))
        b.feed(spin.inputs["Vector"], b.vmath("MULTIPLY", s, (1.0, 0.7, 0.4), (550, -800 - 200 * k)))
        b.feed(spin.inputs["Rotation"], r)
        marks.append((p, spin.outputs[0]))
    apart = b.math("ADD", b.vmath("DISTANCE", marks[0][0], marks[1][0], (850, -500)),
                   b.vmath("DISTANCE", marks[0][1], marks[1][1], (850, -700)), (1000, -600))
    keep = b.boolean("AND", started, b.compare("FLOAT", "GREATER_THAN", apart, 1e-3, (1150, -600)), (1300, -400))
    points = b.node("GeometryNodeMeshToPoints", (700, 500), mode="VERTICES")
    b.feed(points.inputs["Mesh"], line.outputs[0])
    b.feed(points.inputs["Position"], place)
    info = b.node("GeometryNodeObjectInfo", (700, 200), transform_space="ORIGINAL")
    b.feed(info.inputs["Object"], I["Object"])
    paint = b.node("GeometryNodeSetMaterial", (900, 200))
    b.feed(paint.inputs["Geometry"], b.index_switch("GEOMETRY", I["Shape"], _shapes(b, I, info), (850, 350)))
    b.feed(paint.inputs["Selection"], I["Ghost"])
    b.feed(paint.inputs["Material"], I["Material"])
    share = b.math("DIVIDE", number, I["Copies"], (900, 0))
    grow = b.math("ADD", 1, b.math("MULTIPLY", share, b.math("SUBTRACT", I["End Size"], 1, (900, -150)), (1050, 0)), (1200, 0))
    put = b.node("GeometryNodeInstanceOnPoints", (1400, 400))
    b.feed(put.inputs["Points"], points.outputs[0])
    b.feed(put.inputs["Selection"], keep)
    b.feed(put.inputs["Instance"], paint.outputs[0])
    b.feed(put.inputs["Rotation"], turn)
    b.feed(put.inputs["Scale"], b.vmath("SCALE", size, scale=grow, loc=(1250, 200)))
    # The number of a copy survives the missing ones, so its fade is read from the points.
    return put, share, points


def _build(tree, kind):
    b = _Builder(tree)
    I = b.node("NodeGroupInput", (-3300, 0)).outputs
    geo = I["Geometry"]
    if kind == "TRACER":
        result = _tracer(b, I, geo)
    else:
        put, share, points = _echo(b, I, geo)
        fade = b.math("SUBTRACT", 1, b.math("MULTIPLY", share, I["Fade"], (1050, 700)), (1200, 700))
        marked = b.store(points.outputs[0], "trail_fade", "FLOAT", "POINT", fade, (1000, 500))
        b.feed(put.inputs["Points"], marked)
        result = put.outputs[0]
    out = b.node("NodeGroupOutput", (3500, 500))
    b.feed(out.inputs["Geometry"], result)


def upgrade():
    """Bring trees of an older version up to date in place. They look the same until the trail is recorded again."""
    for tree in bpy.data.node_groups:
        kind = tree.get("mf_trail")
        if kind and tree.get("mf_trail_version") != VERSION and not tree.library:
            have = {item.name for item in tree.interface.items_tree if item.item_type == "SOCKET" and item.in_out == "INPUT"}
            _sockets(tree, [spec for spec in COMMON + INPUTS[kind] if spec[0] not in have])
            tree.nodes.clear()
            _build(tree, kind)
            tree["mf_trail_version"] = VERSION


def _sockets(tree, specs):
    for name, sort, default, low, high, tip in specs:
        sock = tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + sort)
        sock.description = tip
        if default is not None:
            sock.default_value = default
        if low is not None:
            sock.min_value = low
        if high is not None:
            sock.max_value = high


def group(kind):
    for tree in bpy.data.node_groups:
        if tree.get("mf_trail") == kind and tree.get("mf_trail_version") == VERSION and not tree.library:
            return tree
    tree = bpy.data.node_groups.new("MF Tracer" if kind == "TRACER" else "MF Echo Trail", "GeometryNodeTree")
    try:
        for io in ("INPUT", "OUTPUT"):
            tree.interface.new_socket(name="Geometry", in_out=io, socket_type="NodeSocketGeometry")
        _sockets(tree, COMMON + INPUTS[kind])
        _build(tree, kind)
        tree["mf_trail"], tree["mf_trail_version"] = kind, VERSION
        return tree
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise


def material(kind, color):
    """A glowing, see-through color. "Color", "Glow" and "Opacity" are shown in the panel."""
    mat = bpy.data.materials.new("Tracer" if kind == "TRACER" else "Echo Trail")
    if not mat.node_tree:
        mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    tree = mat.node_tree
    bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")

    def node(idname, name, x, y):
        n = tree.nodes.new(idname)
        n.name = n.label = name
        n.location = (x, y)
        return n
    rgb, glow, solid = (node(i, n, -700, y) for i, n, y in (("ShaderNodeRGB", "Color", 400), ("ShaderNodeValue", "Glow", 150),
                                                             ("ShaderNodeValue", "Opacity", 0)))
    rgb.outputs[0].default_value = (*color, 1)
    glow.outputs[0].default_value, solid.outputs[0].default_value = (1.0, 1.0) if kind == "TRACER" else (0.25, 0.5)
    fade = node("ShaderNodeAttribute", "Fade", -700, -150)
    fade.attribute_type = "GEOMETRY" if kind == "TRACER" else "INSTANCER"
    fade.attribute_name = "trail_fade"
    alpha = node("ShaderNodeMath", "Alpha", -400, -50)
    alpha.operation = "MULTIPLY"
    links = tree.links
    links.new(solid.outputs[0], alpha.inputs[0])
    links.new(fade.outputs["Fac"], alpha.inputs[1])
    links.new(rgb.outputs[0], bsdf.inputs["Base Color"])
    links.new(rgb.outputs[0], bsdf.inputs["Emission Color"])
    links.new(glow.outputs[0], bsdf.inputs["Emission Strength"])
    links.new(alpha.outputs[0], bsdf.inputs["Alpha"])
    mat.diffuse_color = (*color, 1)
    return mat
