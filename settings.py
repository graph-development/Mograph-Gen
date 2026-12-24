# SPDX-License-Identifier: GPL-2.0-or-later
"""What the Mograph Gen panel remembers in each scene."""

import bpy
from bpy.props import BoolProperty, EnumProperty, PointerProperty

TABS = (
    ("CLONE", "Clone", "Make many copies and arrange them", 0),
    ("ANIMATE", "Animate", "In and Out, deformers, fracture, trails and loops", 1),
    ("SCENE", "Scene", "Tags, takes and sliders", 2),
    ("EXPORT", "Export", "Send the scene to After Effects", 3),
)


class MOGRAPHGEN_PG_Settings(bpy.types.PropertyGroup):
    tab: EnumProperty(name="Tab", items=TABS, options={"SKIP_SAVE"})
    auto_subdivide: BoolProperty(
        name="Auto Subdivide", default=True, options=set(),
        description="Cut a simple mesh fine enough when a deformer is added, so that even a plain cube bends well")
    in_out_when: EnumProperty(name="Animate", options=set(), items=(
        ("IN", "In", "Appear, starting at the current frame", 0),
        ("OUT", "Out", "Leave, gone at the last frame of the scene", 1),
        ("BOTH", "Both", "Appear at the first frame and be gone at the last one", 2)))


def register():
    bpy.utils.register_class(MOGRAPHGEN_PG_Settings)
    bpy.types.Scene.mograph_gen = PointerProperty(type=MOGRAPHGEN_PG_Settings)


def unregister():
    if hasattr(bpy.types.Scene, "mograph_gen"):
        del bpy.types.Scene.mograph_gen
    if MOGRAPHGEN_PG_Settings.is_registered:
        bpy.utils.unregister_class(MOGRAPHGEN_PG_Settings)
