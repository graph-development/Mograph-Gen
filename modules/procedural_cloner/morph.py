# SPDX-License-Identifier: GPL-2.0-or-later
"""Morph: the clones fly from their layout to a second one with one slider."""

import math

import bpy
from bpy.types import Operator

from .packing import SPLIT, STACK, _at, _count

SIZE = "mf_morph_size"                      # 0 for a clone that only exists in the other layout


def build(b, I, points, target, is_mirror, is_text):
    """Returns the points and whether Morph is working."""
    from . import ATTR_ROT, ATTR_SCALE, _active_input, _active_output
    x, y = 1700, 2600
    na = _count(b, points, "POINTCLOUD", "Point Count", (x, y - 200))
    nb = _count(b, target, "POINTCLOUD", "Point Count", (x, y - 350))
    fixed = b.boolean("OR", is_mirror, b.compare("INT", "EQUAL", I("Mode"), STACK, (x, y - 600)), (x + 150, y - 600))
    ready = b.boolean("AND", b.compare("INT", "GREATER_THAN", na, 0, (x + 150, y - 750)),
                      b.compare("INT", "GREATER_THAN", nb, 0, (x + 150, y - 900)), (x + 300, y - 800))
    on = b.boolean("AND", b.boolean("AND", I("Morph Enable"), ready, (x + 450, y - 800)), b.boolean("NOT", fixed, loc=(x + 300, y - 600)), (x + 600, y - 700))

    # Both ends look complete: a clone that is too many in one layout has no size there. Letters stay as many as they are.
    total = b.switch("INT", is_text, b.math("MAXIMUM", na, nb, (x + 150, y - 200)), na, (x + 300, y - 200))
    pts = b.node("GeometryNodePoints", (x + 450, y))
    b.feed(pts.inputs["Count"], total)
    i = b.index((x + 300, y - 350))
    ia = b.math("FLOORED_MODULO", i, b.math("MAXIMUM", na, 1.0, (x + 300, y - 450)), (x + 450, y - 350))
    ib = b.math("FLOORED_MODULO", i, b.math("MAXIMUM", nb, 1.0, (x + 300, y - 500)), (x + 450, y - 500))
    even = b.math("FLOOR", b.math("DIVIDE", b.math("MULTIPLY", i, nb, (x + 450, y - 950)), b.math("MAXIMUM", total, 1.0, (x + 450, y - 1100)), (x + 600, y - 950)),
                  loc=(x + 750, y - 950))
    ib = b.switch("INT", is_text, ib, even, (x + 900, y - 600))
    in_a = b.switch("FLOAT", b.compare("INT", "LESS_THAN", i, na, (x + 600, y - 350)), 0.0, 1.0, (x + 750, y - 350))
    in_b = b.switch("FLOAT", b.boolean("OR", is_text, b.compare("INT", "LESS_THAN", i, nb, (x + 600, y - 500)), (x + 750, y - 500)), 0.0, 1.0, (x + 900, y - 450))

    rnd = b.node("FunctionNodeRandomValue", (x + 600, y - 1250), data_type="FLOAT")
    _active_input(rnd, "Min").default_value, _active_input(rnd, "Max").default_value = 0.0, 1.0
    rnd.inputs["Seed"].default_value = 71
    order = b.math("DIVIDE", i, b.math("MAXIMUM", b.math("SUBTRACT", total, 1.0, (x + 600, y - 1100)), 1.0, (x + 750, y - 1100)), (x + 900, y - 1050))
    order = b.switch("FLOAT", I("Morph Random"), order, _active_output(rnd, "Value"), (x + 1050, y - 1100))
    late = I("Morph Stagger")
    t = b.math("SUBTRACT", b.math("MULTIPLY", I("Morph Amount"), b.math("ADD", 1.0, late, (x + 1050, y - 1300)), (x + 1200, y - 1200)),
               b.math("MULTIPLY", order, late, (x + 1200, y - 1050)), (x + 1350, y - 1100))
    f = b.map_range(t, 0.0, 1.0, 0.0, 1.0, (x + 1500, y - 1100))

    def mix(kind, a, c, loc):
        nd = b.node("ShaderNodeMix", loc, data_type=kind)
        b.feed(_active_input(nd, "Factor"), f)
        b.feed(_active_input(nd, "A"), a)
        b.feed(_active_input(nd, "B"), c)
        return _active_output(nd, "Result")

    def turn(geometry, index, loc):
        nd = b.node("FunctionNodeEulerToRotation", loc)
        b.feed(nd.inputs[0], _at(b, geometry, "FLOAT_VECTOR", b.read(ATTR_ROT, "FLOAT_VECTOR", (loc[0] - 300, loc[1])), index, (loc[0] - 150, loc[1])))
        return nd.outputs[0]

    here = b.position((x + 1050, y - 300))
    place = mix("VECTOR", _at(b, points, "FLOAT_VECTOR", here, ia, (x + 1200, y - 200)), _at(b, target, "FLOAT_VECTOR", here, ib, (x + 1200, y - 400)), (x + 1650, y - 300))
    away = b.node("FunctionNodeRandomValue", (x + 1500, y - 700), data_type="FLOAT_VECTOR")
    _active_input(away, "Min").default_value, _active_input(away, "Max").default_value = (-1.0,) * 3, (1.0,) * 3
    away.inputs["Seed"].default_value = 72
    far = b.math("MULTIPLY", b.math("SINE", b.math("MULTIPLY", f, math.pi, (x + 1650, y - 1000)), loc=(x + 1800, y - 1000)), I("Morph Scatter"), (x + 1950, y - 900))
    place = b.vmath("ADD", place, b.vmath("SCALE", _active_output(away, "Value"), loc=(x + 2100, y - 700), scale=far), (x + 2250, y - 400))
    back = b.node("FunctionNodeRotationToEuler", (x + 1950, y - 500))
    b.feed(back.inputs[0], mix("ROTATION", turn(points, ia, (x + 1500, y - 450)), turn(target, ib, (x + 1500, y - 550)), (x + 1800, y - 500)))
    tiles = b.compare("INT", "EQUAL", I("Mode"), SPLIT, (x + 1350, y - 1500))
    born = b.switch("VECTOR", tiles, (1.0, 1.0, 1.0), _at(b, points, "FLOAT_VECTOR", b.read(ATTR_SCALE, "FLOAT_VECTOR", (x + 1200, y - 1650)), ia, (x + 1350, y - 1650)),
                    (x + 1500, y - 1500))
    size = mix("FLOAT", in_a, in_b, (x + 1650, y - 1300))

    set_ = b.node("GeometryNodeSetPosition", (x + 2400, y))
    b.feed(set_.inputs["Geometry"], pts.outputs["Points"])
    b.feed(set_.inputs["Position"], place)
    geo = b.store(set_.outputs["Geometry"], ATTR_ROT, "FLOAT_VECTOR", "POINT", back.outputs[0], (x + 2550, y))
    geo = b.store(geo, SIZE, "FLOAT", "POINT", size, (x + 2700, y))
    geo = b.store(geo, ATTR_SCALE, "FLOAT_VECTOR", "POINT",
                  b.vmath("SCALE", mix("VECTOR", born, (1.0, 1.0, 1.0), (x + 2550, y - 400)), loc=(x + 2700, y - 300), scale=size), (x + 2850, y))
    return b.switch("GEOMETRY", on, points, geo, (x + 3150, y)), on


