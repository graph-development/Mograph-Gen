# SPDX-License-Identifier: GPL-2.0-or-later
"""The cloner is made of small node groups, one for every step.

Blender checks a whole node tree again after every new node and every new link. In one big tree
that took six seconds, in many small ones it takes less than one. All cloner trees of a file
share these groups. Their names start with a dot, so they are not in the way in the Add menu.
"""

import bpy

KEY = "mf_cloner_part"                      # which step a group is, and of which version
OLD = "old"
SOCKETS = {"VALUE": "NodeSocketFloat", "INT": "NodeSocketInt", "BOOLEAN": "NodeSocketBool", "VECTOR": "NodeSocketVector",
           "ROTATION": "NodeSocketRotation", "STRING": "NodeSocketString", "RGBA": "NodeSocketColor", "OBJECT": "NodeSocketObject",
           "IMAGE": "NodeSocketImage", "COLLECTION": "NodeSocketCollection", "MATERIAL": "NodeSocketMaterial",
           "GEOMETRY": "NodeSocketGeometry"}


def _own():
    """The steps in this file. A linked group could be gone tomorrow, so it is never used."""
    return [nt for nt in bpy.data.node_groups if nt.library is None and nt.override_library is None and KEY in nt]


def add(b, I, name, make, loc=(0, 0), **given):
    """Put one step into the tree of b and return its result (or a list of results).

    make(b, I, **given) builds the nodes of the step, the first time only. I(name) is a setting of
    the cloner; given are the sockets of other steps that this one works with."""
    from . import TREE_VERSION
    key = f"{name} {TREE_VERSION}"
    group = next((nt for nt in _own() if nt[KEY] == key), None) or _make(b, I, name, key, make, given)
    nd = b.node("GeometryNodeGroup", loc, node_tree=group, label=name)
    for sock in nd.inputs:
        b.feed(sock, given[sock.name] if sock.name in given else I(sock.name))
    return nd.outputs[0] if len(nd.outputs) == 1 else list(nd.outputs)


def _make(b, I, name, key, make, given):
    nt = bpy.data.node_groups.new(".Cloner " + name, "GeometryNodeTree")
    try:
        inner = type(b)(nt)
        g_in, g_out = inner.node("NodeGroupInput", (0, 0)), inner.node("NodeGroupOutput", (0, 0))

        def take(key, like):
            """An input of the step with this name. It is made when the step asks for it."""
            if key not in g_in.outputs:
                nt.interface.new_socket(name=key, in_out="INPUT", socket_type=SOCKETS[like.type])
            return g_in.outputs[key]

        result = make(inner, lambda key: take(key, I(key)), **{key: take(key, like) for key, like in given.items()})
        for i, sock in enumerate(result if isinstance(result, (tuple, list)) else (result,)):
            nt.interface.new_socket(name=f"Result {i + 1}" if i else "Result", in_out="OUTPUT", socket_type=SOCKETS[sock.type])
            inner.links.new(sock, g_out.inputs[i])
    except Exception:
        bpy.data.node_groups.remove(nt)
        raise
    others = [nd.location for nd in nt.nodes if nd not in (g_in, g_out)]
    if others:
        high = max(at.y for at in others)
        g_in.location = (min(at.x for at in others) - 300, high)
        g_out.location = (max(at.x for at in others) + 300, high)
    nt[KEY] = key
    return nt


def renew():
    """Build every step again the next time it is needed."""
    for nt in _own():
        nt[KEY] = OLD


def clean():
    """Throw away the steps that no cloner uses any more."""
    while unused := [nt for nt in _own() if nt.users == 0]:
        for nt in unused:
            bpy.data.node_groups.remove(nt)
