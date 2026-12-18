"""Geometry checks for the optional generalization repairs."""
import numpy as np
import shapely as shp

from centerline_extractor.cartography import close_notches, conflicts, merge_crossings


class Feedback:
    pushInfo = pushWarning = staticmethod(print)

    def isCanceled(self):
        return False


def check_notches():
    feedback = Feedback()
    ring = [(0, 0), (4, 0), (4.05, 4), (4.1, 0), (10, 0), (10, 10), (0, 10)]
    box = shp.box(0, 0, 10, 10)
    for coords in (ring, ring[::-1]):
        source = shp.Polygon(coords)
        assert close_notches(source, 0.05, feedback).equals(source)
        assert close_notches(source, 0.2, feedback).equals(box)
        assert source.area < box.area
        outer = shp.box(-5, -5, 15, 15)
        # An indentation into a hole is a protrusion from the road.
        island = shp.Polygon(outer.exterior, [coords])
        assert close_notches(island, 0.2, feedback).equals(island)
        spike = [*coords]
        spike[spike.index((4.05, 4))] = (4.05, -4)
        island = shp.Polygon(outer.exterior, [spike])
        fixed = close_notches(island, 0.2, feedback)
        assert len(fixed.interiors) == 1 and fixed.equals(outer.difference(box))


def check_crossings():
    feedback = Feedback()
    area = shp.box(-20, -20, 20, 20)
    a, b = (-0.5, -0.5), (0.5, 0.5)
    def roads(pairs):
        return np.array([shp.LineString(pair) for pair in pairs])

    lines = roads([(a, b), (a, (-12, 0)), ((0, -12), a), (b, (12, 0)), ((0, 12), b)])
    assert len(merge_crossings(lines, area, 1, feedback)) == 5
    result = merge_crossings(lines, area, 2, feedback)
    assert len(result) == 4 and not conflicts(result)
    assert all((0, 0) in list(line.coords) for line in result)
    blocked = area.difference(shp.box(-0.1, 1, 0.1, 2))
    assert len(merge_crossings(lines, blocked, 2, feedback)) == 5
    barrier = roads([((-0.1, 1), (0.1, 1))])
    assert len(merge_crossings(np.r_[lines, barrier], area, 2, feedback)) == 6
    a, b = (0, 0), (1, 0)
    staggered = roads([(a, b), (a, (-10, 0)), (a, (0, -10)), (b, (10, 0)), (b, (1, 10))])
    assert len(merge_crossings(staggered, area, 2, feedback)) == 5


def check_nudges():
    from centerline_extractor.orientation import suppress_nudges

    feedback = Feedback()
    area = shp.box(-40, -10, 40, 25)
    joint = (0, 1)
    roads = np.array([shp.LineString([(-30, 0), joint]),
                      shp.LineString([joint, (30, 0)]),
                      shp.LineString([joint, (0, 20)])])
    for limit in [0, 0.5]:
        unchanged = suppress_nudges(roads, area, limit, feedback)
        assert shp.equals_exact(roads, unchanged, 0).all()
    aligned = suppress_nudges(roads, area, 2, feedback)
    assert len(aligned) == 3 and not conflicts(aligned)
    assert all((0, 0) in list(line.coords) for line in aligned)
    assert aligned[2].coords[-1] == (0, 20)
    narrow = shp.box(-40, -1, 40, 25)
    assert shp.equals_exact(roads, suppress_nudges(roads, narrow, 2, feedback), 0).all()
    curve = shp.LineString([(-12, 0), (-6, 1.1), (0, 1.5), (6, 1.1), (12, 0)])
    assert suppress_nudges([curve], area, 2, feedback)[0].equals_exact(curve, 0)
    jog = shp.LineString([(-30, 0), (-12, 0), (-6, 1), (6, 1), (12, 0), (30, 0)])
    assert len(suppress_nudges([jog], area, 2, feedback)[0].coords) == 2

    # Smooth circular arc chords must not be flattened by nudge suppression.
    angles = np.linspace(0, np.pi / 2, 17)
    arc = shp.LineString([(380 * np.cos(a), 380 * np.sin(a)) for a in angles])
    arc_band = arc.buffer(12.0, cap_style="flat")
    kept = suppress_nudges([arc], arc_band, 2.0, feedback)[0]
    assert len(kept.coords) == len(arc.coords)


def check_width_aware_straightening():
    from centerline_extractor.cartography import straighten
    from centerline_extractor.engine import build_graph, remove_corner_spurs

    feedback = Feedback()
    # Narrow winding 2.4 m sliver: width-aware tolerance must prevent wall-hugging.
    xs = np.linspace(0, 300, 120)
    ys = 40 * np.sin(2 * np.pi * xs / 300)
    sliver = shp.LineString(np.column_stack([xs, ys])).buffer(1.2, cap_style="flat")
    graph = build_graph(sliver, 1.5, feedback)
    remove_corner_spurs(graph, sliver, 1.5)
    lines = straighten(graph, sliver, 1.25, feedback, rounded=False)
    assert len(lines) == 1
    mid_samples = [lines[0].interpolate(f, normalized=True) for f in np.linspace(0.1, 0.9, 50)]
    min_clr = min(pt.distance(sliver.boundary) for pt in mid_samples)
    assert min_clr >= 0.80, f"Sliver centerline hugged wall: {min_clr:.2f}m"

    # Wide 24 m T-junction: width-aware fit_nodes aligns all three rays cleanly.
    t_poly = shp.box(-200, -12, 200, 12).union(shp.box(-12, 0, 12, 200))
    t_graph = build_graph(t_poly, 1.5, feedback)
    remove_corner_spurs(t_graph, t_poly, 1.5)
    t_lines = straighten(t_graph, t_poly, 1.25, feedback, rounded=False)
    assert len(t_lines) == 3
    assert sum(len(ln.coords) for ln in t_lines) == 6


if __name__ == "__main__":
    check_notches()
    check_crossings()
    check_nudges()
    check_width_aware_straightening()
    print("Repair checks passed")
