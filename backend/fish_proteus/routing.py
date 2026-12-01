"""Obstacle-aware orthogonal router for blueprint wiring.

The vendored Proteus codec can emit a wire only pin to pin, with a fixed
"leave the pin, run on a 2.54 mm lane" heuristic that ignores device bodies and
other wires. That is why a 20-part drawing turns into a tangle: wires run
across chips and on top of each other.

This module routes a **two-pin connection** on a 1.27 mm grid with A*: it avoids
device boxes, other nets' wires and foreign pins, and returns the explicit
orthogonal polyline that ``Circuit.connect(first, second, points=...)`` accepts
(Proteus requires the first segment to leave the pin along its exit direction
and the last to enter the second pin against its direction).

Coordinates are Proteus native integers (100000 = 1 mm). Nothing here touches a
project; the blueprint engine feeds in measured geometry.
"""
from __future__ import annotations

import heapq
from math import ceil, floor

UNITS_PER_MM = 100000
GRID = 127000  # one routing cell = 1.27 mm, i.e. half a 2.54 mm pin pitch
LEAD = 2 * GRID  # 2.54 mm of straight wire before the router may turn
DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))  # +x, +y, -x, -y in native units


def snap(value):
    """Snap a native coordinate onto the routing grid."""
    return int(round(value / GRID)) * GRID


def snap_point(point):
    return (snap(point[0]), snap(point[1]))


def _cell(point):
    return (int(round(point[0] / GRID)), int(round(point[1] / GRID)))


