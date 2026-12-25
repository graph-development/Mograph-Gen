# SPDX-License-Identifier: GPL-2.0-or-later
"""Starter scenes: small, ready-to-play examples of each tool.

Every starter is built in a new scene, so the user's own scene is never touched.
"""

import math

import bpy
from bpy.props import EnumProperty
from bpy.types import Menu, Operator


def _op(category, name):
    """An operator from a Mograph Gen tool, or None when that tool is switched off."""
    group = getattr(bpy.ops, category, None)
    if group is None:
        return None
    op = getattr(group, name, None)
    try:
        op.get_rna_type()
    except (AttributeError, KeyError):
        return None
    return op


def _select_only(context, *objs):
    for o in context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        context.view_layer.objects.active = objs[-1]


def _camera(context, location, look_at=(0.0, 0.0, 0.0), lens=50.0):
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.lens = lens
    context.collection.objects.link(cam)
    cam.location = location
    direction = cam.location - __import__("mathutils").Vector(look_at)
    cam.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    context.scene.camera = cam
    return cam


def _sun(context, energy=3.0, rotation=(0.8, 0.2, 0.6)):
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = energy
    sun.rotation_euler = rotation
    context.collection.objects.link(sun)
    return sun


def _material(name, color, roughness=0.4):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def _key(obj, path, frame, value):
    setattr(obj, path, value)
    obj.keyframe_insert(path, frame=frame)


ORANGE = (0.93, 0.31, 0.15)
PEACH = (0.98, 0.78, 0.68)


# -- Starters -----------------------------------------------------------------

def starter_cloner(context):
    from .modules import procedural_cloner as pc

    bpy.ops.mesh.primitive_cube_add(size=0.6, location=(0, 0, 0))
    src = context.active_object
    src.data.materials.append(_material("Clone Orange", ORANGE))
    bpy.ops.procedural_cloner.create_cloner()
    cloner = context.active_object
    cloner.procedural_cloner.mode = "GRID"
    mod = pc.get_cloner_modifier(cloner)
    pc.set_input(mod, "Grid Count X", 9)
    pc.set_input(mod, "Grid Count Y", 9)
    pc.set_input(mod, "Grid Spacing", (0.8, 0.8, 0.8))
    pc.set_input(mod, "Effector Position", (0.0, 0.0, 1.2))
    pc.set_input(mod, "Effector Scale", (0.5, 0.5, 0.5))
    _op("procedural_cloner", "field_action")(action="ADD", shape="SPHERE")
    gizmo = context.active_object
    pc.set_input(mod, "Falloff Radius", 3.0)
    _key(gizmo, "location", 1, (-5.0, -2.0, 0.0))
    _key(gizmo, "location", 120, (5.0, 2.0, 0.0))
    pc.set_input(mod, "Random Enable", True)
    pc.set_input(mod, "Random Use Falloff", True)
    _camera(context, (9.0, -9.0, 7.0), lens=40)
    _sun(context)
    _select_only(context, cloner)
    return "Play the timeline: the field moves across the grid"


def starter_fracture(context):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=1.5)
    ball = context.active_object
    ball.data.materials.append(_material("Shell", PEACH))
    ball.procedural_fracture.piece_count = 40
    bpy.ops.procedural_fracture.shatter_mesh()
    frac = context.active_object
    _op("procedural_fracture", "add_falloff_gizmo")()
    gizmo = context.active_object
    frac.procedural_fracture.falloff_radius = 2.0
    _key(gizmo, "location", 1, (0.0, 0.0, -4.0))
    _key(gizmo, "location", 120, (0.0, 0.0, 4.0))
    _camera(context, (7.0, -7.0, 4.0), lens=45)
    _sun(context)
    _select_only(context, frac)
    return "Play the timeline: the gizmo blasts the chunks as it passes"


def starter_product(context):
    rig = _op("motion_camera_rig", "create_rig")
    light = _op("studio_light_rig", "spawn_light")
    context.scene.render.engine = "CYCLES"
    bpy.ops.mesh.primitive_plane_add(size=30)
    floor = context.active_object
    floor.data.materials.append(_material("Floor", (0.05, 0.05, 0.06), 0.6))
    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, radius=1, location=(0, 0, 1))
    hero = context.active_object
    bpy.ops.object.shade_smooth()
    hero.data.materials.append(_material("Hero", ORANGE, 0.25))
    _select_only(context, hero)
    light(preset="SOFTBOX")
    _select_only(context, hero)
    light(preset="STRIP_RIM")
    rim = context.active_object
    rim.location = (-2.5, 2.5, 2.0)
    _select_only(context, hero)
    rig()
    cam = context.active_object
    cfg = cam.motion_cam_rig
    cfg.boom_distance = 6.0
    cfg.crane_height = 1.0
    cfg.orbit_pitch = math.radians(75)
    cfg.keyframe_insert("orbit_yaw", frame=1)
    cfg.orbit_yaw = math.radians(60)
    cfg.keyframe_insert("orbit_yaw", frame=120)
    cfg.enable_target_track = True
    _select_only(context, cam)
    return "A product turntable: camera rig orbit plus softbox and rim light (Cycles)"


def starter_takes(context):
    add = bpy.ops.take_system.add_take
    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, radius=1, location=(0, 0, 1))
    bpy.ops.object.shade_smooth()
    hero = context.active_object
    bpy.ops.mesh.primitive_plane_add(size=20)
    sun = _sun(context, 4.0)
    lamp = bpy.data.objects.new("Lamp", bpy.data.lights.new("Lamp", "POINT"))
    lamp.data.energy = 300
    lamp.location = (2, -2, 3)
    context.collection.objects.link(lamp)
    wide = _camera(context, (8, -8, 5), (0, 0, 1), lens=35)
    wide.name = "Wide"
    close = _camera(context, (2.5, -2.5, 1.6), (0, 0, 1), lens=85)
    close.name = "Close"
    settings = context.scene.take_system
    plans = (("Day Wide", wide, 4.0, 0.0), ("Night Close", close, 0.2, 800.0), ("Day Close", close, 4.0, 0.0))
    for name, cam, sun_power, lamp_power in plans:
        add()
        take = settings.takes[settings.active_index]
        take.name = name
        take.override_camera = True
        take.camera = cam
        _select_only(context, sun, lamp)
        _op("take_system", "add_selected_lights")()
        for item in take.light_overrides:
            item.override_energy = True
            item.energy = sun_power if item.obj == sun else lamp_power
    settings.active_index = 0
    _select_only(context, hero)
    return "Three Takes: click one in the Scene tab to switch camera and lighting"


def _grid(context, color, count=(7, 7), size=0.6):
    from .modules import procedural_cloner as pc
    bpy.ops.mesh.primitive_cube_add(size=size)
    context.active_object.data.materials.append(_material("Clone Color", color))
    bpy.ops.procedural_cloner.create_cloner()
    cloner = context.active_object
    cloner.procedural_cloner.mode = "GRID"
    mod = pc.get_cloner_modifier(cloner)
    for axis, n in zip("XY", count):
        pc.set_input(mod, f"Grid Count {axis}", n)
    pc.set_input(mod, "Grid Spacing", (size * 1.35,) * 3)
    return cloner


def starter_in_out(context):
    cloner = _grid(context, PEACH)
    context.view_layer.update()
    bpy.ops.mograph_in_out.apply(style="POP", when="BOTH")
    s = cloner.mograph_in_out
    s.order, s.stagger = "CENTER", 0.8
    context.scene.frame_set(14)                    # frame 1 is still empty
    _camera(context, (8.0, -8.0, 7.0), lens=45)
    _sun(context)
    _select_only(context, cloner)
    return "Play the timeline: the clones pop in from the center and leave again"


def starter_bend(context):
    from .modules import procedural_cloner as pc
    bpy.ops.mesh.primitive_cube_add(size=1)
    bar = context.active_object
    for v in bar.data.vertices:
        v.co.x, v.co.y, v.co.z = v.co.x * 0.7, v.co.y * 0.7, v.co.z * 5
    bar.data.materials.append(_material("Bar", ORANGE))
    context.view_layer.update()
    bpy.ops.deformers.add(kind="BEND")
    mod = bar.modifiers["MF Bend"]
    holder, prop = pc._input_holder(mod, pc._ident(mod.node_group, "Angle"))
    for frame, angle in ((1, 0.0), (60, 180.0), (120, 0.0)):
        pc.set_input(mod, "Angle", math.radians(angle))
        holder.keyframe_insert(prop, frame=frame)
    _camera(context, (0.0, -14.0, 1.5), lens=50)
    _sun(context)
    _select_only(context, bar)
    return "Play the timeline: a plain cube bends smoothly, Auto Subdivide does the cutting"


def starter_loop(context):
    balls = []
    for k, color in enumerate((ORANGE, PEACH)):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.35)
        bpy.ops.object.shade_smooth()
        ball = context.active_object
        ball.data.materials.append(_material("Ball", color))
        for i, (x, y, z) in enumerate(((-3, 0, 0), (0, 2, 1.6), (3, 0, 0), (0, -2, -1.6))):
            _key(ball, "location", 1 + i * 30, (x, y, z) if k == 0 else (-x, -y, z))
        balls.append(ball)
    for ball in balls:
        _select_only(context, ball)
        bpy.ops.mograph_trails.add(kind="TRACER")
        bpy.ops.mograph_trails.add(kind="ECHO")
    bpy.ops.mograph_loop.make(scope="SCENE")
    _camera(context, (7.0, -9.0, 5.0), lens=45)
    _sun(context)
    _select_only(context, balls[0])
    return "Play the timeline: two balls with trails, looping with no jump"


STARTERS = (
    ("CLONER", "Cloner + Field", "Grid cloner with a moving field", "MOD_ARRAY", starter_cloner),
    ("IN_OUT", "Pop In and Out", "Clones that pop in from the center and leave again", "ACTION", starter_in_out),
    ("BEND", "Bending Bar", "A plain cube that bends smoothly", "MOD_SIMPLEDEFORM", starter_bend),
    ("LOOP", "Endless Trails", "Two moving balls with trails, in a perfect loop", "FILE_REFRESH", starter_loop),
    ("FRACTURE", "Fracture Blast", "Shattered sphere with a gizmo passing through", "MOD_EXPLODE", starter_fracture),
    ("PRODUCT", "Product Turntable", "Camera rig orbit with softbox and rim light", "CAMERA_DATA", starter_product),
    ("TAKES", "Takes Demo", "Three Takes with different cameras and lighting", "RENDER_ANIMATION", starter_takes),
)


# What a starter works with, and what to say when it is switched off.
NEEDS = {
    "CLONER": ("Turn on Cloner in Preferences first", ("procedural_cloner", "create_cloner")),
    "IN_OUT": ("Turn on Cloner and In and Out in Preferences first", ("mograph_in_out", "apply"), ("procedural_cloner", "create_cloner")),
    "BEND": ("Turn on Deformers in Preferences first", ("deformers", "add")),
    "LOOP": ("Turn on Trails and Perfect Loop in Preferences first", ("mograph_trails", "add"), ("mograph_loop", "make")),
    "FRACTURE": ("Turn on Fracture in Preferences first", ("procedural_fracture", "shatter_mesh")),
    "PRODUCT": ("This scene needs the Camera Gen and Light Gen add-ons", ("motion_camera_rig", "create_rig"), ("studio_light_rig", "spawn_light")),
    "TAKES": ("Turn on Takes in Preferences first", ("take_system", "add_take")),
}


def _missing(key):
    """Why this starter cannot be built now, or nothing."""
    message, *tools = NEEDS[key]
    return message if any(_op(*tool) is None for tool in tools) else ""


class MOTIONFORGE_OT_StarterScene(Operator):
    bl_idname = "motion_forge.starter_scene"
    bl_label = "Starter Scene"
    bl_description = "Build a small example in a new scene (your current scene is left as it is)"
    bl_options = {"REGISTER", "UNDO"}

    starter: EnumProperty(
        name="Starter",
        items=[(k, label, desc, icon, i) for i, (k, label, desc, icon, _fn) in enumerate(STARTERS)],
    )

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        key, label, _desc, _icon, build = next(s for s in STARTERS if s[0] == self.starter)
        missing = _missing(key)
        if missing:
            self.report({"WARNING"}, missing)
            return {"CANCELLED"}
        scene = bpy.data.scenes.new(f"Starter - {label}")
        scene.frame_start, scene.frame_end = 1, 120
        scene.world = bpy.data.worlds.new(f"{label} World")
        scene.world.color = (0.02, 0.02, 0.025)
        if context.window is not None:
            context.window.scene = scene
            message = build(bpy.context)
        else:
            layer = scene.view_layers[0]
            with context.temp_override(scene=scene, view_layer=layer, collection=scene.collection):
                message = build(bpy.context)
        self.report({"INFO"}, f"{label}: {message}")
        return {"FINISHED"}


class MOTIONFORGE_MT_Starters(Menu):
    bl_label = "Starter Scenes"
    bl_idname = "MOTIONFORGE_MT_starters"

    def draw(self, _context):
        layout = self.layout
        for key, label, _desc, icon, _fn in STARTERS:
            if key == "PRODUCT" and _missing(key):
                continue  # needs the rig from Camera Gen and the lights from Light Gen
            layout.operator("motion_forge.starter_scene", text=label, icon=icon).starter = key


CLASSES = (MOTIONFORGE_OT_StarterScene, MOTIONFORGE_MT_Starters)
