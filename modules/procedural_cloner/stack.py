# SPDX-License-Identifier: GPL-2.0-or-later
"""Field layers and the list of effectors."""

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy.types import Menu, Operator, PropertyGroup

LAYER_ITEMS = [
    ("CLAMP", "Clamp", "Keep the weight between Min and Max", "SNAP_INCREMENT", 1),
    ("INVERT", "Invert", "Turn the weight around: 1 becomes 0", "ARROW_LEFTRIGHT", 2),
    ("CURVE", "Curve", "Reshape the weight with a curve", "FCURVE", 3),
    ("RAMP", "Color Ramp", "Reshape the weight with a gradient (its brightness is used)", "COLORSET_13_VEC", 4),
    ("QUANTIZE", "Quantize", "Snap the weight to a number of steps", "IPO_CONSTANT", 5),
    ("MAP_RANGE", "Map Range", "Stretch a part of the weight to 0..1", "MOD_LENGTH", 6),
]
LAYER_AB = {"CLAMP": ("Min", "Max"), "QUANTIZE": ("Steps", None), "MAP_RANGE": ("From Min", "From Max")}
LAYER_DEFAULTS = {"CLAMP": (0.0, 1.0), "QUANTIZE": (4.0, 1.0), "MAP_RANGE": (0.0, 1.0)}
MAX_LAYERS = 4
SAMPLES = 17

# key, label, the input that switches it on (None = the formula modifier), icon
EFFECTORS = (
    ("falloff", "Plain", "Effector Enable", "EMPTY_ARROWS"),
    ("step", "Step", "Step Enable", "IPO_LINEAR"),
    ("random", "Random", "Random Enable", "RNDCURVE"),
    ("shader", "Shader", "Shader Enable", "TEXTURE"),
    ("sound", "Sound", "Sound Enable", "SOUND"),
    ("time", "Time", "Time Enable", "TIME"),
    ("motion", "Auto Motion", "Motion Enable", "FORCE_HARMONIC"),
    ("formula", "Formula", None, "CON_TRANSFORM"),
    ("volume", "Volume", "Volume Enable", "MESH_CUBE"),
    ("path", "Spline", "Path Enable", "CURVE_BEZCURVE"),
    ("target", "Target", "Target Enable", "TRACKER"),
    ("push", "Push Apart", "Push Enable", "FORCE_FORCE"),
    ("color", "Color", "Color Enable", "COLOR"),
    ("visibility", "Visibility", "Visibility Enable", "HIDE_OFF"),
    ("lag", "Delay", "Lag Enable", "MOD_TIME"),
)
EFFECTOR_KEYS = [e[0] for e in EFFECTORS]
_INFO = {e[0]: e for e in EFFECTORS}


def _cloner():
    from . import get_cloner_modifier, get_input, set_input
    return get_cloner_modifier, get_input, set_input


# ---------------------------------------------------------------------------
# Falloff layers
# ---------------------------------------------------------------------------

def _kind_value(kind):
    return next(v for k, _l, _d, _i, v in LAYER_ITEMS if k == kind)


def write_layers(obj):
    get_mod, _get, set_input = _cloner()
    mod = get_mod(obj)
    if mod is None:
        return
    layers = obj.procedural_cloner.field_layers
    for k in range(MAX_LAYERS):
        value = 0
        if k < len(layers) and not layers[k].mute:
            value = _kind_value(layers[k].kind)
        set_input(mod, f"Layer {k + 1} Type", value)


def _on_layer_update(self, _context):
    write_layers(self.id_data)


class CLONER_PG_FieldLayer(PropertyGroup):
    kind: EnumProperty(name="Layer", items=LAYER_ITEMS, default="INVERT", update=_on_layer_update)
    mute: BoolProperty(name="Mute", description="Switch this layer off", default=False, update=_on_layer_update)
    show: BoolProperty(name="Show", default=True)


def shapes_tree(obj, create=False):
    """The cloner's own node group that only holds the Curve and Color Ramp widgets."""
    cfg = obj.procedural_cloner
    nt = cfg.shapes
    if nt is None and create:
        nt = bpy.data.node_groups.new(f"Cloner Shapes ({obj.name})", "GeometryNodeTree")
        nt.use_fake_user = True
        nt["mf_cloner_shapes"] = True
        curve = nt.nodes.new("ShaderNodeFloatCurve")
        curve.name = "Curve"
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.name = "Ramp"
        ramp.location = (0, -300)
        cfg.shapes = nt
    return nt


