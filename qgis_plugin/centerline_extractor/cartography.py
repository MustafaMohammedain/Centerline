"""Cartographic cleanup of a single polygon's extracted network."""
from collections import defaultdict
from math import atan2, ceil, cos, dist, pi, sin, tan

import numpy as np
import shapely as shp

from .engine import boundary_tree, chain_edges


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


def fit_nodes(lines, tolerance, boundary_index=None):
    """Intersect the approaches to a junction using least squares."""
    connections = defaultdict(list)
    for i, line in enumerate(lines):
        connections[line.coords[0]].append((i, 1))
        connections[line.coords[-1]].append((i, -1))
    shifts = {}
    for node, arms in connections.items():
        if len(arms) < 3:
            continue
        radius = None
        if boundary_index is not None:
            point = shp.Point(node)
            radius = float(point.distance(boundary_index.geometries[boundary_index.nearest(point)]))
        reach_cap = max(7 * tolerance, 3.0 * radius) if radius is not None else 7 * tolerance
        shift_limit = (
            max(tolerance, min(0.32 * radius, 3.5 * tolerance))
            if radius is not None
            else tolerance
        )
        normals, offsets = [], []
        for index, sign in arms:
            line = lines[index]
            reach = min(reach_cap, line.length * 0.45)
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
        if rank != 2 or np.linalg.norm(shift) > shift_limit:
            continue
        target = tuple(node + shift)
        if boundary_index is not None and radius is not None:
            target_pt = shp.Point(target)
            target_clr = float(target_pt.distance(boundary_index.geometries[boundary_index.nearest(target_pt)]))
            if target_clr < 0.70 * radius:
                continue
        shifts[node] = target
    # A moved node must never merge with an unrelated junction or a dead end.
    destinations = defaultdict(list)
    for node, target in shifts.items():
        destinations[target].append(node)
    return {
        node: target for node, target in shifts.items()
        if target not in connections and len(destinations[target]) == 1
    }


def _simplify_adaptive(points, boundary_index, tolerance, radius_fraction=0.25, endpoint_tols=(0.0, 0.0)):
    """Douglas-Peucker simplification clamped by local corridor half-width."""
    n = len(points)
    if n <= 2 or tolerance <= 0:
        return list(points)
    xy = np.asarray(points, dtype=np.float64)
    # Closed ring: preserve closure by splitting at the farthest point first.
    if points[0] == points[-1] and n >= 4:
        dists = np.hypot(xy[:, 0] - xy[0, 0], xy[:, 1] - xy[0, 1])
        split = int(np.argmax(dists[1:-1])) + 1
        left = _simplify_adaptive(points[:split + 1], boundary_index, tolerance, radius_fraction)
        right = _simplify_adaptive(points[split:], boundary_index, tolerance, radius_fraction)
        return left[:-1] + right

    pts_geom = shp.points(xy)
    radii = shp.distance(pts_geom, boundary_index.geometries[boundary_index.nearest(pts_geom)])
    local_tol = np.minimum(tolerance, radius_fraction * radii)
    # Near a junction shifted by fit_nodes, relax tolerance across its Voronoi bow.
    if endpoint_tols[0] > tolerance or endpoint_tols[1] > tolerance:
        diffs = np.diff(xy, axis=0)
        cum = np.concatenate(([0.0], np.cumsum(np.hypot(diffs[:, 0], diffs[:, 1]))))
        total = cum[-1]
        if endpoint_tols[0] > tolerance:
            span = max(3.5 * endpoint_tols[0], 2.5 * radii[0])
            weight = np.clip(1.0 - cum / max(span, 1e-9), 0.0, 1.0)
            local_tol = np.maximum(local_tol, tolerance + weight * (endpoint_tols[0] - tolerance))
        if endpoint_tols[1] > tolerance:
            span = max(3.5 * endpoint_tols[1], 2.5 * radii[-1])
            weight = np.clip(1.0 - (total - cum) / max(span, 1e-9), 0.0, 1.0)
            local_tol = np.maximum(local_tol, tolerance + weight * (endpoint_tols[1] - tolerance))
    local_tol = np.maximum(local_tol, 1e-4)

    keep = np.zeros(n, dtype=bool)
    keep[0] = True
    keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        seg = xy[end] - xy[start]
        seg_len2 = float(seg[0] * seg[0] + seg[1] * seg[1])
        mid = xy[start + 1:end]
        rel = mid - xy[start]
        if seg_len2 <= 1e-18:
            perp = np.hypot(rel[:, 0], rel[:, 1])
        else:
            t = np.clip((rel[:, 0] * seg[0] + rel[:, 1] * seg[1]) / seg_len2, 0.0, 1.0)
            proj = xy[start] + t[:, None] * seg
            perp = np.hypot(mid[:, 0] - proj[:, 0], mid[:, 1] - proj[:, 1])
        ratios = perp / local_tol[start + 1:end]
        best = int(np.argmax(ratios))
        if ratios[best] > 1.0:
            idx = start + 1 + best
            keep[idx] = True
            stack.append((start, idx))
            stack.append((idx, end))
    return [tuple(xy[i]) for i in np.flatnonzero(keep)]


