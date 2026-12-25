# SPDX-License-Identifier: GPL-2.0-or-later
"""In and Out for the clones of a Cloner: every clone gets its own start time."""

import bpy

from ..procedural_cloner import _Builder, _active_input, _active_output

VERSION = 2
NAME = "MF In and Out"

INPUTS = (
    ("Use In", "Bool", True), ("In Style", "Int", 0), ("In Start", "Float", 1.0), ("In Length", "Float", 20.0),
    ("In Move", "Vector", (0.0, 0.0, 0.0)),
    ("Use Out", "Bool", False), ("Out Style", "Int", 0), ("Out End", "Float", 100.0), ("Out Length", "Float", 20.0),
    ("Out Move", "Vector", (0.0, 0.0, 0.0)),
    ("Spread", "Float", 0.0), ("Order", "Int", 0), ("Reverse", "Bool", False), ("Seed", "Int", 0),
    ("Overshoot", "Float", 1.70158), ("Hide", "Bool", True),
    ("Delay Each", "Float", 0.0),                           # new in version 2. "Spread" was the delay of all clones together
)


def _ease(b, p, over, y):
    """The four styles: Pop, Slide, Bounce, Scale. 0 at the start, 1 when finished."""
    q = b.math("SUBTRACT", p, 1, (0, y))
    q2 = b.math("MULTIPLY", q, q, (150, y))
    q3 = b.math("MULTIPLY", q2, q, (300, y))
    pop = b.math("ADD", b.math("ADD", 1, b.math("MULTIPLY", q3, b.math("ADD", over, 1, (300, y - 150)), (450, y)), (600, y)),
                 b.math("MULTIPLY", q2, over, (450, y - 150)), (750, y))
    slide = b.math("SUBTRACT", 1, b.math("MULTIPLY", q2, q2, (450, y - 300)), (750, y - 300))
    scale = b.math("ADD", 1, q3, (750, y - 450))
    arcs = []
    for i, (shift, up) in enumerate(((0, 0), (1.5, .75), (2.25, .9375), (2.625, .984375))):
        d = b.math("SUBTRACT", p, shift / 2.75, (150, y - 600 - 150 * i))
        arcs.append(b.math("ADD", b.math("MULTIPLY", b.math("MULTIPLY", d, d, (300, y - 600 - 150 * i)), 7.5625,
                                         (450, y - 600 - 150 * i)), up, (600, y - 600 - 150 * i)))
    bounce = arcs[0]
    for i, arc in enumerate(arcs[1:]):
        bounce = b.math("MINIMUM", bounce, arc, (750 + 150 * i, y - 600))
    return pop, slide, bounce, scale


def _half(b, raw, style, over, hide, move, y, leaving=False):
    """Scale and movement of one half, from its time: 0 = start, 1 = finished."""
    p = b.math("MINIMUM", b.math("MAXIMUM", raw, 0, (-300, y)), 1, (-150, y))
    eased = b.index_switch("FLOAT", style, _ease(b, p, over, y), (1300, y))
    grows = b.boolean("OR", b.compare("INT", "EQUAL", style, 0, (1300, y - 200)),
                      b.compare("INT", "EQUAL", style, 3, (1300, y - 400)), (1500, y - 300))
    seen = b.compare("FLOAT", "GREATER_THAN" if leaving else "GREATER_EQUAL", raw, 0.0 if leaving else -1e-4, (1300, y - 600))
    shown = b.switch("FLOAT", b.boolean("AND", hide, b.boolean("NOT", seen, loc=(1450, y - 600)), (1600, y - 600)), 1.0, 0.0,
                     (1750, y - 600))
    size = b.switch("FLOAT", grows, shown, eased, (1950, y))
    away = b.switch("FLOAT", grows, b.math("SUBTRACT", 1, eased, (1500, y - 100)), 0.0, (1950, y - 200))
    return size, b.vmath("SCALE", move, scale=away, loc=(2150, y - 200))