def own_shapes(obj):
    """A duplicated cloner still shares the Curve and the Color Ramp of the first one. Give it its own."""
    cfg = obj.procedural_cloner
    nt = cfg.shapes
    if nt is not None and (nt.library is not None or nt.users - nt.use_fake_user > 1):
        cfg.shapes = nt.copy()
        cfg.shapes.name = f"Cloner Shapes ({obj.name})"


def sample_shapes(nt):
    """17 samples of the curve and of the ramp's brightness."""
    curve, ramp = nt.nodes.get("Curve"), nt.nodes.get("Ramp")
    xs = [k / (SAMPLES - 1) for k in range(SAMPLES)]
    cs = rs = None
    if curve is not None:
        mapping = curve.mapping
        mapping.initialize()
        cs = [mapping.evaluate(mapping.curves[3] if len(mapping.curves) > 3 else mapping.curves[0], x) for x in xs]
    if ramp is not None:
        rs = [sum(ramp.color_ramp.evaluate(x)[:3]) / 3.0 for x in xs]
    return cs, rs


def shapes_out_of_date(obj):
    get_mod, get_input, _set = _cloner()
    nt = obj.procedural_cloner.shapes
    mod = get_mod(obj)
    if nt is None or mod is None:
        return False
    cs, rs = sample_shapes(nt)
    for prefix, values in (("Curve", cs), ("Ramp", rs)):
        if values is None:
            continue
        for k, v in enumerate(values):
            if abs((get_input(mod, f"{prefix} {k:02d}", 0.0) or 0.0) - v) > 1e-4:
                return True
    return False


def sync_shapes(obj):
    get_mod, _get, set_input = _cloner()
    nt = obj.procedural_cloner.shapes
    mod = get_mod(obj)
    if nt is None or mod is None:
        return
    cs, rs = sample_shapes(nt)
    for prefix, values in (("Curve", cs), ("Ramp", rs)):
        for k, v in enumerate(values or ()):
            set_input(mod, f"{prefix} {k:02d}", float(v))


_pending = set()


def request_sync(obj):
    """Called while drawing (which may not write data): sync from a timer instead."""
    name = obj.name
    if name in _pending:
        return
    _pending.add(name)

    def run():
        _pending.discard(name)
        ob = bpy.data.objects.get(name)
        if ob is not None:
            own_shapes(ob)
            sync_shapes(ob)
        return None
    bpy.app.timers.register(run, first_interval=0.05)


def _swap_ab(mod, a, b):
    _g, get_input, set_input = _cloner()
    for suffix in ("A", "B"):
        va = get_input(mod, f"Layer {a} {suffix}")
        vb = get_input(mod, f"Layer {b} {suffix}")
        set_input(mod, f"Layer {a} {suffix}", vb)
        set_input(mod, f"Layer {b} {suffix}", va)


class CLONER_OT_AddLayer(Operator):
    bl_idname = "procedural_cloner.add_layer"
    bl_label = "Add Field Layer"
    bl_description = "Add a layer that changes the strength of the fields (up to 4, from top to bottom)"
    bl_options = {"REGISTER", "UNDO"}

    kind: EnumProperty(name="Layer", items=LAYER_ITEMS, default="INVERT")

    @classmethod
    def poll(cls, context):
        obj = _active(context)
        return obj is not None \
            and len(obj.procedural_cloner.field_layers) < MAX_LAYERS

    def execute(self, context):
        obj = _active(context)
        get_mod, _g, set_input = _cloner()
        mod = get_mod(obj)
        layers = obj.procedural_cloner.field_layers
        slot = len(layers) + 1
        a, b = LAYER_DEFAULTS.get(self.kind, (0.0, 1.0))
        set_input(mod, f"Layer {slot} A", a)
        set_input(mod, f"Layer {slot} B", b)
        item = layers.add()
        item.kind = self.kind
        if self.kind in {"CURVE", "RAMP"}:
            shapes_tree(obj, create=True)
            sync_shapes(obj)
        write_layers(obj)
        return {"FINISHED"}


class CLONER_OT_LayerAction(Operator):
    bl_idname = "procedural_cloner.layer_action"
    bl_label = "Field Layer"
    bl_description = "Move or remove this layer"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    index: IntProperty()
    action: EnumProperty(items=[("UP", "Up", ""), ("DOWN", "Down", ""), ("REMOVE", "Remove", "")])

    def execute(self, context):
        obj = _active(context)
        get_mod, _g, set_input = _cloner()
        mod = get_mod(obj)
        layers = obj.procedural_cloner.field_layers
        i = self.index
        if not (0 <= i < len(layers)) or mod is None:
            return {"CANCELLED"}
        if self.action == "UP" and i > 0:
            layers.move(i, i - 1)
            _swap_ab(mod, i, i + 1)
        elif self.action == "DOWN" and i < len(layers) - 1:
            layers.move(i, i + 1)
            _swap_ab(mod, i + 1, i + 2)
        elif self.action == "REMOVE":
            for k in range(i + 1, len(layers)):
                _swap_ab(mod, k, k + 1)
            layers.remove(i)
        write_layers(obj)
        return {"FINISHED"}


