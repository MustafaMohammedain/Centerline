"""Cartographic cleanup of a single polygon's extracted network."""
from collections import defaultdict
from math import atan2, ceil, cos, dist, pi, sin, tan

import numpy as np
import shapely as shp

from .engine import chain_edges


def close_notches(polygon, width, feedback):
    """Bridge narrow V-shaped cuts into the footprint, never outward projections."""
    if width <= 0:
        return polygon
    rings = shp.get_rings(polygon)
    ccw = shp.is_ccw(rings)
    removed = 0
    for i, ring in enumerate(rings):
        xy = shp.get_coordinates(ring)[:-1]
        if len(xy) < 4:
            continue
        left, right = np.roll(xy, 1, axis=0), np.roll(xy, -1, axis=0)
        span = right - left
        mouth = np.hypot(*span.T)
        a, b = left - xy, right - xy
        cross = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
        # The polygon interior lies on different sides of shell and hole rings.
        if ccw[i] == (i > 0):
            cross = -cross
        tip = ((mouth <= width) & (cross > 6 * mouth ** 2)
               & ((a * span).sum(axis=1) <= 0) & ((b * span).sum(axis=1) >= 0))
        tip &= ~(np.roll(tip, 1) | np.roll(tip, -1))
        if tip.any() and (~tip).sum() >= 3:
            rings[i] = shp.LinearRing(xy[~tip])
            removed += int(tip.sum())
    if not removed:
        return polygon
    result = shp.Polygon(rings[0], rings[1:].tolist())
    if not result.is_valid or not result.covers(polygon):
        feedback.pushWarning("Skipped notch repair to preserve the polygon boundary.")
        return polygon
    feedback.pushInfo(f"Closed {removed:,} narrow V-shaped cuts in the working polygon.")
    return result


def fill_small_holes(polygon, area_limit, feedback):
    if area_limit <= 0 or not polygon.interiors:
        return polygon
    rings = shp.get_rings(polygon)[1:]
    keep = shp.area(shp.polygons(rings)) > area_limit
    removed = int((~keep).sum())
    if removed:
        feedback.pushInfo(f"Ignored {removed:,} small holes in the working polygon.")
        return shp.Polygon(polygon.exterior, rings[keep].tolist())
    return polygon


def collapse_loops(graph, polygon, max_area, feedback):
    """Replace compact, empty junction faces with a shared node inside the face."""
    lines = [shp.LineString(chain) for chain in chain_edges(graph)]
    if not lines:
        return
    faces = shp.get_parts(shp.polygonize(lines))
    faces = faces[shp.area(faces) <= max_area]
    if not len(faces):
        return
    tree = shp.STRtree(lines)
    count = 0
    for face in faces:
        if feedback.isCanceled():
            break
        if face.interiors or face.length ** 2 > 32 * face.area or not polygon.covers(face):
            continue
        ring = list(face.exterior.coords)
        # Adjacent faces can share edges. Recheck the original ring after each edit.
        if any(not graph.has_edge(a, b) for a, b in zip(ring, ring[1:])):
            continue
        junctions = [v for v in ring[:-1] if graph.degree[v] >= 3]
        if len(junctions) < 3:
            continue
        nearby = tree.geometries[tree.query(face)]
        if shp.relate_pattern(face, nearby, "T********").any():
            continue
        center = face.centroid.coords[0]
        if center in graph or not face.contains(shp.Point(center)):
            continue
        spokes = shp.MultiLineString([(center, v) for v in junctions])
        if not face.covers(spokes) or not spokes.is_simple:
            continue
        graph.remove_edges_from(zip(ring, ring[1:]))
        graph.remove_nodes_from([v for v in ring[:-1] if graph.degree[v] == 0])
        graph.add_edges_from((center, v) for v in junctions)
        count += 1
    feedback.pushInfo(f"Collapsed {count:,} empty junction loops.")


def fit_nodes(lines, tolerance):
    """Intersect the approaches to a junction using least squares."""
    connections = defaultdict(list)
    for i, line in enumerate(lines):
        connections[line.coords[0]].append((i, 1))
        connections[line.coords[-1]].append((i, -1))
    shifts = {}
    for node, arms in connections.items():
        if len(arms) < 3:
            continue
        normals, offsets = [], []
        for index, sign in arms:
            line = lines[index]
            reach = min(7 * tolerance, line.length * 0.45)
            if reach < 2 * tolerance:
                continue
            near = np.array(line.interpolate(sign * reach * 0.4).coords[0]) - node
            far = np.array(line.interpolate(sign * reach).coords[0]) - node
            dx, dy = far - near
            length = np.hypot(dx, dy)
            if length < reach * 0.52:
                continue
            normal = np.array([-dy, dx]) / length
            normals.append(normal)
            offsets.append(normal @ near)
        if len(normals) < 3:
            continue
        shift, _, rank, _ = np.linalg.lstsq(normals, offsets, rcond=0.12)
        if rank == 2 and np.linalg.norm(shift) <= tolerance:
            shifts[node] = tuple(node + shift)
    # A moved node must never merge with an unrelated junction or a dead end.
    destinations = defaultdict(list)
    for node, target in shifts.items():
        destinations[target].append(node)
    return {
        node: target for node, target in shifts.items()
        if target not in connections and len(destinations[target]) == 1
    }


