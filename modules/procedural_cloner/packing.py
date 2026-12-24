# SPDX-License-Identifier: GPL-2.0-or-later
"""Layouts that know how big every clone is: Stack puts them side by side, Split Grid fits them into tiles."""

import math

STACK, SPLIT = 10, 11                       # their numbers in the Mode menu
LO, HI, BASE = "mf_lo", "mf_hi", "mf_base_scale"
AXES = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _count(b, geometry, component, name, loc):
    from . import _active_output
    size = b.node("GeometryNodeAttributeDomainSize", loc, component=component)
    b.feed(size.inputs["Geometry"], geometry)
    return _active_output(size, name)


def _at(b, geometry, data_type, value, index, loc):
    from . import _active_input, _active_output
    nd = b.node("GeometryNodeSampleIndex", loc, data_type=data_type, domain="POINT")
    b.feed(nd.inputs["Geometry"], geometry)
    b.feed(_active_input(nd, "Value"), value)
    b.feed(nd.inputs["Index"], index)
    return _active_output(nd, "Value")


def kids(b, I, source):
    """What Stack and Split Grid clone: the objects of the collection, or the source when there is none.
    Returns them as instances, and one point per object that holds the corners of its box."""
    from . import _active_input, _active_output
    x, y = -2400, -9000
    info = b.node("GeometryNodeCollectionInfo", (x, y))
    b.feed(info.inputs["Collection"], I("Source Collection"))
    info.inputs["Separate Children"].default_value = True
    placed = b.node("GeometryNodeSetPosition", (x + 200, y))          # keep the turn and size, forget the place
    b.feed(placed.inputs["Geometry"], _active_output(info, "Instances", "Geometry"))
    placed.inputs["Position"].default_value = (0.0, 0.0, 0.0)
    children = placed.outputs["Geometry"]
    n = _count(b, children, "INSTANCES", "Instance Count", (x + 400, y - 200))
    single = b.node("GeometryNodeGeometryToInstance", (x + 200, y + 200))
    b.links.new(source, single.inputs[0])
    has = b.compare("INT", "GREATER_THAN", n, 0, (x + 550, y - 200))
    out = b.switch("GEOMETRY", has, single.outputs[0], children, (x + 700, y))
    count = b.math("MAXIMUM", n, 1.0, (x + 550, y - 350))

    pts = b.node("GeometryNodePoints", (x + 850, y))
    b.feed(pts.inputs["Count"], count)
    r_in = b.node("GeometryNodeRepeatInput", (x + 1000, y))
    r_out = b.node("GeometryNodeRepeatOutput", (x + 2100, y))
    r_in.pair_with_output(r_out)
    r_out.repeat_items.new("INT", "Number")
    b.feed(r_in.inputs["Iterations"], count)
    b.feed(_active_input(r_in, "Geometry"), pts.outputs["Points"])
    r_in.inputs["Number"].default_value = 0
    k = r_in.outputs["Number"]
    mine = b.compare("INT", "EQUAL", b.index((x + 1000, y - 300)), k, (x + 1150, y - 300))
    one = b.node("GeometryNodeSeparateGeometry", (x + 1300, y - 200), domain="INSTANCE")
    b.feed(one.inputs["Geometry"], out)
    b.feed(one.inputs["Selection"], mine)
    real = b.node("GeometryNodeRealizeInstances", (x + 1450, y - 200))
    b.feed(real.inputs["Geometry"], one.outputs["Selection"])
    box = b.node("GeometryNodeBoundBox", (x + 1600, y - 200))
    b.feed(box.inputs["Geometry"], real.outputs["Geometry"])
    geo = _active_output(r_in, "Geometry")
    for i, (name, corner) in enumerate(((LO, "Min"), (HI, "Max"))):
        geo = b.store(geo, name, "FLOAT_VECTOR", "POINT", box.outputs[corner], (x + 1750 + 150 * i, y))
        geo.node.inputs["Selection"].default_value = True
        b.feed(geo.node.inputs["Selection"], mine)
    b.feed(_active_input(r_out, "Geometry"), geo)
    b.feed(r_out.inputs["Number"], b.math("ADD", k, 1.0, (x + 1900, y - 200)))
    return out, _active_output(r_out, "Geometry")


def _corners(b, points, boxes, pick, x, y):
    """Give every point the box of the object that will stand on it."""
    for i, name in enumerate((LO, HI)):
        points = b.store(points, name, "FLOAT_VECTOR", "POINT",
                         _at(b, boxes, "FLOAT_VECTOR", b.read(name, "FLOAT_VECTOR", (x, y - 200)), pick, (x + 150, y - 200 - 200 * i)),
                         (x + 300 + 150 * i, y))
    return points


