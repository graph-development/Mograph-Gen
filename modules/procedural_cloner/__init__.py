# SPDX-License-Identifier: GPL-2.0-or-later
# Procedural Cloner & Effectors - Graph Dev
#
# Every animatable setting lives on the Geometry Nodes modifier itself, so
# keyframes, drivers and renders all work natively. The add-on's own
# PropertyGroup only keeps the dropdowns (mode, falloff shape...) and
# bookkeeping that Geometry Nodes cannot express.

import math
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from .. import hidden, keys, later
from . import appearance, distribution, fields, formula, morph, motion, packing, parts, stack


NODE_GROUP_NAME = "ProceduralCloner_GN"
MODIFIER_NAME = "Procedural Cloner"
TOOL = "procedural_cloner"

# Bump whenever the node tree changes. Older trees are upgraded in place
# (socket identifiers are kept, so users' values and keyframes survive).
TREE_VERSION = 12

ATTR_ROT = "cloner_rot"
ATTR_WEIGHT = "cloner_weight"
ATTR_INDEX = "cloner_index"
ATTR_HOME = "cloner_home"          # where the clone stands before any effector moves it (In/Out sorts by it)
ATTR_DELAY_W = "cloner_delay_w"
ATTR_DELAY_V = "cloner_delay_v"
ATTR_SCALE = "cloner_scale"
ATTR_LAG_P = "cloner_lag_p"
ATTR_LAG_V = "cloner_lag_v"


# ---------------------------------------------------------------------------
# Interface specification: (name, socket type, default, min, max, subtype)
# ---------------------------------------------------------------------------

_F = "NodeSocketFloat"
_I = "NodeSocketInt"
_B = "NodeSocketBool"
_V = "NodeSocketVector"
_O = "NodeSocketObject"
_IMG = "NodeSocketImage"
_S = "NodeSocketString"
_M = "NodeSocketMaterial"

FIELD_SPECS = (
    ("Falloff Shape", _I, 0, 0, 6, "NONE"),
    ("Effector Object", _O, None, None, None, "NONE"),
    ("Falloff Radius", _F, 3.0, 0.001, None, "DISTANCE"),
    ("Falloff Softness", _F, 0.75, 0.0, 1.0, "FACTOR"),
    ("Falloff Invert", _B, False, None, None, "NONE"),
    ("Noise Scale", _F, 0.5, 0.0, None, "NONE"),
    ("Noise Speed", _F, 0.5, None, None, "NONE"),
    ("Noise Contrast", _F, 2.0, 0.0, None, "NONE"),
    ("Noise Seed", _I, 0, None, None, "NONE"),
)
RING_SPEC = ("Ring Width", _F, 0.25, 0.001, 1.0, "FACTOR")