def draw_layers(layout, obj, mod):
    from . import draw_input
    cfg = obj.procedural_cloner
    box = layout.box()
    row = box.row(align=True)
    row.label(text="Layers", icon="MODIFIER")
    row.operator_menu_enum("procedural_cloner.add_layer", "kind", text="Add", icon="ADD")
    if not cfg.field_layers:
        box.label(text="Reshape the weight: Curve, Clamp...")
        return
    need_sync = False
    for i, layer in enumerate(cfg.field_layers):
        col = box.column(align=True)
        row = col.row(align=True)
        row.prop(layer, "show", text="", emboss=False, icon="DISCLOSURE_TRI_DOWN" if layer.show else "DISCLOSURE_TRI_RIGHT")
        row.prop(layer, "mute", text="", emboss=False, icon="HIDE_ON" if layer.mute else "HIDE_OFF")
        row.prop(layer, "kind", text="")
        for action, icon in (("UP", "TRIA_UP"), ("DOWN", "TRIA_DOWN"), ("REMOVE", "X")):
            op = row.operator("procedural_cloner.layer_action", text="", icon=icon)
            op.index, op.action = i, action
        if not layer.show:
            continue
        sub = col.column(align=True)
        sub.active = not layer.mute
        a_label, b_label = LAYER_AB.get(layer.kind, (None, None))
        if a_label:
            draw_input(sub, mod, f"Layer {i + 1} A", text=a_label)
        if b_label:
            draw_input(sub, mod, f"Layer {i + 1} B", text=b_label)
        nt = shapes_tree(obj)
        if layer.kind in {"CURVE", "RAMP"}:
            if nt is None:
                sub.label(text="Remove and add the layer again.", icon="ERROR")
                continue
            if layer.kind == "CURVE" and nt.nodes.get("Curve"):
                sub.template_curve_mapping(nt.nodes["Curve"], "mapping")
            elif layer.kind == "RAMP" and nt.nodes.get("Ramp"):
                sub.template_color_ramp(nt.nodes["Ramp"], "color_ramp", expand=True)
            need_sync = True
    if need_sync and shapes_out_of_date(obj):
        request_sync(obj)


# ---------------------------------------------------------------------------
# Effector stack
# ---------------------------------------------------------------------------

def _names(text):
    return [k for k in text.split(",") if k in EFFECTOR_KEYS]


def _switch(obj, mod, key):
    """The modifier and the input that turn an effector on. (None, None) while there is no Formula."""
    from . import formula
    if _INFO[key][2] is None:
        fmod = formula.get_modifier(obj)
        return (fmod, "Formula Enable") if fmod is not None else (None, None)
    return mod, _INFO[key][2]


def _enabled(obj, mod, key):
    from . import get_input
    owner, name = _switch(obj, mod, key)
    return owner is not None and bool(get_input(owner, name))


def shown(obj, mod):
    """Effectors in the list: switched on now, or added before and only switched off for a while."""
    kept = _names(obj.procedural_cloner.effector_shown)
    return [k for k in EFFECTOR_KEYS if _enabled(obj, mod, k) or k in kept and _switch(obj, mod, k)[0] is not None]


def remember(obj):
    """An effector that was on once stays in the list when its switch is turned off or animated."""
    mod = _cloner()[0](obj)
    if mod is None:
        return
    now = ",".join(shown(obj, mod))
    if now != obj.procedural_cloner.effector_shown:
        obj.procedural_cloner.effector_shown = now


def _active(context):
    from . import _find_active_cloner
    return _find_active_cloner(context)


def use_fields(obj, mod, keys=None, on=True):
    """Effectors that can be limited by the fields listen to them. on=False: the last field is gone, so all of them stop
    listening, or they would not do anything any more."""
    from . import _ident, set_input
    if keys is None:
        keys = shown(obj, mod) if on else EFFECTOR_KEYS
    for key in keys:
        owner, name = _switch(obj, mod, key)
        name = (name or "").replace(" Enable", " Use Falloff")
        if owner is not None and _ident(owner.node_group, name):
            set_input(owner, name, on)
    if not keys:
        set_input(mod, "Effector Enable", True)             # no effector yet: the simplest one, so that you see something