class Router:
    """A* maze router with per-net edge occupancy and soft bend costs."""

    def __init__(self, *, bend_cost=6, crossing_cost=40, reuse_cost=400, margin=60, max_expansions=120000):
        self.bend_cost = bend_cost
        self.crossing_cost = crossing_cost
        self.reuse_cost = reuse_cost
        self.margin = margin
        self.max_expansions = max_expansions
        self.blocked = set()          # cells (cx, cy) that wires must not enter
        self.used_edges = {}          # frozenset({cell_a, cell_b}) -> owner key
        self.visits = {}              # cell -> set(owner) to discourage crossings
        self.bounds = None            # ((minx,miny),(maxx,maxy)) in cells
        self.exempt = set()           # cells the current connection may still use
        self._window = None           # per-route search window in cells

    def _inside_window(self, cell):
        if self._window is None:
            return True
        (lo_x, lo_y), (hi_x, hi_y) = self._window
        return lo_x <= cell[0] <= hi_x and lo_y <= cell[1] <= hi_y

    # ---------------------------------------------------------------- obstacles
    def add_rectangle(self, rect, *, inflate=GRID):
        """Block every cell whose centre lies inside ``rect`` grown by ``inflate``."""
        min_x, min_y, max_x, max_y = rect
        left = ceil((min_x - inflate) / GRID)
        right = floor((max_x + inflate) / GRID)
        bottom = ceil((min_y - inflate) / GRID)
        top = floor((max_y + inflate) / GRID)
        for cx in range(left, right + 1):
            for cy in range(bottom, top + 1):
                self.blocked.add((cx, cy))

    def add_point_block(self, point, radius=1):
        cx, cy = _cell(point)
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                self.blocked.add((cx + dx, cy + dy))

    def set_bounds(self, min_x, min_y, max_x, max_y):
        """Routing stays inside this rectangle (native units), grown by ``margin`` cells."""
        lo = _cell((min_x, min_y))
        hi = _cell((max_x, max_y))
        self.bounds = ((lo[0] - self.margin, lo[1] - self.margin),
                       (hi[0] + self.margin, hi[1] + self.margin))

    def _inside_bounds(self, cell):
        if self.bounds is None:
            return True
        (lo_x, lo_y), (hi_x, hi_y) = self.bounds
        return lo_x <= cell[0] <= hi_x and lo_y <= cell[1] <= hi_y

    def is_free(self, cell):
        if cell in self.exempt:
            return True
        return cell not in self.blocked and self._inside_bounds(cell) and self._inside_window(cell)

    # -------------------------------------------------------------------- A*
    def route(self, start, start_direction, end, end_direction, *, owner=None, window=48):
        """Route one connection; returns native point list or ``None`` when no path fits."""
        self.exempt = {_cell(start), _cell(end)}
        self._window = None
        start_cell, end_cell = _cell(start), _cell(end)
        if window:
            self._window = ((min(start_cell[0], end_cell[0]) - window, min(start_cell[1], end_cell[1]) - window),
                            (max(start_cell[0], end_cell[0]) + window, max(start_cell[1], end_cell[1]) + window))
        try:
            start_face = self._first_free_lead(start, start_direction, owner)
            end_face = self._first_free_lead(end, end_direction, owner)
            if start_face is None or end_face is None:
                return None
            path = self._astar(start_face, end_face, owner)
            if path is None:
                return None
            native = [start, (start_face[0] * GRID, start_face[1] * GRID)]
            native.extend((cx * GRID, cy * GRID) for cx, cy in path[1:-1])
            native.append((end_face[0] * GRID, end_face[1] * GRID))
            native.append(end)
            return clean_path(native)
        finally:
            self.exempt = set()
            self._window = None

    def _first_free_lead(self, point, direction, owner):
        """Find the first free cell going outward along the pin's exit direction."""
        cx, cy = _cell(point)
        for step in range(2, 7):
            cell = (cx + direction[0] * step, cy + direction[1] * step)
            if not self.is_free(cell):
                continue
            if self._edge_owner((cx + direction[0] * (step - 1), cy + direction[1] * (step - 1)), cell) not in (None, owner):
                continue
            return cell
        return None

    def _edge_owner(self, a, b):
        return self.used_edges.get(frozenset((a, b)))

    def _astar(self, start, goal, owner):
        if start == goal:
            return [start]
        counter = 0
        initial = self._direction_between(start, goal)
        heap = [(0, counter, start, initial, 0)]
        best = {(start, initial): 0}
        parents = {(start, initial): None}
        expansions = 0
        while heap:
            estimate, _, cell, heading, cost = heapq.heappop(heap)
            if best.get((cell, heading), 1 << 60) < cost:
                continue
            if cell == goal:
                return self._reconstruct(parents, (cell, heading), start)
            expansions += 1
            if expansions > self.max_expansions:
                return None
            for index, (dx, dy) in enumerate(DIRECTIONS):
                neighbour = (cell[0] + dx, cell[1] + dy)
                if not self.is_free(neighbour):
                    continue
                if self._edge_owner(cell, neighbour) not in (None, owner):
                    continue
                step = 1
                if index != heading:
                    step += self.bend_cost
                if neighbour in self.visits and owner not in self.visits[neighbour]:
                    step += self.crossing_cost
                if self._edge_owner(cell, neighbour) == owner:
                    step += 2
                new_cost = cost + step
                key = (neighbour, index)
                if new_cost >= best.get(key, 1 << 60):
                    continue
                best[key] = new_cost
                parents[key] = (cell, heading)
                estimate = new_cost + self._heuristic(neighbour, goal)
                counter += 1
                heapq.heappush(heap, (estimate, counter, neighbour, index, new_cost))
        return None

    @staticmethod
    def _direction_between(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if abs(dx) >= abs(dy):
            return 0 if dx >= 0 else 2
        return 1 if dy >= 0 else 3

    @staticmethod
    def _heuristic(cell, goal):
        return abs(goal[0] - cell[0]) + abs(goal[1] - cell[1])

    @staticmethod
    def _reconstruct(parents, key, start):
        path = []
        while key is not None:
            path.append(key[0])
            key = parents.get(key)
        return list(reversed(path))

    # ---------------------------------------------------------------- occupancy
    def claim(self, path_native, owner):
        """Mark a routed polyline as used by ``owner`` so later nets avoid it."""
        cells = []
        for first, second in zip(path_native, path_native[1:]):
            a, b = _cell(first), _cell(second)
            direction = (0 if b[0] == a[0] else (1 if b[0] > a[0] else -1),
                         0 if b[1] == a[1] else (1 if b[1] > a[1] else -1))
            cx, cy = a
            cells.append((cx, cy))
            while (cx, cy) != b:
                cx += direction[0]
                cy += direction[1]
                cells.append((cx, cy))
        for cell in cells:
            self.visits.setdefault(cell, set())
            if owner is not None:
                self.visits[cell].add(owner)
        for a, b in zip(cells, cells[1:]):
            self.used_edges[frozenset((a, b))] = owner


def clean_path(points):
    """Drop duplicate and collinear vertices; keep the pin endpoints."""
    kept = []
    for point in points:
        point = (int(point[0]), int(point[1]))
        if not kept or point != kept[-1]:
            kept.append(point)
    if not kept:
        return []
    result = [kept[0]]
    for point in kept[1:]:
        if len(result) >= 2:
            first, second = result[-2], result[-1]
            if (first[0] == second[0] == point[0]) or (first[1] == second[1] == point[1]):
                result[-1] = point
                continue
        result.append(point)
    return result


__all__ = ["Router", "GRID", "LEAD", "clean_path", "snap", "snap_point"]
