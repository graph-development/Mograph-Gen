# SPDX-License-Identifier: GPL-2.0-or-later
"""A tool hides the object it works from: the source of a cloner, the mesh that was broken.
When nothing uses that object any more, you see it again. An object that you hid yourself stays hidden.

A tool keeps what it hid in its own settings of the hidden object (the property "before")."""

from contextlib import contextmanager

import bpy

TOOLS = ("procedural_cloner", "procedural_fracture")
FREE = -1                                   # not hidden by this tool
_seen = {}


def _state(ob):
    return ob.hide_viewport + 2 * ob.hide_render


def _set(ob, state):
    for name, value in (("hide_viewport", bool(state & 1)), ("hide_render", bool(state & 2))):
        if getattr(ob, name) != value:
            setattr(ob, name, value)


def _others(ob):
    """How the object looked before the first tool hid it, or None while no tool hides it."""
    found = [g.before for g in (getattr(ob, tool, None) for tool in TOOLS) if g is not None and g.before != FREE]
    return found[0] if found else None


def is_hidden(ob, tool):
    return getattr(ob, tool).before != FREE


def hide(ob, tool):
    group, before = getattr(ob, tool), _others(ob)
    if group.before == FREE and (before is not None or _state(ob) != 3):
        group.before = _state(ob) if before is None else before
    _set(ob, 3)


def show(ob):
    """You asked to see it."""
    for tool in TOOLS:
        group = getattr(ob, tool, None)
        if group is not None and group.before != FREE:
            group.before = FREE
    _set(ob, 0)


def forget(ob, tool):
    """Leave it as it is, for good."""
    group = getattr(ob, tool)
    if group.before != FREE:
        group.before = FREE


def release(ob, tool):
    """This tool does not need it any more."""
    before = getattr(ob, tool).before
    forget(ob, tool)
    if before != FREE and _others(ob) is None:
        _set(ob, before)


@contextmanager
def shown(ob, context):
    """Show it for a moment. Blender does not calculate the modifiers of an object that you cannot see."""
    top, was, eye, linked = context.scene.collection, ob.hide_viewport, False, False
    ob.hide_viewport = False
    try:
        context.view_layer.update()
        if not ob.visible_get():                            # in a hidden collection, or in none of this view layer
            if ob.name not in top.objects:
                top.objects.link(ob)
                linked = True
            context.view_layer.update()
            eye = ob.hide_get()
            if eye:
                ob.hide_set(False)
            context.view_layer.update()
        yield
    finally:
        if eye:
            ob.hide_set(True)
        if linked:
            top.objects.unlink(ob)
        ob.hide_viewport = was


def alive(ob):
    """An object that was deleted can stay in the file for a while, but it is in no collection."""
    return bool(ob.users_collection)


def lost(tool, scene, depsgraph):
    """Was an object deleted since the last time?"""
    if not (depsgraph.id_type_updated("COLLECTION") or depsgraph.id_type_updated("SCENE")):
        return False
    now, before = (len(bpy.data.objects), len(scene.objects)), _seen.get(tool)
    _seen[tool] = now
    return before is not None and (now[0] < before[0] or now[1] < before[1])


def release_unused(tool, used):
    """Show what the tool still hides although it is not one of the used objects any more."""
    for ob in list(bpy.data.objects):
        if ob.library is None and is_hidden(ob, tool) and ob not in used:
            release(ob, tool)
