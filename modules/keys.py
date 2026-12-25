# SPDX-License-Identifier: GPL-2.0-or-later
"""Small helpers for keyframes, shared by the tools. Works with the old actions of
Blender 4.2 and the layered ones of 4.4 and later."""

import bpy
import numpy as np
from mathutils import Matrix, Quaternion

NUMBER, TURN, SIZE, OFFSET = "mf_clone", "mf_clone_turn", "mf_clone_size", "mf_clone_offset"      # see deformers/nodes.py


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


def own(obj):
    """Linked copies (Alt+D) share one action. Before we write to it, this object gets an action of its own."""
    ad = obj.animation_data
    action = ad.action if ad else None
    if action is None or action.library is None and action.users - action.use_fake_user < 2:
        return
    slot = getattr(ad, "action_slot", None)

    def shares(other):
        """Another object with these very curves. (Its data can use another slot of the same action.)"""
        if other == obj or not isinstance(other, bpy.types.Object):
            return False
        there = other.animation_data
        return there is None or there.action != action or getattr(there.action_slot, "handle", 0) == slot.handle if slot else True

    if action.library is not None or any(shares(o) for o in bpy.data.user_map(subset={action}).get(action, ())):
        name = slot.identifier if slot else ""
        ad.action = action.copy()
        if name:
            ad.action_slot = ad.action.slots.get(name) or ad.action_slot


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
    out = _melted_clones(cloner.evaluated_get(depsgraph))
    if out:
        return out
    for inst in depsgraph.object_instances:
        if inst.is_instance and inst.parent is not None and inst.parent.original == cloner:
            path = [v for v in inst.persistent_id if v != 0x7fffffff]
            out.setdefault(path[-1] if path else 0, inst.matrix_world.copy())
    return out


def _melted_clones(ev):
    """In front of a deformer the clones become one mesh. Every point still knows its clone (see deformers/nodes.py),
    so each clone is found again where the deformer moved and turned it."""
    mesh = ev.data if ev.type == "MESH" else None
    if mesh is None or NUMBER not in mesh.attributes:
        return {}
    n = len(mesh.vertices)

    def read(name, kind, width, dtype=np.float32):
        out = np.empty(n * width, dtype)
        mesh.attributes[name].data.foreach_get(kind, out)
        return out.reshape(n, width) if width > 1 else out
    try:
        ids, turns = read(NUMBER, "value", 1, np.int32), read(TURN, "value", 4)
        sizes, rest = read(SIZE, "vector", 3), read(OFFSET, "vector", 3)
        spots = np.empty(n * 3, np.float32)
        mesh.vertices.foreach_get("co", spots)
    except (KeyError, RuntimeError, TypeError):
        return {}
    numbers, first, at = np.unique(ids, return_index=True, return_inverse=True)
    at = at.reshape(-1)
    count = np.bincount(at)

    def mean(values):
        return np.stack([np.bincount(at, weights=column) for column in values.T], 1) / count[:, None]
    spots = spots.reshape(n, 3)
    middle, middle_rest = mean(spots), mean(rest)
    a, b = rest - middle_rest[at], spots - middle[at]
    spread = mean(np.stack([a[:, i] * b[:, k] for i in range(3) for k in range(3)], 1)).reshape(-1, 3, 3)
    u, s, vt = np.linalg.svd(spread)                        # the turn that fits best between the two shapes
    turned = np.swapaxes(vt, 1, 2)
    turned[:, :, 2] *= np.sign(np.linalg.det(turned @ np.swapaxes(u, 1, 2)))[:, None]
    turned = turned @ np.swapaxes(u, 1, 2)
    turned[s[:, 1] <= 1e-6 * s[:, 0]] = np.identity(3)      # a line, a point: any turn would fit
    places = middle - np.einsum("nij,nj->ni", turned, middle_rest)
    return {int(k): ev.matrix_world @ (Matrix.Translation(places[i]) @ Matrix(turned[i].tolist()).to_4x4()
                                       @ Matrix.LocRotScale(None, Quaternion(turns[first[i]].tolist()), sizes[first[i]].tolist()))
            for i, k in enumerate(numbers)}
