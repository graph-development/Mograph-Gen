# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared Geometry Nodes modifiers for Deformers."""

import math
import bpy
from .. import keys
from ..procedural_cloner import _Builder, _active_input, _active_output

REALIZE_VERSION = 2


def _interface(tree, kind):
    def socket(name, kind, default, tip, low=None, high=None, subtype=None):
        sock = tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + kind)
        sock.description = tip
        if subtype:
            sock.subtype = subtype
        if default is not None:
            sock.default_value = default
        if low is not None:
            sock.min_value = low
        if high is not None:
            sock.max_value = high

    if kind == "WAVE":
        socket("Strength", "Float", 0.25, "Height of each wave")
        socket("Wavelength", "Float", 3.0, "Distance between crests", 0.001)
        socket("Speed", "Float", 0.5, "Cycles per second, negative to reverse")
        socket("Phase", "Float", 0.0, "Shift the wave in cycles")
    else:
        socket("Angle", "Float", math.radians(90), "How far the object curls", subtype="ANGLE")
    socket("Axis", "Int", 0, "Act along X (0), Y (1) or Z (2)", 0, 2)
    socket("Direction", "Int", 2, "Push towards X (0), Y (1) or Z (2)", 0, 2)
    socket("Start", "Float", 0.0, "Start of the affected range", 0.0, 1.0)
    socket("End", "Float", 1.0, "End of the affected range", 0.0, 1.0)
    socket("Controller", "Object", None, "Move or rotate the effect")


def _space(b, geo, inputs):
    """Vertex position in the controller's space, measured along Axis and Direction."""
    origin = b.object_info(inputs["Controller"], (-800, -400))
    axis = inputs["Axis"]
    # Direction can never equal Axis: step to the next one instead.
    clash = b.compare("INT", "EQUAL", axis, inputs["Direction"], (-600, -700))
    following = b.math("MODULO", b.math("ADD", axis, 1, (-600, -900)), 3, (-400, -900))
    facing = b.switch("INT", clash, inputs["Direction"], following, (-200, -700))

    def rotate(v, invert, loc):
        node = b.node("ShaderNodeVectorRotate", loc, rotation_type="EULER_XYZ", invert=invert)
        b.feed(node.inputs["Vector"], v)
        b.feed(_active_input(node, "Rotation"), origin.outputs["Rotation"])
        return node.outputs["Vector"]

    def unit(index, loc):
        return b.index_switch("VECTOR", index, [(1, 0, 0), (0, 1, 0), (0, 0, 1)], loc)

    rel = b.vmath("SUBTRACT", b.position((-800, -100)), origin.outputs["Location"], (-600, -100))
    local = rotate(rel, True, (-400, -100))
    along, across = unit(axis, (-200, -300)), unit(facing, (0, -700))
    d = b.vmath("DOT_PRODUCT", local, along, (0, -100))
    # Measure the span along the rotated axis, including on flat objects.
    span = b.node("GeometryNodeAttributeStatistic", (200, 300), data_type="FLOAT", domain="POINT")
    b.feed(span.inputs["Geometry"], geo)
    b.feed(_active_input(span, "Attribute"), d)
    lo, hi = (_active_output(span, key) for key in ("Min", "Max"))
    return local, d, lo, hi, along, across, rotate


def _bend(b, geo, inputs):
    local, d, lo, hi, along, across, rotate = _space(b, geo, inputs)
    size = b.math("SUBTRACT", hi, lo, (400, 300))
    first = b.math("ADD", lo, b.math("MULTIPLY", size, inputs["Start"], (600, 300)), (800, 300))
    last = b.math("ADD", lo, b.math("MULTIPLY", size, inputs["End"], (600, 100)), (800, 100))
    length = b.math("MAXIMUM", b.math("SUBTRACT", last, first, (1000, 200)), 1e-6, (1200, 200))
    middle = b.math("MULTIPLY", b.math("ADD", first, last, (1000, 0)), 0.5, (1200, 0))
    s = b.math("SUBTRACT", d, middle, (1400, 0))
    half = b.math("MULTIPLY", length, 0.5, (1400, 200))
    # Inside the range the object follows an arc. Outside it carries on straight.
    inner = b.math("MINIMUM", b.math("MAXIMUM", s, b.math("MULTIPLY", half, -1, (1600, 300)), (1800, 100)),
                   half, (2000, 100))
    rest = b.math("SUBTRACT", s, inner, (2200, 0))
    turn = b.math("DIVIDE", inputs["Angle"], length, (1400, 500))
    flat = b.compare("FLOAT", "LESS_THAN", b.math("ABSOLUTE", inputs["Angle"], loc=(1400, 700)), 1e-4, (1600, 700))
    radius = b.math("DIVIDE", 1, b.switch("FLOAT", flat, turn, 1.0, (1800, 500)), (2000, 500))
    theta = b.math("MULTIPLY", inner, turn, (2200, 300))
    sine, cosine = b.math("SINE", theta, loc=(2400, 300)), b.math("COSINE", theta, loc=(2400, 100))
    h = b.vmath("DOT_PRODUCT", local, across, (2000, -300))
    arm = b.math("SUBTRACT", radius, h, (2200, -200))
    new_d = b.math("ADD", middle, b.math("ADD", b.math("MULTIPLY", arm, sine, (2600, 300)),
                                         b.math("MULTIPLY", rest, cosine, (2600, 150)), (2800, 250)), (3000, 250))
    new_h = b.math("ADD", b.math("SUBTRACT", radius, b.math("MULTIPLY", arm, cosine, (2600, 0)), (2800, 0)),
                   b.math("MULTIPLY", rest, sine, (2600, -150)), (3000, 0))
    shift = b.vmath("ADD",
                    b.vmath("SCALE", along, scale=b.math("SUBTRACT", new_d, d, (3200, 250)), loc=(3400, 200)),
                    b.vmath("SCALE", across, scale=b.math("SUBTRACT", new_h, h, (3200, 0)), loc=(3400, 0)), (3600, 100))
    move = b.node("GeometryNodeSetPosition", (4000, 300))
    b.feed(move.inputs["Geometry"], geo)
    b.feed(move.inputs["Selection"], b.boolean("NOT", flat, loc=(3600, 500)))
    b.feed(move.inputs["Offset"], rotate(shift, False, (3800, 100)))
    return move.outputs["Geometry"]


