# SPDX-License-Identifier: GPL-2.0-or-later
"""Small helpers for keyframes, shared by the tools. Works with the old actions of
Blender 4.2 and the layered ones of 4.4 and later."""


def curves(id_data):
    """The F-Curves that animate this data-block (an empty list when there are none)."""
    ad = getattr(id_data, "animation_data", None)
    action = ad.action if ad else None
    if action is None:
        return []
    if hasattr(action, "layers"):
        slot = ad.action_slot
        for layer in action.layers:
            for strip in layer.strips:
                bag = strip.channelbag(slot) if slot else None
                if bag is not None:
                    return bag.fcurves
        return []
    return action.fcurves


def drop(id_data, *paths):
    """Remove the curves of these properties."""
    found = curves(id_data)
    for fc in [fc for fc in found if fc.data_path in paths]:
        found.remove(fc)


def write(id_data, path, index, keys):
    """Replace one curve. keys: (frame, value, interpolation, easing, overshoot)."""
    found = curves(id_data)
    for fc in [fc for fc in found if fc.data_path == path and fc.array_index == index]:
        found.remove(fc)
    many = hasattr(id_data.path_resolve(path), "__len__")
    id_data.keyframe_insert(path, index=index if many else -1, frame=keys[0][0])
    fc = next(fc for fc in curves(id_data) if fc.data_path == path and fc.array_index == index)
    fc.keyframe_points.clear()
    for frame, value, kind, easing, back in keys:
        k = fc.keyframe_points.insert(frame, value, options={"FAST"})
        k.interpolation, k.easing, k.back = kind, easing, back
    fc.update()
    return fc


def refresh(id_data):
    """Make Blender read changed keys again at this frame."""
    id_data.update_tag(refresh={"OBJECT", "DATA", "TIME"} if id_data.id_type == "OBJECT" else set())


def clones_of(depsgraph, cloner):
    """{clone number: world matrix} of a Cloner at this moment."""
    out = {}
    for inst in depsgraph.object_instances:
        if inst.is_instance and inst.parent is not None and inst.parent.original == cloner:
            path = [v for v in inst.persistent_id if v != 0x7fffffff]
            out.setdefault(path[-1] if path else 0, inst.matrix_world.copy())
    return out
