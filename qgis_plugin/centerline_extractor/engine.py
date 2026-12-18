from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from math import hypot
from os import cpu_count

import numpy as np
import networkx as nx
import shapely as shp


def chain_edges(graph):
    seen = set()
    starts = [node for node, degree in graph.degree if degree != 2]
    for start in [*starts, *graph]:
        for neighbor in graph[start]:
            if (start, neighbor) in seen:
                continue
            chain = [start, neighbor]
            seen.update(((start, neighbor), (neighbor, start)))
            while chain[-1] != start and graph.degree[chain[-1]] == 2:
                previous, current = chain[-2:]
                following = next(node for node in graph[current] if node != previous)
                chain.append(following)
                seen.update(((current, following), (following, current)))
            yield chain


def boundary_tree(polygon):
    boundary = polygon.boundary
    # Bound the amount of boundary that each clearance query must search.
    chunks = []
    for ring in shp.get_parts(boundary):
        coordinates = shp.get_coordinates(ring)
        chunks.extend(
            shp.LineString(coordinates[start:start + 17])
            for start in range(0, len(coordinates) - 1, 16)
        )
    return shp.STRtree(chunks)


def _is_corner_wedge(chain, radius, spacing, boundary_index):
    """Detect a straight Voronoi bisector collapsing linearly into a convex corner."""
    if radius <= 0 or len(chain) < 2:
        return False
    line = shp.LineString(chain)
    length = line.length
    if length <= 0 or length > 4.0 * radius:
        return False
    chord = hypot(chain[0][0] - chain[-1][0], chain[0][1] - chain[-1][1])
    if chord < 0.96 * length:
        return False
    # Sample from junction (chain[-1]) toward tip (chain[0]).
    fractions = np.linspace(0.0, 1.0, 9)
    samples = shp.line_interpolate_point(line, 1.0 - fractions, normalized=True)
    radii = shp.distance(samples, boundary_index.geometries[boundary_index.nearest(samples)])
    if radii[-1] > max(1.5 * spacing, 0.15 * radius):
        return False
    if np.diff(radii).max() >= -0.03 * radius:
        return False
    expected = radii[0] * (1.0 - fractions) + radii[-1] * fractions
    return bool(np.max(np.abs(radii - expected)) <= 0.07 * radius)


def remove_corner_spurs(graph, polygon, spacing):
    boundary_index = boundary_tree(polygon)
    for _ in range(5):
        terminals = {}
        chains = list(chain_edges(graph))
        for chain in chains:
            if graph.degree[chain[-1]] == 1:
                chain = chain[::-1]
            if graph.degree[chain[0]] == 1 and graph.degree[chain[-1]] >= 3:
                terminals.setdefault(chain[-1], []).append(chain)
        if not terminals:
            break

        junctions = list(terminals)
        points = shp.points(junctions)
        radii = shp.distance(points, boundary_index.geometries[boundary_index.nearest(points)])
        removed = 0
        for junction, radius in zip(junctions, radii, strict=True):
            branches = terminals[junction]
            short = []
            for chain in branches:
                length = sum(hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(chain, chain[1:]))
                is_wedge = (
                    length > max(spacing, 1.2 * radius)
                    and _is_corner_wedge(chain, radius, spacing, boundary_index)
                )
                if length <= max(2 * spacing, 1.6 * radius) or is_wedge:
                    short.append((length, is_wedge, chain))
            if len(short) == 2 and len(branches) == 2 and graph.degree[junction] == 3:
                first, second = (chain[0] for _, _, chain in short)
                cap = tuple((a + b) / 2 for a, b in zip(first, second, strict=True))
                stem = shp.LineString([junction, cap])
                # A butt cap leaves a pair of similarly short corner branches.
                cap_point = shp.Point(cap)
                nearest_segment = boundary_index.geometries[boundary_index.nearest(cap_point)]
                if (
                    cap not in graph
                    and stem.length >= 0.25 * spacing
                    and nearest_segment.distance(cap_point) < max(1.5 * spacing, 0.25 * radius)
                    and polygon.covers(stem)
                ):
                    graph.remove_nodes_from(node for _, _, chain in short for node in chain[:-1])
                    graph.add_edge(junction, cap)
                    removed += 2
                    continue
            for length, is_wedge, chain in sorted(short, key=lambda item: item[0]):
                if (length <= max(spacing, 1.2 * radius) or is_wedge) and graph.degree[junction] > 2:
                    graph.remove_nodes_from(chain[:-1])
                    removed += 1
        if not removed:
            break