def sharpen_bends(points, tolerance):
    """Extend two long tangents across a short, rounded corner."""
    result = [points[0]]
    i = 1
    while i < len(points) - 1:
        start = result[-1]
        a = points[i]
        j = i + 1
        while j < len(points) - 1 and dist(points[j], points[j + 1]) < 3 * tolerance:
            j += 1
        if (j < len(points) - 1 and dist(start, a) >= 3 * tolerance
                and dist(a, points[j]) <= 5 * tolerance):
            b, end = points[j], points[j + 1]
            u = np.subtract(a, start) / dist(start, a)
            v = np.subtract(end, b) / dist(end, b)
            if abs(u @ v) < 0.88:
                left, right = np.linalg.solve(np.column_stack((u, v)), np.subtract(b, a))
                if 0 < left <= 4 * tolerance and 0 < right <= 4 * tolerance:
                    corner = tuple(a + left * u)
                    if shp.LineString(points[i:j + 1]).distance(shp.Point(corner)) <= tolerance:
                        result.append(corner)
                        i = j + 1
                        continue
        result.append(a)
        i += 1
    result.append(points[-1])
    return result


def round_bends(line, tolerance, free_ring=False):
    """Insert tangent circular arcs without moving connected endpoints."""
    points = list(line.coords)
    if len(points) < 3:
        return line
    if free_ring:
        points = [points[-2], *points]
    result = [] if free_ring else [points[0]]
    for a, b, c in zip(points, points[1:], points[2:]):
        incoming, outgoing = dist(a, b), dist(b, c)
        if min(incoming, outgoing) == 0:
            result.append(b)
            continue
        ux, uy = (b[0] - a[0]) / incoming, (b[1] - a[1]) / incoming
        vx, vy = (c[0] - b[0]) / outgoing, (c[1] - b[1]) / outgoing
        turn = atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        # Skip gentle deflections and near reversals. Limit the tangent
        # setback so consecutive arcs never consume the same segment.
        if abs(turn) < pi / 12 or abs(turn) > 5 * pi / 6:
            result.append(b)
            continue
        half = abs(turn) / 2
        setback = min(2 * tolerance * tan(half), 0.45 * min(incoming, outgoing),
                      0.95 * tolerance / tan(half / 2))
        radius = setback / tan(half)
        side = 1 if turn > 0 else -1
        start = (b[0] - setback * ux, b[1] - setback * uy)
        result.append(start)
        # LineString outputs approximate the arc with steps of at most 10 degrees.
        steps = ceil(abs(turn) / (pi / 18))
        for step in range(1, steps):
            angle = turn * step / steps
            along = side * radius * sin(angle)
            across = side * radius * (1 - cos(angle))
            result.append((start[0] + ux * along - uy * across,
                           start[1] + uy * along + ux * across))
        result.append((b[0] + setback * vx, b[1] + setback * vy))
    result.append(result[0] if free_ring else points[-1])
    return shp.LineString(result)


def conflicts(lines):
    """Find contacts beyond a shared line endpoint, including overlaps."""
    pairs = shp.STRtree(lines).query(lines, predicate="intersects")
    a, b = pairs[:, pairs[0] < pairs[1]]
    # DE-9IM boundary rules treat a closed line as having no endpoints.
    # Explicitly compare intersection points to both sets of end coordinates.
    contacts = shp.intersection(lines[a], lines[b])
    simple = shp.get_type_id(contacts) == 0
    xy = shp.get_coordinates(shp.get_point(lines, 0))
    ends = shp.get_coordinates(shp.get_point(lines, -1))
    common = np.zeros(len(a), dtype=bool)
    pts = shp.get_coordinates(contacts[simple])

    def is_endpoint(ids):
        return (xy[ids] == pts).all(axis=1) | (ends[ids] == pts).all(axis=1)

    common[simple] = is_endpoint(a[simple]) & is_endpoint(b[simple])
    # Parallel links can share both endpoints.
    for i in np.flatnonzero(~simple):
        if contacts[i].geom_type == "MultiPoint":
            shared = {tuple(xy[a[i]]), tuple(ends[a[i]])} & {tuple(xy[b[i]]), tuple(ends[b[i]])}
            common[i] = all(
                p.coords[0] in shared for p in contacts[i].geoms
            )
    return set(zip(a[~common], b[~common]))