def tidy(b, clones, on):
    """Clones without a size are taken out at the very end, so the numbers of the others never change."""
    x = 17000
    gone = b.node("GeometryNodeDeleteGeometry", (x, 600), domain="INSTANCE")
    b.feed(gone.inputs["Geometry"], clones)
    b.feed(gone.inputs["Selection"], b.compare("FLOAT", "LESS_THAN", b.read(SIZE, "FLOAT", (x - 300, 500)), 1e-3, (x - 150, 500)))
    return b.switch("GEOMETRY", on, clones, gone.outputs["Geometry"], (x + 200, 400))


def possible(cfg):
    return cfg.mode not in {"MIRROR", "STACK"}


def source_layout(cfg):
    return cfg.collection_layout if cfg.mode == "COLLECTION" else cfg.mode


class CLONER_OT_MorphKeys(Operator):
    bl_idname = "procedural_cloner.morph_keys"
    bl_label = "Animate the Morph"
    bl_description = "Morph in two seconds, starting at the current frame. Click again at another frame to move it there"
    bl_options = {"REGISTER", "UNDO"}

    back: bpy.props.BoolProperty(name="And Back", description="Return to the first layout after a second of rest", default=False)

    @classmethod
    def poll(cls, context):
        from . import _find_active_cloner, get_cloner_modifier
        return get_cloner_modifier(_find_active_cloner(context)) is not None

    def execute(self, context):
        from . import _find_active_cloner, get_cloner_modifier, input_path, set_input
        from .. import keys
        obj = _find_active_cloner(context)
        mod = get_cloner_modifier(obj)
        fps = context.scene.render.fps / context.scene.render.fps_base
        first = context.scene.frame_current
        frames = [(first, 0.0), (first + round(2 * fps), 1.0)]
        if self.back:
            frames += [(first + round(3 * fps), 1.0), (first + round(5 * fps), 0.0)]
        set_input(mod, "Morph Enable", True)
        keys.write(obj, input_path(mod, "Morph Amount"), 0, [(at, value, "LINEAR", "AUTO", 0.0) for at, value in frames])
        keys.refresh(obj)
        self.report({"INFO"}, f"The clones morph from frame {frames[0][0]} to {frames[-1][0]}")
        return {"FINISHED"}


def draw(layout, cfg, mod, draw_layout):
    from . import draw_input, get_input
    if not possible(cfg):
        layout.label(text="Not for this layout", icon="INFO")
        return
    draw_input(layout, mod, "Morph Enable", text="Morph to Another Layout")
    if not get_input(mod, "Morph Enable"):
        return
    layout.prop(cfg, "morph_to", text="To")
    if cfg.morph_to == source_layout(cfg):
        layout.label(text="Choose another layout", icon="ERROR")
        return
    draw_layout(layout.box(), cfg, mod, cfg.morph_to)
    col = layout.column(align=True)
    draw_input(col, mod, "Morph Amount", text="Morph", slider=True)
    draw_input(col, mod, "Morph Stagger", text="One After Another")
    draw_input(col, mod, "Morph Scatter", text="Scatter")
    draw_input(layout, mod, "Morph Random", text="Random Order")
    layout.operator("procedural_cloner.morph_keys", text="Animate from Here", icon="KEY_HLT")