def voronoi_edges(coordinates, polygon, feedback):
    if len(coordinates) < 20_000:
        diagram = shp.voronoi_polygons(shp.MultiPoint(coordinates), only_edges=True)
        yield shp.get_parts(diagram)
        return

    west, south, east, north = polygon.bounds
    # Limit the grid for geometries with a wide extent and low vertex density.
    size = max(200.0, (east - west) / 75, (north - south) / 75)
    columns, rows = np.meshgrid(np.arange(west, east, size), np.arange(south, north, size))
    xs, ys = columns.ravel(), rows.ravel()
    intersects = shp.intersects(polygon, shp.box(xs, ys, xs + size, ys + size))
    bounds = np.column_stack((xs[intersects], ys[intersects]))
    sorted_coordinates = coordinates[np.argsort(coordinates[:, 0])]
    sorted_x = sorted_coordinates[:, 0]
    # The nearest sampled site to the tile centre plus the centre-to-corner
    # distance bounds the nearest-site distance anywhere inside that tile.
    sites = shp.points(coordinates)
    site_index = shp.STRtree(sites)
    centers = shp.points(bounds + size / 2)
    halos = shp.distance(centers, sites[site_index.nearest(centers)]) + size / np.sqrt(2)

    jobs = iter(zip(bounds, halos, strict=True))

    def calculate(job):
        (x, y), halo = job
        start, stop = np.searchsorted(sorted_x, [x - halo, x + size + halo])
        candidates = sorted_coordinates[start:stop]
        nearby = candidates[(candidates[:, 1] >= y - halo) & (candidates[:, 1] <= y + size + halo)]
        tile = shp.box(x, y, x + size, y + size)
        diagram = shp.voronoi_polygons(shp.MultiPoint(nearby), extend_to=tile, only_edges=True)
        edges = shp.get_parts(diagram)
        clipped = shp.clip_by_rect(edges, x, y, x + size, y + size)
        # Fast rectangle clipping can omit edges that lie exactly on a seam.
        left, bottom, right, top = shp.bounds(edges).T
        on_seam = ((left == right) & ((left == x) | (left == x + size))) | (
            (bottom == top) & ((bottom == y) | (bottom == y + size))
        )
        clipped[on_seam] = shp.intersection(edges[on_seam], tile)
        return clipped

    # GEOS releases the GIL here. Keep a small queue and consume results in
    # tile order so graph insertion and pruning retain their previous ordering.
    workers = min(len(bounds), 8, max(1, (cpu_count() or 1) - 1))
    if workers <= 1:
        for index, job in enumerate(jobs):
            if feedback.isCanceled():
                break
            report_tile(feedback, index, len(bounds))
            yield calculate(job)
        return

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="centerline")
    pending = deque(pool.submit(calculate, job) for job in islice(jobs, 2 * workers))
    try:
        for index in range(len(bounds)):
            if feedback.isCanceled():
                break
            report_tile(feedback, index, len(bounds))
            result = pending.popleft().result()
            job = next(jobs, None)
            if job is not None:
                pending.append(pool.submit(calculate, job))
            yield result
    finally:
        pool.shutdown(cancel_futures=True)


def report_tile(feedback, index, total):
    if index % 25 == 0:
        feedback.setProgressText(f"Extracting centerlines from tile {index + 1:,} of {total:,}")


def build_graph(polygon, spacing, feedback):
    shp.prepare(polygon)
    rings = shp.segmentize(polygon.boundary, spacing)
    coordinates = shp.get_coordinates(rings)
    graph = nx.Graph()
    # Remove rounding discrepancies between local Voronoi diagrams at tile seams.
    # The tolerance is one micrometre in the required metre-based CRS.
    for edges in voronoi_edges(coordinates, polygon, feedback):
        if feedback.isCanceled():
            break
        candidates = edges[shp.get_type_id(edges) == 1]
        midpoints = shp.line_interpolate_point(candidates, 0.5, normalized=True)
        candidates = candidates[shp.contains(polygon, midpoints)]
        starts = np.round(shp.get_coordinates(shp.get_point(candidates, 0)), 6)
        ends = np.round(shp.get_coordinates(shp.get_point(candidates, -1)), 6)
        nonzero = np.any(starts != ends, axis=1)
        pairs = np.stack((starts[nonzero], ends[nonzero]), axis=1)
        covered = pairs[shp.covers(polygon, shp.linestrings(pairs))]
        graph.add_edges_from((tuple(start), tuple(end)) for start, end in covered)
    return graph