def _place(b, I, scale, domain, x, y):
    """Where a clone of this size stands so that the row has no gaps and no overlaps."""
    from . import _active_input
    axis = b.index_switch("VECTOR", I("Stack Axis"), AXES, (x, y))
    lo = b.vmath("MULTIPLY", b.read(LO, "FLOAT_VECTOR", (x, y - 150)), scale, (x + 150, y - 150))
    hi = b.vmath("MULTIPLY", b.read(HI, "FLOAT_VECTOR", (x, y - 300)), scale, (x + 150, y - 300))
    long = b.vmath("DOT_PRODUCT", b.vmath("SUBTRACT", hi, lo, (x + 300, y - 250)), axis, (x + 450, y - 250))
    acc = b.node("GeometryNodeAccumulateField", (x + 750, y - 250), data_type="FLOAT", domain=domain)
    b.feed(_active_input(acc, "Value"), b.math("ADD", long, I("Stack Gap"), (x + 600, y - 250)))
    half = b.math("MULTIPLY", b.math("SUBTRACT", acc.outputs["Total"], I("Stack Gap"), (x + 900, y - 400)), 0.5, (x + 1050, y - 400))
    start = b.math("SUBTRACT", acc.outputs["Trailing"], b.switch("FLOAT", I("Stack Center"), 0.0, half, (x + 1200, y - 400)),
                   (x + 1350, y - 250))
    along = b.math("SUBTRACT", start, b.vmath("DOT_PRODUCT", lo, axis, (x + 1200, y - 150)), (x + 1500, y - 250))
    # Across the row the clones are centered, or they stand on the floor.
    middle = b.vmath("SCALE", b.vmath("ADD", lo, hi, (x + 300, y - 450)), loc=(x + 450, y - 450), scale=-0.5)
    m, low = b.separate(middle, (x + 600, y - 450)), b.separate(lo, (x + 600, y - 600))
    floor = b.switch("FLOAT", I("Stack Floor"), m["Z"], b.math("MULTIPLY", low["Z"], -1.0, (x + 750, y - 600)), (x + 900, y - 600))
    across = b.vmath("MULTIPLY", b.combine(m["X"], m["Y"], floor, (x + 1050, y - 550)),
                     b.vmath("SUBTRACT", (1.0, 1.0, 1.0), axis, (x + 1050, y - 700)), (x + 1200, y - 600))
    return b.vmath("ADD", b.vmath("SCALE", axis, loc=(x + 1650, y - 200), scale=along), across, (x + 1800, y - 300))


def stack(b, I, boxes, pick):
    from . import ATTR_SCALE, _active_input, _active_output
    x, y = 200, -9000
    pts = b.node("GeometryNodePoints", (x, y))
    b.feed(pts.inputs["Count"], I("Stack Count"))
    geo = _corners(b, pts.outputs["Points"], boxes, pick, x + 150, y)
    rnd = b.node("FunctionNodeRandomValue", (x + 450, y - 300), data_type="FLOAT")
    b.feed(_active_input(rnd, "Min"), b.math("SUBTRACT", 1.0, I("Stack Random"), (x + 300, y - 500)))
    b.feed(_active_input(rnd, "Max"), 1.0)
    b.feed(rnd.inputs["Seed"], I("Stack Seed"))
    geo = b.store(geo, ATTR_SCALE, "FLOAT_VECTOR", "POINT", _active_output(rnd, "Value"), (x + 750, y))
    move = b.node("GeometryNodeSetPosition", (x + 2900, y))
    b.feed(move.inputs["Geometry"], geo)
    b.feed(move.inputs["Position"], _place(b, I, b.read(ATTR_SCALE, "FLOAT_VECTOR", (x + 750, y - 700)), "POINT", x + 900, y))
    return move.outputs["Geometry"]


def remember_size(b, clones):
    size = b.node("GeometryNodeInputInstanceScale", (2150, 700)).outputs["Scale"]
    return b.store(clones, BASE, "FLOAT_VECTOR", "INSTANCE", size, (2300, 700))


