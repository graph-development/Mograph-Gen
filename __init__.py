# SPDX-License-Identifier: GPL-2.0-or-later
"""Mograph Gen: Graph Dev's motion design toolkit for Blender (its first name was Motion Forge).

Each tool lives in its own folder under ``modules/`` and keeps its own ``register()`` /
``unregister()``; tools that are shown in the panel also have a ``draw()``. ``ui.py`` puts them
into one panel. This file only loads the tools the user has switched on in Preferences, and
keeps a broken one from stopping the others.

The id ``motion_forge`` and the names of operators and properties stay as they were, so older
projects open and the update message still reaches everyone.
"""

import importlib
import os
import sys
import tomllib
import traceback

import bpy
from bpy.props import BoolProperty, StringProperty

from . import links, settings, title_buttons, ui
from .modules import later
from . import gt_updates  # update-popup

with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as _file:
    ADDON_VERSION = tuple(int(n) for n in tomllib.load(_file)["version"].split("."))     # one place for the version

# (key, label, description, icon, tab in the panel)
MODULES = (
    ("procedural_cloner", "Cloner",
     "Clone on lines, grids, rings, splines and surfaces, with effectors", "MOD_ARRAY", "Clone"),
    ("in_out", "In and Out",
     "One click makes objects or clones appear and leave", "ACTION", "Animate"),
    ("auto_motion", "Auto Motion",
     "Objects and clones wiggle, swing, pulse or turn without keyframes", "FORCE_HARMONIC", "Animate"),
    ("deformers", "Deformers",
     "Stack bends, twists, tapers and waves on selected objects", "MOD_SIMPLEDEFORM", "Animate"),
    ("trails", "Trails",
     "A line or see-through copies behind everything that moves", "CURVE_PATH", "Animate"),
    ("procedural_fracture", "Fracture",
     "Break meshes into pieces with a falloff gizmo and a physics bake", "MOD_EXPLODE", "Animate"),
    ("perfect_loop", "Perfect Loop",
     "Make the animation repeat with no jump", "FILE_REFRESH", "Animate"),
    ("take_system", "Takes",
     "Scene variations, changed settings and batch rendering", "RENDER_ANIMATION", "Scene"),
    ("object_tags", "Object Tags",
     "Protection, visibility, look-at, light linking and other object tags", "BOOKMARKS", "Scene"),
    ("visual_parameter_linker", "Parameter Linker",
     "Node rigs for sliders and transforms that compile to drivers", "NODETREE", "Scene"),
    ("ae_3d_bridge", "After Effects Export",
     "Send cameras, lights, nulls, solids and clones to After Effects", "EXPORT", "Export"),
)
_INFO = {key: (label, desc) for key, label, desc, *_ in MODULES}

_loaded = {}   # key -> imported module that is currently registered
_errors = {}   # key -> last error text


def _prefs():
    addon = bpy.context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def _module_name(key):
    return f"{__package__}.modules.{key}"


def tool(key):
    """The module of a tool, or None while it is switched off."""
    return _loaded.get(key)


def _enable(key):
    if key in _loaded:
        return
    name = _module_name(key)
    try:
        module = importlib.import_module(name)
        module.register()
    except Exception:
        _errors[key] = traceback.format_exc(limit=3)
        print(f"Mograph Gen: could not load {key}\n{_errors[key]}")
        mod = sys.modules.get(name)
        if mod is not None:
            try:
                mod.unregister()
            except Exception:
                pass
        return
    _errors.pop(key, None)
    _loaded[key] = module


def _disable(key):
    module = _loaded.pop(key, None)
    if module is None:
        return
    try:
        module.unregister()
    except Exception:
        _errors[key] = traceback.format_exc(limit=3)
        print(f"Mograph Gen: error while unloading {key}\n{_errors[key]}")


def _toggle_update(key):
    def update(self, _context):
        if getattr(self, f"use_{key}"):
            _enable(key)
        else:
            _disable(key)
    return update


# (keymap name, operator idname, menu idname, label) of every shortcut of this add-on
SHORTCUTS = (
    ("Object Mode", "wm.call_menu_pie", "MOTIONFORGE_MT_pie", "Mograph Gen Pie"),
    ("Object Mode", "wm.call_menu_pie", "TAGS_MT_pie", "Object Tags Pie"),
)


