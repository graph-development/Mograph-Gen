# SPDX-License-Identifier: GPL-2.0-or-later
"""One panel with four tabs. What people use every day is open, the rest is folded away."""

import bpy

from . import links, title_buttons
from . import gt_updates  # update-popup

CATEGORY = "Mograph Gen"
_tool = None                            # tool(key) -> the module, or None while it is switched off


def fold(layout, idname, title, icon="NONE", closed=True):
    """A section that folds. Returns its body, or None while it is closed."""
    header, body = layout.panel("mograph_gen_" + idname, default_closed=closed)
    header.label(text=title, icon=icon)
    return body


def _part(layout, context, key, title, icon, closed=True):
    module = _tool(key)
    if module is not None:
        body = fold(layout, key, title, icon, closed)
        if body:
            module.draw(body, context, fold)


def _nothing(layout, keys):
    if not any(_tool(k) for k in keys):
        layout.label(text="These tools are switched off", icon="INFO")
        layout.operator("motion_forge.open_preferences", text="Preferences", icon="PREFERENCES")


def draw_clone(layout, context):
    module = _tool("procedural_cloner")
    if module:
        module.draw(layout, context, fold)
    _nothing(layout, ("procedural_cloner",))


def draw_animate(layout, context):
    _part(layout, context, "in_out", "In and Out", "ACTION", closed=False)
    _part(layout, context, "auto_motion", "Auto Motion", "FORCE_HARMONIC", closed=False)
    _part(layout, context, "deformers", "Deformers", "MOD_SIMPLEDEFORM", closed=False)
    _part(layout, context, "trails", "Trails", "CURVE_PATH")
    _part(layout, context, "procedural_fracture", "Fracture", "MOD_EXPLODE")
    _part(layout, context, "perfect_loop", "Perfect Loop", "FILE_REFRESH")
    _nothing(layout, ("in_out", "auto_motion", "deformers", "trails", "procedural_fracture", "perfect_loop"))


def draw_scene(layout, context):
    _part(layout, context, "take_system", "Takes", "RENDER_ANIMATION", closed=False)
    _part(layout, context, "object_tags", "Object Tags", "BOOKMARKS")
    _part(layout, context, "visual_parameter_linker", "Sliders & Parameter Linker", "NODETREE")
    _nothing(layout, ("take_system", "object_tags", "visual_parameter_linker"))


def draw_export(layout, context):
    module = _tool("ae_3d_bridge")
    if module:
        module.draw(layout, context, fold)
    _nothing(layout, ("ae_3d_bridge",))


class MOGRAPHGEN_PT_main(bpy.types.Panel):
    bl_label = CATEGORY
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    def draw_header_preset(self, _context):
        row = self.layout.row(align=True)
        row.menu("MOTIONFORGE_MT_starters", text="", icon="FILE_NEW")
        row.operator("motion_forge.open_preferences", text="", icon="PREFERENCES", emboss=False)
        title_buttons.draw(row, links.HELP_URL, links.GUIDE_URL)

    def draw(self, context):
        layout, settings = self.layout, context.scene.mograph_gen
        gt_updates.draw_notice(layout)  # update-popup
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.prop(settings, "tab", expand=True)
        {"CLONE": draw_clone, "ANIMATE": draw_animate, "SCENE": draw_scene, "EXPORT": draw_export}[settings.tab](layout, context)


def register(tool):
    global _tool
    _tool = tool
    bpy.utils.register_class(MOGRAPHGEN_PT_main)


def unregister():
    if MOGRAPHGEN_PT_main.is_registered:
        bpy.utils.unregister_class(MOGRAPHGEN_PT_main)