def make_room(b, I, clones):
    """After the effectors: when a clone grows, the others in the row step aside."""
    from . import ATTR_SCALE
    x, y = 13800, -3000
    now = b.node("GeometryNodeInputInstanceScale", (x, y)).outputs["Scale"]
    first = b.vmath("MAXIMUM", b.read(BASE, "FLOAT_VECTOR", (x, y - 150)), (1e-6, 1e-6, 1e-6), (x + 150, y - 150))
    born = b.read(ATTR_SCALE, "FLOAT_VECTOR", (x, y - 300))
    size = b.vmath("MULTIPLY", born, b.vmath("ABSOLUTE", b.vmath("DIVIDE", now, first, (x + 300, y)), loc=(x + 450, y)), (x + 600, y))
    delta = b.vmath("SUBTRACT", _place(b, I, size, "INSTANCE", x + 750, y), _place(b, I, born, "INSTANCE", x + 750, y - 1000), (x + 2700, y))
    tr = b.node("GeometryNodeTranslateInstances", (x + 2850, y + 200))
    tr.inputs["Local Space"].default_value = False
    b.feed(tr.inputs["Instances"], clones)
    b.feed(tr.inputs["Translation"], delta)
    return b.switch("GEOMETRY", b.compare("INT", "EQUAL", I("Mode"), STACK, (x + 2850, y)), clones, tr.outputs["Instances"], (x + 3000, y + 200))