def sharpen_bends(points, tolerance, boundary_index=None, closed=False):
    """Extend two long tangents across a short, rounded corner.

    Returns (updated_points, max_corner_displacement).
    """
    if closed and len(points) >= 5 and points[0] == points[-1]:
        # Rotate ring so index 0 is on a long straight edge, sharpen open loop, re-close.
        ring = list(points[:-1])
        m = len(ring)
        lengths = [dist(ring[k], ring[(k + 1) % m]) for k in range(m)]
        start_edge = int(np.argmax(lengths))
        anchor = (
            (ring[start_edge][0] + ring[(start_edge + 1) % m][0]) / 2,
            (ring[start_edge][1] + ring[(start_edge + 1) % m][1]) / 2,
        )
        rotated = [anchor] + [ring[(start_edge + 1 + k) % m] for k in range(m)] + [anchor]
        sharpened, disp = sharpen_bends(rotated, tolerance, boundary_index, closed=False)
        # Drop the synthetic midpoint anchor and close at the first sharpened corner.
        if len(sharpened) >= 4:
            core = sharpened[1:-1]
            return [*core, core[0]], disp
        return list(points), 0.0

    result = [points[0]]
    max_disp = 0.0
    i = 1
    while i < len(points) - 1:
        start = result[-1]
        a = points[i]
        bend_tol = tolerance
        radius = None
        if boundary_index is not None:
            pa = shp.Point(a)
            radius = float(pa.distance(boundary_index.geometries[boundary_index.nearest(pa)]))
            bend_tol = max(tolerance, min(0.32 * radius, 3.5 * tolerance))
        j = i + 1
        while j < len(points) - 1 and dist(points[j], points[j + 1]) < 3 * bend_tol:
            j += 1
        if (j < len(points) - 1 and dist(start, a) >= 3 * tolerance
                and dist(a, points[j]) <= 5 * bend_tol):
            b, end = points[j], points[j + 1]
            u = np.subtract(a, start) / dist(start, a)
            v = np.subtract(end, b) / dist(end, b)
            if abs(u @ v) < 0.88:
                left, right = np.linalg.solve(np.column_stack((u, v)), np.subtract(b, a))
                if 0 < left <= 4 * bend_tol and 0 < right <= 4 * bend_tol:
                    corner = tuple(a + left * u)
                    corner_pt = shp.Point(corner)
                    disp = float(shp.LineString(points[i:j + 1]).distance(corner_pt))
                    clr_ok = True
                    if boundary_index is not None and radius is not None:
                        c_clr = float(corner_pt.distance(boundary_index.geometries[boundary_index.nearest(corner_pt)]))
                        clr_ok = c_clr >= 0.70 * radius
                    if disp <= bend_tol and clr_ok:
                        result.append(corner)
                        max_disp = max(max_disp, disp)
                        i = j + 1
                        continue
        result.append(a)
        i += 1
    result.append(points[-1])
    return result, max_disp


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
        # Skip negligible deflections and near reversals. Limit the tangent
        # setback so consecutive arcs never consume the same segment.
        if abs(turn) < pi / 36 or abs(turn) > 5 * pi / 6:
            result.append(b)
            continue
        half = abs(turn) / 2
        setback = min(2 * tolerance * tan(half), 0.45 * min(incoming, outgoing),
                      0.95 * tolerance / tan(half / 2))
        radius = setback / tan(half)
        side = 1 if turn > 0 else -1
        start = (b[0] - setback * ux, b[1] - setback * uy)
        result.append(start)
        # Approximate the arc with steps of at most 7.5 degrees (at least 2 steps).
        steps = max(2, ceil(abs(turn) / (pi / 24)))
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