def _forget_keys(obj, owner, name):
    from . import _ident, _input_fcurves
    ident, curves = _ident(owner.node_group, name), _input_fcurves(obj)
    for fc in list(curves or ()):
        if f'modifiers["{owner.name}"]' in fc.data_path and (f'["{ident}"]' in fc.data_path or f".{ident}." in fc.data_path):
            curves.remove(fc)


class CLONER_OT_EffectorAction(Operator):
    bl_idname = "procedural_cloner.effector_action"
    bl_label = "Effector"
    bl_options = {"REGISTER", "UNDO"}

    key: EnumProperty(name="Effector", items=[(k, label, "", icon, i) for i, (k, label, _s, icon) in enumerate(EFFECTORS)])
    action: EnumProperty(items=[("ADD", "Add", "Add this effector to the clones"), ("REMOVE", "Remove", "Take this effector away"),
                                ("TOGGLE", "Open/Close", "Show or hide its settings")])

    @classmethod
    def description(cls, _context, properties):
        return {"ADD": "Add an effector that moves, turns, scales or colors the clones",
                "REMOVE": "Take this effector away", "TOGGLE": "Show or hide its settings"}[properties.action]

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and _cloner()[0](_active(context)) is not None

    def execute(self, context):
        from . import _find_active_cloner, fields, formula
        get_mod, _get, set_input = _cloner()
        obj = _find_active_cloner(context)
        mod, cfg = get_mod(obj), obj.procedural_cloner
        closed = set(_names(cfg.effector_closed))
        kept = shown(obj, mod)
        if self.action == "TOGGLE":
            closed.symmetric_difference_update({self.key})
        elif self.action == "ADD":
            if self.key == "formula":
                formula.ensure(obj)
            set_input(*_switch(obj, mod, self.key), True)
            if fields.shown(obj, mod) and self.key not in kept:
                use_fields(obj, mod, [self.key])
            closed.discard(self.key)
            kept.append(self.key)
        else:
            owner, name = _switch(obj, mod, self.key)
            if owner is not None:
                _forget_keys(obj, owner, name)
                set_input(owner, name, False)
            if self.key == "formula":
                formula.remove(obj)
            kept = [k for k in kept if k != self.key]
        cfg.effector_closed = ",".join(sorted(closed))
        cfg.effector_shown = ",".join(k for k in EFFECTOR_KEYS if k in kept)
        return {"FINISHED"}


class CLONER_MT_AddEffector(Menu):
    bl_idname = "CLONER_MT_add_effector"
    bl_label = "Add Effector"

    def draw(self, context):
        obj = _active(context)
        there = shown(obj, _cloner()[0](obj))
        for key, label, _socket, icon in EFFECTORS:
            if key not in there:
                op = self.layout.operator("procedural_cloner.effector_action", text=label, icon=icon)
                op.key, op.action = key, "ADD"


class CLONER_OT_ToggleFormula(Operator):
    bl_idname = "procedural_cloner.toggle_formula"
    bl_label = "Formula Effector"
    bl_description = "Add or remove the Formula effector (a second modifier on this cloner)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        get_mod, _, _ = _cloner()
        return context.mode == "OBJECT" and get_mod(_active(context)) is not None

    def execute(self, context):
        from . import formula
        obj = _active(context)
        try:
            if formula.get_modifier(obj) is None:
                formula.ensure(obj)
            else:
                formula.remove(obj)
        except Exception as exc:
            self.report({"WARNING"}, f"Could not change the Formula effector: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


def draw_stack(layout, obj, mod, drawers):
    from . import draw_input
    closed = _names(obj.procedural_cloner.effector_closed)
    layout.menu("CLONER_MT_add_effector", icon="ADD")
    for key in shown(obj, mod):
        _k, label, _socket, icon = _INFO[key]
        box = layout.box()
        row = box.row(align=True)
        is_open = key not in closed
        op = row.operator("procedural_cloner.effector_action", text="", emboss=False,
                          icon="DISCLOSURE_TRI_DOWN" if is_open else "DISCLOSURE_TRI_RIGHT")
        op.key, op.action = key, "TOGGLE"
        draw_input(row, *_switch(obj, mod, key), text="")
        row.label(text=label, icon=icon)
        op = row.operator("procedural_cloner.effector_action", text="", icon="X", emboss=False)
        op.key, op.action = key, "REMOVE"
        if is_open:
            col = box.column()
            col.active = _enabled(obj, mod, key) or key == "sound"
            drawers[key](col, obj, mod)


CLASSES = (
    CLONER_PG_FieldLayer,
    CLONER_OT_AddLayer,
    CLONER_OT_LayerAction,
    CLONER_OT_EffectorAction,
    CLONER_MT_AddEffector,
    CLONER_OT_ToggleFormula,
)
