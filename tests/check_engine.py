from collections import Counter

import networkx as nx
import shapely as shp
from shapely.geometry import box

from centerline_extractor.engine import build_graph, chain_edges, remove_corner_spurs


class Feedback:
    def isCanceled(self):
        return False

    def setProgressText(self, message):
        print(message, flush=True)


wide_l = box(0, 0, 200, 26).union(box(174, 0, 200, 200))
wide_ring = box(0, 0, 200, 140).difference(box(22, 22, 178, 118))
short_stub = box(0, -12, 200, 12).union(box(94, 0, 106, 28))

for name, polygon, spacing, cycles, expected_dangles in [
    ("straight", box(0, 0, 100, 9), 1.5, 0, 2),
    ("ring", box(0, 0, 100, 100).difference(box(8, 8, 92, 92)), 1.5, 1, 0),
    ("tiled ring", box(0, 0, 400, 400).difference(box(8, 8, 392, 392)), 0.125, 1, 0),
    ("wide L-bend", wide_l, 1.5, 0, 2),
    ("wide ring", wide_ring, 1.5, 1, 0),
    ("short side stub", short_stub, 1.5, 0, 3),
]:
    graph = build_graph(polygon, spacing, Feedback())
    remove_corner_spurs(graph, polygon, spacing)
    lines = [shp.LineString(path) for path in chain_edges(graph)]
    components = nx.number_connected_components(graph)
    assert components == 1, (name, components)
    assert graph.number_of_edges() - graph.number_of_nodes() + components == cycles, name
    assert shp.covers(polygon, lines).all(), name
    assert Counter(dict(graph.degree()).values()).get(1, 0) == expected_dangles, name
    print(name, len(lines), round(sum(line.length for line in lines), 2), flush=True)