def split(b, I, boxes, pick):
    """Cut a rectangle into random tiles, a third or more of the tiles in every round.

    The plan (which tile is cut, and in which direction) never depends on the animated cuts, so the tiles can
    move without popping."""
    from . import ATTR_SCALE, _active_input, _active_output
    x, y = 200, -11000

    def chance(low, high, salt, loc):
        rnd = b.node("FunctionNodeRandomValue", loc, data_type="FLOAT")
        b.feed(_active_input(rnd, "Min"), low)
        b.feed(_active_input(rnd, "Max"), high)
        b.feed(rnd.inputs["ID"], b.read("mf_id", "INT", (loc[0] - 150, loc[1])))
        b.feed(rnd.inputs["Seed"], b.math("ADD", I("Split Seed"), float(salt), (loc[0] - 150, loc[1] - 150)))
        return _active_output(rnd, "Value")

    root = b.node("GeometryNodePoints", (x, y))
    root.inputs["Count"].default_value = 1
    whole = b.combine(I("Split Width"), I("Split Height"), loc=(x, y - 200))
    geo = b.store(root.outputs["Points"], "mf_id", "INT", "POINT", 1, (x + 150, y))
    for i, (name, value) in enumerate((("mf_plan_size", whole), ("mf_size", whole), ("mf_plan", (0.0, 0.0, 0.0)), ("mf_tile", (0.0, 0.0, 0.0)))):
        geo = b.store(geo, name, "FLOAT_VECTOR", "POINT", value, (x + 300 + 150 * i, y))
    x += 1000
    want = I("Split Count")
    rounds = b.math("ADD", b.math("CEIL", b.math("DIVIDE", b.math("LOGARITHM", want, math.e, (x - 450, y - 300)), math.log(1.5), (x - 300, y - 300)),
                                  loc=(x - 150, y - 300)), 2.0, (x, y - 300))
    r_in = b.node("GeometryNodeRepeatInput", (x, y))
    r_out = b.node("GeometryNodeRepeatOutput", (x + 3000, y))
    r_in.pair_with_output(r_out)
    b.feed(r_in.inputs["Iterations"], rounds)
    b.feed(_active_input(r_in, "Geometry"), geo)
    cur = _active_output(r_in, "Geometry")
    n = _count(b, cur, "POINTCLOUD", "Point Count", (x + 150, y - 300))
    cut = b.math("MINIMUM", b.math("SUBTRACT", want, n, (x + 300, y - 300)),
                 b.math("CEIL", b.math("MULTIPLY", n, 0.5, (x + 300, y - 450)), loc=(x + 450, y - 450)), (x + 600, y - 300))
    # The largest tiles are cut first. More variety also cuts some of the smaller ones.
    ps = b.separate(b.read("mf_plan_size", "FLOAT_VECTOR", (x + 150, y - 600)), (x + 300, y - 600))
    luck = chance(b.math("SUBTRACT", 1.0, b.math("MULTIPLY", I("Split Variety"), 0.75, (x + 150, y - 900)), (x + 300, y - 900)), 1.0, 11, (x + 450, y - 800))
    area = b.math("MULTIPLY", b.math("MULTIPLY", ps["X"], ps["Y"], (x + 450, y - 600)), luck, (x + 600, y - 600))
    order = b.node("GeometryNodeSortElements", (x + 750, y), domain="POINT")
    b.feed(order.inputs["Geometry"], cur)
    b.feed(order.inputs["Sort Weight"], b.math("MULTIPLY", area, -1.0, (x + 750, y - 600)))
    sep = b.node("GeometryNodeSeparateGeometry", (x + 900, y), domain="POINT")
    b.feed(sep.inputs["Geometry"], order.outputs["Geometry"])
    b.feed(sep.inputs["Selection"], b.compare("FLOAT", "LESS_THAN", b.index((x + 750, y - 300)), cut, (x + 900, y - 300)))
    two = b.node("GeometryNodeDuplicateElements", (x + 1050, y), domain="POINT")
    b.feed(two.inputs["Geometry"], sep.outputs["Selection"])
    two.inputs["Amount"].default_value = 2
    second = two.outputs["Duplicate Index"]

    # Where the cut goes: r in the plan, the moving one on screen.
    spread = b.math("MULTIPLY", I("Split Variety"), 0.35, (x + 900, y - 900))
    r = b.math("ADD", 0.5, chance(b.math("MULTIPLY", spread, -1.0, (x + 1050, y - 1050)), spread, 23, (x + 1200, y - 900)), (x + 1350, y - 900))
    seconds = b.node("GeometryNodeInputSceneTime", (x + 900, y - 1300)).outputs["Seconds"]
    wave = b.math("SINE", b.math("MULTIPLY", b.math("ADD", b.math("MULTIPLY", seconds, I("Split Speed"), (x + 1050, y - 1300)),
                                                    chance(0.0, 1.0, 37, (x + 1050, y - 1500)), (x + 1200, y - 1300)), math.tau, (x + 1350, y - 1300)),
                  loc=(x + 1500, y - 1300))
    moving = b.math("ADD", r, b.math("MULTIPLY", wave, b.math("MULTIPLY", I("Split Motion"), 0.3, (x + 1500, y - 1450)), (x + 1650, y - 1300)), (x + 1800, y - 1200))
    moving = b.math("MINIMUM", b.math("MAXIMUM", moving, 0.12, (x + 1950, y - 1200)), 0.88, (x + 2100, y - 1200))
    wide = b.switch("VECTOR", b.compare("FLOAT", "GREATER_EQUAL", ps["X"], ps["Y"], (x + 1050, y - 600)), AXES[1], AXES[0], (x + 1200, y - 600))
    geo = b.store(two.outputs["Geometry"], "mf_r", "FLOAT", "POINT", r, (x + 1350, y))
    geo = b.store(geo, "mf_live", "FLOAT", "POINT", moving, (x + 1500, y))
    geo = b.store(geo, "mf_way", "FLOAT_VECTOR", "POINT", wide, (x + 1650, y))
    way = b.read("mf_way", "FLOAT_VECTOR", (x + 1650, y - 300))
    for i, (ratio, centre, size) in enumerate((("mf_r", "mf_plan", "mf_plan_size"), ("mf_live", "mf_tile", "mf_size"))):
        ly = y - 300 - 250 * i
        q = b.read(ratio, "FLOAT", (x + 1650, ly - 100))
        part = b.switch("FLOAT", second, q, b.math("SUBTRACT", 1.0, q, (x + 1800, ly - 100)), (x + 1950, ly - 100))
        # from the middle of the old tile to the middle of the new one, as a part of the old size
        shift = b.switch("FLOAT", second, b.math("MULTIPLY", b.math("SUBTRACT", q, 1.0, (x + 1800, ly)), 0.5, (x + 1950, ly)),
                         b.math("MULTIPLY", q, 0.5, (x + 1800, ly + 50)), (x + 2100, ly))
        old = b.read(size, "FLOAT_VECTOR", (x + 1950, ly - 200))
        middle = b.vmath("ADD", b.read(centre, "FLOAT_VECTOR", (x + 2100, ly - 200)),
                         b.vmath("SCALE", b.vmath("MULTIPLY", old, way, (x + 2100, ly - 100)), loc=(x + 2250, ly), scale=shift), (x + 2400, ly))
        less = b.vmath("SCALE", way, loc=(x + 2250, ly - 200), scale=b.math("SUBTRACT", part, 1.0, (x + 2100, ly - 300)))
        smaller = b.vmath("MULTIPLY", old, b.vmath("ADD", (1.0, 1.0, 1.0), less, (x + 2400, ly - 200)), (x + 2550, ly - 200))
        geo = b.store(geo, centre, "FLOAT_VECTOR", "POINT", middle, (x + 2100 + 300 * i, y))
        geo = b.store(geo, size, "FLOAT_VECTOR", "POINT", smaller, (x + 2250 + 300 * i, y))
    geo = b.store(geo, "mf_id", "INT", "POINT", b.math("ADD", b.math("MULTIPLY", b.read("mf_id", "INT", (x + 2400, y + 200)), 2.0, (x + 2550, y + 200)),
                                                       second, (x + 2700, y + 200)), (x + 2700, y))
    join = b.node("GeometryNodeJoinGeometry", (x + 2850, y))
    b.links.new(sep.outputs["Inverted"], join.inputs["Geometry"])
    b.links.new(geo, join.inputs["Geometry"])
    b.feed(_active_input(r_out, "Geometry"), join.outputs["Geometry"])

    # Number the tiles from the top left, so that Step and Stagger run over the wall.
    x += 3200
    plan = b.separate(b.read("mf_plan", "FLOAT_VECTOR", (x, y - 200)), (x + 150, y - 200))
    order = b.node("GeometryNodeSortElements", (x + 300, y), domain="POINT")
    b.feed(order.inputs["Geometry"], _active_output(r_out, "Geometry"))
    b.feed(order.inputs["Sort Weight"], b.math("SUBTRACT", plan["X"], plan["Y"], (x + 300, y - 200)))
    geo = _corners(b, order.outputs["Geometry"], boxes, pick, x + 450, y)
    lo, hi = b.read(LO, "FLOAT_VECTOR", (x + 900, y - 200)), b.read(HI, "FLOAT_VECTOR", (x + 900, y - 350))
    tile = b.separate(b.read("mf_size", "FLOAT_VECTOR", (x + 900, y - 500)), (x + 1050, y - 500))
    box = b.separate(b.vmath("SUBTRACT", hi, lo, (x + 1050, y - 300)), (x + 1200, y - 300))
    fit = []
    for i, c in enumerate("XY"):
        room = b.math("MAXIMUM", b.math("SUBTRACT", tile[c], I("Split Gap"), (x + 1200, y - 500 - 150 * i)), 0.001, (x + 1350, y - 500 - 150 * i))
        flat = b.compare("FLOAT", "LESS_THAN", box[c], 1e-6, (x + 1350, y - 300 - 100 * i))
        fit.append(b.switch("FLOAT", flat, b.math("DIVIDE", room, b.math("MAXIMUM", box[c], 1e-6, (x + 1350, y - 800 - 100 * i)), (x + 1500, y - 500 - 150 * i)),
                            1.0, (x + 1650, y - 400 - 150 * i)))
    geo = b.store(geo, ATTR_SCALE, "FLOAT_VECTOR", "POINT", b.combine(fit[0], fit[1], 1.0, (x + 1800, y - 400)), (x + 1800, y))
    mid = b.vmath("MULTIPLY", b.vmath("SCALE", b.vmath("ADD", lo, hi, (x + 1650, y - 800)), loc=(x + 1800, y - 800), scale=0.5),
                  b.read(ATTR_SCALE, "FLOAT_VECTOR", (x + 1800, y - 950)), (x + 1950, y - 800))
    mid = b.separate(mid, (x + 2100, y - 800))
    set_ = b.node("GeometryNodeSetPosition", (x + 2400, y))
    b.feed(set_.inputs["Geometry"], geo)
    b.feed(set_.inputs["Position"], b.vmath("SUBTRACT", b.read("mf_tile", "FLOAT_VECTOR", (x + 2100, y - 500)),
                                            b.combine(mid["X"], mid["Y"], b.separate(lo, (x + 2100, y - 950))["Z"], (x + 2250, y - 800)), (x + 2400, y - 500)))
    return set_.outputs["Geometry"]