def merge_crossings(lines, polygon, limit, feedback):
    """Contract short links only when the four approaches form two through roads."""
    if limit <= 0 or not len(lines):
        return lines
    lines = np.asarray(lines, dtype=object)
    ends = defaultdict(list)
    for i, line in enumerate(lines):
        for end in (0, -1):
            ends[line.coords[end]].append((i, end))
    lengths = shp.length(lines)
    proposed = lines.copy()
    groups = {}
    owner = {}
    centers = set()
    for link in np.argsort(lengths, kind="stable"):
        if lengths[link] > limit:
            break
        if feedback.isCanceled():
            return lines
        a, b = lines[link].coords[0], lines[link].coords[-1]
        if a == b or len(ends[a]) != 3 or len(ends[b]) != 3:
            continue
        arms = [(i, end) for i, end in ends[a] + ends[b] if i != link]
        indices = {i for i, _ in arms}
        if len(indices) != 4 or indices.intersection(owner) or link in owner:
            continue
        # Protect tight clusters, rings and short side streets. A staggered
        # pair of T junctions with a through arm along the link is ambiguous.
        if min(lengths[i] for i in indices) < 2 * lengths[link]:
            continue
        center = tuple((np.array(a) + b) / 2)
        if center in ends or center in centers:
            continue
        axis = np.subtract(b, a) / dist(a, b)
        directions = []
        for i, end in arms:
            reach = min(lengths[i] * 0.5, max(3 * lengths[link], 5.0))
            sample = lines[i].interpolate(reach if end == 0 else -reach).coords[0]
            vector = np.subtract(sample, lines[i].coords[end])
            if np.linalg.norm(vector) < 0.8 * reach:
                break
            directions.append(vector / np.linalg.norm(vector))
        if len(directions) != 4:
            continue
        u, v, w, z = directions
        if max(abs(d @ axis) for d in directions) > cos(pi / 12):
            continue
        opposite = -cos(pi / 7)
        if (abs(u @ v) > 0.8 or abs(w @ z) > 0.8
                or min(max(u @ w, v @ z), max(u @ z, v @ w)) > opposite):
            continue
        changes = {}
        for i, end in arms:
            coords = list(lines[i].coords)
            coords[end] = center
            changes[i] = shp.LineString(coords)
        candidates = list(changes.values())
        if not (shp.is_simple(candidates) & shp.is_valid(candidates)
                & shp.covers(polygon, candidates)).all():
            continue
        centers.add(center)
        groups[link] = indices
        for i, line in changes.items():
            proposed[i] = line
            owner[i] = link

    # Recheck together so adjacent proposals cannot introduce a crossing.
    # Restoring a rejected group can also affect its neighbours.
    while groups:
        keep = np.ones(len(lines), dtype=bool)
        keep[list(groups)] = False
        ids = np.flatnonzero(keep)
        reject = {owner[ids[i]] for pair in conflicts(proposed[keep])
                  for i in pair if ids[i] in owner}
        if not reject:
            feedback.pushInfo(f"Merged {len(groups):,} split four-way crossings.")
            return proposed[keep]
        for link in reject:
            for i in groups.pop(link):
                proposed[i] = lines[i]
                del owner[i]
    return lines


def straighten(graph, polygon, tolerance, feedback, rounded=False):
    original = np.array([shp.LineString(chain) for chain in chain_edges(graph)])
    if not len(original):
        return original
    shifts = fit_nodes(original, tolerance)
    proposed = original.copy()
    for index, line in enumerate(original):
        if index % 128 == 0 and feedback.isCanceled():
            return original
        points = list(line.simplify(0.35 * tolerance).coords)
        for end in (0, -1):
            points[end] = shifts.get(points[end], points[end])
        if not line.is_closed and len(points) >= 4:
            points = sharpen_bends(points, tolerance)
        candidate = shp.LineString(points).simplify(tolerance)
        # Keep a closed chain anchored to its shared junction.
        if candidate.coords[0] != points[0] or candidate.coords[-1] != points[-1]:
            candidate = shp.LineString(points)
        if rounded:
            free_ring = line.is_closed and graph.degree[line.coords[0]] == 2
            candidate = round_bends(candidate, tolerance, free_ring)
        proposed[index] = candidate

    # Revert unsafe edits together at shared nodes. Fixed endpoints prevent
    # a rejected adjustment from splitting the network at a junction.
    fixed = set()
    baseline = conflicts(original)
    for _ in range(5):
        safe = (shp.is_simple(proposed) & shp.is_valid(proposed)
                & shp.covers(polygon, proposed)
                & (shp.hausdorff_distance(original, proposed) <= tolerance)
                & (shp.is_closed(original) == shp.is_closed(proposed)))
        bad = set(np.flatnonzero(~safe)) - fixed
        for a, b in conflicts(proposed) - baseline:
            bad.update((a, b))
        if not bad:
            feedback.pushInfo(f"Vertices before and after straightening: "
                              f"{shp.count_coordinates(original):,} / {shp.count_coordinates(proposed):,}.")
            return proposed
        fixed.update(bad)
        locked = {original[i].coords[end] for i in fixed for end in (0, -1)}
        for index, line in enumerate(original):
            if index in fixed:
                proposed[index] = line
            elif line.coords[0] in locked or line.coords[-1] in locked:
                coords = list(proposed[index].coords)
                for end in (0, -1):
                    if line.coords[end] in locked:
                        coords[end] = line.coords[end]
                proposed[index] = shp.LineString(coords)
    feedback.pushWarning("Keeping original linework for this part due to conflicting edits.")
    return original