INPUT_SPECS = (
    # General
    ("Mode", _I, 0, 0, 11, "NONE"),
    ("Source Object", _O, None, None, None, "NONE"),
    # Off: clones sit on the cloner. On (every project from before 2.0): they keep the source's place
    ("Follow Source", _B, False, None, None, "NONE"),
    ("Realize Instances", _B, False, None, None, "NONE"),
    # Written by sync_material: the material in the cloner's own slot
    ("Use Clone Material", _B, False, None, None, "NONE"),
    ("Clone Material", _M, None, None, None, "NONE"),
    # Linear
    ("Linear Count", _I, 5, 1, 10000, "NONE"),
    ("Linear Offset", _V, (2.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Linear Step Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    # Grid
    ("Grid Count X", _I, 3, 1, 1000, "NONE"),
    ("Grid Count Y", _I, 3, 1, 1000, "NONE"),
    ("Grid Count Z", _I, 1, 1, 1000, "NONE"),
    ("Grid Spacing", _V, (2.0, 2.0, 2.0), None, None, "TRANSLATION"),
    ("Grid Center", _B, True, None, None, "NONE"),
    # Radial
    ("Radial Count", _I, 8, 3, 10000, "NONE"),
    ("Radial Radius", _F, 3.0, 0.0, None, "DISTANCE"),
    ("Radial Align", _B, True, None, None, "NONE"),
    # Spline
    ("Spline Object", _O, None, None, None, "NONE"),
    ("Spline Count Mode", _I, 0, 0, 1, "NONE"),
    ("Spline Count", _I, 10, 1, 10000, "NONE"),
    ("Spline Step", _F, 1.0, 0.01, None, "DISTANCE"),
    ("Spline Start", _F, 0.0, 0.0, 1.0, "FACTOR"),
    ("Spline End", _F, 1.0, 0.0, 1.0, "FACTOR"),
    ("Spline Offset", _F, 0.0, None, None, "NONE"),
    ("Spline Loop", _B, False, None, None, "NONE"),
    ("Spline Align", _B, True, None, None, "NONE"),
    ("Spline Bank", _F, 0.0, None, None, "ANGLE"),
    # Surface
    ("Surface Object", _O, None, None, None, "NONE"),
    ("Surface Mode", _I, 0, 0, 1, "NONE"),
    ("Surface Count", _I, 50, 1, 100000, "NONE"),
    ("Surface Seed", _I, 0, None, None, "NONE"),
    ("Surface Align", _B, True, None, None, "NONE"),
    # Honeycomb
    ("Honey Count X", _I, 5, 1, 1000, "NONE"),
    ("Honey Count Y", _I, 5, 1, 1000, "NONE"),
    ("Honey Spacing", _F, 2.0, 0.0, None, "DISTANCE"),
    ("Honey Center", _B, True, None, None, "NONE"),
    # Mirror
    ("Mirror X", _B, True, None, None, "NONE"),
    ("Mirror Y", _B, False, None, None, "NONE"),
    ("Mirror Z", _B, False, None, None, "NONE"),
    ("Mirror Offset", _V, (1.5, 0.0, 0.0), None, None, "TRANSLATION"),
    # Text (one clone per letter)
    ("Text String", _S, "MOTION", None, None, "NONE"),
    ("Text Size", _F, 1.0, 0.0, None, "DISTANCE"),
    ("Text Spacing", _F, 1.0, 0.0, None, "NONE"),
    ("Text Depth", _F, 0.1, 0.0, None, "DISTANCE"),
    ("Text Center", _B, True, None, None, "NONE"),
    # Falloff field
    *FIELD_SPECS,
    # Field layers on the falloff (see stack.py); Curve/Ramp are lookup tables
    ("Layer 1 Type", _I, 0, 0, 6, "NONE"),
    ("Layer 1 A", _F, 0.0, None, None, "NONE"),
    ("Layer 1 B", _F, 1.0, None, None, "NONE"),
    ("Layer 2 Type", _I, 0, 0, 6, "NONE"),
    ("Layer 2 A", _F, 0.0, None, None, "NONE"),
    ("Layer 2 B", _F, 1.0, None, None, "NONE"),
    ("Layer 3 Type", _I, 0, 0, 6, "NONE"),
    ("Layer 3 A", _F, 0.0, None, None, "NONE"),
    ("Layer 3 B", _F, 1.0, None, None, "NONE"),
    ("Layer 4 Type", _I, 0, 0, 6, "NONE"),
    ("Layer 4 A", _F, 0.0, None, None, "NONE"),
    ("Layer 4 B", _F, 1.0, None, None, "NONE"),
    ("Curve 00", _F, 0.0, None, None, "NONE"),
    ("Curve 01", _F, 0.0625, None, None, "NONE"),
    ("Curve 02", _F, 0.125, None, None, "NONE"),
    ("Curve 03", _F, 0.1875, None, None, "NONE"),
    ("Curve 04", _F, 0.25, None, None, "NONE"),
    ("Curve 05", _F, 0.3125, None, None, "NONE"),
    ("Curve 06", _F, 0.375, None, None, "NONE"),
    ("Curve 07", _F, 0.4375, None, None, "NONE"),
    ("Curve 08", _F, 0.5, None, None, "NONE"),
    ("Curve 09", _F, 0.5625, None, None, "NONE"),
    ("Curve 10", _F, 0.625, None, None, "NONE"),
    ("Curve 11", _F, 0.6875, None, None, "NONE"),
    ("Curve 12", _F, 0.75, None, None, "NONE"),
    ("Curve 13", _F, 0.8125, None, None, "NONE"),
    ("Curve 14", _F, 0.875, None, None, "NONE"),
    ("Curve 15", _F, 0.9375, None, None, "NONE"),
    ("Curve 16", _F, 1.0, None, None, "NONE"),
    ("Ramp 00", _F, 0.0, None, None, "NONE"),
    ("Ramp 01", _F, 0.0625, None, None, "NONE"),
    ("Ramp 02", _F, 0.125, None, None, "NONE"),
    ("Ramp 03", _F, 0.1875, None, None, "NONE"),
    ("Ramp 04", _F, 0.25, None, None, "NONE"),
    ("Ramp 05", _F, 0.3125, None, None, "NONE"),
    ("Ramp 06", _F, 0.375, None, None, "NONE"),
    ("Ramp 07", _F, 0.4375, None, None, "NONE"),
    ("Ramp 08", _F, 0.5, None, None, "NONE"),
    ("Ramp 09", _F, 0.5625, None, None, "NONE"),
    ("Ramp 10", _F, 0.625, None, None, "NONE"),
    ("Ramp 11", _F, 0.6875, None, None, "NONE"),
    ("Ramp 12", _F, 0.75, None, None, "NONE"),
    ("Ramp 13", _F, 0.8125, None, None, "NONE"),
    ("Ramp 14", _F, 0.875, None, None, "NONE"),
    ("Ramp 15", _F, 0.9375, None, None, "NONE"),
    ("Ramp 16", _F, 1.0, None, None, "NONE"),
    # Delay
    ("Delay Enable", _B, False, None, None, "NONE"),
    ("Delay Strength", _F, 0.8, 0.0, 0.99, "FACTOR"),
    ("Delay Spring", _F, 0.0, 0.0, 0.95, "FACTOR"),
    # Falloff (plain) effector
    ("Effector Enable", _B, True, None, None, "NONE"),
    ("Effector Strength", _F, 1.0, -10.0, 10.0, "NONE"),
    ("Effector Position", _V, (0.0, 0.0, 1.5), None, None, "TRANSLATION"),
    ("Effector Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Effector Scale", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    # Step effector
    ("Step Enable", _B, False, None, None, "NONE"),
    ("Step Use Falloff", _B, False, None, None, "NONE"),
    ("Step Position", _V, (0.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Step Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Step Scale", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    # Random effector
    ("Random Enable", _B, False, None, None, "NONE"),
    ("Random Use Falloff", _B, False, None, None, "NONE"),
    ("Random Seed", _I, 0, None, None, "NONE"),
    ("Random Position", _V, (0.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Random Rotation", _V, (0.0, 0.0, math.radians(45.0)), None, None, "EULER"),
    ("Random Scale", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    # Shader effector: a pattern or image drives the clones
    ("Shader Enable", _B, False, None, None, "NONE"),
    ("Shader Use Falloff", _B, False, None, None, "NONE"),
    ("Shader Pattern", _I, 0, 0, 3, "NONE"),
    ("Shader Image", _IMG, None, None, None, "NONE"),
    ("Shader Scale", _F, 0.5, 0.0, None, "NONE"),
    ("Shader Offset", _V, (0.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Shader Contrast", _F, 1.0, 0.0, None, "NONE"),
    ("Shader Position", _V, (0.0, 0.0, 1.0), None, None, "TRANSLATION"),
    ("Shader Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Shader Scale Amount", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    # Sound effector: a baked, keyframed level (see Bake Sound)
    ("Sound Enable", _B, False, None, None, "NONE"),
    ("Sound Use Falloff", _B, False, None, None, "NONE"),
    ("Sound Level", _F, 0.0, 0.0, None, "FACTOR"),
    ("Sound Mode", _I, 0, 0, 1, "NONE"),
    ("Sound Gain", _F, 1.0, 0.0, None, "NONE"),
    ("Sound Position", _V, (0.0, 0.0, 1.0), None, None, "TRANSLATION"),
    ("Sound Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Sound Scale", _V, (0.5, 0.5, 0.5), None, None, "NONE"),
    # Time effector: offsets that grow with scene time
    ("Time Enable", _B, False, None, None, "NONE"),
    ("Time Use Falloff", _B, False, None, None, "NONE"),
    ("Time Speed", _F, 1.0, None, None, "NONE"),
    ("Time Position", _V, (0.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Time Rotation", _V, (0.0, 0.0, math.radians(90.0)), None, None, "EULER"),
    ("Time Scale", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    # Target effector: clones turn one axis toward an object
    ("Target Enable", _B, False, None, None, "NONE"),
    ("Target Use Falloff", _B, False, None, None, "NONE"),
    ("Target Object", _O, None, None, None, "NONE"),
    ("Target Axis", _I, 0, 0, 2, "NONE"),
    ("Target Strength", _F, 1.0, 0.0, 1.0, "FACTOR"),
    # Push Apart effector: clones move apart until they stop overlapping
    ("Push Enable", _B, False, None, None, "NONE"),
    ("Push Use Falloff", _B, False, None, None, "NONE"),
    ("Push Radius", _F, 1.0, 0.0, None, "DISTANCE"),
    ("Push Iterations", _I, 6, 1, 100, "NONE"),
    ("Push Strength", _F, 1.0, 0.0, 1.0, "FACTOR"),
    # Volume effector: acts only inside (or outside) a closed mesh
    ("Volume Enable", _B, False, None, None, "NONE"),
    ("Volume Object", _O, None, None, None, "NONE"),
    ("Volume Invert", _B, False, None, None, "NONE"),
    ("Volume Delete", _B, False, None, None, "NONE"),
    ("Volume Position", _V, (0.0, 0.0, 0.0), None, None, "TRANSLATION"),
    ("Volume Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Volume Scale", _V, (0.5, 0.5, 0.5), None, None, "NONE"),
    # Spline effector: pulls clones onto a curve
    ("Path Enable", _B, False, None, None, "NONE"),
    ("Path Use Falloff", _B, False, None, None, "NONE"),
    ("Path Object", _O, None, None, None, "NONE"),
    ("Path Strength", _F, 1.0, 0.0, 1.0, "FACTOR"),
    ("Path Offset", _F, 0.0, None, None, "NONE"),
    ("Path Align", _B, True, None, None, "NONE"),
    # Delay effector: clones lag behind their target position
    ("Lag Enable", _B, False, None, None, "NONE"),
    ("Lag Use Falloff", _B, False, None, None, "NONE"),
    ("Lag Strength", _F, 0.8, 0.0, 0.99, "FACTOR"),
    ("Lag Spring", _F, 0.3, 0.0, 0.95, "FACTOR"),
    # New sockets follow all version 6 inputs.
    RING_SPEC,
    # Distribution inputs are separate from the existing Volume effector.
    ("Fill Object", _O, None, None, None, "NONE"),
    ("Fill Count", _I, 100, 1, 100000, "NONE"),
    ("Fill Seed", _I, 0, None, None, "NONE"),
    ("Fill Attempts", _I, 8, 1, 32, "NONE"),
    ("Source Collection", "NodeSocketCollection", None, None, None, "NONE"),
    ("Collection Seed", _I, 0, None, None, "NONE"),
    ("Collection Layout", _I, 0, 0, 6, "NONE"),
    ("Color Enable", _B, False, None, None, "NONE"),
    ("Color Driver", _I, 0, 0, 2, "NONE"),
    ("Color A", "NodeSocketColor", (0.025, 0.12, 0.85, 1.0), None, None, "NONE"),
    ("Color B", "NodeSocketColor", (1.0, 0.28, 0.04, 1.0), None, None, "NONE"),
    ("Color Strength", _F, 1.0, 0.0, 1.0, "FACTOR"),
    ("Color Seed", _I, 0, None, None, "NONE"),
    ("Color Material", _B, True, None, None, "NONE"),
    ("Visibility Enable", _B, False, None, None, "NONE"),
    ("Visibility Driver", _I, 0, 0, 2, "NONE"),
    ("Visibility Threshold", _F, 0.5, 0.0, 1.0, "FACTOR"),
    ("Visibility Invert", _B, False, None, None, "NONE"),
    ("Visibility Seed", _I, 0, None, None, "NONE"),
    ("Field 2 Enable", _B, False, None, None, "NONE"),
    ("Field Blend", _I, 0, 0, 4, "NONE"),
    *(("Field 2 " + name, *spec) for name, *spec in (*FIELD_SPECS, RING_SPEC)),
    ("Field 1 Enable", _B, True, None, None, "NONE"),
    *(entry for n in ("Field 3 ", "Field 4 ") for entry in (
        (n + "Enable", _B, False, None, None, "NONE"), (n + "Blend", _I, 0, 0, 4, "NONE"),
        *((n + name, *spec) for name, *spec in (*FIELD_SPECS, RING_SPEC)))),
    # Collection, Stack and Split Grid: which object comes next
    ("Collection Order", _I, 0, 0, 1, "NONE"),
    # Stack
    ("Stack Count", _I, 8, 1, 10000, "NONE"),
    ("Stack Axis", _I, 0, 0, 2, "NONE"),
    ("Stack Gap", _F, 0.1, None, None, "DISTANCE"),
    ("Stack Random", _F, 0.5, 0.0, 0.95, "FACTOR"),
    ("Stack Seed", _I, 0, None, None, "NONE"),
    ("Stack Center", _B, True, None, None, "NONE"),
    ("Stack Floor", _B, True, None, None, "NONE"),
    # Split Grid
    ("Split Count", _I, 20, 1, 2000, "NONE"),
    ("Split Width", _F, 6.0, 0.01, None, "DISTANCE"),
    ("Split Height", _F, 4.0, 0.01, None, "DISTANCE"),
    ("Split Gap", _F, 0.05, 0.0, None, "DISTANCE"),
    ("Split Variety", _F, 0.6, 0.0, 1.0, "FACTOR"),
    ("Split Seed", _I, 0, None, None, "NONE"),
    ("Split Motion", _F, 0.0, 0.0, 1.0, "FACTOR"),
    ("Split Speed", _F, 0.2, None, None, "NONE"),
    # Morph to a second layout
    ("Morph Enable", _B, False, None, None, "NONE"),
    ("Morph Layout", _I, 2, 0, 6, "NONE"),
    ("Morph Amount", _F, 0.0, 0.0, 1.0, "FACTOR"),
    ("Morph Stagger", _F, 0.5, 0.0, 5.0, "NONE"),
    ("Morph Scatter", _F, 0.0, 0.0, None, "DISTANCE"),
    ("Morph Random", _B, False, None, None, "NONE"),
    # Auto Motion effector
    ("Motion Enable", _B, False, None, None, "NONE"),
    ("Motion Use Falloff", _B, False, None, None, "NONE"),
    ("Motion Type", _I, 0, 0, 2, "NONE"),
    ("Motion Speed", _F, 0.5, None, None, "NONE"),
    ("Motion Offset", _F, 1.0, None, None, "NONE"),
    ("Motion Seed", _I, 0, None, None, "NONE"),
    ("Motion Position", _V, (0.0, 0.0, 0.3), None, None, "TRANSLATION"),
    ("Motion Rotation", _V, (0.0, 0.0, 0.0), None, None, "EULER"),
    ("Motion Scale", _V, (0.0, 0.0, 0.0), None, None, "NONE"),
    ("Motion Turn", _V, (0.0, 0.0, 2 * math.pi), None, None, "EULER"),
)


# ---------------------------------------------------------------------------
# Socket helpers
# ---------------------------------------------------------------------------

def _active_input(node, *names):
    for name in names:
        for sock in node.inputs:
            if sock.name == name and sock.enabled:
                return sock
    return node.inputs[names[0]]


def _active_output(node, *names):
    for name in names:
        for sock in node.outputs:
            if sock.name == name and sock.enabled:
                return sock
    for name in names:
        if name in node.outputs:
            return node.outputs[name]
    return node.outputs[names[0]]


_INPUT_TIPS = {
    "Ring Width": "Thickness of the tube as a fraction of the ring radius",
    "Fill Object": "Choose a closed mesh with outward-facing normals",
    "Fill Count": "Maximum number of clones to place inside the mesh",
    "Fill Seed": "Change the sample positions without changing the target mesh",
    "Fill Attempts": "Test more positions to fill thin shapes, at the cost of more work",
    "Source Collection": "Pick one child per clone. Keep the cloner outside this collection",
    "Collection Seed": "Change the choice of objects without moving the points",
    "Field 1 Enable": "Switch this field on or off",
    "Field 2 Enable": "Switch this field on or off",
    "Field 3 Enable": "Switch this field on or off",
    "Field 4 Enable": "Switch this field on or off",
    "Color Enable": "Give each clone a color between A and B",
    "Color A": "Color at zero weight",
    "Color B": "Color at full weight",
    "Color Seed": "Change the random colors",
    "Color Strength": "Scale the blend from A towards B",
    "Color Material": "Use the built-in shader. Turn off to read cloner_color in your own material",
    "Visibility Enable": "Hide whole clones in the viewport and render",
    "Visibility Threshold": "Hide clones with a value below this cutoff",
    "Visibility Invert": "Swap which clones are visible",
    "Visibility Seed": "Change the random visibility pattern",
    "Stack Gap": "Space between two clones. A negative value lets them overlap",
    "Stack Random": "How much smaller some of the clones are",
    "Stack Floor": "All clones stand on the same height. Off: their middles line up",
    "Split Count": "Number of tiles",
    "Split Variety": "0 cuts every tile in the middle. 1 mixes big and small tiles",
    "Split Motion": "The cuts between the tiles move by themselves",
    "Split Speed": "Moves per second",
    "Morph Amount": "0 is the first layout, 1 is the second one",
    "Morph Stagger": "0 moves all clones together. More lets them leave one after another",
    "Morph Scatter": "How far the clones fly apart on their way",
    "Morph Random": "The clones leave in a random order",
    "Motion Speed": "Moves or turns per second",
    "Motion Offset": "How far the wave has moved on at the last clone. 0 moves all clones together",
    "Motion Seed": "Change the random moves",
    "Motion Turn": "The angle of one turn, for each axis",
}


def _sync_interface(nt):
    """Make the tree's interface match INPUT_SPECS without recreating sockets
    that already exist, so modifier values and keyframes keep working.
    Returns the inputs that are new, with their defaults."""
    added = {}
    iface = nt.interface
    sockets = [it for it in iface.items_tree if it.item_type == "SOCKET"]

    if not any(s.in_out == "OUTPUT" and s.socket_type == "NodeSocketGeometry" for s in sockets):
        iface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    existing = {s.name: s for s in sockets if s.in_out == "INPUT"}
    wanted = {spec[0] for spec in INPUT_SPECS}

    for name, sock in list(existing.items()):
        if name not in wanted:
            iface.remove(sock)
            del existing[name]

    for name, stype, default, min_v, max_v, subtype in INPUT_SPECS:
        sock = existing.get(name)
        if sock is not None and sock.socket_type != stype:
            iface.remove(sock)
            sock = None
        if sock is None:
            sock = iface.new_socket(name=name, in_out="INPUT", socket_type=stype)
            tip = _INPUT_TIPS.get(name) or _INPUT_TIPS.get(name[8:] if name.startswith("Field ") else "")
            if tip and hasattr(sock, "description"):
                sock.description = tip
            if default is not None and hasattr(sock, "default_value"):
                sock.default_value = default
                added[name] = default
        if subtype != "NONE" and hasattr(sock, "subtype"):
            try:
                sock.subtype = subtype
            except (AttributeError, TypeError):
                pass
        if min_v is not None and hasattr(sock, "min_value"):
            sock.min_value = min_v
        if max_v is not None and hasattr(sock, "max_value"):
            sock.max_value = max_v
    return added


class _Builder:
    """Tiny helper to keep the node-building code readable."""

    def __init__(self, nt):
        self.nt = nt
        self.nodes = nt.nodes
        self.links = nt.links

    def node(self, idname, loc, **props):
        nd = self.nodes.new(idname)
        nd.location = loc
        for key, val in props.items():
            setattr(nd, key, val)
        return nd

    def feed(self, sock, val):
        if isinstance(val, bpy.types.NodeSocket):
            self.links.new(val, sock)
        elif val is not None:
            sock.default_value = val

    def math(self, op, a, b=None, loc=(0, 0), clamp=False):
        nd = self.node("ShaderNodeMath", loc, operation=op, use_clamp=clamp)
        self.feed(nd.inputs[0], a)
        if b is not None:
            self.feed(nd.inputs[1], b)
        return nd.outputs[0]

    def vmath(self, op, a, b=None, loc=(0, 0), scale=None):
        nd = self.node("ShaderNodeVectorMath", loc, operation=op)
        self.feed(nd.inputs[0], a)
        if b is not None:
            self.feed(nd.inputs[1], b)
        if scale is not None:
            self.feed(nd.inputs["Scale"], scale)
        if op in {"DOT_PRODUCT", "DISTANCE", "LENGTH"}:
            return nd.outputs["Value"]
        return nd.outputs["Vector"]

    def combine(self, x=None, y=None, z=None, loc=(0, 0)):
        nd = self.node("ShaderNodeCombineXYZ", loc)
        self.feed(nd.inputs["X"], x)
        self.feed(nd.inputs["Y"], y)
        self.feed(nd.inputs["Z"], z)
        return nd.outputs["Vector"]

    def separate(self, vec, loc=(0, 0)):
        nd = self.node("ShaderNodeSeparateXYZ", loc)
        self.feed(nd.inputs["Vector"], vec)
        return nd.outputs

    def switch(self, input_type, cond, false, true, loc=(0, 0)):
        nd = self.node("GeometryNodeSwitch", loc, input_type=input_type)
        self.feed(nd.inputs["Switch"], cond)
        self.feed(_active_input(nd, "False"), false)
        self.feed(_active_input(nd, "True"), true)
        return _active_output(nd, "Output")

    def index_switch(self, data_type, index, values, loc=(0, 0)):
        nd = self.node("GeometryNodeIndexSwitch", loc, data_type=data_type)
        while len(nd.index_switch_items) < len(values):
            nd.index_switch_items.new()
        self.feed(nd.inputs["Index"], index)
        for i, val in enumerate(values):
            self.feed(nd.inputs[i + 1], val)
        return nd.outputs[0]

    def compare(self, data_type, op, a, b, loc=(0, 0)):
        nd = self.node("FunctionNodeCompare", loc, data_type=data_type, operation=op)
        self.feed(_active_input(nd, "A"), a)
        self.feed(_active_input(nd, "B"), b)
        return nd.outputs["Result"]

    def boolean(self, op, a, b=None, loc=(0, 0)):
        nd = self.node("FunctionNodeBooleanMath", loc, operation=op)
        self.feed(nd.inputs[0], a)
        if b is not None:
            self.feed(nd.inputs[1], b)
        return nd.outputs[0]

    def map_range(self, value, f_min, f_max, t_min, t_max, loc=(0, 0)):
        nd = self.node("ShaderNodeMapRange", loc, data_type="FLOAT",
                       interpolation_type="SMOOTHSTEP", clamp=True)
        self.feed(_active_input(nd, "Value"), value)
        self.feed(_active_input(nd, "From Min"), f_min)
        self.feed(_active_input(nd, "From Max"), f_max)
        self.feed(_active_input(nd, "To Min"), t_min)
        self.feed(_active_input(nd, "To Max"), t_max)
        return _active_output(nd, "Result")

    def store(self, geo, name, data_type, domain, value, loc=(0, 0)):
        nd = self.node("GeometryNodeStoreNamedAttribute", loc, data_type=data_type, domain=domain)
        nd.inputs["Name"].default_value = name
        self.feed(nd.inputs["Geometry"], geo)
        self.feed(_active_input(nd, "Value"), value)
        return nd.outputs["Geometry"]

    def read(self, name, data_type, loc=(0, 0)):
        nd = self.node("GeometryNodeInputNamedAttribute", loc, data_type=data_type)
        nd.inputs["Name"].default_value = name
        return _active_output(nd, "Attribute")

    def object_info(self, obj_sock, loc=(0, 0)):
        nd = self.node("GeometryNodeObjectInfo", loc, transform_space="RELATIVE")
        self.feed(nd.inputs["Object"], obj_sock)
        return nd

    def align(self, rotation, axis, pivot, vector, loc=(0, 0)):
        nd = None
        # "Align Rotation to Vector" (4.2+); older builds name it Align Euler.
        for idname in ("FunctionNodeAlignRotationToVector", "FunctionNodeAlignEulerToVector"):
            try:
                nd = self.node(idname, loc)
                break
            except RuntimeError:
                continue
        nd.axis = axis
        nd.pivot_axis = pivot
        if rotation is not None:
            self.feed(nd.inputs["Rotation"], rotation)
        self.feed(nd.inputs["Vector"], vector)
        return nd.outputs["Rotation"]

    def index(self, loc=(0, 0)):
        return self.node("GeometryNodeInputIndex", loc).outputs["Index"]

    def position(self, loc=(0, 0)):
        return self.node("GeometryNodeInputPosition", loc).outputs["Position"]


# ---------------------------------------------------------------------------
# Geometry Nodes tree
# ---------------------------------------------------------------------------

def _linear(b, I):
    y = 1600
    line = b.node("GeometryNodeMeshLine", (-2200, y), mode="OFFSET")
    b.feed(line.inputs["Count"], I("Linear Count"))
    b.feed(line.inputs["Offset"], I("Linear Offset"))
    lin_pts = b.node("GeometryNodeMeshToPoints", (-2000, y), mode="VERTICES")
    b.feed(lin_pts.inputs["Mesh"], line.outputs["Mesh"])
    lin_rot = b.vmath("SCALE", I("Linear Step Rotation"), loc=(-2000, y - 200), scale=b.index((-2200, y - 200)))
    lin_geo = b.store(lin_pts.outputs["Points"], ATTR_ROT, "FLOAT_VECTOR", "POINT", lin_rot, (-1800, y))
    return lin_geo


def _grid(b, I):
    """Three lines, one on top of the other."""
    y = 1100
    spc = b.separate(I("Grid Spacing"), (-2400, y - 200))

    def axis_line(count_name, offset_vec, ly):
        nd = b.node("GeometryNodeMeshLine", (-2000, ly), mode="OFFSET")
        b.feed(nd.inputs["Count"], I(count_name))
        b.feed(nd.inputs["Offset"], offset_vec)
        return nd.outputs["Mesh"]

    line_x = axis_line("Grid Count X", b.combine(x=spc["X"], loc=(-2200, y)), y)
    line_y = axis_line("Grid Count Y", b.combine(y=spc["Y"], loc=(-2200, y - 150)), y - 150)
    line_z = axis_line("Grid Count Z", b.combine(z=spc["Z"], loc=(-2200, y - 300)), y - 300)

    inst_xy = b.node("GeometryNodeInstanceOnPoints", (-1800, y))
    b.feed(inst_xy.inputs["Points"], line_y)
    b.feed(inst_xy.inputs["Instance"], line_x)
    real_xy = b.node("GeometryNodeRealizeInstances", (-1650, y))
    b.feed(real_xy.inputs["Geometry"], inst_xy.outputs["Instances"])

    inst_xyz = b.node("GeometryNodeInstanceOnPoints", (-1500, y))
    b.feed(inst_xyz.inputs["Points"], line_z)
    b.feed(inst_xyz.inputs["Instance"], real_xy.outputs["Geometry"])
    real_xyz = b.node("GeometryNodeRealizeInstances", (-1350, y))
    b.feed(real_xyz.inputs["Geometry"], inst_xyz.outputs["Instances"])

    grid_pts = b.node("GeometryNodeMeshToPoints", (-1200, y), mode="VERTICES")
    b.feed(grid_pts.inputs["Mesh"], real_xyz.outputs["Geometry"])

    # Centering offset: -0.5 * (Count - 1) * Spacing
    counts = b.combine(I("Grid Count X"), I("Grid Count Y"), I("Grid Count Z"), (-1800, y - 450))
    span = b.vmath("MULTIPLY", b.vmath("SUBTRACT", counts, (1.0, 1.0, 1.0), (-1650, y - 450)),
                   I("Grid Spacing"), (-1500, y - 450))
    half = b.vmath("SCALE", span, loc=(-1350, y - 450), scale=-0.5)
    center = b.switch("VECTOR", I("Grid Center"), (0.0, 0.0, 0.0), half, (-1200, y - 450))
    grid_set = b.node("GeometryNodeSetPosition", (-1000, y))
    b.feed(grid_set.inputs["Geometry"], grid_pts.outputs["Points"])
    b.feed(grid_set.inputs["Offset"], center)
    grid_geo = grid_set.outputs["Geometry"]
    return grid_geo


def _radial(b, I):
    """Upright, +X looks outward."""
    y = 400
    circle = b.node("GeometryNodeCurvePrimitiveCircle", (-2200, y), mode="RADIUS")
    b.feed(circle.inputs["Resolution"], I("Radial Count"))
    b.feed(circle.inputs["Radius"], I("Radial Radius"))
    rad_pts = b.node("GeometryNodeCurveToPoints", (-2000, y), mode="EVALUATED")
    b.feed(rad_pts.inputs["Curve"], circle.outputs["Curve"])
    rp = b.separate(b.position((-2200, y - 200)), (-2000, y - 200))
    angle = b.math("ARCTAN2", rp["Y"], rp["X"], (-1850, y - 200))
    rad_rot = b.switch("VECTOR", I("Radial Align"), (0.0, 0.0, 0.0),
                       b.combine(z=angle, loc=(-1700, y - 200)), (-1550, y - 200))
    rad_geo = b.store(rad_pts.outputs["Points"], ATTR_ROT, "FLOAT_VECTOR", "POINT", rad_rot, (-1400, y))
    return rad_geo


def _spline(b, I):
    """Along any curve, by factor. Start, End and Offset can be animated."""
    y = -300
    spl = b.object_info(I("Spline Object"), (-2400, y))
    curve_geo = spl.outputs["Geometry"]
    curve_len = b.node("GeometryNodeCurveLength", (-2200, y - 200))
    b.feed(curve_len.inputs["Curve"], curve_geo)

    spl_span = b.math("SUBTRACT", I("Spline End"), I("Spline Start"), (-2200, y - 350))
    by_step = b.math("ADD", b.math("FLOOR", b.math("DIVIDE", b.math("ABSOLUTE", b.math(
        "MULTIPLY", curve_len.outputs["Length"], spl_span, (-2050, y - 200)), loc=(-1900, y - 200)),
        I("Spline Step"), (-1750, y - 200)), loc=(-1600, y - 200)), 1.0, (-1450, y - 200))
    spl_count = b.math("MINIMUM", b.index_switch("FLOAT", I("Spline Count Mode"),
                                                 [I("Spline Count"), by_step], (-1300, y - 150)),
                       100000.0, (-1150, y - 150))

    spl_pts = b.node("GeometryNodePoints", (-1000, y))
    b.feed(spl_pts.inputs["Count"], spl_count)

    spl_idx = b.index((-1300, y - 450))
    denom = b.switch("FLOAT", I("Spline Loop"),
                     b.math("MAXIMUM", b.math("SUBTRACT", spl_count, 1.0, (-1150, y - 550)), 1.0, (-1000, y - 550)),
                     spl_count, (-850, y - 500))
    t = b.math("DIVIDE", spl_idx, denom, (-700, y - 450))
    f_raw = b.math("ADD", b.math("ADD", I("Spline Start"), b.math("MULTIPLY", spl_span, t, (-550, y - 450)),
                                 (-400, y - 450)), I("Spline Offset"), (-250, y - 450))
    f_wrap = b.node("ShaderNodeMath", (-100, y - 550), operation="WRAP")
    b.feed(f_wrap.inputs[0], f_raw)
    f_wrap.inputs[1].default_value = 1.0
    f_wrap.inputs[2].default_value = 0.0
    factor = b.switch("FLOAT", I("Spline Loop"), f_raw, f_wrap.outputs[0], (50, y - 450))

    sample = b.node("GeometryNodeSampleCurve", (200, y - 300), mode="FACTOR", use_all_curves=True)
    b.feed(_active_input(sample, "Curves", "Curve"), curve_geo)
    b.feed(_active_input(sample, "Factor"), factor)

    spl_set = b.node("GeometryNodeSetPosition", (400, y))
    b.feed(spl_set.inputs["Geometry"], spl_pts.outputs["Points"])
    b.feed(spl_set.inputs["Position"], sample.outputs["Position"])

    # Curve normals of a flat curve lie in its plane, so "up" is
    # normal x tangent (world Z for a curve drawn on the ground).
    up = b.vmath("CROSS_PRODUCT", sample.outputs["Normal"], sample.outputs["Tangent"], (400, y - 650))
    banked_up = b.node("ShaderNodeVectorRotate", (400, y - 500), rotation_type="AXIS_ANGLE")
    b.feed(banked_up.inputs["Vector"], up)
    b.feed(_active_input(banked_up, "Axis"), sample.outputs["Tangent"])
    b.feed(_active_input(banked_up, "Angle"), I("Spline Bank"))
    # +X follows the path, +Z points up (rolled by Banking around the path).
    rot_t = b.align(None, "X", "AUTO", sample.outputs["Tangent"], (600, y - 350))
    rot_n = b.align(rot_t, "Z", "X", banked_up.outputs["Vector"], (800, y - 350))
    spl_rot = b.switch("VECTOR", I("Spline Align"), (0.0, 0.0, 0.0), rot_n, (1000, y - 350))
    spl_stored = b.store(spl_set.outputs["Geometry"], ATTR_ROT, "FLOAT_VECTOR", "POINT", spl_rot, (1000, y))

    # Without Loop, clones pushed past either end by Offset disappear.
    outside = b.boolean("OR", b.compare("FLOAT", "LESS_THAN", f_raw, -1e-4, (1000, y - 650)),
                        b.compare("FLOAT", "GREATER_THAN", f_raw, 1.0 + 1e-4, (1000, y - 800)), (1150, y - 700))
    cull = b.boolean("AND", b.boolean("NOT", I("Spline Loop"), loc=(1150, y - 550)), outside, (1300, y - 600))
    spl_del = b.node("GeometryNodeDeleteGeometry", (1300, y), domain="POINT")
    b.feed(spl_del.inputs["Geometry"], spl_stored)
    b.feed(spl_del.inputs["Selection"], cull)
    spl_geo = spl_del.outputs["Geometry"]
    return spl_geo


def _surface(b, I):
    """Scattered on the faces, or one per vertex, turned along the normals."""
    y = -1300
    srf = b.object_info(I("Surface Object"), (-2400, y))
    srf_real = b.node("GeometryNodeRealizeInstances", (-2200, y))
    b.feed(srf_real.inputs["Geometry"], srf.outputs["Geometry"])
    srf_mesh = srf_real.outputs["Geometry"]

    area = b.node("GeometryNodeAttributeStatistic", (-2000, y - 200), data_type="FLOAT", domain="FACE")
    b.feed(area.inputs["Geometry"], srf_mesh)
    b.feed(_active_input(area, "Attribute"), b.node("GeometryNodeInputMeshFaceArea", (-2200, y - 300)).outputs["Area"])
    density = b.math("DIVIDE", I("Surface Count"),
                     b.math("MAXIMUM", _active_output(area, "Sum"), 1e-6, (-1850, y - 200)), (-1700, y - 200))
    dist = b.node("GeometryNodeDistributePointsOnFaces", (-1500, y), distribute_method="RANDOM")
    b.feed(dist.inputs["Mesh"], srf_mesh)
    b.feed(_active_input(dist, "Density"), density)
    b.feed(dist.inputs["Seed"], I("Surface Seed"))
    face_rot = b.switch("VECTOR", I("Surface Align"), (0.0, 0.0, 0.0), dist.outputs["Rotation"], (-1300, y - 200))
    face_geo = b.store(dist.outputs["Points"], ATTR_ROT, "FLOAT_VECTOR", "POINT", face_rot, (-1100, y))

    normal = b.node("GeometryNodeInputNormal", (-2000, y - 600)).outputs["Normal"]
    vert_rot = b.switch("VECTOR", I("Surface Align"), (0.0, 0.0, 0.0),
                        b.align(None, "Z", "AUTO", normal, (-1800, y - 600)), (-1600, y - 600))
    vert_mesh = b.store(srf_mesh, ATTR_ROT, "FLOAT_VECTOR", "POINT", vert_rot, (-1400, y - 500))
    vert_pts = b.node("GeometryNodeMeshToPoints", (-1200, y - 500), mode="VERTICES")
    b.feed(vert_pts.inputs["Mesh"], vert_mesh)

    srf_geo = b.index_switch("GEOMETRY", I("Surface Mode"), [face_geo, vert_pts.outputs["Points"]], (-900, y))
    return srf_geo


def _honeycomb(b, I):
    """Rows of points, every other row shifted by half a step."""
    y, x = -2900, -2400
    cx, cy, sp = I("Honey Count X"), I("Honey Count Y"), I("Honey Spacing")
    hc = b.node("GeometryNodePoints", (x + 1400, y))
    b.feed(hc.inputs["Count"], b.math("MULTIPLY", cx, cy, (x, y)))
    idx = b.index((x, y - 150))
    col = b.math("FLOORED_MODULO", idx, cx, (x + 150, y - 150))
    row = b.math("FLOOR", b.math("DIVIDE", idx, cx, (x + 150, y - 300)), loc=(x + 300, y - 300))
    shift = b.math("MULTIPLY", b.math("FLOORED_MODULO", row, 2.0, (x + 450, y - 300)), 0.5, (x + 600, y - 300))
    row_h = b.math("MULTIPLY", sp, 0.8660254, (x + 300, y - 450))
    px = b.math("MULTIPLY", b.math("ADD", col, shift, (x + 750, y - 150)), sp, (x + 900, y - 150))
    py = b.math("MULTIPLY", row, row_h, (x + 750, y - 300))
    many_rows = b.compare("INT", "GREATER_THAN", cy, 1, (x + 450, y - 600))
    half_w = b.math("MULTIPLY", b.math("ADD", b.math("SUBTRACT", cx, 1.0, (x + 600, y - 600)),
                                       b.math("MULTIPLY", many_rows, 0.5, (x + 600, y - 750)), (x + 750, y - 600)),
                    b.math("MULTIPLY", sp, 0.5, (x + 750, y - 750)), (x + 900, y - 600))
    half_h = b.math("MULTIPLY", b.math("SUBTRACT", cy, 1.0, (x + 600, y - 900)),
                    b.math("MULTIPLY", row_h, 0.5, (x + 750, y - 900)), (x + 900, y - 900))
    centre = b.switch("VECTOR", I("Honey Center"), (0.0, 0.0, 0.0),
                      b.combine(b.math("MULTIPLY", half_w, -1.0, (x + 1050, y - 600)),
                                b.math("MULTIPLY", half_h, -1.0, (x + 1050, y - 900)), loc=(x + 1200, y - 700)),
                      (x + 1300, y - 600))
    b.feed(hc.inputs["Position"], b.vmath("ADD", b.combine(px, py, loc=(x + 1050, y - 200)), centre,
                                          (x + 1250, y - 250)))
    hc_geo = hc.outputs["Points"]
    return hc_geo


def _mirror(b, I):
    """Up to 8 copies, flipped across the cloner's X/Y/Z planes."""
    y, x = -4100, -2400
    mp = b.node("GeometryNodePoints", (x + 900, y))
    mp.inputs["Count"].default_value = 8
    idx = b.index((x, y - 150))
    bits = [b.math("FLOORED_MODULO", b.math("FLOOR", b.math("DIVIDE", idx, float(2 ** k), (x + 150, y - 150 * (k + 1))),
                                            loc=(x + 300, y - 150 * (k + 1))), 2.0, (x + 450, y - 150 * (k + 1)))
            for k in range(3)]
    signs = b.combine(*[b.math("SUBTRACT", 1.0, b.math("MULTIPLY", bit, 2.0, (x + 600, y - 150 * (k + 1))),
                               (x + 750, y - 150 * (k + 1))) for k, bit in enumerate(bits)], loc=(x + 900, y - 300))
    b.feed(mp.inputs["Position"], b.vmath("MULTIPLY", I("Mirror Offset"), signs, (x + 1050, y - 300)))
    mir = b.store(mp.outputs["Points"], ATTR_SCALE, "FLOAT_VECTOR", "POINT", signs, (x + 1200, y))
    unused = None
    for k, axis in enumerate(("Mirror X", "Mirror Y", "Mirror Z")):
        off = b.boolean("AND", b.compare("FLOAT", "GREATER_THAN", bits[k], 0.5, (x + 1050, y - 500 - 150 * k)),
                        b.boolean("NOT", I(axis), loc=(x + 1050, y - 550 - 150 * k)), (x + 1200, y - 500 - 150 * k))
        unused = off if unused is None else b.boolean("OR", unused, off, (x + 1350, y - 500 - 150 * k))
    mdel = b.node("GeometryNodeDeleteGeometry", (x + 1500, y), domain="POINT")
    b.feed(mdel.inputs["Geometry"], mir)
    b.feed(mdel.inputs["Selection"], unused)
    mir_geo = mdel.outputs["Geometry"]
    return mir_geo


def _text(b, I):
    """One clone per letter; each letter becomes its own instance. Returns the points and the letters."""
    y, x = -5300, -2400
    s2c = b.node("GeometryNodeStringToCurves", (x, y))
    b.feed(s2c.inputs["String"], I("Text String"))
    b.feed(s2c.inputs["Size"], I("Text Size"))
    b.feed(s2c.inputs["Character Spacing"], I("Text Spacing"))
    chars = _active_output(s2c, "Curve Instances")
    chars = b.store(chars, "mf_letter", "INT", "INSTANCE", b.index((x, y - 200)), (x + 100, y))
    fill = b.node("GeometryNodeFillCurve", (x + 200, y))
    try:
        fill.mode = "NGONS"
    except (TypeError, AttributeError):
        pass
    b.feed(fill.inputs["Curve"], chars)
    flat = fill.outputs["Mesh"]
    ext = b.node("GeometryNodeExtrudeMesh", (x + 400, y - 150), mode="FACES")
    b.feed(ext.inputs["Mesh"], flat)
    b.feed(ext.inputs["Offset Scale"], I("Text Depth"))
    flip = b.node("GeometryNodeFlipFaces", (x + 400, y + 100))
    b.feed(flip.inputs["Mesh"], flat)
    join = b.node("GeometryNodeJoinGeometry", (x + 600, y))
    b.links.new(ext.outputs["Mesh"], join.inputs["Geometry"])
    b.links.new(flip.outputs["Mesh"], join.inputs["Geometry"])
    solid = b.switch("GEOMETRY", b.compare("FLOAT", "GREATER_THAN", I("Text Depth"), 0.0, (x + 600, y - 300)),
                     flat, join.outputs["Geometry"], (x + 800, y))
    # Fill and Extrude give two instances per letter, so the letters are
    # realized and split again by letter, each around its own pivot.
    pivots = b.node("GeometryNodeInstancesToPoints", (x + 800, y - 400))
    b.feed(pivots.inputs["Instances"], chars)
    real = b.node("GeometryNodeRealizeInstances", (x + 1000, y))
    b.feed(real.inputs["Geometry"], solid)
    letter_id = b.read("mf_letter", "INT", (x + 1000, y - 200))
    pivot = b.node("GeometryNodeSampleIndex", (x + 1150, y - 250), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(pivot.inputs["Geometry"], pivots.outputs["Points"])
    b.feed(_active_input(pivot, "Value"), b.position((x + 1000, y - 350)))
    b.feed(pivot.inputs["Index"], letter_id)
    local = b.node("GeometryNodeSetPosition", (x + 1300, y))
    b.feed(local.inputs["Geometry"], real.outputs["Geometry"])
    b.feed(local.inputs["Offset"], b.vmath("SCALE", _active_output(pivot, "Value"), loc=(x + 1300, y - 250), scale=-1.0))
    split = b.node("GeometryNodeSplitToInstances", (x + 1450, y), domain="FACE")
    b.feed(split.inputs["Geometry"], local.outputs["Geometry"])
    b.feed(split.inputs["Group ID"], letter_id)
    letters = _active_output(split, "Instances")

    bbox = b.node("GeometryNodeBoundBox", (x + 1150, y - 650))
    b.feed(bbox.inputs["Geometry"], real.outputs["Geometry"])
    mid = b.vmath("SCALE", b.vmath("ADD", bbox.outputs["Min"], bbox.outputs["Max"], (x + 1300, y - 650)),
                  loc=(x + 1450, y - 650), scale=-0.5)
    mid = b.vmath("MULTIPLY", mid, (1.0, 1.0, 0.0), (x + 1600, y - 650))
    # One point per letter that has geometry (spaces have none), in split order.
    lpts = b.node("GeometryNodeInstancesToPoints", (x + 1600, y - 300))
    b.feed(lpts.inputs["Instances"], letters)
    gid = b.store(lpts.outputs["Points"], "mf_letter", "INT", "POINT", _active_output(split, "Group ID"), (x + 1750, y - 300))
    home = b.node("GeometryNodeSampleIndex", (x + 1750, y - 450), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(home.inputs["Geometry"], pivots.outputs["Points"])
    b.feed(_active_input(home, "Value"), b.position((x + 1600, y - 500)))
    b.feed(home.inputs["Index"], b.read("mf_letter", "INT", (x + 1600, y - 600)))
    tset = b.node("GeometryNodeSetPosition", (x + 1900, y - 400))
    b.feed(tset.inputs["Geometry"], gid)
    b.feed(tset.inputs["Position"], b.vmath("ADD", _active_output(home, "Value"),
                                            b.switch("VECTOR", I("Text Center"), (0.0, 0.0, 0.0), mid, (x + 1750, y - 650)),
                                            (x + 1900, y - 600)))
    txt_geo = tset.outputs["Geometry"]
    return txt_geo, letters


LAYER_KINDS = (
    # (identifier, label, icon, A label, B label)
    ("NONE", "None", "BLANK1", "", ""),
    ("CLAMP", "Clamp", "SNAP_INCREMENT", "Min", "Max"),
    ("INVERT", "Invert", "ARROW_LEFTRIGHT", "", ""),
    ("CURVE", "Curve", "FCURVE", "", ""),
    ("RAMP", "Color Ramp", "COLORSET_13_VEC", "", ""),
    ("QUANTIZE", "Quantize", "IPO_CONSTANT", "Steps", ""),
    ("MAP_RANGE", "Map Range", "ARROW_LEFTRIGHT", "From Min", "From Max"),
)
LAYER_SLOTS = 4


def _lookup(b, I, prefix, w, loc):
    """Piecewise-linear lookup through 17 samples (Curve 00..16 / Ramp 00..16)."""
    x, y = loc
    ws = b.math("MULTIPLY", b.math("MINIMUM", b.math("MAXIMUM", w, 0.0, (x, y)), 1.0, (x + 100, y)), 16.0, (x + 200, y))
    seg = b.math("MINIMUM", b.math("FLOOR", ws, loc=(x + 300, y)), 15.0, (x + 400, y))
    frac = b.math("SUBTRACT", ws, seg, (x + 500, y))
    a = b.index_switch("FLOAT", seg, [I(f"{prefix} {k:02d}") for k in range(16)], (x + 600, y))
    c = b.index_switch("FLOAT", seg, [I(f"{prefix} {k:02d}") for k in range(1, 17)], (x + 600, y - 300))
    return b.math("ADD", a, b.math("MULTIPLY", b.math("SUBTRACT", c, a, (x + 750, y)), frac, (x + 850, y)), (x + 950, y))


def _layer(b, I, weight):
    """One layer on the fields: Clamp, Invert, Curve, Ramp, Quantize or Map Range."""
    w, x, ly = weight, 0, 0
    a, bb = I("A"), I("B")
    clamp = b.math("MAXIMUM", b.math("MINIMUM", w, bb, (x, ly)), a, (x + 100, ly))
    inv = b.math("SUBTRACT", 1.0, w, (x, ly - 100))
    curve = _lookup(b, I, "Curve", w, (x, ly - 200))
    ramp = _lookup(b, I, "Ramp", w, (x, ly - 550))
    steps = b.math("MAXIMUM", b.math("ROUND", a, loc=(x, ly - 850)), 1.0, (x + 100, ly - 850))
    quant = b.math("DIVIDE", b.math("FLOOR", b.math("ADD", b.math("MULTIPLY", w, steps, (x + 200, ly - 850)), 0.5,
                                                     (x + 300, ly - 850)), loc=(x + 400, ly - 850)),
                   steps, (x + 500, ly - 850))
    span = b.math("SUBTRACT", bb, a, (x, ly - 950))
    safe = b.switch("FLOAT", b.compare("FLOAT", "LESS_THAN", b.math("ABSOLUTE", span, loc=(x + 100, ly - 1000)),
                                       1e-6, (x + 200, ly - 1000)), span, 1e-6, (x + 300, ly - 950))
    remap = b.math("MINIMUM", b.math("MAXIMUM", b.math("DIVIDE", b.math("SUBTRACT", w, a, (x + 400, ly - 950)),
                                                        safe, (x + 500, ly - 950)), 0.0, (x + 600, ly - 950)),
                   1.0, (x + 700, ly - 950))
    return b.index_switch("FLOAT", I("Type"), [w, clamp, inv, curve, ramp, quant, remap], (x + 1100, ly))


def _layers(b, I, weight):
    """Up to four layers, one after the other."""
    for k in range(1, LAYER_SLOTS + 1):
        weight = parts.add(b, lambda name, k=k: I(f"Layer {k} {name}" if name in {"Type", "A", "B"} else name),
                           "Field Layer", _layer, (300 * k, 0), weight=weight)
    return weight


def _field_delay(b, I, clones, weight):
    """The strength follows the fields like a damped spring (a simulation, one value per clone)."""
    y = -1700
    base_pts = b.node("GeometryNodeInstancesToPoints", (1300, y))
    b.feed(base_pts.inputs["Instances"], clones)
    init = b.store(base_pts.outputs["Points"], ATTR_DELAY_W, "FLOAT", "POINT", weight, (1450, y))
    init = b.store(init, ATTR_DELAY_V, "FLOAT", "POINT", 0.0, (1600, y))

    sim_in = b.node("GeometryNodeSimulationInput", (1750, y))
    sim_out = b.node("GeometryNodeSimulationOutput", (2600, y))
    sim_in.pair_with_output(sim_out)
    b.feed(sim_in.inputs["Geometry"], init)
    stepping = b.compare("FLOAT", "GREATER_THAN", sim_in.outputs["Delta Time"], 0.0, (1900, y - 400))

    w_old = b.read(ATTR_DELAY_W, "FLOAT", (1750, y - 200))
    v_old = b.read(ATTR_DELAY_V, "FLOAT", (1750, y - 300))
    stiffness = b.math("SUBTRACT", 1.0, I("Delay Strength"), (1900, y - 550))
    v_step = b.math("ADD", b.math("MULTIPLY", v_old, I("Delay Spring"), (1900, y - 250)),
                    b.math("MULTIPLY", b.math("SUBTRACT", weight, w_old, (1900, y - 700)), stiffness, (2050, y - 600)),
                    (2200, y - 300))
    v_new = b.switch("FLOAT", stepping, v_old, v_step, (2300, y - 300))
    sim_geo = b.store(sim_in.outputs["Geometry"], ATTR_DELAY_V, "FLOAT", "POINT", v_new, (2300, y))
    # Read the just-stored velocity so position update uses the new value.
    w_new = b.math("ADD", w_old, b.math("MULTIPLY", b.read(ATTR_DELAY_V, "FLOAT", (2300, y - 500)), stepping,
                                        (2450, y - 450)), (2450, y - 300))
    sim_geo = b.store(sim_geo, ATTR_DELAY_W, "FLOAT", "POINT", w_new, (2450, y))
    b.feed(_active_input(sim_out, "Geometry"), sim_geo)

    sampled = b.node("GeometryNodeSampleIndex", (2750, y), data_type="FLOAT", domain="POINT")
    b.feed(sampled.inputs["Geometry"], _active_output(sim_out, "Geometry"))
    b.feed(_active_input(sampled, "Value"), b.read(ATTR_DELAY_W, "FLOAT", (2600, y - 200)))
    b.feed(sampled.inputs["Index"], b.index((2600, y - 300)))
    w_final = b.switch("FLOAT", I("Delay Enable"), weight, _active_output(sampled, "Value"), (2900, y))
    return w_final


def _mask(b, I, name, weight, x):
    """How strong an effector is on every clone: its switch, and the fields when it listens to them."""
    m = b.switch("FLOAT", I(name + " Use Falloff"), 1.0, weight, (x, -1100))
    return b.switch("FLOAT", I(name + " Enable"), 0.0, m, (x, -1000))


def _transform(b, geo, w_pos, w_rot, w_scl, label_x):
    tr = b.node("GeometryNodeTranslateInstances", (label_x, 300))
    tr.inputs["Local Space"].default_value = False
    b.feed(tr.inputs["Instances"], geo)
    b.feed(tr.inputs["Translation"], w_pos)
    rt = b.node("GeometryNodeRotateInstances", (label_x + 150, 300))
    rt.inputs["Local Space"].default_value = True
    b.feed(rt.inputs["Instances"], tr.outputs["Instances"])
    b.feed(rt.inputs["Rotation"], w_rot)
    sc = b.node("GeometryNodeScaleInstances", (label_x + 300, 300))
    sc.inputs["Local Space"].default_value = True
    b.feed(sc.inputs["Instances"], rt.outputs["Instances"])
    b.feed(sc.inputs["Scale"], b.vmath("ADD", (1.0, 1.0, 1.0), w_scl, (label_x + 300, 100)))
    return sc.outputs["Instances"]


def _apply(b, I, clones, w, prefix, scale_name, x):
    """Move, turn and scale the clones by the amounts of one effector."""
    return _transform(b, clones,
                      b.vmath("SCALE", I(prefix + " Position"), loc=(x, -1200), scale=w),
                      b.vmath("SCALE", I(prefix + " Rotation"), loc=(x + 150, -1200), scale=w),
                      b.vmath("SCALE", I(scale_name), loc=(x + 300, -1200), scale=w), x)


def _plain(b, I, clones, weight):
    w = b.switch("FLOAT", I("Effector Enable"), 0.0,
                 b.math("MULTIPLY", weight, I("Effector Strength"), (0, -150)), (0, 0))
    return _apply(b, I, clones, w, "Effector", "Effector Scale", 0)


def _step(b, I, clones, weight):
    """The number of the clone, from 0 to 1, ramps up along the clones."""
    mask = b.switch("FLOAT", I("Step Use Falloff"), 1.0, weight, (0, -150))
    w = b.switch("FLOAT", I("Step Enable"), 0.0,
                 b.math("MULTIPLY", b.read(ATTR_INDEX, "FLOAT", (0, -300)), mask, (150, -150)), (150, 0))
    return _apply(b, I, clones, w, "Step", "Step Scale", 0)


def _random(b, I, clones, weight):
    """One seed per channel, so that the three are independent."""
    x = 0
    rnd_mask = b.switch("FLOAT", I("Random Use Falloff"), 1.0, weight, (x, -150))
    rnd_gate = b.switch("FLOAT", I("Random Enable"), 0.0, rnd_mask, (x, 0))

    def random_channel(seed_offset, amount, ly):
        rnd = b.node("FunctionNodeRandomValue", (x, ly), data_type="FLOAT_VECTOR")
        _active_input(rnd, "Min").default_value = (-1.0, -1.0, -1.0)
        _active_input(rnd, "Max").default_value = (1.0, 1.0, 1.0)
        b.feed(_active_input(rnd, "Seed"), b.math("ADD", I("Random Seed"), float(seed_offset), (-150, ly)))
        weighted = b.vmath("SCALE", _active_output(rnd, "Value"), loc=(x + 150, ly), scale=rnd_gate)
        return b.vmath("MULTIPLY", weighted, amount, (x + 300, ly))
    return _transform(b, clones,
                      random_channel(0, I("Random Position"), -400),
                      random_channel(101, I("Random Rotation"), -600),
                      random_channel(202, I("Random Scale"), -800), x)


def _shader(b, I, clones, weight):
    """Noise, Voronoi, Wave or an image, read at every clone."""
    x = 3800
    coord = b.vmath("SCALE", b.vmath("ADD", b.position((x - 300, -1400)), I("Shader Offset"), (x - 150, -1400)),
                    loc=(x, -1400), scale=I("Shader Scale"))
    noise = b.node("ShaderNodeTexNoise", (x, -1600), noise_dimensions="3D")
    # Perlin noise is exactly 0.5 on whole-number coordinates, where evenly
    # spaced clones often sit, so the pattern is shifted off the lattice.
    b.feed(noise.inputs["Vector"], b.vmath("ADD", coord, (0.371, 0.613, 0.137), (x - 100, -1600)))
    noise.inputs["Scale"].default_value = 1.0
    voro = b.node("ShaderNodeTexVoronoi", (x, -1800))
    b.feed(voro.inputs["Vector"], coord)
    voro.inputs["Scale"].default_value = 1.0
    wave = b.node("ShaderNodeTexWave", (x, -2000))
    b.feed(wave.inputs["Vector"], coord)
    wave.inputs["Scale"].default_value = 1.0
    img = b.node("GeometryNodeImageTexture", (x, -2200))
    b.feed(img.inputs["Image"], I("Shader Image"))
    b.feed(img.inputs["Vector"], coord)
    img_v = b.vmath("DOT_PRODUCT", _active_output(img, "Color"), (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0), (x + 150, -2200))
    pattern = b.index_switch("FLOAT", I("Shader Pattern"), [
        _active_output(noise, "Factor", "Fac"),
        b.math("MINIMUM", _active_output(voro, "Distance"), 1.0, (x + 150, -1800)),
        _active_output(wave, "Factor", "Fac"),
        img_v,
    ], (x + 300, -1700))
    shaped = b.math("ADD", b.math("MULTIPLY", b.math("SUBTRACT", pattern, 0.5, (x + 450, -1700)),
                                  I("Shader Contrast"), (x + 600, -1700)), 0.5, (x + 750, -1700), clamp=True)
    w = b.math("MULTIPLY", shaped, _mask(b, I, "Shader", weight, x), (x + 900, -1500))
    return _apply(b, I, clones, w, "Shader", "Shader Scale Amount", x)


def _sound(b, I, clones, weight):
    """One level for all clones, or an equalizer along the clones."""
    x = 4300
    level = b.math("MULTIPLY", I("Sound Level"), I("Sound Gain"), (x, -1400))
    idx = b.read(ATTR_INDEX, "FLOAT", (x, -1550))
    eq = b.map_range(idx, b.math("SUBTRACT", level, 0.15, (x + 150, -1550)), level, 1.0, 0.0, (x + 300, -1550))
    sound_w = b.index_switch("FLOAT", I("Sound Mode"), [level, eq], (x + 450, -1450))
    w = b.math("MULTIPLY", sound_w, _mask(b, I, "Sound", weight, x), (x + 600, -1400))
    return _apply(b, I, clones, w, "Sound", "Sound Scale", x)


def _time(b, I, clones, weight):
    """Grows with the time of the scene."""
    x = 4800
    seconds = b.node("GeometryNodeInputSceneTime", (x, -1400)).outputs["Seconds"]
    w = b.math("MULTIPLY", b.math("MULTIPLY", seconds, I("Time Speed"), (x + 150, -1400)),
               _mask(b, I, "Time", weight, x), (x + 300, -1400))
    return _apply(b, I, clones, w, "Time", "Time Scale", x)


def _target(b, I, clones, weight):
    """Turns one axis toward an object."""
    x = 5300
    tgt = b.object_info(I("Target Object"), (x, -1400))
    tgt_scale = b.vmath("DOT_PRODUCT", b.vmath("ABSOLUTE", tgt.outputs["Scale"], loc=(x, -1600)),
                        (1.0, 1.0, 1.0), (x + 150, -1600))
    has_tgt = b.compare("FLOAT", "GREATER_THAN", tgt_scale, 1e-6, (x + 300, -1600))
    factor = b.math("MULTIPLY", b.math("MULTIPLY", I("Target Strength"), has_tgt, (x + 450, -1600)),
                    _mask(b, I, "Target", weight, x), (x + 600, -1600))
    current = b.node("GeometryNodeInputInstanceRotation", (x, -1800)).outputs["Rotation"]
    direction = b.vmath("SUBTRACT", tgt.outputs["Location"], b.position((x, -2000)), (x + 150, -2000))
    aimed = []
    for i, axis in enumerate(("X", "Y", "Z")):
        nd = b.node("FunctionNodeAlignRotationToVector", (x + 300, -1800 - 150 * i), axis=axis, pivot_axis="AUTO")
        b.feed(nd.inputs["Rotation"], current)
        b.feed(nd.inputs["Factor"], factor)
        b.feed(nd.inputs["Vector"], direction)
        aimed.append(nd.outputs["Rotation"])
    aim = b.index_switch("ROTATION", I("Target Axis"), aimed, (x + 500, -1800))
    inv = b.node("FunctionNodeInvertRotation", (x + 500, -2000))
    b.feed(inv.inputs["Rotation"], current)
    # Local-space delta inverse(current) * aim, applied around each clone's own
    # origin (world-space Rotate Instances would also swing positions).
    delta = b.node("FunctionNodeRotateRotation", (x + 650, -1900), rotation_space="LOCAL")
    b.feed(delta.inputs["Rotation"], inv.outputs["Rotation"])
    b.feed(delta.inputs["Rotate By"], aim)
    rot = b.node("GeometryNodeRotateInstances", (x + 800, 300))
    rot.inputs["Local Space"].default_value = True
    b.feed(rot.inputs["Instances"], clones)
    b.feed(rot.inputs["Rotation"], delta.outputs["Rotation"])
    return rot.outputs["Instances"]


def _push(b, I, clones, weight):
    """Push Apart: moves the clones apart, in a repeat zone."""
    x = 6000
    gate = _mask(b, I, "Push", weight, x)
    pts = b.node("GeometryNodeInstancesToPoints", (x, -1400))
    b.feed(pts.inputs["Instances"], clones)
    pts = b.store(pts.outputs["Points"], "cloner_push_mask", "FLOAT", "POINT", gate, (x + 150, -1400))
    rep_in = b.node("GeometryNodeRepeatInput", (x + 300, -1400))
    rep_out = b.node("GeometryNodeRepeatOutput", (x + 1100, -1400))
    rep_in.pair_with_output(rep_out)
    b.feed(rep_in.inputs["Iterations"], I("Push Iterations"))
    b.feed(_active_input(rep_in, "Geometry"), pts)
    cur = _active_output(rep_in, "Geometry")
    near = b.node("GeometryNodeIndexOfNearest", (x + 450, -1600))
    b.feed(near.inputs["Position"], b.position((x + 300, -1600)))
    near_pos = b.node("GeometryNodeSampleIndex", (x + 600, -1600), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(near_pos.inputs["Geometry"], cur)
    b.feed(_active_input(near_pos, "Value"), b.position((x + 450, -1800)))
    b.feed(near_pos.inputs["Index"], near.outputs["Index"])
    away = b.vmath("SUBTRACT", b.position((x + 600, -1900)), _active_output(near_pos, "Value"), (x + 750, -1700))
    overlap = b.math("MAXIMUM", b.math("SUBTRACT", I("Push Radius"), b.vmath("LENGTH", away, loc=(x + 750, -1900)),
                                       (x + 900, -1900)), 0.0, (x + 900, -2000))
    push = b.vmath("SCALE", b.vmath("NORMALIZE", away, loc=(x + 900, -1700)), loc=(x + 1000, -1700),
                   scale=b.math("MULTIPLY", b.math("MULTIPLY", overlap, 0.5, (x + 1000, -1900)),
                                b.read("cloner_push_mask", "FLOAT", (x + 900, -2100)), (x + 1000, -2000)))
    moved = b.node("GeometryNodeSetPosition", (x + 1000, -1400))
    b.feed(moved.inputs["Geometry"], cur)
    b.feed(moved.inputs["Offset"], push)
    b.feed(_active_input(rep_out, "Geometry"), moved.outputs["Geometry"])
    relaxed = b.node("GeometryNodeSampleIndex", (x + 1250, -1400), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(relaxed.inputs["Geometry"], _active_output(rep_out, "Geometry"))
    b.feed(_active_input(relaxed, "Value"), b.position((x + 1100, -1600)))
    b.feed(relaxed.inputs["Index"], b.index((x + 1100, -1700)))
    offset = b.vmath("SCALE", b.vmath("SUBTRACT", _active_output(relaxed, "Value"), b.position((x + 1250, -1600)),
                                      (x + 1400, -1500)), loc=(x + 1550, -1500), scale=I("Push Strength"))
    tr = b.node("GeometryNodeTranslateInstances", (x + 1700, 300))
    tr.inputs["Local Space"].default_value = False
    b.feed(tr.inputs["Instances"], clones)
    b.feed(tr.inputs["Translation"], offset)
    return tr.outputs["Instances"]


def _volume(b, I, clones):
    """Only inside a closed mesh. One ray tells: when it hits a back face, the clone is inside."""
    x = 8000
    vol = b.object_info(I("Volume Object"), (x, -1400))
    vreal = b.node("GeometryNodeRealizeInstances", (x + 150, -1400))
    b.feed(vreal.inputs["Geometry"], vol.outputs["Geometry"])
    faces = b.node("GeometryNodeAttributeDomainSize", (x + 300, -1600), component="MESH")
    b.feed(faces.inputs["Geometry"], vreal.outputs["Geometry"])
    has_vol = b.compare("INT", "GREATER_THAN", _active_output(faces, "Face Count"), 0, (x + 450, -1600))
    ray = b.node("GeometryNodeRaycast", (x + 300, -1400))
    b.feed(ray.inputs["Target Geometry"], vreal.outputs["Geometry"])
    b.feed(_active_input(ray, "Ray Direction"), (0.0, 0.0, 1.0))
    b.feed(_active_input(ray, "Ray Length"), 1e6)
    facing = b.compare("FLOAT", "GREATER_THAN", b.vmath("DOT_PRODUCT", _active_output(ray, "Hit Normal"),
                                                         (0.0, 0.0, 1.0), (x + 450, -1500)), 0.0, (x + 600, -1500))
    inside = b.boolean("AND", _active_output(ray, "Is Hit"), facing, (x + 750, -1450))
    inside = b.boolean("XOR", inside, I("Volume Invert"), (x + 900, -1450))
    inside = b.boolean("AND", inside, has_vol, (x + 1050, -1450))
    enabled = b.boolean("AND", I("Volume Enable"), has_vol, (x + 1050, -1650))
    w = b.math("MULTIPLY", inside, enabled, (x + 1200, -1450))
    clones = _apply(b, I, clones, w, "Volume", "Volume Scale", x)
    vdel = b.node("GeometryNodeDeleteGeometry", (x + 1500, 300), domain="INSTANCE")
    b.feed(vdel.inputs["Geometry"], clones)
    b.feed(vdel.inputs["Selection"], b.boolean("AND", b.boolean("AND", enabled, I("Volume Delete"), (x + 1300, -1700)),
                                               b.boolean("NOT", inside, loc=(x + 1300, -1850)), (x + 1450, -1700)))
    return vdel.outputs["Geometry"]


def _path(b, I, clones, weight):
    """Spline: pulls the clones onto a curve, the first one to its start."""
    x = 9800
    po = b.object_info(I("Path Object"), (x, -1400))
    cpts = b.node("GeometryNodeAttributeDomainSize", (x + 150, -1600), component="CURVE")
    b.feed(cpts.inputs["Geometry"], po.outputs["Geometry"])
    has_path = b.compare("INT", "GREATER_THAN", _active_output(cpts, "Point Count"), 0, (x + 300, -1600))
    fac = b.node("ShaderNodeMath", (x + 300, -1400), operation="WRAP")
    b.feed(fac.inputs[0], b.math("ADD", b.math("MULTIPLY", b.read(ATTR_INDEX, "FLOAT", (x, -1800)), 0.9999,
                                                (x + 150, -1800)), I("Path Offset"), (x + 300, -1800)))
    fac.inputs[1].default_value = 1.0
    fac.inputs[2].default_value = 0.0
    smp = b.node("GeometryNodeSampleCurve", (x + 450, -1400), mode="FACTOR", use_all_curves=True)
    b.feed(_active_input(smp, "Curves", "Curve"), po.outputs["Geometry"])
    b.feed(_active_input(smp, "Factor"), fac.outputs[0])
    w = b.math("MULTIPLY", b.math("MULTIPLY", _mask(b, I, "Path", weight, x), I("Path Strength"),
                                  (x + 600, -1000)), has_path, (x + 750, -1000))
    move = b.vmath("SCALE", b.vmath("SUBTRACT", smp.outputs["Position"], b.position((x + 450, -1700)),
                                    (x + 600, -1700)), loc=(x + 750, -1700), scale=w)
    tr = b.node("GeometryNodeTranslateInstances", (x + 900, 300))
    tr.inputs["Local Space"].default_value = False
    b.feed(tr.inputs["Instances"], clones)
    b.feed(tr.inputs["Translation"], move)
    current = b.node("GeometryNodeInputInstanceRotation", (x + 900, -1900)).outputs["Rotation"]
    al = b.node("FunctionNodeAlignRotationToVector", (x + 1050, -1900), axis="X", pivot_axis="AUTO")
    b.feed(al.inputs["Rotation"], current)
    b.feed(al.inputs["Factor"], b.math("MULTIPLY", w, I("Path Align"), (x + 900, -2050)))
    b.feed(al.inputs["Vector"], smp.outputs["Tangent"])
    inv = b.node("FunctionNodeInvertRotation", (x + 1050, -2100))
    b.feed(inv.inputs["Rotation"], current)
    delta = b.node("FunctionNodeRotateRotation", (x + 1200, -2000), rotation_space="LOCAL")
    b.feed(delta.inputs["Rotation"], inv.outputs["Rotation"])
    b.feed(delta.inputs["Rotate By"], al.outputs["Rotation"])
    rot = b.node("GeometryNodeRotateInstances", (x + 1350, 300))
    rot.inputs["Local Space"].default_value = True
    b.feed(rot.inputs["Instances"], tr.outputs["Instances"])
    b.feed(rot.inputs["Rotation"], delta.outputs["Rotation"])
    return rot.outputs["Instances"]


def _lag(b, I, clones, weight):
    """Delay: the clones follow their place like a spring (a simulation)."""
    x = 11600
    tpts = b.node("GeometryNodeInstancesToPoints", (x, -1400))
    b.feed(tpts.inputs["Instances"], clones)
    target = tpts.outputs["Points"]
    init = b.store(target, ATTR_LAG_P, "FLOAT_VECTOR", "POINT", b.position((x, -1600)), (x + 150, -1400))
    init = b.store(init, ATTR_LAG_V, "FLOAT_VECTOR", "POINT", (0.0, 0.0, 0.0), (x + 300, -1400))
    s_in = b.node("GeometryNodeSimulationInput", (x + 450, -1400))
    s_out = b.node("GeometryNodeSimulationOutput", (x + 1500, -1400))
    s_in.pair_with_output(s_out)
    b.feed(s_in.inputs["Geometry"], init)
    stepping = b.compare("FLOAT", "GREATER_THAN", s_in.outputs["Delta Time"], 0.0, (x + 600, -1800))
    goal = b.node("GeometryNodeSampleIndex", (x + 600, -1600), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(goal.inputs["Geometry"], target)
    b.feed(_active_input(goal, "Value"), b.position((x + 450, -1700)))
    b.feed(goal.inputs["Index"], b.index((x + 450, -1800)))
    p_old = b.read(ATTR_LAG_P, "FLOAT_VECTOR", (x + 600, -1300))
    v_old = b.read(ATTR_LAG_V, "FLOAT_VECTOR", (x + 600, -1200))
    pull = b.vmath("SCALE", b.vmath("SUBTRACT", _active_output(goal, "Value"), p_old, (x + 750, -1600)),
                   loc=(x + 900, -1600), scale=b.math("SUBTRACT", 1.0, I("Lag Strength"), (x + 750, -1750)))
    v_new = b.vmath("ADD", b.vmath("SCALE", v_old, loc=(x + 750, -1200), scale=I("Lag Spring")), pull, (x + 1050, -1300))
    v_new = b.switch("VECTOR", stepping, v_old, v_new, (x + 1150, -1300))
    sim = b.store(s_in.outputs["Geometry"], ATTR_LAG_V, "FLOAT_VECTOR", "POINT", v_new, (x + 1200, -1400))
    p_new = b.vmath("ADD", p_old, b.read(ATTR_LAG_V, "FLOAT_VECTOR", (x + 1200, -1600)), (x + 1350, -1600))
    sim = b.store(sim, ATTR_LAG_P, "FLOAT_VECTOR", "POINT", p_new, (x + 1350, -1400))
    b.feed(_active_input(s_out, "Geometry"), sim)
    lagged = b.node("GeometryNodeSampleIndex", (x + 1650, -1400), data_type="FLOAT_VECTOR", domain="POINT")
    b.feed(lagged.inputs["Geometry"], _active_output(s_out, "Geometry"))
    b.feed(_active_input(lagged, "Value"), b.read(ATTR_LAG_P, "FLOAT_VECTOR", (x + 1500, -1600)))
    b.feed(lagged.inputs["Index"], b.index((x + 1500, -1700)))
    amount = _mask(b, I, "Lag", weight, x)
    offset = b.vmath("SCALE", b.vmath("SUBTRACT", _active_output(lagged, "Value"), b.position((x + 1650, -1600)),
                                      (x + 1800, -1500)), loc=(x + 1950, -1500), scale=amount)
    lt = b.node("GeometryNodeTranslateInstances", (x + 2100, 300))
    lt.inputs["Local Space"].default_value = False
    b.feed(lt.inputs["Instances"], clones)
    b.feed(lt.inputs["Translation"], offset)
    return lt.outputs["Instances"]


def _number(b, I, clones, morphing):
    """When clones are taken away, the others keep their numbers: trails, loops, After Effects and random
    colors in a material know them by it."""
    x = 5000
    leaving = b.boolean("OR", b.boolean("OR", b.boolean("AND", I("Volume Enable"), I("Volume Delete"), (x, -900)), I("Visibility Enable"),
                                        (x + 150, -900)), morphing, (x + 300, -900))
    leaving = b.boolean("AND", leaving, b.boolean("NOT", I("Realize Instances"), loc=(x + 300, -1050)), (x + 450, -900))
    known = b.node("GeometryNodeInputNamedAttribute", (x, -700), data_type="INT")          # clones on a surface have one
    known.inputs["Name"].default_value = "id"
    number = b.node("GeometryNodeSetID", (x + 450, -600))
    b.feed(number.inputs["Geometry"], clones)
    b.feed(number.inputs["ID"], b.switch("INT", known.outputs["Exists"], b.index((x, -1200)), _active_output(known, "Attribute"), (x + 200, -700)))
    return b.switch("GEOMETRY", leaving, clones, number.outputs["Geometry"], (x + 650, -700))


def _build_nodes(nt):
    """The whole cloner: layout, clones, fields, effectors. Every step is a small group of its own (see parts.py)."""
    nt.nodes.clear()
    b = _Builder(nt)
    g_in = b.node("NodeGroupInput", (-2600, 0))
    g_out = b.node("NodeGroupOutput", (8000, 300))
    I = {sock.name: sock for sock in g_in.outputs}.__getitem__

    def part(name, make, loc, **given):
        return parts.add(b, I, name, make, loc, **given)

    # -- The layouts: points that know their rotation -----------------------
    layouts = [part(name, make, (-2000, 2400 - 400 * i)) for i, (name, make) in enumerate((
        ("Linear", _linear), ("Grid", _grid), ("Radial", _radial), ("Spline", _spline), ("Surface", _surface), ("Honeycomb", _honeycomb)))]
    mir_geo = part("Mirror", _mirror, (-2000, 0))
    txt_geo, letters = part("Text", _text, (-2000, -400))
    fill_geo = part("Volume Fill", distribution.volume, (-2000, -800))
    children, pick = part("Collection", distribution.collection, (-2000, -1200))

    # -- The clones ----------------------------------------------------------
    is_collection = b.compare("INT", "GREATER_EQUAL", I("Mode"), 9, (1400, -450))
    is_packed = b.compare("INT", "GREATER_EQUAL", I("Mode"), packing.STACK, (1400, -600))
    is_mirror = b.compare("INT", "EQUAL", I("Mode"), 6, (1400, -50))
    # Clones keep the source's own turn and size. Its place only counts with
    # Follow Source, and in Mirror mode, where the cloner is the mirror.
    there = b.object_info(I("Source Object"), (900, 100))
    here = b.object_info(I("Source Object"), (900, -150))
    here.transform_space = "ORIGINAL"
    turned = b.node("GeometryNodeTransform", (1100, -150))
    for name in ("Geometry", "Rotation", "Scale"):
        b.feed(turned.inputs[name], here.outputs[name])
    src_geo = b.switch("GEOMETRY", b.boolean("OR", is_mirror, I("Follow Source"), (900, -350)),
                       turned.outputs["Geometry"], there.outputs["Geometry"], (1200, 50))
    is_text = b.compare("INT", "EQUAL", I("Mode"), 7, (1400, -150))
    kids, boxes = part("Children", packing.kids, (1100, 1700), source=src_geo)
    children = b.switch("GEOMETRY", is_packed, children, kids, (1300, 1900))
    coll_geo = b.index_switch("GEOMETRY", I("Collection Layout"), layouts + [fill_geo], (1300, 700))
    points = b.index_switch("GEOMETRY", I("Mode"), layouts + [
        mir_geo, txt_geo, fill_geo, coll_geo, part("Stack", packing.stack, (1300, 1450), boxes=boxes, pick=pick),
        part("Split Grid", packing.split, (1300, 1200), boxes=boxes, pick=pick)], (1600, 400))
    morph_geo = b.index_switch("GEOMETRY", I("Morph Layout"), layouts + [fill_geo], (1300, 1000))
    points, morphing = part("Morph", morph.build, (1700, 700), points=points, target=morph_geo, is_mirror=is_mirror, is_text=is_text)
    inst = b.node("GeometryNodeInstanceOnPoints", (1800, 300))
    b.feed(inst.inputs["Points"], points)
    # Text mode clones the letters themselves, one per point.
    # A material on the cloner itself replaces the source's materials.
    paint = b.node("GeometryNodeSetMaterial", (1700, 200))
    source = b.switch("GEOMETRY", is_text, src_geo, letters, (1300, 200))
    b.feed(paint.inputs["Geometry"], b.switch("GEOMETRY", is_collection, source, children, (1500, 200)))
    b.feed(paint.inputs["Selection"], I("Use Clone Material"))
    b.feed(paint.inputs["Material"], I("Clone Material"))
    b.feed(inst.inputs["Instance"], appearance.paint(b, I, paint.outputs["Geometry"]))
    b.feed(inst.inputs["Pick Instance"], b.boolean("OR", is_text, is_collection, (1600, -450)))
    b.feed(inst.inputs["Instance Index"], b.switch("INT", is_collection, b.index((1400, -250)), pick, (1600, -250)))
    b.feed(inst.inputs["Rotation"], b.read(ATTR_ROT, "FLOAT_VECTOR", (1600, 0)))
    # Mirror mode flips clones with negative scale. Stack, Split Grid and Morph size them.
    sized = b.boolean("OR", b.boolean("OR", is_mirror, is_packed, (1400, -700)), morphing, (1500, -700))
    b.feed(inst.inputs["Scale"], b.switch("VECTOR", sized, (1.0, 1.0, 1.0),
                                          b.read(ATTR_SCALE, "FLOAT_VECTOR", (1400, -300)), (1600, -100)))
    clones = inst.outputs["Instances"]

    size = b.node("GeometryNodeAttributeDomainSize", (1800, -100), component="INSTANCES")
    b.feed(size.inputs["Geometry"], clones)
    norm_idx = b.math("DIVIDE", b.index((1800, -250)),
                      b.math("MAXIMUM", b.math("SUBTRACT", _active_output(size, "Instance Count"), 1.0,
                                               (2000, -100)), 1.0, (2150, -100)), (2300, -150))
    clones = b.store(clones, ATTR_INDEX, "FLOAT", "INSTANCE", norm_idx, (2300, 300))
    clones = b.store(clones, ATTR_HOME, "FLOAT_VECTOR", "INSTANCE", b.position((2150, 450)), (2300, 450))
    clones = packing.remember_size(b, clones)

    # -- The fields: how strong the effectors are on every clone ------------
    w_field = part("Fields", fields.build, (2500, -400))
    w_field = part("Field Layers", _layers, (2700, -400), weight=w_field)
    w_final = part("Field Delay", _field_delay, (2900, -400), clones=clones, weight=w_field)
    # Exported to shaders (Attribute node, type Instancer) as cloner_weight.
    clones = b.store(clones, ATTR_WEIGHT, "FLOAT", "INSTANCE", w_final, (3100, 300))
    weight = b.read(ATTR_WEIGHT, "FLOAT", (3100, -400))

    # -- The effectors, one after the other ----------------------------------
    x = 3300
    for name, make in (("Plain", _plain), ("Step", _step), ("Random", _random), ("Shader", _shader), ("Sound", _sound),
                       ("Time", _time), ("Auto Motion", motion.effector), ("Target", _target), ("Push Apart", _push)):
        clones = part(name + " Effector", make, (x, 300), clones=clones, weight=weight)
        x += 200
    clones = part("Clone Numbers", _number, (x, 300), clones=clones, morphing=morphing)
    clones = part("Volume Effector", _volume, (x + 200, 300), clones=clones)
    clones = part("Spline Effector", _path, (x + 400, 300), clones=clones, weight=weight)
    clones = part("Delay Effector", _lag, (x + 600, 300), clones=clones, weight=weight)
    clones = part("Make Room", packing.make_room, (x + 800, 300), clones=clones)
    clones = part("Color and Visibility", appearance.build, (x + 1000, 300), clones=clones, weight=weight)
    clones = morph.tidy(b, clones, morphing, x + 1300)

    real = b.node("GeometryNodeRealizeInstances", (x + 1900, 500))
    b.feed(real.inputs["Geometry"], clones)
    b.feed(g_out.inputs["Geometry"], b.switch("GEOMETRY", I("Realize Instances"), clones, real.outputs["Geometry"], (x + 2100, 300)))


def _is_tree(nt):
    """A cloner tree. One that came from another project can have a number behind its name."""
    return nt is not None and nt.bl_idname == "GeometryNodeTree" and (
        "cloner_tree_version" in nt or nt.name.split(".")[0] == NODE_GROUP_NAME)


def _own_trees():
    """The cloner trees of this file. A linked one is never used: it cannot be changed, and it is gone when its file is."""
    return [nt for nt in bpy.data.node_groups if nt.library is None and nt.override_library is None and _is_tree(nt)]


def _is_old(nt):
    return nt.get("cloner_tree_version") != TREE_VERSION


def get_or_create_cloner_node_group():
    """The tree for a new cloner. It is built the first time, and brought up to date when it is an old one."""
    own = _own_trees()
    nt = next((t for t in own if t.name == NODE_GROUP_NAME), own[0] if own else None)
    if nt is None:
        nt = bpy.data.node_groups.new(NODE_GROUP_NAME, "GeometryNodeTree")
        _sync_interface(nt)
        _build_nodes(nt)
        nt["cloner_tree_version"] = TREE_VERSION
    elif _is_old(nt):
        _upgrade_trees([nt])
    return nt


def _upgrade_trees(trees):
    """Build trees again without replacing them. Their inputs keep the names that Blender gave them inside, so all
    values, keyframes, drivers and Takes keep working."""
    if not trees:
        return
    users = {}
    for obj in bpy.data.objects:
        for mod in obj.modifiers if obj.library is None else ():
            if mod.type == "NODES" and mod.node_group is not None:
                users.setdefault(mod.node_group, []).append((obj, mod))
    for nt in trees:
        version = nt.get("cloner_tree_version", 0)
        added = _sync_interface(nt)
        _build_nodes(nt)
        nt["cloner_tree_version"] = TREE_VERSION
        if version < 9:
            added["Follow Source"] = True
        for obj, mod in users.get(nt, ()):
            for name, value in added.items():               # Blender starts a new input at zero in old projects
                set_input(mod, name, value)
            if mod == get_cloner_modifier(obj):
                _upgrade_cloner(obj, mod, version)
    parts.clean()


def _upgrade_cloner(obj, mod, version):
    cfg = obj.procedural_cloner
    write_enums(obj)
    stack.write_layers(obj)
    if version < 10 and get_input(mod, "Field 2 Enable") and cfg.field_blend not in {"ADD", "MAXIMUM"} \
            and get_input(mod, "Effector Object") is None and cfg.falloff_shape != "NOISE":
        set_input(mod, "Field 2 Enable", False)             # nothing to cut from or to multiply with: it had no effect
    source = cfg.last_source
    if version < 12 and source is not None and cfg.hide_source and source.hide_viewport and source.hide_render:
        source.procedural_cloner.before = 0                 # it was the cloner that hid it
    sync_side_effects(obj)
    stack.remember(obj)


# ---------------------------------------------------------------------------
# Modifier input access (Blender 4.2 - 5.x)
# ---------------------------------------------------------------------------

def _ident(nt, name):
    if nt is None:
        return None
    for item in nt.interface.items_tree:
        if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name == name:
            return item.identifier
    return None


def _input_holder(mod, ident):
    """Return (struct, prop_name) to read/write/draw one modifier input."""
    props = getattr(mod, "properties", None)
    inputs = getattr(props, "inputs", None) if props is not None else None
    if inputs is not None and hasattr(inputs, ident):
        return getattr(inputs, ident), "value"  # Blender 5.x
    return mod, f'["{ident}"]'  # Blender 4.x ID properties


def get_input(mod, name, fallback=None):
    ident = _ident(mod.node_group, name)
    if not ident:
        return fallback
    holder, prop = _input_holder(mod, ident)
    if prop == "value":
        return holder.value
    return mod.get(ident, fallback)


def set_input(mod, name, val):
    ident = _ident(mod.node_group, name)
    if not ident:
        return False
    holder, prop = _input_holder(mod, ident)
    current = holder.value if prop == "value" else mod.get(ident)
    try:
        same = tuple(current) == tuple(val)
    except TypeError:
        same = current == val
    if same:
        return False
    if prop == "value":
        holder.value = val
    else:
        mod[ident] = val
    mod.id_data.update_tag()
    if isinstance(val, (bpy.types.Object, bpy.types.Collection)):
        mod.node_group = mod.node_group                     # Blender has to see that the cloner now needs this object
    return True


def input_path(mod, name):
    """The data path of an input, to put keyframes on it."""
    holder, prop = _input_holder(mod, _ident(mod.node_group, name))
    return holder.path_from_id("value") if prop == "value" else f'modifiers["{mod.name}"]{prop}'


def draw_input(layout, mod, name, text=None, **kwargs):
    ident = _ident(mod.node_group, name)
    if not ident:
        layout.label(text=f"Missing input: {name}", icon="ERROR")
        return
    holder, prop = _input_holder(mod, ident)
    layout.prop(holder, prop, text=name if text is None else text, **kwargs)


def get_cloner_modifier(obj):
    if obj is None or not obj.procedural_cloner.is_cloner:
        return None
    mod = obj.modifiers.get(MODIFIER_NAME)
    if mod is None or mod.type != "NODES" or mod.node_group is None:
        return None
    return mod


# ---------------------------------------------------------------------------
# Python-side sync (dropdowns + things Geometry Nodes cannot do)
# ---------------------------------------------------------------------------

ENUM_SOCKETS = {
    "mode": "Mode",
    "collection_layout": "Collection Layout",
    "falloff_shape": "Falloff Shape",
    "second_shape": "Field 2 Falloff Shape",
    "field_blend": "Field Blend",
    "third_shape": "Field 3 Falloff Shape",
    "third_blend": "Field 3 Blend",
    "fourth_shape": "Field 4 Falloff Shape",
    "fourth_blend": "Field 4 Blend",
    "color_driver": "Color Driver",
    "visibility_driver": "Visibility Driver",
    "spline_count_mode": "Spline Count Mode",
    "surface_mode": "Surface Mode",
    "shader_pattern": "Shader Pattern",
    "sound_mode": "Sound Mode",
    "target_axis": "Target Axis",
    "collection_order": "Collection Order",
    "stack_axis": "Stack Axis",
    "morph_to": "Morph Layout",
    "motion_type": "Motion Type",
}


def _enum_index(cfg, prop):
    return cfg.bl_rna.properties[prop].enum_items[getattr(cfg, prop)].value


def write_enums(obj):
    mod = get_cloner_modifier(obj)
    if mod is None:
        return
    cfg = obj.procedural_cloner
    for prop, sock in ENUM_SOCKETS.items():
        set_input(mod, sock, _enum_index(cfg, prop))


def uses_collection(cfg, mod):
    """The clones come from a collection, not from one source object. (Stack and Split Grid skip an empty one.)"""
    if cfg.mode not in {"STACK", "SPLIT"}:
        return cfg.mode == "COLLECTION"
    many = get_input(mod, "Source Collection")
    return many is not None and bool(many.objects or many.children)


def _used_sources():
    return {o.procedural_cloner.last_source for o in _all_cloners() if hidden.alive(o)}


def _release(source):
    """A source is back in the scene as soon as no cloner works from it any more."""
    if source not in _used_sources():
        hidden.release(source, TOOL)


_in_eye = False


def _set_eye(source, hide):
    """Hide or show a source. All cloners that share it have the same eye in the panel."""
    global _in_eye
    _in_eye = True
    try:
        for other in _all_cloners():
            cfg = other.procedural_cloner
            if other.library is None and cfg.last_source == source and cfg.hide_source != hide:
                cfg.hide_source = hide
    finally:
        _in_eye = False
    if hide:
        hidden.hide(source, TOOL)
    else:
        hidden.show(source)


def clone_material(obj):
    """The first material in the cloner's own slots, or None."""
    return next((s.material for s in obj.material_slots if s.material), None)


def sync_material(obj, mod):
    """Clones are copies of the source, so Blender ignores the cloner's own
    material slot. Hand that material to the node tree."""
    mat = clone_material(obj)
    if mat is not None:
        set_input(mod, "Clone Material", mat)
    set_input(mod, "Use Clone Material", mat is not None)


def sync_side_effects(obj):
    """Hide/unhide the source, pass on the cloner's material and keep the
    gizmo's drawn size = radius."""
    mod = get_cloner_modifier(obj)
    if mod is None:
        return
    sync_material(obj, mod)
    cfg = obj.procedural_cloner

    source = get_input(mod, "Source Object")
    if source == obj or uses_collection(cfg, mod):
        source = None
    previous = cfg.last_source
    if previous != source:
        cfg.last_source = source
        if previous is not None and previous != obj:
            _release(previous)
        if source is not None and (cfg.hide_source or hidden.is_hidden(source, TOOL)):
            _set_eye(source, True)
    elif source is not None and source.library is not None and cfg.hide_source:
        hidden.hide(source, TOOL)                           # Blender shows a linked object again when the file is opened

    fields.forget_deleted(obj, mod)
    for prefix, shape in zip(fields.SLOTS, (getattr(cfg, p) for p in fields.SHAPE_PROPS)):
        gizmo = get_input(mod, prefix + "Effector Object")
        if gizmo and gizmo.type == "EMPTY" and shape != "NOISE" and not gizmo.library:
            radius = get_input(mod, prefix + "Falloff Radius", 1.0)
            if abs(gizmo.empty_display_size - radius) > 1e-6:
                gizmo.empty_display_size = radius
            if gizmo.get("mf_field") and gizmo.empty_display_type != fields.DISPLAY[shape]:
                gizmo.empty_display_type = fields.DISPLAY[shape]


def _on_enum_update(self, context):
    obj = self.id_data
    write_enums(obj)
    sync_side_effects(obj)


def _on_hide_update(self, context):
    if _in_eye:
        return
    hide = self.hide_source
    sync_side_effects(self.id_data)
    if self.last_source is not None:
        _set_eye(self.last_source, hide)


def _all_cloners():
    return [o for o in bpy.data.objects if o.procedural_cloner.is_cloner]


_in_handler = False


@persistent
def _on_depsgraph_update(scene, depsgraph):
    global _in_handler
    if _in_handler:
        return
    _in_handler = True
    try:
        old = False
        for upd in depsgraph.updates:
            idb = upd.id
            if isinstance(idb, bpy.types.Object):
                ob = idb.original
                if ob.procedural_cloner.is_cloner and ob.library is None:
                    old = old or _needs_upgrade(ob)
                    sync_side_effects(ob)
                    stack.remember(ob)
                    stack.own_shapes(ob)
            elif isinstance(idb, bpy.types.Mesh) and not idb.original.vertices:
                # Adding a material slot can tag only the cloner's (empty) mesh.
                mesh = idb.original
                for ob in _all_cloners():
                    if ob.data == mesh and ob.library is None:
                        sync_side_effects(ob)
        if hidden.lost(TOOL, scene, depsgraph):
            hidden.release_unused(TOOL, _used_sources())
        if old:
            _upgrade_soon()
    except ReferenceError:
        pass
    finally:
        _in_handler = False


@persistent
def _on_load_post(*_args):
    _upgrade_file()


def _needs_upgrade(obj):
    """Was this cloner made with another version, or does it work with the tree of a linked file?"""
    mod = get_cloner_modifier(obj)
    return mod is not None and not mod.node_group.is_missing and _is_tree(mod.node_group) \
        and (mod.node_group.library is not None or _is_old(mod.node_group))


def _upgrade_soon():
    """A cloner from another project just came in. Not inside the handler, where Blender is still busy."""
    if bpy.app.background:
        _upgrade_file()
    elif not bpy.app.timers.is_registered(_upgrade_file):
        bpy.app.timers.register(_upgrade_file, first_interval=0.1)


def _upgrade_file(everything=False):
    """Bring every cloner of this file up to date, also the ones that brought a tree of their own."""
    cloners = [o for o in _all_cloners() if o.library is None]
    copies = {}
    for obj in cloners:
        mod = get_cloner_modifier(obj)
        linked = mod.node_group if mod is not None and mod.node_group.library is not None else None
        if linked is not None and _needs_upgrade(obj):
            if linked not in copies:
                copies[linked] = linked.copy()
                copies[linked].name = NODE_GROUP_NAME
            mod.node_group = copies[linked]
    own = list(copies.values())
    old = own + [nt for nt in _own_trees() if nt not in own and (everything or _is_old(nt))]
    _upgrade_trees(old)
    if old:
        later.update_all()                                  # In and Out and the deformers of the same project
    for obj in cloners:
        stack.remember(obj)
        stack.own_shapes(obj)
        source = obj.procedural_cloner.last_source
        if source is not None and source.library is not None:
            sync_side_effects(obj)
    return None


# ---------------------------------------------------------------------------
# Property Group (dropdowns + bookkeeping only)
# ---------------------------------------------------------------------------

class CLONER_PG_ObjectSettings(PropertyGroup):
    is_cloner: BoolProperty(default=False, options={"HIDDEN"})
    last_source: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    before: IntProperty(default=hidden.FREE, options={"HIDDEN"})     # on the source: how it was before a cloner hid it

    mode: EnumProperty(
        name="Mode",
        items=[
            ("LINEAR", "Linear", "Clone along a step vector", "TRACKING_FORWARDS", 0),
            ("GRID", "Grid", "Clone in a 3D XYZ lattice", "MESH_GRID", 1),
            ("RADIAL", "Radial", "Clone around a circular ring", "MESH_CIRCLE", 2),
            ("SPLINE", "Spline", "Clone along a Curve object", "CURVE_BEZCURVE", 3),
            ("SURFACE", "Surface", "Scatter over a mesh's faces or vertices", "MESH_ICOSPHERE", 4),
            ("HONEYCOMB", "Honeycomb", "Clone in rows where every other row is shifted by half a step", "MESH_CIRCLE", 5),
            ("MIRROR", "Mirror", "Mirror the source across the cloner's X, Y and Z planes", "MOD_MIRROR", 6),
            ("TEXT", "Text", "Type a text; every letter becomes its own clone", "FONT_DATA", 7),
            ("VOLUME", "Volume", "Scatter clones inside a closed mesh", "MESH_CUBE", 8),
            ("COLLECTION", "Collection", "Clone the objects of a collection", "OUTLINER_COLLECTION", 9),
            ("STACK", "Stack", "Side by side without gaps or overlaps, also when the clones have different sizes", "ALIGN_JUSTIFY", 10),
            ("SPLIT", "Split Grid", "Cut a rectangle into random tiles. Every clone fills its tile", "MOD_BUILD", 11),
        ],
        default="LINEAR",
        update=_on_enum_update,
    )
    collection_layout: EnumProperty(name="Layout", items=distribution.LAYOUTS, default="LINEAR", update=_on_enum_update)
    color_driver: EnumProperty(name="Color By", items=appearance.DRIVERS, default="INDEX", update=_on_enum_update)
    visibility_driver: EnumProperty(name="Show By", items=appearance.DRIVERS, default="INDEX", update=_on_enum_update)
    falloff_shape: EnumProperty(name="Shape", items=fields.SHAPES, default="SPHERE", update=_on_enum_update)
    second_shape: EnumProperty(name="Shape", items=fields.SHAPES, default="SPHERE", update=_on_enum_update)
    third_shape: EnumProperty(name="Shape", items=fields.SHAPES, default="SPHERE", update=_on_enum_update)
    fourth_shape: EnumProperty(name="Shape", items=fields.SHAPES, default="SPHERE", update=_on_enum_update)
    field_blend: EnumProperty(name="Blend", items=fields.BLENDS, default="ADD", update=_on_enum_update)
    third_blend: EnumProperty(name="Blend", items=fields.BLENDS, default="ADD", update=_on_enum_update)
    fourth_blend: EnumProperty(name="Blend", items=fields.BLENDS, default="ADD", update=_on_enum_update)
    field_closed: StringProperty(options={"HIDDEN"})
    spline_count_mode: EnumProperty(
        name="Distribution",
        items=[
            ("COUNT", "Count", "Fixed number of clones along the curve", 0),
            ("STEP", "Step", "One clone every Step distance", 1),
        ],
        default="COUNT",
        update=_on_enum_update,
    )
    surface_mode: EnumProperty(
        name="Distribute On",
        items=[
            ("FACES", "Faces", "Random scatter across the faces", 0),
            ("VERTICES", "Vertices", "One clone per vertex", 1),
        ],
        default="FACES",
        update=_on_enum_update,
    )
    shader_pattern: EnumProperty(
        name="Pattern",
        items=[
            ("NOISE", "Noise", "Cloudy noise", "FORCE_TURBULENCE", 0),
            ("VORONOI", "Voronoi", "Cells", "MOD_PARTICLE_INSTANCE", 1),
            ("WAVE", "Wave", "Bands", "MOD_WAVE", 2),
            ("IMAGE", "Image", "An image, mapped by clone X/Y position", "IMAGE_DATA", 3),
        ],
        default="NOISE",
        update=_on_enum_update,
    )
    sound_mode: EnumProperty(
        name="Sound Mode",
        items=[
            ("ALL", "All Clones", "Every clone follows the sound level", 0),
            ("EQUALIZER", "Equalizer", "Clones switch on one after another as the level rises", 1),
        ],
        default="ALL",
        update=_on_enum_update,
    )
    target_axis: EnumProperty(
        name="Aim Axis",
        items=[("X", "X", "", 0), ("Y", "Y", "", 1), ("Z", "Z", "", 2)],
        default="X",
        update=_on_enum_update,
    )
    collection_order: EnumProperty(name="Pick", default="RANDOM", update=_on_enum_update, items=[
        ("RANDOM", "Random", "A random object for every clone", 0), ("ORDER", "In Order", "One after another, by name", 1)])
    stack_axis: EnumProperty(name="Direction", default="X", update=_on_enum_update,
                             items=[("X", "X", "From left to right", 0), ("Y", "Y", "From front to back", 1), ("Z", "Z", "On top of each other", 2)])
    morph_to: EnumProperty(name="Morph To", description="The second layout", items=distribution.LAYOUTS, default="RADIAL", update=_on_enum_update)
    motion_type: EnumProperty(name="Motion", items=motion.KINDS, default="WIGGLE", update=_on_enum_update)
    field_layers: CollectionProperty(type=stack.CLONER_PG_FieldLayer)
    shapes: PointerProperty(type=bpy.types.NodeTree, options={"HIDDEN"})
    effector_order: StringProperty(options={"HIDDEN"})      # not used any more, but Takes of older files may name it
    effector_shown: StringProperty(options={"HIDDEN"})
    effector_closed: StringProperty(default="step,random,shader,sound,time,motion,formula,volume,path,target,push,lag,color,visibility",
                                    options={"HIDDEN"})
    formula: StringProperty(
        name="Formula", default=formula.DEFAULT, update=formula.on_formula_update,
        description="An expression per clone, for example sin(t * 3 + i * 6.28). "
                    "Its value times Position, Rotation and Scale moves each clone",
    )
    formula_error: StringProperty(options={"HIDDEN"})
    hide_source: BoolProperty(
        name="Hide Source Object",
        description="Hide the original source object in viewport and renders",
        default=True,
        update=_on_hide_update,
    )


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _find_active_cloner(context):
    obj = context.active_object
    if obj and obj.procedural_cloner.is_cloner:
        return obj
    return fields.owner_of(obj)


class CLONER_OT_CreateCloner(Operator):
    bl_idname = "procedural_cloner.create_cloner"
    bl_label = "Create Cloner"
    bl_description = (
        "Create a Procedural Cloner. The active object becomes the clone source; "
        "another selected Curve starts Spline mode, another selected Mesh starts Surface mode"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        source = context.active_object
        if source and not source.select_get():
            source = None
        others = [o for o in context.selected_objects if o != source]
        source = fields.owner_of(source) or source              # the handle of a field stands for its cloner
        if source and source.procedural_cloner.is_cloner:
            mod = get_cloner_modifier(source)
            source = get_input(mod, "Source Object") if mod else None

        spline_target = next((o for o in others if o.type == "CURVE"), None)
        surface_target = next((o for o in others if o.type == "MESH"), None)

        spawn = source.matrix_world.translation.copy() if source else context.scene.cursor.location.copy()

        mesh = bpy.data.meshes.new("ProceduralCloner_Mesh")
        cloner = bpy.data.objects.new("Procedural_Cloner", mesh)
        cloner.location = spawn
        context.collection.objects.link(cloner)

        nt = get_or_create_cloner_node_group()
        mod = cloner.modifiers.new(name=MODIFIER_NAME, type="NODES")
        mod.node_group = nt

        cfg = cloner.procedural_cloner
        cfg.is_cloner = True
        if source:
            set_input(mod, "Source Object", source)
        if spline_target:
            set_input(mod, "Spline Object", spline_target)
            cfg.mode = "SPLINE"
        elif surface_target:
            set_input(mod, "Surface Object", surface_target)
            cfg.mode = "SURFACE"
        write_enums(cloner)
        sync_side_effects(cloner)

        for o in context.selected_objects:
            o.select_set(False)
        cloner.select_set(True)
        context.view_layer.objects.active = cloner
        return {"FINISHED"}


class CLONER_OT_UseSelected(Operator):
    bl_idname = "procedural_cloner.use_selected"
    bl_label = "Use the Selected Objects"
    bl_description = "Clone all the other selected objects"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = _find_active_cloner(context)
        return context.mode == "OBJECT" and get_cloner_modifier(obj) is not None and any(o != obj for o in context.selected_objects)

    def execute(self, context):
        cloner = _find_active_cloner(context)
        chosen = [o for o in context.selected_objects if not o.procedural_cloner.is_cloner and fields.owner_of(o) is None]
        if not chosen:
            self.report({"WARNING"}, "Select the objects first, then hold Shift and click the cloner")
            return {"CANCELLED"}
        coll = bpy.data.collections.new("Clones of " + cloner.name)
        for obj in chosen:
            coll.objects.link(obj)
        set_input(get_cloner_modifier(cloner), "Source Collection", coll)
        sync_side_effects(cloner)
        return {"FINISHED"}


class CLONER_OT_RebuildNodeTree(Operator):
    bl_idname = "procedural_cloner.rebuild_node_tree"
    bl_label = "Rebuild Node Tree"
    bl_description = "Regenerate the Geometry Nodes setup (values and keyframes are kept)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _find_active_cloner(context) is not None

    def execute(self, context):
        parts.renew()
        _upgrade_file(everything=True)
        for obj in _all_cloners():
            if obj.library is not None:
                continue
            mod = obj.modifiers.get(MODIFIER_NAME)
            if mod is None or mod.type != "NODES":
                mod = obj.modifiers.new(name=MODIFIER_NAME, type="NODES")
                obj.modifiers.move(len(obj.modifiers) - 1, 0)       # the clones come first, then what works on them
            if not _is_tree(mod.node_group):
                mod.node_group = get_or_create_cloner_node_group()
                write_enums(obj)
                stack.write_layers(obj)
                sync_side_effects(obj)
        self.report({"INFO"}, "Procedural Cloner node tree rebuilt")
        return {"FINISHED"}


def _forget_modifiers(obj):
    """The modifiers are gone, so their keyframes and drivers go too, and In and Out is over."""
    keys.own(obj)
    keys.drop(obj, *{fc.data_path for fc in keys.curves(obj) if fc.data_path.startswith("modifiers[")})
    ad = obj.animation_data
    for fc in [fc for fc in ad.drivers if fc.data_path.startswith("modifiers[")] if ad else ():
        ad.drivers.remove(fc)
    s = getattr(obj, "mograph_in_out", None)
    if s is not None and s.group:
        s.group = ""
        s.use_in = s.use_out = False


class CLONER_OT_ConvertToObjects(Operator):
    bl_idname = "procedural_cloner.convert_to_objects"
    bl_label = "Make Editable (Apply)"
    bl_description = "Turn the clones (with every effector, the formula too) into one plain mesh"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and get_cloner_modifier(_find_active_cloner(context)) is not None

    def execute(self, context):
        cloner = _find_active_cloner(context)
        mod = get_cloner_modifier(cloner)
        cfg = cloner.procedural_cloner
        if uses_collection(cfg, mod):
            error = distribution.collection_error(cloner, get_input(mod, "Source Collection"))
            if error:
                self.report({"WARNING"}, error)
                return {"CANCELLED"}
        elif get_input(mod, "Source Object") is None and cfg.mode != "TEXT":
            self.report({"WARNING"}, "Cloner has no Source Object to apply")
            return {"CANCELLED"}
        layout = cfg.collection_layout if cfg.mode == "COLLECTION" else cfg.mode
        if layout == "VOLUME":
            target = get_input(mod, "Fill Object")
            if not target or target == cloner or target.type != "MESH":
                self.report({"WARNING"}, "Choose a closed mesh to fill before applying")
                return {"CANCELLED"}
        last = formula.realize_modifier(cloner)
        old_main = get_input(mod, "Realize Instances")
        old_last = get_input(last, "Realize Instances")
        set_input(mod, "Realize Instances", last == mod)
        if last != mod:
            set_input(last, "Realize Instances", True)
        try:
            deps = context.evaluated_depsgraph_get()
            mesh = bpy.data.meshes.new_from_object(cloner.evaluated_get(deps), preserve_all_data_layers=True,
                                                   depsgraph=deps)
            if not mesh.vertices and (layout == "VOLUME" or cfg.mode == "COLLECTION"
                                      or get_input(mod, "Visibility Enable")):
                bpy.data.meshes.remove(mesh)
                raise ValueError("No visible mesh to apply. Check the distribution and visibility")
        except Exception as exc:
            set_input(mod, "Realize Instances", old_main)
            if last != mod:
                set_input(last, "Realize Instances", old_last)
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        old = cloner.data
        cloner.modifiers.clear()
        _forget_modifiers(cloner)
        cloner.data = mesh
        if old is not None and old.users == 0:
            bpy.data.meshes.remove(old)
        source, cfg.is_cloner, cfg.last_source = cfg.last_source, False, None
        if source is not None and source not in _used_sources():
            hidden.forget(source, TOOL)                             # the mesh took its place, so it stays out of sight
        self.report({"INFO"}, f"Applied '{cloner.name}' to mesh")
        return {"FINISHED"}


def _input_fcurves(obj):
    """F-Curves of an object's action, for legacy and layered (4.4+) actions."""
    ad = obj.animation_data
    action = ad.action if ad else None
    if action is None:
        return None
    try:
        from bpy_extras import anim_utils
        bag = anim_utils.action_get_channelbag_for_slot(action, ad.action_slot)
        return bag.fcurves if bag is not None else None
    except (ImportError, AttributeError):
        return getattr(action, "fcurves", None)


def sound_envelope(path, fps, frame_count, band="ALL", smoothing=0.3):
    """Loudness per frame (0-1) of a sound file, using Blender's audio module."""
    import aud
    import numpy as np

    snd = aud.Sound(path)
    if band == "LOW":
        snd = snd.lowpass(200.0, 0.7)
    elif band == "MID":
        snd = snd.highpass(200.0, 0.7).lowpass(2500.0, 0.7)
    elif band == "HIGH":
        snd = snd.highpass(2500.0, 0.7)
    rate = snd.specs[0]
    data = np.asarray(snd.data(), dtype=np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1)
    per = rate / fps
    env = np.zeros(frame_count, dtype=np.float32)
    for i in range(frame_count):
        a, b = int(i * per), int((i + 1) * per)
        chunk = data[a:b]
        if chunk.size:
            env[i] = float(np.sqrt(np.mean(chunk * chunk)))
    peak = float(env.max()) if env.size else 0.0
    if peak > 0:
        env /= peak
    smoothing = min(max(smoothing, 0.0), 0.95)
    for i in range(1, frame_count):  # Fast attack, slow release.
        if env[i] < env[i - 1]:
            env[i] = env[i - 1] * smoothing + env[i] * (1.0 - smoothing)
    return env


class CLONER_OT_BakeSound(Operator):
    bl_idname = "procedural_cloner.bake_sound"
    bl_label = "Bake Sound"
    bl_description = (
        "Read an audio file and key its loudness on every frame into Sound Level, "
        "so the Sound effector follows the music"
    )
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.wav;*.mp3;*.ogg;*.flac;*.aac;*.m4a", options={"HIDDEN"})
    band: EnumProperty(
        name="Frequencies",
        items=[
            ("ALL", "Full Range", "Overall loudness"),
            ("LOW", "Bass", "Below about 200 Hz (kicks, bass)"),
            ("MID", "Mids", "About 200-2500 Hz (vocals, snares)"),
            ("HIGH", "Highs", "Above about 2500 Hz (hats, cymbals)"),
        ],
        default="ALL",
    )
    smoothing: FloatProperty(
        name="Smoothing", description="How slowly the level falls after a hit", default=0.4, min=0.0, max=0.95,
    )
    add_strip: BoolProperty(
        name="Add to Timeline", description="Also add the sound to the Sequencer so it plays with the animation",
        default=True,
    )

    @classmethod
    def poll(cls, context):
        return get_cloner_modifier(_find_active_cloner(context)) is not None

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        path = bpy.path.abspath(self.filepath)
        cloner = _find_active_cloner(context)
        mod = get_cloner_modifier(cloner)
        scene = context.scene
        fps = scene.render.fps / scene.render.fps_base
        start, end = scene.frame_start, scene.frame_end
        try:
            env = sound_envelope(path, fps, end - start + 1, self.band, self.smoothing)
        except Exception as exc:  # aud raises plain Exceptions for unreadable files
            self.report({"ERROR"}, f"Could not read the sound: {exc}")
            return {"CANCELLED"}

        data_path = input_path(mod, "Sound Level")
        fcurves = _input_fcurves(cloner)
        if fcurves is not None:
            for fc in [fc for fc in fcurves if fc.data_path == data_path]:
                fcurves.remove(fc)
        set_input(mod, "Sound Level", float(env[0]))
        cloner.keyframe_insert(data_path=data_path, frame=start)
        fcurves = _input_fcurves(cloner)
        fc = next((f for f in fcurves if f.data_path == data_path), None) if fcurves is not None else None
        if fc is None:
            self.report({"ERROR"}, "Could not create the Sound Level keyframes")
            return {"CANCELLED"}
        fc.keyframe_points.clear()
        fc.keyframe_points.add(len(env))
        co = []
        for i, v in enumerate(env):
            co += [start + i, float(v)]
        fc.keyframe_points.foreach_set("co", co)
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
        fc.update()

        set_input(mod, "Sound Enable", True)
        if self.add_strip:
            se = scene.sequence_editor or scene.sequence_editor_create()
            # Blender 5 renamed sequences to strips; an empty collection is falsy.
            strips = se.strips if hasattr(se, "strips") else getattr(se, "sequences", None)
            name = bpy.path.basename(path)
            if strips is not None and not any(getattr(s, "sound", None) and
                                              bpy.path.abspath(s.sound.filepath) == path for s in strips):
                try:
                    strips.new_sound(name=name, filepath=path, channel=1, frame_start=start)
                except (RuntimeError, TypeError):
                    pass
        self.report({"INFO"}, f"Baked {len(env)} frames of sound into Sound Level")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# UI Panels
# ---------------------------------------------------------------------------

def _cloner_and_mod(context):
    obj = _find_active_cloner(context)
    return obj, get_cloner_modifier(obj)


def draw(layout, context, fold):
    cloner, mod = _cloner_and_mod(context)
    row = layout.row()
    row.scale_y = 1.3
    row.operator("procedural_cloner.create_cloner", text="Clone Selected" if context.selected_objects and cloner is None else "New Cloner", icon="ADD")
    if cloner is None:
        layout.label(text="Select an object, then clone it", icon="INFO")
        return
    if mod is None:
        layout.label(text="Cloner modifier is missing.", icon="ERROR")
        layout.operator("procedural_cloner.rebuild_node_tree", text="Rebuild", icon="FILE_REFRESH")
        return
    cfg = cloner.procedural_cloner
    grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.prop(cfg, "mode", expand=True)

    box = layout.box()
    if cfg.mode in {"COLLECTION", "STACK", "SPLIT"}:
        many, filled = get_input(mod, "Source Collection"), uses_collection(cfg, mod)
        draw_input(box, mod, "Source Collection", text="Source" if cfg.mode == "COLLECTION" else "Collection")
        if filled:
            error = distribution.collection_error(cloner, many)
            if error:
                box.label(text=error, icon="ERROR")
        elif many:
            box.label(text="This collection is empty", icon="INFO")
        if not (many and filled) and [o for o in context.selected_objects if o != cloner]:
            box.operator("procedural_cloner.use_selected", icon="RESTRICT_SELECT_OFF")
        if many and filled:
            row = box.row(align=True)
            row.prop(cfg, "collection_order", expand=True)
            if cfg.collection_order == "RANDOM":
                draw_input(box, mod, "Collection Seed", text="Pick Seed")
        elif cfg.mode != "COLLECTION":
            _draw_source(box, cfg, mod)
        if cfg.mode == "COLLECTION":
            box.prop(cfg, "collection_layout")
    elif cfg.mode == "TEXT":
        box.label(text="The letters are the clones.", icon="FONT_DATA")
    else:
        _draw_source(box, cfg, mod)
    _draw_layout(box, cfg, mod, morph.source_layout(cfg))

    body = fold(layout, "morph", "Morph", "MOD_SIMPLIFY")
    if body:
        morph.draw(body, cfg, mod, _draw_layout)

    body = fold(layout, "effectors", "Effectors", "FORCE_TURBULENCE", closed=False)
    if body:
        stack.draw_stack(body, cloner, mod, DRAWERS)
    body = fold(layout, "fields", "Fields", "SPHERE", closed=False)
    if body:
        _draw_fields(body, cloner, mod, fold)
    body = fold(layout, "clone_more", "More", "OPTIONS")
    if body:
        draw_input(body, formula.realize_modifier(cloner), "Realize Instances", text="Realize")
        if cfg.mode not in {"COLLECTION", "TEXT", "MIRROR", "STACK", "SPLIT"}:
            draw_input(body, mod, "Follow Source", text="Follow the Source's Place")
        row = body.row(align=True)
        row.operator("procedural_cloner.rebuild_node_tree", text="Rebuild", icon="FILE_REFRESH")
        row.operator("procedural_cloner.convert_to_objects", text="Apply to Mesh", icon="CHECKMARK")


def _draw_source(box, cfg, mod):
    row = box.row(align=True)
    draw_input(row, mod, "Source Object", text="Source")
    row.prop(cfg, "hide_source", text="", icon="HIDE_ON" if cfg.hide_source else "HIDE_OFF")
    if get_input(mod, "Source Object") is None:
        box.label(text="Pick a Source object to clone.", icon="ERROR")


def _draw_layout(layout, cfg, mod, mode):
    dist = layout
    if mode == "STACK":
        packing.draw_stack(dist, cfg, mod)
    elif mode == "SPLIT":
        packing.draw_split(dist, mod)
    elif mode == "VOLUME":
        distribution.draw_volume(dist, mod)
    elif mode == "LINEAR":
        draw_input(dist, mod, "Linear Count", text="Count")
        draw_input(dist.row(), mod, "Linear Offset", text="Step")
        draw_input(dist.row(), mod, "Linear Step Rotation", text="Turn")
    elif mode == "GRID":
        col = dist.column(align=True)
        draw_input(col, mod, "Grid Count X", text="Count X")
        draw_input(col, mod, "Grid Count Y", text="Y")
        draw_input(col, mod, "Grid Count Z", text="Z")
        draw_input(dist.row(), mod, "Grid Spacing", text="Spacing")
        draw_input(dist, mod, "Grid Center", text="Center Grid")
    elif mode == "RADIAL":
        draw_input(dist, mod, "Radial Count", text="Count")
        draw_input(dist, mod, "Radial Radius", text="Radius")
        draw_input(dist, mod, "Radial Align", text="Face Outward")
    elif mode == "SPLINE":
        draw_input(dist, mod, "Spline Object", text="Curve")
        if get_input(mod, "Spline Object") is None:
            dist.label(text="Pick a Curve object.", icon="ERROR")
        dist.row().prop(cfg, "spline_count_mode", expand=True)
        if cfg.spline_count_mode == "COUNT":
            draw_input(dist, mod, "Spline Count", text="Count")
        else:
            draw_input(dist, mod, "Spline Step", text="Step")
        col = dist.column(align=True)
        draw_input(col, mod, "Spline Start", text="Start")
        draw_input(col, mod, "Spline End", text="End")
        draw_input(col, mod, "Spline Offset", text="Offset")
        row = dist.row(align=True)
        draw_input(row, mod, "Spline Loop", text="Loop")
        draw_input(row, mod, "Spline Align", text="Align")
        draw_input(dist, mod, "Spline Bank", text="Banking")
    elif mode == "SURFACE":
        draw_input(dist, mod, "Surface Object", text="Surface")
        if get_input(mod, "Surface Object") is None:
            dist.label(text="Pick a Mesh object.", icon="ERROR")
        dist.row().prop(cfg, "surface_mode", expand=True)
        if cfg.surface_mode == "FACES":
            draw_input(dist, mod, "Surface Count", text="Count")
            draw_input(dist, mod, "Surface Seed", text="Seed")
        draw_input(dist, mod, "Surface Align", text="Align to Normals")
    elif mode == "HONEYCOMB":
        col = dist.column(align=True)
        draw_input(col, mod, "Honey Count X", text="Count X")
        draw_input(col, mod, "Honey Count Y", text="Rows")
        draw_input(dist.row(), mod, "Honey Spacing", text="Spacing")
        draw_input(dist, mod, "Honey Center", text="Center")
    elif mode == "MIRROR":
        row = dist.row(align=True)
        draw_input(row, mod, "Mirror X", text="X", toggle=True)
        draw_input(row, mod, "Mirror Y", text="Y", toggle=True)
        draw_input(row, mod, "Mirror Z", text="Z", toggle=True)
        draw_input(dist.row(), mod, "Mirror Offset", text="Offset")
        dist.label(text="Offset places the first copy.")
    elif mode == "TEXT":
        draw_input(dist, mod, "Text String", text="")
        col = dist.column(align=True)
        draw_input(col, mod, "Text Size", text="Size")
        draw_input(col, mod, "Text Spacing", text="Spacing")
        draw_input(col, mod, "Text Depth", text="Depth")
        draw_input(dist, mod, "Text Center", text="Center")


def _draw_fields(layout, cloner, mod, fold):
    fields.draw(layout, cloner, mod)
    if not fields.shown(cloner, mod):
        return
    body = fold(layout, "fields_more", "Layers & Delay", "OPTIONS")
    if not body:
        return
    stack.draw_layers(body, cloner, mod)
    box = body.box()
    draw_input(box, mod, "Delay Enable", text="Delay (Inertia)")
    if get_input(mod, "Delay Enable"):
        col = box.column(align=True)
        draw_input(col, mod, "Delay Strength", text="Strength")
        draw_input(col, mod, "Delay Spring", text="Spring")
        box.label(text="Play from the start frame", icon="PLAY")


def _amounts(layout, mod, prefix, scale_name, falloff=True):
    # Each vector in its own row, so X/Y/Z sit side by side in any container.
    if falloff:
        draw_input(layout, mod, prefix + " Use Falloff", text="Use Fields")
    draw_input(layout.row(), mod, prefix + " Position", text="Position")
    draw_input(layout.row(), mod, prefix + " Rotation", text="Rotation")
    draw_input(layout.row(), mod, scale_name, text="Scale")


def _draw_falloff(layout, cloner, mod):
    draw_input(layout, mod, "Effector Strength", text="Strength")
    _amounts(layout, mod, "Effector", "Effector Scale", falloff=False)


def _draw_step(layout, cloner, mod):
    layout.label(text="First clone 0, last clone full")
    _amounts(layout, mod, "Step", "Step Scale")


def _draw_random(layout, cloner, mod):
    row = layout.row(align=True)
    draw_input(row, mod, "Random Seed", text="Seed")
    draw_input(row, mod, "Random Use Falloff", text="Use Fields", toggle=True)
    draw_input(layout.row(), mod, "Random Position", text="Position")
    draw_input(layout.row(), mod, "Random Rotation", text="Rotation")
    draw_input(layout.row(), mod, "Random Scale", text="Scale")


def _draw_shader(layout, cloner, mod):
    cfg = cloner.procedural_cloner
    layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True).prop(cfg, "shader_pattern", expand=True)
    if cfg.shader_pattern == "IMAGE":
        draw_input(layout, mod, "Shader Image", text="Image")
    col = layout.column(align=True)
    draw_input(col, mod, "Shader Scale", text="Pattern Scale")
    draw_input(col, mod, "Shader Contrast", text="Contrast")
    draw_input(layout.row(), mod, "Shader Offset", text="Offset")
    _amounts(layout, mod, "Shader", "Shader Scale Amount")


def _draw_sound(layout, cloner, mod):
    row = layout.row()
    row.scale_y = 1.2
    row.operator("procedural_cloner.bake_sound", icon="SOUND")
    col = layout.column()
    col.active = bool(get_input(mod, "Sound Enable"))
    col.row().prop(cloner.procedural_cloner, "sound_mode", expand=True)
    sub = col.column(align=True)
    draw_input(sub, mod, "Sound Level", text="Level")
    draw_input(sub, mod, "Sound Gain", text="Gain")
    _amounts(col, mod, "Sound", "Sound Scale")


def _draw_time(layout, cloner, mod):
    layout.label(text="Amounts per second of animation.")
    draw_input(layout, mod, "Time Speed", text="Speed")
    _amounts(layout, mod, "Time", "Time Scale")


def _draw_formula(layout, cloner, mod):
    cfg = cloner.procedural_cloner
    fmod = formula.get_modifier(cloner)
    if fmod is None:
        return
    layout.prop(cfg, "formula", text="")
    if cfg.formula_error:
        layout.label(text=cfg.formula_error, icon="ERROR")
    col = layout.column(align=True)
    col.scale_y = 0.8
    col.label(text="i index 0-1 · n number · count")
    col.label(text="t seconds · f frame · w fields")
    col.label(text="x y z position · r random")
    draw_input(layout, fmod, "Formula Strength", text="Strength")
    draw_input(layout, fmod, "Formula Use Falloff", text="Use Fields")
    draw_input(layout.row(), fmod, "Formula Position", text="Position")
    draw_input(layout.row(), fmod, "Formula Rotation", text="Rotation")
    draw_input(layout.row(), fmod, "Formula Scale", text="Scale")


def _draw_volume(layout, cloner, mod):
    draw_input(layout, mod, "Volume Object", text="Mesh")
    if get_input(mod, "Volume Object") is None:
        layout.label(text="Pick a closed mesh.", icon="INFO")
    row = layout.row(align=True)
    draw_input(row, mod, "Volume Invert", text="Outside", toggle=True)
    draw_input(row, mod, "Volume Delete", text="Delete Others", toggle=True)
    draw_input(layout.row(), mod, "Volume Position", text="Position")
    draw_input(layout.row(), mod, "Volume Rotation", text="Rotation")
    draw_input(layout.row(), mod, "Volume Scale", text="Scale")


def _draw_path(layout, cloner, mod):
    draw_input(layout, mod, "Path Object", text="Curve")
    col = layout.column(align=True)
    draw_input(col, mod, "Path Strength", text="Strength")
    draw_input(col, mod, "Path Offset", text="Offset")
    row = layout.row(align=True)
    draw_input(row, mod, "Path Align", text="Align")
    draw_input(row, mod, "Path Use Falloff", text="Use Fields")


def _draw_target(layout, cloner, mod):
    draw_input(layout, mod, "Target Object", text="Target")
    layout.row().prop(cloner.procedural_cloner, "target_axis", expand=True)
    draw_input(layout, mod, "Target Strength", text="Strength")
    draw_input(layout, mod, "Target Use Falloff", text="Use Fields")


def _draw_push(layout, cloner, mod):
    col = layout.column(align=True)
    draw_input(col, mod, "Push Radius", text="Radius")
    draw_input(col, mod, "Push Iterations", text="Iterations")
    draw_input(col, mod, "Push Strength", text="Strength")
    draw_input(layout, mod, "Push Use Falloff", text="Use Fields")


def _draw_lag(layout, cloner, mod):
    col = layout.column(align=True)
    draw_input(col, mod, "Lag Strength", text="Strength")
    draw_input(col, mod, "Lag Spring", text="Spring")
    draw_input(layout, mod, "Lag Use Falloff", text="Use Fields")
    layout.label(text="Play from the start frame.", icon="PLAY")


DRAWERS = {
    "falloff": _draw_falloff, "step": _draw_step, "random": _draw_random, "shader": _draw_shader,
    "sound": _draw_sound, "time": _draw_time, "motion": motion.draw, "formula": _draw_formula, "volume": _draw_volume,
    "color": appearance.draw_color, "visibility": appearance.draw_visibility,
    "path": _draw_path, "target": _draw_target, "push": _draw_push, "lag": _draw_lag,
}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

CLASSES = stack.CLASSES + fields.CLASSES + (
    CLONER_PG_ObjectSettings,
    CLONER_OT_CreateCloner,
    CLONER_OT_UseSelected,
    morph.CLONER_OT_MorphKeys,
    CLONER_OT_RebuildNodeTree,
    CLONER_OT_ConvertToObjects,
    CLONER_OT_BakeSound,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.procedural_cloner = PointerProperty(type=CLONER_PG_ObjectSettings)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    bpy.app.handlers.load_post.append(_on_load_post)
    # Upgrade a file that is already open when the add-on is enabled/updated.
    bpy.app.timers.register(_upgrade_file, first_interval=0.1)


def unregister():
    for handlers, fn in ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
                         (bpy.app.handlers.load_post, _on_load_post)):
        if fn in handlers:
            handlers.remove(fn)
    if bpy.app.timers.is_registered(_upgrade_file):
        bpy.app.timers.unregister(_upgrade_file)
    if hasattr(bpy.types.Object, "procedural_cloner"):
        del bpy.types.Object.procedural_cloner
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