def _wave(b, geo, inputs):
    _local, d, lo, hi, _along, across, rotate = _space(b, geo, inputs)
    u = b.math("DIVIDE", b.math("SUBTRACT", d, lo, (400, 300)),
               b.math("SUBTRACT", hi, lo, (400, 100)), (600, 300))
    inside = b.boolean("AND", b.compare("FLOAT", "GREATER_EQUAL", u, inputs["Start"], (800, 300)),
                       b.compare("FLOAT", "LESS_EQUAL", u, inputs["End"], (800, 100)), (1000, 300))
    time = b.node("GeometryNodeInputSceneTime", (0, -400)).outputs["Seconds"]
    cycles = b.math("SUBTRACT", b.math("DIVIDE", d, inputs["Wavelength"], (200, -150)),
                    b.math("MULTIPLY", time, inputs["Speed"], (200, -400)), (400, -150))
    angle = b.math("MULTIPLY", b.math("ADD", cycles, inputs["Phase"], (600, -150)), math.tau, (800, -150))
    height = b.math("MULTIPLY", b.math("SINE", angle, loc=(1000, -150)), inputs["Strength"], (1200, -150))
    offset = b.vmath("SCALE", rotate(across, False, (1200, -500)), scale=height, loc=(1400, -150))
    move = b.node("GeometryNodeSetPosition", (1600, 300))
    b.feed(move.inputs["Geometry"], geo)
    b.feed(move.inputs["Selection"], inside)
    b.feed(move.inputs["Offset"], offset)
    return move.outputs["Geometry"]


NAMES = {"SUBDIVIDE": "MF Auto Subdivide"}
DETAIL = 32            # pieces along the longest side
BUDGET = 200000        # never make more faces than about this


def _subdivide_interface(tree):
    for name, kind, default, low, high, tip in (
            ("Detail", "Int", DETAIL, 2, 256, "Pieces along the longest side. More is smoother and slower"),
            ("Smooth", "Bool", True, None, None, "Smooth shading inside each original face. Its real edges stay sharp")):
        sock = tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + kind)
        sock.default_value, sock.description = default, tip
        if low is not None:
            sock.min_value, sock.max_value = low, high


def _subdivide(b, geo, inputs):
    """Cut the mesh just as much as it needs, live: a dense mesh is left as it is."""
    ends = b.node("GeometryNodeInputMeshEdgeVertices", (-800, -200))
    length = b.vmath("DISTANCE", ends.outputs["Position 1"], ends.outputs["Position 2"], (-600, -200))
    stat = b.node("GeometryNodeAttributeStatistic", (-400, -100), data_type="FLOAT", domain="EDGE")
    b.feed(stat.inputs["Geometry"], geo)
    b.feed(_active_input(stat, "Attribute"), length)
    box = b.node("GeometryNodeBoundBox", (-800, -500))
    b.feed(box.inputs["Geometry"], geo)
    x, y, z = b.separate(b.vmath("SUBTRACT", box.outputs["Max"], box.outputs["Min"], (-600, -500)), (-400, -500))
    size = b.math("MAXIMUM", b.math("MAXIMUM", x, y, (-200, -500)), z, (0, -500))
    pieces = b.math("DIVIDE", b.math("MULTIPLY", _active_output(stat, "Max"), inputs["Detail"], (-200, -200)),
                    b.math("MAXIMUM", size, 1e-6, (200, -500)), (400, -300))
    wanted = b.math("CEIL", b.math("SUBTRACT", b.math("LOGARITHM", b.math("MAXIMUM", pieces, 1, (600, -300)), 2, (800, -300)),
                                   0.02, (1000, -300)), loc=(1200, -300))
    count = b.node("GeometryNodeAttributeDomainSize", (200, -800), component="MESH")
    b.feed(count.inputs[0], geo)
    room = b.math("FLOOR", b.math("LOGARITHM", b.math("DIVIDE", BUDGET, b.math("MAXIMUM", count.outputs["Face Count"], 1,
                  (400, -800)), (600, -800)), 4, (800, -800)), loc=(1000, -800))
    level = b.math("MAXIMUM", b.math("MINIMUM", b.math("MINIMUM", wanted, room, (1400, -400)), 7, (1600, -400)), 0, (1800, -400))
    # Every edge between flat faces stays sharp. The new cuts in between are smooth.
    flat = b.boolean("NOT", b.node("GeometryNodeInputShadeSmooth", (-800, 700)).outputs[0], loc=(-600, 700))
    sharp = b.boolean("NOT", b.node("GeometryNodeInputEdgeSmooth", (-800, 900)).outputs[0], loc=(-600, 900))
    marked = b.store(geo, "sharp_edge", "BOOLEAN", "EDGE", b.boolean("OR", flat, sharp, (-400, 800)), (-200, 700))
    prepared = b.switch("GEOMETRY", inputs["Smooth"], geo, marked, (0, 500))
    cut = b.node("GeometryNodeSubdivideMesh", (2000, 300))
    b.feed(cut.inputs[0], prepared)
    b.feed(cut.inputs["Level"], level)
    smooth = b.node("GeometryNodeSetShadeSmooth", (2200, 500))
    b.feed(smooth.inputs[0], cut.outputs[0])
    done = b.switch("GEOMETRY", inputs["Smooth"], cut.outputs[0], smooth.outputs[0], (2400, 300))
    # Nothing to cut: hand the mesh on untouched, shading included.
    return b.switch("GEOMETRY", b.compare("FLOAT", "GREATER_THAN", level, 0.5, (2000, -300)), geo, done, (2600, 300))