def _find_user_item(context, km_name, idname, menu):
    """The USER keyconfig copy of a shortcut (edits to the add-on keyconfig are not saved)."""
    kc = context.window_manager.keyconfigs.user
    km = kc.keymaps.get(km_name) if kc else None
    if km is None:
        return None, None
    for kmi in km.keymap_items:
        if kmi.idname == idname and getattr(kmi.properties, "name", "") == menu:
            return km, kmi
    return km, None


def _draw_shortcuts(box, context):
    box.label(text="Shortcuts", icon="KEYINGSET")
    col = box.column(align=True)
    for km_name, idname, menu, label in SHORTCUTS:
        km, kmi = _find_user_item(context, km_name, idname, menu)
        row = col.row(align=True)
        if kmi is None:
            row.label(text=f"{label}: turn its tool on to set a key", icon="INFO")
            continue
        row.prop(kmi, "active", text="", emboss=False)
        row.label(text=label)
        sub = row.row(align=True)
        sub.active = kmi.active
        sub.prop(kmi, "type", text="", full_event=True)
        if kmi.is_user_modified:
            op_row = row.row(align=True)
            op_row.context_pointer_set("keymap", km)
            op_row.operator("preferences.keyitem_restore", text="", icon="BACK").item_id = kmi.id
    box.label(text="Changes are saved with your Blender preferences.", icon="INFO")


class MOTIONFORGE_AP_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    presets_folder: StringProperty(
        name="Presets Folder", subtype="DIR_PATH", default="",
        description="Where Tag presets are saved. Leave empty for Blender's config folder, "
                    "which keeps them when Mograph Gen is reinstalled or updated",
    )

    # One switch per entry in MODULES (written out so Blender sees plain annotations).
    use_procedural_cloner: BoolProperty(
        name=_INFO["procedural_cloner"][0], description=_INFO["procedural_cloner"][1], default=True,
        update=_toggle_update("procedural_cloner"))
    use_in_out: BoolProperty(
        name=_INFO["in_out"][0], description=_INFO["in_out"][1], default=True,
        update=_toggle_update("in_out"))
    use_auto_motion: BoolProperty(
        name=_INFO["auto_motion"][0], description=_INFO["auto_motion"][1], default=True,
        update=_toggle_update("auto_motion"))
    use_deformers: BoolProperty(
        name=_INFO["deformers"][0], description=_INFO["deformers"][1], default=True,
        update=_toggle_update("deformers"))
    use_trails: BoolProperty(
        name=_INFO["trails"][0], description=_INFO["trails"][1], default=True,
        update=_toggle_update("trails"))
    use_procedural_fracture: BoolProperty(
        name=_INFO["procedural_fracture"][0], description=_INFO["procedural_fracture"][1], default=True,
        update=_toggle_update("procedural_fracture"))
    use_perfect_loop: BoolProperty(
        name=_INFO["perfect_loop"][0], description=_INFO["perfect_loop"][1], default=True,
        update=_toggle_update("perfect_loop"))
    use_take_system: BoolProperty(
        name=_INFO["take_system"][0], description=_INFO["take_system"][1], default=True,
        update=_toggle_update("take_system"))
    use_object_tags: BoolProperty(
        name=_INFO["object_tags"][0], description=_INFO["object_tags"][1], default=True,
        update=_toggle_update("object_tags"))
    use_visual_parameter_linker: BoolProperty(
        name=_INFO["visual_parameter_linker"][0], description=_INFO["visual_parameter_linker"][1], default=True,
        update=_toggle_update("visual_parameter_linker"))
    use_ae_3d_bridge: BoolProperty(
        name=_INFO["ae_3d_bridge"][0], description=_INFO["ae_3d_bridge"][1], default=True,
        update=_toggle_update("ae_3d_bridge"))

    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="Tools", icon="TOOL_SETTINGS")
        for key, label, _desc, icon, tab in MODULES:
            row = box.row(align=True)
            row.prop(self, f"use_{key}", text=label, icon=icon)
            sub = row.row()
            sub.alignment = "RIGHT"
            if key in _errors:
                sub.alert = True
                sub.label(text="Failed to load", icon="ERROR")
            elif key in _loaded:
                sub.label(text=f"in {tab}", icon="CHECKMARK")
            else:
                sub.label(text="Off")
            if key in _errors:
                col = box.column(align=True)
                col.alert = True
                for line in _errors[key].strip().splitlines()[-3:]:
                    col.label(text=line.strip())

        box = layout.box()
        box.label(text="Presets", icon="PRESET")
        box.prop(self, "presets_folder", text="Folder")
        try:
            from . import paths
            box.label(text=paths.root(), icon="FILE_FOLDER")
        except Exception:
            pass

        _draw_shortcuts(layout.box(), context)
        gt_updates.draw_preferences(layout)  # update-popup
        links.guide_button(layout)
        links.help_button(layout)


