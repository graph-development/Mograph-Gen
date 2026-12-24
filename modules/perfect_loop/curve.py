# SPDX-License-Identifier: GPL-2.0-or-later
"""The curve math of Perfect Loop. A curve is worked on as a plain list of keys and written back at the end."""

SMALL = 1e-4
EASED = {"SINE", "QUAD", "CUBIC", "QUART", "QUINT", "EXPO", "CIRC", "BACK", "BOUNCE", "ELASTIC"}
OUTSIDE = {"BACK", "BOUNCE", "ELASTIC"}           # their automatic easing is "out", the others' is "in"


class Key:
    __slots__ = ("co", "left", "right", "kind", "easing", "back", "amplitude", "period")

    def __init__(self, x, y, kind="BEZIER"):
        self.co, self.left, self.right, self.kind = (x, y), (x, y), (x, y), kind
        self.easing, self.back, self.amplitude, self.period = "AUTO", 1.70158, 0.8, 4.1


def read(fc):
    out = []
    for p in fc.keyframe_points:
        k = Key(*p.co, p.interpolation)
        k.left, k.right = tuple(p.handle_left), tuple(p.handle_right)
        k.easing, k.back, k.amplitude, k.period = p.easing, p.back, p.amplitude, p.period
        out.append(k)
    return out


def write(fc, keys, offset=False):
    points = fc.keyframe_points
    points.clear()
    points.add(len(keys))
    for p, k in zip(points, keys):
        p.co = k.co
        p.interpolation, p.easing = k.kind, k.easing
        p.back, p.amplitude, p.period = k.back, k.amplitude, k.period
        p.handle_left_type = p.handle_right_type = "FREE"
        p.handle_left, p.handle_right = k.left, k.right
    for mod in list(fc.modifiers):
        fc.modifiers.remove(mod)
    cycle = fc.modifiers.new("CYCLES")
    cycle.mode_before = cycle.mode_after = "REPEAT_OFFSET" if offset else "REPEAT"
    fc.update()


def _mix(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _split(a, b, x, y):
    """A new key at x on the piece between two Bezier keys. The curve keeps its shape."""
    p0, p1, p2, p3 = a.co, a.right, b.left, b.co
    length = p3[0] - p0[0]
    first, second = abs(p1[0] - p0[0]), abs(p3[0] - p2[0])
    if first + second > length:                                    # Blender shortens handles that overlap
        part = length / (first + second)
        p1, p2 = _mix(p0, p1, part), _mix(p3, p2, part)
    low, high = 0.0, 1.0
    for _ in range(50):
        t = (low + high) / 2
        q = _mix(_mix(_mix(p0, p1, t), _mix(p1, p2, t), t), _mix(_mix(p1, p2, t), _mix(p2, p3, t), t), t)
        low, high = (t, high) if q[0] < x else (low, t)
    a1, m, b2 = _mix(p0, p1, t), _mix(p1, p2, t), _mix(p2, p3, t)
    new = Key(x, y)
    new.left, new.right = _mix(a1, m, t), _mix(m, b2, t)
    a.right, b.left = a1, b2
    return new


def cut(keys, value, start, end):
    """Keys from start to end only, with a key exactly on both. `value(x)` reads the untouched curve."""
    keys = list(keys)
    for x in (start, end):
        if any(abs(k.co[0] - x) < SMALL for k in keys):
            continue
        after = next((i for i, k in enumerate(keys) if k.co[0] > x), len(keys))
        if after in (0, len(keys)):                                # outside of the keys: straight on
            keys.insert(after, Key(x, value(x), "LINEAR"))
            if after:
                keys[after - 1].kind = "LINEAR"
            continue
        a, b = keys[after - 1], keys[after]
        if a.kind == "BEZIER":
            new = [_split(a, b, x, value(x))]
        elif a.kind in EASED:                                      # these cannot be split, so every frame gets a key
            frames = [f for f in range(int(a.co[0]) + 1, int(b.co[0]) + 1) if a.co[0] + SMALL < f < b.co[0] - SMALL]
            new = [Key(f, value(f), "LINEAR") for f in sorted(set(frames) | {x})]
            a.kind = "LINEAR"
        else:
            new = [Key(x, value(x), a.kind)]
        keys[after:after] = new
    return [k for k in keys if start - SMALL <= k.co[0] <= end + SMALL]


def sampled(value, start, end):
    return [Key(x, value(x), "LINEAR") for x in range(start, end + 1)]


def smooth(keys, value, start, end, back, target, low, high):
    """Leave the curve `back` frames before the end and arrive at the target with the speed of the start."""
    turn = end - back
    tail = cut(keys, value, start, turn)
    h = 0.02
    leave = 0.0 if len(tail) > 1 and tail[-2].kind == "CONSTANT" else (value(turn) - value(turn - h)) / h
    arrive = 0.0 if tail[0].kind == "CONSTANT" else (value(start + h) - value(start)) / h
    last, goal = tail[-1], Key(end, target)
    limit = (min(low, target), max(high, target))
    last.kind = "BEZIER"
    last.right = (turn + back / 3, min(limit[1], max(limit[0], last.co[1] + leave * back / 3)))
    goal.left = (end - back / 3, min(limit[1], max(limit[0], target - arrive * back / 3)))
    return tail + [goal]


def stretch_last(keys, end, target):
    """The last key repeats the first one: move it one frame on, so that frame is not shown twice."""
    last = keys[-1]
    dx, dy = end - last.co[0], target - last.co[1]
    last.co = (end, target)
    last.left = (last.left[0] + dx, last.left[1] + dy)
    return keys


def mirrored(keys, start, middle, end):
    """The same curve in half the time, then backwards."""
    part = (middle - start) / max(SMALL, keys[-1].co[0] - start)

    def there(p):
        return (start + (p[0] - start) * part, p[1])

    def back(p):
        return (end - (p[0] - start) * part, p[1])
    flip = {"EASE_IN": "EASE_OUT", "EASE_OUT": "EASE_IN", "EASE_IN_OUT": "EASE_IN_OUT"}
    first, second = [], []
    for i, k in enumerate(keys):
        n = Key(*there(k.co), k.kind)
        n.left, n.right = there(k.left), there(k.right)
        n.easing, n.back, n.amplitude, n.period = k.easing, k.back, k.amplitude, k.period
        first.append(n)
        m = Key(*back(k.co), "LINEAR")
        m.left, m.right = back(k.right), back(k.left)
        if i:                                                      # the piece in front of this key is played after it now
            p = keys[i - 1]
            m.kind, m.back, m.amplitude, m.period = p.kind, p.back, p.amplitude, p.period
            m.easing = flip[("EASE_OUT" if p.kind in OUTSIDE else "EASE_IN") if p.easing == "AUTO" else p.easing]
        second.append(m)
    second.reverse()
    turn = first.pop()
    second[0].left = turn.left
    return first + second
