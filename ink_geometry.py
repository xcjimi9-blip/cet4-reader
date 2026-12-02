import math


class EraserSweep:
    """A circular eraser swept along one pointer movement."""

    def __init__(self, start, end, radius):
        self.start = start
        self.end = end
        self.radius = radius
        self.dx = end[0] - start[0]
        self.dy = end[1] - start[1]
        self.length = math.hypot(self.dx, self.dy)
        self.bounds = (min(start[0], end[0]) - radius, min(start[1], end[1]) - radius,
                       max(start[0], end[0]) + radius, max(start[1], end[1]) + radius)

    def contains(self, point):
        if point is None:
            return False
        x, y = point[0] - self.start[0], point[1] - self.start[1]
        factor = 0
        if self.length:
            factor = max(0, min(1, (x * self.dx + y * self.dy) / self.length ** 2))
        return (x - factor * self.dx) ** 2 + (y - factor * self.dy) ** 2 <= self.radius ** 2

    def interval(self, start, end):
        """Return the fraction of the ink segment inside the swept area, if any."""
        left, top, right, bottom = self.bounds
        if (max(start[0], end[0]) < left or min(start[0], end[0]) > right
                or max(start[1], end[1]) < top or min(start[1], end[1]) > bottom):
            return None
        vx, vy = end[0] - start[0], end[1] - start[1]
        length_squared = vx * vx + vy * vy
        if not length_squared:
            return (0, 1) if self.contains(start) else None

        intervals = []
        centers = (self.start, self.end) if self.length else (self.start,)
        for cx, cy in centers:
            x, y = start[0] - cx, start[1] - cy
            dot = x * vx + y * vy
            determinant = dot ** 2 - length_squared * (x * x + y * y - self.radius ** 2)
            if determinant >= 0:
                root = math.sqrt(determinant)
                lo = max(0, (-dot - root) / length_squared)
                hi = min(1, (-dot + root) / length_squared)
                if lo <= hi:
                    intervals.append((lo, hi))

        if self.length:
            # Between the two endpoint disks the sweep is a rotated rectangle.
            ux, uy = self.dx / self.length, self.dy / self.length
            x, y = start[0] - self.start[0], start[1] - self.start[1]
            lo, hi = 0, 1
            for position, velocity, lower, upper in (
                (x * ux + y * uy, vx * ux + vy * uy, 0, self.length),
                (y * ux - x * uy, vy * ux - vx * uy, -self.radius, self.radius),
            ):
                if abs(velocity) < 1e-9:
                    if lower <= position <= upper:
                        continue
                    break
                limits = sorted(((lower - position) / velocity, (upper - position) / velocity))
                lo, hi = max(lo, limits[0]), min(hi, limits[1])
            else:
                if lo <= hi:
                    intervals.append((lo, hi))

        if intervals:
            return min(lo for lo, _ in intervals), max(hi for _, hi in intervals)
        return None


def cut_path(path, project, anchor, sweep, distance_limit, whole):
    """Return surviving fragments, or None when the gesture missed this path."""
    previous = project(path[0])
    changed = sweep.contains(previous)
    if changed and whole:
        return []
    fragment = [] if changed else [path[0]]
    fragments = []
    for source in path[1:]:
        current = project(source)
        connected = previous is not None and current is not None and math.dist(previous, current) <= distance_limit
        interval = sweep.interval(previous, current) if connected else None
        hit_point = sweep.contains(current) if interval is None and not connected else False
        if hit_point or interval is not None:
            if whole:
                return []
            changed = True
            if interval is not None:
                lo, hi = interval
                if lo > 1e-6:
                    boundary = anchor(*interpolate(previous, current, lo))
                    if boundary is not None:
                        fragment.append(boundary)
            if fragment:
                fragments.append(fragment)
            fragment = []
            if interval is not None and hi < 1 - 1e-6:
                boundary = anchor(*interpolate(previous, current, hi))
                if boundary is not None:
                    fragment.append(boundary)
                fragment.append(source)
        else:
            fragment.append(source)
        previous = current
    if fragment:
        fragments.append(fragment)
    return fragments if changed else None


def interpolate(start, end, fraction):
    return start[0] + (end[0] - start[0]) * fraction, start[1] + (end[1] - start[1]) * fraction
