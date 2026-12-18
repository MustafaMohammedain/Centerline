"""Suppress local offsets along the prevailing direction of a street."""
from collections import defaultdict
from math import cos, dist, radians

import numpy as np
import shapely as shp

from .cartography import conflicts
from .engine import boundary_tree


def through_runs(paths):
    """Walk unambiguous continuations, including the main arm of a T."""
    neighbors = defaultdict(set)
    for path in paths:
        for a, b in zip(path, path[1:]):
            if a != b:
                neighbors[a].add(b)
                neighbors[b].add(a)
    following = {}
    for node, adjacent in neighbors.items():
        if len(adjacent) not in (2, 3):
            continue
        units = {v: ((v[0]-node[0])/dist(node, v), (v[1]-node[1])/dist(node, v))
                 for v in adjacent}
        pairs = [(a, b) for a, (x, y) in units.items() for b, (u, v) in units.items()
                 if a < b and x*u + y*v < -cos(radians(30))]
        if len(pairs) == 1:
            a, b = pairs[0]
            following[a, node] = b
            following[b, node] = a
    # Closed runs have no reliable end anchors. Leave them alone.
    for a, adjacent in neighbors.items():
        for b in sorted(adjacent):
            if (b, a) in following:
                continue
            run = [a, b]
            while (run[-2], run[-1]) in following:
                run.append(following[run[-2], run[-1]])
            if len(run) >= 3 and run[0] < run[-1] and len(set(run)) == len(run):
                yield run, neighbors


def adjustments(run, neighbors, limit):
    """Find stretches with small lateral residuals and consistent headings."""
    anchors = set(shp.LineString(run).simplify(limit, preserve_topology=False).coords)
    start = 0
    for stop in range(1, len(run)):
        if run[stop] not in anchors:
            continue
        part = run[start:stop + 1]
        start = stop
        if len(part) < 3 or dist(part[0], part[-1]) < 8:
            continue
        xy = np.array(part)
        axis = xy[-1] - xy[0]
        span = np.linalg.norm(axis)
        axis /= span
        along = (xy - xy[0]) @ axis
        offsets = xy[0] + along[:, None] * axis - xy
        deviation = np.linalg.norm(offsets, axis=1).max()
        if deviation < 1e-6 or deviation > min(limit, span / 6):
            continue
        steps = np.diff(xy, axis=0)
        headings = np.arctan2(steps[:, 1]*axis[0] - steps[:, 0]*axis[1], steps @ axis)
        if np.max(np.abs(headings)) > radians(30):
            continue
        turns = np.diff(headings)
        has_junction = any(len(neighbors[v]) == 3 for v in part[1:-1])
        monotonic = turns.min() >= -0.01 or turns.max() <= 0.01
        # Preserve sustained curvature. A local dogleg reverses turn direction
        # unless it is a degree-3 T-junction bow or negligible collinear noise.
        if monotonic and not has_junction and abs(turns.sum()) > radians(1.5):
            continue
        if monotonic and abs(turns.sum()) > radians(8):
            continue
        if abs(headings[-1] - headings[0]) > radians(14):
            continue
        if any(np.linalg.norm(delta) > 0.20 * min(dist(v, n) for n in neighbors[v])
               for v, delta in zip(part[1:-1], offsets[1:-1]) if len(neighbors[v]) == 3):
            continue
        yield [(v, tuple(v + delta), len(neighbors[v]) == 3)
               for v, delta in zip(part, offsets)]


def suppress_nudges(lines, polygon, limit, feedback):
    if limit <= 0 or not len(lines):
        return lines
    lines = np.asarray(lines, dtype=object)
    paths = [list(line.coords) for line in lines]
    groups = []
    for run, neighbors in through_runs(paths):
        if feedback.isCanceled():
            return lines
        groups.extend(adjustments(run, neighbors, limit))
    if not groups:
        return lines
    tree = boundary_tree(polygon)

    def clearance(coords):
        points = shp.points(coords)
        return shp.distance(points, tree.geometries[tree.nearest(points)])

    # Keep the centerline away from the edge on genuine bends and narrow
    # constrictions, checking both projected vertices and replacement chords.
    check_before = []
    check_after = []
    group_slices = []
    for group in groups:
        start_idx = len(check_before)
        for v_b, v_a, _ in group:
            check_before.append(v_b)
            check_after.append(v_a)
        for (b0, a0, _), (b1, a1, _) in zip(group, group[1:]):
            check_before.append(((b0[0] + b1[0]) / 2, (b0[1] + b1[1]) / 2))
            check_after.append(((a0[0] + a1[0]) / 2, (a0[1] + a1[1]) / 2))
        group_slices.append((start_idx, len(check_before)))
    keep = clearance(check_after) >= 0.8 * clearance(check_before)
    edits = {}
    owners = {}
    anchors = {path[0] for path in paths if path[0] == path[-1]}
    for group, (start_idx, stop_idx) in zip(groups, group_slices, strict=True):
        ok = keep[start_idx:stop_idx].all()
        if not ok or any(v in anchors for v, _, _ in group[1:-1]):
            continue
        changed_nodes = [v for v, _, _ in group[1:-1]]
        for node, target, junction in group[1:-1]:
            # Keep each T junction shared with the connecting side street.
            edits[node] = target if junction else None
            owners[node] = changed_nodes

    def undo(node):
        if node in edits:
            for v in owners[node]:
                edits.pop(v, None)
    # Never detach a side road, move a junction onto another vertex or let
    # a chord cut across a barrier. Recheck neighbours after each rollback.
    occupied = {v for path in paths for v in path}
    targets = defaultdict(list)
    for node, target in edits.items():
        if target is not None:
            targets[target].append(node)
    for target, nodes in targets.items():
        if target in occupied or len(nodes) > 1:
            for node in nodes:
                undo(node)
    for _ in range(5):
        proposed = lines.copy()
        changed = set()
        for i, path in enumerate(paths):
            if any(v in edits for v in path):
                coords = [edits.get(v, v) for v in path if edits.get(v, v) is not None]
                if len(coords) < 2:
                    return lines
                proposed[i] = shp.LineString(coords)
                changed.add(i)
        if not changed or feedback.isCanceled():
            return lines
        ids = np.array(sorted(changed))
        candidates = proposed[ids]
        safe = (shp.is_valid(candidates) & shp.is_simple(candidates)
                & shp.covers(polygon, candidates)
                & (shp.hausdorff_distance(lines[ids], candidates) <= limit))
        rejected = set(ids[~safe])
        rejected.update(i for pair in conflicts(proposed) for i in pair if i in changed)
        if not rejected:
            feedback.pushInfo(f"Aligned {len(changed):,} lines to their main direction.")
            return proposed
        for i in rejected:
            for v in paths[i]:
                undo(v)
    feedback.pushWarning("Skipped nudge suppression due to conflicting edits.")
    return lines