def _order(b, geo, I):
    """0 for the clone that comes first, 1 for the last one. And the number of the last one."""
    index = b.index((-2600, -600))
    count = b.node("GeometryNodeAttributeDomainSize", (-2600, -800), component="INSTANCES")
    b.feed(count.inputs[0], geo)
    final = b.math("SUBTRACT", count.outputs["Instance Count"], 1, (-2400, -800))
    last = b.math("MAXIMUM", final, 1, (-2200, -800))
    one = b.math("DIVIDE", index, last, (-2000, -600))
    # Where the Cloner put the clone, before any effector moved it: the order never changes while it plays.
    home = b.node("GeometryNodeInputNamedAttribute", (-2600, -1100), data_type="FLOAT_VECTOR")
    home.inputs["Name"].default_value = "cloner_home"
    pos = b.switch("VECTOR", home.outputs["Exists"], b.position((-2600, -1300)), _active_output(home, "Attribute"), (-2400, -1100))

    def share(value, y):
        stat = b.node("GeometryNodeAttributeStatistic", (-1900, y), data_type="FLOAT", domain="INSTANCE")
        b.feed(stat.inputs["Geometry"], geo)
        b.feed(_active_input(stat, "Attribute"), value)
        low, high = _active_output(stat, "Min"), _active_output(stat, "Max")
        return b.math("DIVIDE", b.math("SUBTRACT", value, low, (-1700, y)),
                      b.math("MAXIMUM", b.math("SUBTRACT", high, low, (-1700, y - 150)), 1e-6, (-1500, y - 150)), (-1350, y))

    xyz = b.separate(pos, (-2200, -1100))
    mid = b.node("GeometryNodeAttributeStatistic", (-2200, -1700), data_type="FLOAT_VECTOR", domain="INSTANCE")
    b.feed(mid.inputs["Geometry"], geo)
    b.feed(_active_input(mid, "Attribute"), pos)
    middle = b.vmath("SCALE", b.vmath("ADD", _active_output(mid, "Min"), _active_output(mid, "Max"), (-2050, -1700)), scale=0.5,
                     loc=(-1950, -1700))
    chance = b.node("FunctionNodeRandomValue", (-1900, -2100), data_type="FLOAT")
    b.feed(_active_input(chance, "Seed"), I["Seed"])
    key = b.index_switch("FLOAT", I["Order"], [
        one, share(xyz["X"], -900), share(xyz["Z"], -1200),
        share(b.vmath("DISTANCE", pos, middle, (-1900, -1500)), -1500), _active_output(chance, "Value")], (-1100, -900))
    return b.switch("FLOAT", I["Reverse"], key, b.math("SUBTRACT", 1, key, (-950, -1100)), (-800, -900)), final


def _build(tree):
    b = _Builder(tree)
    I = b.node("NodeGroupInput", (-3000, 0)).outputs
    geo = I["Geometry"]
    now = b.node("GeometryNodeInputSceneTime", (-1400, 300)).outputs["Frame"]
    share, final = _order(b, geo, I)
    # The clones are counted here, so Delay Each stays true when their number changes.
    spread = b.math("ADD", I["Spread"], b.math("MULTIPLY", I["Delay Each"], final, (-1100, -300)), (-900, -300))
    wait = b.math("MULTIPLY", share, spread, (-650, -300))
    came = b.math("DIVIDE", b.math("SUBTRACT", b.math("SUBTRACT", now, I["In Start"], (-900, 300)), wait, (-600, 300)),
                  I["In Length"], (-450, 300))
    goes = b.math("SUBTRACT", b.math("SUBTRACT", I["Out End"], b.math("SUBTRACT", spread, wait, (-600, -450)), (-600, -600)),
                  now, (-500, -900))
    left = b.math("DIVIDE", goes, I["Out Length"], (-450, -900))
    s_in, m_in = _half(b, b.switch("FLOAT", I["Use In"], 1.0, came, (-380, 300)), I["In Style"], I["Overshoot"], I["Hide"],
                       I["In Move"], 600)
    s_out, m_out = _half(b, b.switch("FLOAT", I["Use Out"], 1.0, left, (-380, -900)), I["Out Style"], I["Overshoot"], I["Hide"],
                         I["Out Move"], -900, leaving=True)
    size = b.math("MULTIPLY", s_in, s_out, (2400, 200))
    scale = b.node("GeometryNodeScaleInstances", (2700, 200))
    b.feed(scale.inputs["Instances"], geo)
    b.feed(scale.inputs["Scale"], b.combine(size, size, size, (2550, 0)))
    move = b.node("GeometryNodeTranslateInstances", (2900, 200))
    b.feed(move.inputs["Instances"], scale.outputs[0])
    b.feed(move.inputs["Translation"], b.vmath("ADD", m_in, m_out, (2550, -300)))
    move.inputs["Local Space"].default_value = False
    out = b.node("NodeGroupOutput", (3100, 200))
    b.feed(out.inputs["Geometry"], move.outputs[0])


def upgrade():
    """Bring trees of an older version up to date in place. Returns them."""
    old = [t for t in bpy.data.node_groups if t.get("mf_in_out", VERSION) != VERSION and not t.library]
    for tree in old:
        have = {item.name for item in tree.interface.items_tree if item.item_type == "SOCKET" and item.in_out == "INPUT"}
        for name, kind, default in INPUTS:
            if name not in have:
                tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + kind).default_value = default
        tree.nodes.clear()
        _build(tree)
        tree["mf_in_out"] = VERSION
    return old


def group():
    for tree in bpy.data.node_groups:
        if tree.get("mf_in_out") == VERSION and not tree.library:
            return tree
    tree = bpy.data.node_groups.new(NAME, "GeometryNodeTree")
    try:
        for io in ("INPUT", "OUTPUT"):
            tree.interface.new_socket(name="Geometry", in_out=io, socket_type="NodeSocketGeometry")
        for name, kind, default in INPUTS:
            tree.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocket" + kind).default_value = default
        _build(tree)
        tree["mf_in_out"] = VERSION
        return tree
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise
