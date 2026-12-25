# SPDX-License-Identifier: GPL-2.0-or-later
"""Work that has to go through the whole timeline waits until a slider rests: recording trails, making a
Perfect Loop. What still has to be done is written down in the scene (the properties "waiting"), so undo,
saving and opening a file cannot lose it.

Also here: what has to be brought up to date when a file of an older version is opened."""

from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent

REST = 0.4                                  # seconds
_dragging = False
_updates = []


@contextmanager
def slider():
    """A setting was changed in the panel, and more changes may follow at once. Without a window nobody waits."""
    global _dragging
    before, _dragging = _dragging, not bpy.app.background
    try:
        yield
    finally:
        _dragging = before


def waits():
    return _dragging


def soon():
    if bpy.app.timers.is_registered(finish):
        bpy.app.timers.unregister(finish)
    bpy.app.timers.register(finish, first_interval=REST)


def _waiting(scene):
    loop = getattr(scene, "mograph_loop", None)
    return loop is not None and loop.waiting or any(
        o.mograph_trail.waiting for o in scene.objects if hasattr(o, "mograph_trail"))


def finish():
    """Do now what was waiting. As a timer it runs again after a render: the timeline must not move during one."""
    if bpy.app.is_job_running("RENDER"):
        return REST
    context = bpy.context
    if _waiting(context.scene):
        from . import perfect_loop, trails
        if hasattr(context.scene, "mograph_loop"):
            perfect_loop.finish(context)
        if hasattr(bpy.types.Object, "mograph_trail"):
            trails.finish(context)
    return None


@persistent
def _on_undo(*_args):
    if _waiting(bpy.context.scene):
        soon()


@persistent
def _on_save(*_args):
    finish()


_HANDLERS = (("undo_post", _on_undo), ("redo_post", _on_undo), ("load_post", _on_undo), ("save_pre", _on_save))


def register():
    for name, function in _HANDLERS:
        getattr(bpy.app.handlers, name).append(function)


def unregister():
    for name, function in _HANDLERS:
        if function in getattr(bpy.app.handlers, name):
            getattr(bpy.app.handlers, name).remove(function)
    if bpy.app.timers.is_registered(finish):
        bpy.app.timers.unregister(finish)


# ---------------------------------------------------------------- files of an older version

def add_update(function):
    """Run it for every file that is opened, and for the one that is open now."""
    _updates.append(function)
    bpy.app.handlers.load_post.append(persistent(function))
    bpy.app.timers.register(function, first_interval=0.1)


def remove_update(function):
    if function in _updates:
        _updates.remove(function)
    if function in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(function)
    if bpy.app.timers.is_registered(function):
        bpy.app.timers.unregister(function)


def update_all():
    """Something of an older version came in from another file."""
    for function in list(_updates):
        function()