def apply_rounding(lines, polygon, tolerance, feedback):
    """Apply tangent-arc corner rounding safely after junction & nudge cleanup."""
    if tolerance <= 0 or not len(lines):
        return lines
    original = np.asarray(lines, dtype=object)
    endpoints = defaultdict(int)
    for line in original:
        endpoints[line.coords[0]] += 1
        endpoints[line.coords[-1]] += 1
    proposed = original.copy()
    for i, line in enumerate(original):
        if i % 128 == 0 and feedback.isCanceled():
            return original
        free_ring = line.is_closed and endpoints[line.coords[0]] == 2
        proposed[i] = round_bends(line, tolerance, free_ring=free_ring)
    baseline = conflicts(original)
    safe = (shp.is_simple(proposed) & shp.is_valid(proposed)
            & shp.covers(polygon, proposed)
            & (shp.hausdorff_distance(original, proposed) <= tolerance + 1e-6)
            & (shp.is_closed(original) == shp.is_closed(proposed)))
    bad = set(np.flatnonzero(~safe))
    for a, b in conflicts(proposed) - baseline:
        bad.update((a, b))
    for i in bad:
        proposed[i] = original[i]
    return proposed


def straighten(graph, polygon, tolerance, feedback, rounded=False):
    original = np.array([shp.LineString(chain) for chain in chain_edges(graph)])
    if not len(original):
        return original
    tree = boundary_tree(polygon)
    shifts = fit_nodes(original, tolerance, tree)
    proposed = original.copy()
    line_limits = np.full(len(original), tolerance, dtype=np.float64)
    for index, line in enumerate(original):
        if index % 128 == 0 and feedback.isCanceled():
            return original
        orig_coords = list(line.coords)
        start_shift = dist(orig_coords[0], shifts[orig_coords[0]]) if orig_coords[0] in shifts else 0.0
        end_shift = dist(orig_coords[-1], shifts[orig_coords[-1]]) if orig_coords[-1] in shifts else 0.0
        points = _simplify_adaptive(orig_coords, tree, 0.35 * tolerance)
        for end in (0, -1):
            points[end] = shifts.get(points[end], points[end])
        corner_disp = 0.0
        if len(points) >= 4:
            free_closed = line.is_closed and graph.degree[orig_coords[0]] == 2
            if not line.is_closed or free_closed:
                points, corner_disp = sharpen_bends(points, tolerance, tree, closed=free_closed)
        line_limits[index] = max(tolerance, start_shift, end_shift, corner_disp) + 1e-6
        simplified = _simplify_adaptive(
            points, tree, tolerance, endpoint_tols=(start_shift, end_shift)
        )
        candidate = shp.LineString(simplified)
        # Keep a closed chain anchored to its shared junction.
        if not (line.is_closed and graph.degree[orig_coords[0]] == 2):
            if candidate.coords[0] != points[0] or candidate.coords[-1] != points[-1]:
                candidate = shp.LineString(points)
        if rounded:
            free_ring = line.is_closed and graph.degree[orig_coords[0]] == 2
            candidate = round_bends(candidate, tolerance, free_ring)
        proposed[index] = candidate

    # Revert unsafe edits together at shared nodes. Fixed endpoints prevent
    # a rejected adjustment from splitting the network at a junction.
    fixed = set()
    baseline = conflicts(original)
    for _ in range(5):
        safe = (shp.is_simple(proposed) & shp.is_valid(proposed)
                & shp.covers(polygon, proposed)
                & (shp.hausdorff_distance(original, proposed) <= line_limits)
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
