# SPDX-License-Identifier: GPL-2.0-or-later
"""Auto Motion effector: every clone moves by itself, without keyframes."""

import math

# Three waves make a Wiggle. After four beats they all start again, so it can loop.
WAVES = ((0.75, 1.0), (1.0, 0.7), (1.75, 0.5))
WIGGLE_BEATS = 4
KINDS = (
    ("WIGGLE", "Wiggle", "Small random moves, every clone in its own way", "RNDCURVE", 0),
    ("SWING", "Back and Forth", "To one side and to the other, like a wave through the clones", "FORCE_HARMONIC", 1),
    ("TURN", "Keep Turning", "Turn all the time", "FILE_REFRESH", 2),
)


def effector(b, I, clones, weight):
    from . import ATTR_INDEX, _active_input, _active_output, _mask, _transform
    x, y = 200, -2600
    gate = _mask(b, I, "Motion", weight, 0)
    beats = b.math("MULTIPLY", b.node("GeometryNodeInputSceneTime", (x, y)).outputs["Seconds"], I("Motion Speed"), (x + 150, y))

    def wiggle(salt, ly):
        out = None
        for k, (rate, size) in enumerate(WAVES):
            rnd = b.node("FunctionNodeRandomValue", (x + 150, ly - 150 * k), data_type="FLOAT_VECTOR")
            _active_input(rnd, "Min").default_value, _active_input(rnd, "Max").default_value = (0.0,) * 3, (math.tau,) * 3
            b.feed(rnd.inputs["Seed"], b.math("ADD", I("Motion Seed"), float(salt + k), (x, ly - 150 * k)))
            turn = b.math("MULTIPLY", beats, rate * math.tau, (x + 300, ly - 150 * k))
            wave = b.vmath("SINE", b.vmath("ADD", _active_output(rnd, "Value"), b.combine(turn, turn, turn, (x + 450, ly - 150 * k)), (x + 600, ly - 150 * k)),
                           loc=(x + 750, ly - 150 * k))
            wave = b.vmath("SCALE", wave, loc=(x + 900, ly - 150 * k), scale=size / 1.7)
            out = wave if out is None else b.vmath("ADD", out, wave, (x + 1050, ly - 150 * k))
        return out

    late = b.math("MULTIPLY", b.read(ATTR_INDEX, "FLOAT", (x, y - 1500)), I("Motion Offset"), (x + 150, y - 1500))
    swing = b.math("SINE", b.math("MULTIPLY", b.math("SUBTRACT", beats, late, (x + 300, y - 1500)), math.tau, (x + 450, y - 1500)), loc=(x + 600, y - 1500))
    both = b.combine(swing, swing, swing, (x + 750, y - 1500))
    kind = I("Motion Type")
    one = b.separate(wiggle(300, y - 1000), (x + 1200, y - 1000))["X"]
    parts = (("Motion Position", [wiggle(100, y), both, (0.0, 0.0, 0.0)]), ("Motion Rotation", [wiggle(200, y - 500), both, (0.0, 0.0, 0.0)]),
             ("Motion Scale", [b.combine(one, one, one, (x + 1350, y - 1000)), both, (0.0, 0.0, 0.0)]))
    out = []
    for n, (name, waves) in enumerate(parts):
        value = b.vmath("MULTIPLY", b.index_switch("VECTOR", kind, waves, (x + 1500, y - 300 * n)), I(name), (x + 1650, y - 300 * n))
        if name == "Motion Rotation":
            keep = b.vmath("SCALE", I("Motion Turn"), loc=(x + 1650, y - 1200), scale=beats)
            value = b.switch("VECTOR", b.compare("INT", "EQUAL", kind, 2, (x + 1650, y - 1350)), value, keep, (x + 1800, y - 300 * n))
        out.append(b.vmath("SCALE", value, loc=(x + 1950, y - 300 * n), scale=gate))
    moved = _transform(b, clones, *out, x)
    return b.switch("GEOMETRY", I("Motion Enable"), clones, moved, (x + 450, 500))


def draw(layout, cloner, mod):
    from . import draw_input
    cfg = cloner.procedural_cloner
    layout.prop(cfg, "motion_type", text="")
    draw_input(layout, mod, "Motion Speed", text="Speed")
    col = layout.column(align=True)
    if cfg.motion_type == "TURN":
        draw_input(col.row(), mod, "Motion Turn", text="Turn")
    else:
        draw_input(col.row(), mod, "Motion Position", text="Position")
        draw_input(col.row(), mod, "Motion Rotation", text="Rotation")
        draw_input(col.row(), mod, "Motion Scale", text="Scale")
        if cfg.motion_type == "SWING":
            draw_input(layout, mod, "Motion Offset", text="Offset")
        else:
            draw_input(layout, mod, "Motion Seed", text="Seed")
    draw_input(layout, mod, "Motion Use Falloff", text="Use Fields")