def _realize(b, geo):
    """Make one mesh of the clones. Every point keeps the number of its clone, and how that clone stood before the
    deformers: In and Out, trails, Perfect Loop and After Effects find the clones again with it (keys.clones_of)."""
    known = b.node("GeometryNodeInputNamedAttribute", (-1900, 0), data_type="INT")
    known.inputs["Name"].default_value = "id"
    number = b.switch("INT", known.outputs["Exists"], b.index((-1900, -200)), _active_output(known, "Attribute"), (-1700, 0))
    geo = b.store(geo, keys.NUMBER, "INT", "INSTANCE", number, (-1500, 300))
    geo = b.store(geo, keys.TURN, "QUATERNION", "INSTANCE", b.node("GeometryNodeInputInstanceRotation", (-1500, 0)).outputs[0], (-1300, 300))
    geo = b.store(geo, keys.SIZE, "FLOAT_VECTOR", "INSTANCE", b.node("GeometryNodeInputInstanceScale", (-1300, 0)).outputs[0], (-1100, 300))
    geo = b.store(geo, keys.OFFSET, "FLOAT_VECTOR", "INSTANCE", b.position((-1100, 0)), (-900, 300))
    real = b.node("GeometryNodeRealizeInstances", (-700, 300))
    b.feed(real.inputs["Geometry"], geo)
    away = b.vmath("SUBTRACT", b.position((-700, 0)), b.read(keys.OFFSET, "FLOAT_VECTOR", (-700, -150)), (-500, 0))
    return b.store(real.outputs["Geometry"], keys.OFFSET, "FLOAT_VECTOR", "POINT", away, (-300, 300))


def _is_old(tree):
    return tree.get("mf_deformer") == "REALIZE" and tree.get("mf_deformer_version") != REALIZE_VERSION


def upgrade():
    """Trees of an older version are built again in place: the modifiers that use them stay as they are."""
    for tree in bpy.data.node_groups:
        if _is_old(tree) and not tree.library:
            tree.nodes.clear()
            _fill(tree, "REALIZE")


def group(kind):
    for tree in bpy.data.node_groups:
        if tree.get("mf_deformer") == kind and not tree.library and not _is_old(tree):
            return tree
    tree = bpy.data.node_groups.new(NAMES.get(kind, "MF " + kind.title()), "GeometryNodeTree")
    try:
        for io in ("INPUT", "OUTPUT"):
            tree.interface.new_socket(name="Geometry", in_out=io, socket_type="NodeSocketGeometry")
        if kind == "SUBDIVIDE":
            _subdivide_interface(tree)
        elif kind != "REALIZE":
            _interface(tree, kind)
        _fill(tree, kind)
        return tree
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise


def _fill(tree, kind):
    b = _Builder(tree)
    inputs = b.node("NodeGroupInput", (-2100 if kind == "REALIZE" else -1000, 300)).outputs
    geo = inputs["Geometry"]
    if kind == "REALIZE":
        result = _realize(b, geo)
        tree["mf_deformer_version"] = REALIZE_VERSION
    elif kind == "SUBDIVIDE":
        result = _subdivide(b, geo, inputs)
    else:
        result = (_wave if kind == "WAVE" else _bend)(b, geo, inputs)
    out = b.node("NodeGroupOutput", (-100 if kind == "REALIZE" else 2800 if kind == "SUBDIVIDE" else 4200, 300))
    b.feed(out.inputs["Geometry"], result)
    tree["mf_deformer"] = kind