def draw_stack(layout, cfg, mod):
    from . import draw_input
    draw_input(layout, mod, "Stack Count", text="Count")
    layout.row().prop(cfg, "stack_axis", expand=True)
    col = layout.column(align=True)
    draw_input(col, mod, "Stack Gap", text="Gap")
    draw_input(col, mod, "Stack Random", text="Random Size")
    draw_input(col, mod, "Stack Seed", text="Seed")
    row = layout.row(align=True)
    draw_input(row, mod, "Stack Center", text="Center")
    if cfg.stack_axis != "Z":
        draw_input(row, mod, "Stack Floor", text="On the Floor")


def draw_split(layout, mod):
    from . import draw_input, get_input
    draw_input(layout, mod, "Split Count", text="Tiles")
    col = layout.column(align=True)
    draw_input(col, mod, "Split Width", text="Width")
    draw_input(col, mod, "Split Height", text="Height")
    col = layout.column(align=True)
    draw_input(col, mod, "Split Gap", text="Gap")
    draw_input(col, mod, "Split Variety", text="Variety")
    draw_input(col, mod, "Split Seed", text="Seed")
    col = layout.column(align=True)
    draw_input(col, mod, "Split Motion", text="Move the Tiles")
    if get_input(mod, "Split Motion"):
        draw_input(col, mod, "Split Speed", text="Speed")