# ---------------------------------------------------------------------------
# Pie menu and shortcut
# ---------------------------------------------------------------------------

def _has(category, name):
    group = getattr(bpy.ops, category, None)
    try:
        getattr(group, name).get_rna_type()
        return True
    except (AttributeError, KeyError):
        return False


class MOTIONFORGE_OT_OpenPreferences(bpy.types.Operator):
    bl_idname = "motion_forge.open_preferences"
    bl_label = "Mograph Gen Preferences"
    bl_description = "Turn tools on or off, change shortcuts and the presets folder"

    def execute(self, context):
        try:
            bpy.ops.preferences.addon_show(module=__package__)
        except RuntimeError:
            bpy.ops.screen.userpref_show()
        return {"FINISHED"}


class MOTIONFORGE_MT_Pie(bpy.types.Menu):
    bl_label = "Mograph Gen"
    bl_idname = "MOTIONFORGE_MT_pie"

    def draw(self, _context):
        pie = self.layout.menu_pie()
        # Pie order: West, East, South, North, North-West, North-East, South-West, South-East
        slots = (
            ("procedural_cloner", "create_cloner", "Cloner", "MOD_ARRAY", {}),
            ("procedural_fracture", "shatter_mesh", "Fracture", "MOD_EXPLODE", {}),
            ("take_system", "add_take", "Add Take", "RENDER_ANIMATION", {}),
            ("mograph_in_out", "apply", "Pop In", "FULLSCREEN_ENTER", {"style": "POP", "when": "IN"}),
            ("deformers", "add", "Bend", "MOD_SIMPLEDEFORM", {"kind": "BEND"}),
            ("mograph_trails", "add", "Tracer", "CURVE_PATH", {"kind": "TRACER"}),
            ("mograph_loop", "make", "Perfect Loop", "FILE_REFRESH", {"scope": "SCENE"}),
            ("ae_3d_bridge", "export_jsx", "Export to After Effects", "EXPORT", {}),
        )
        for category, name, label, icon, values in slots:
            if not _has(category, name):
                pie.separator()
                continue
            op = pie.operator(f"{category}.{name}", text=label, icon=icon)
            for key, value in values.items():
                setattr(op, key, value)


_keymaps = []


_UI_CLASSES = (
    MOTIONFORGE_OT_OpenPreferences,
    MOTIONFORGE_MT_Pie,
)


def register():
    from . import starters
    bpy.utils.register_class(MOTIONFORGE_AP_Preferences)
    settings.register()
    later.register()
    for cls in _UI_CLASSES + starters.CLASSES:
        bpy.utils.register_class(cls)

    prefs = _prefs()
    for key, *_ in MODULES:
        if prefs is None or getattr(prefs, f"use_{key}"):
            _enable(key)
    ui.register(tool)

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:
        km = kc.keymaps.new(name="Object Mode", space_type="EMPTY")
        kmi = km.keymap_items.new("wm.call_menu_pie", "M", "PRESS", shift=True, alt=True)
        kmi.properties.name = MOTIONFORGE_MT_Pie.bl_idname
        _keymaps.append((km, kmi))
    gt_updates.register(__package__)  # update-popup (keep last)


def unregister():
    gt_updates.unregister()  # update-popup (keep first)
    from . import starters
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    ui.unregister()
    title_buttons.unregister()
    for key, *_ in reversed(MODULES):
        _disable(key)
    _errors.clear()
    for cls in reversed(_UI_CLASSES + starters.CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
    later.unregister()
    settings.unregister()
    bpy.utils.unregister_class(MOTIONFORGE_AP_Preferences)
