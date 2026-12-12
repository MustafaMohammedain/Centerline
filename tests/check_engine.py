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


for name, polygon, spacing, cycles in [
    ("straight", box(0, 0, 100, 9), 1.5, 0),
    ("ring", box(0, 0, 100, 100).difference(box(8, 8, 92, 92)), 1.5, 1),
    ("tiled ring", box(0, 0, 400, 400).difference(box(8, 8, 392, 392)), 0.125, 1),
]:
    graph = build_graph(polygon, spacing, Feedback())
    remove_corner_spurs(graph, polygon, spacing)
    lines = [shp.LineString(path) for path in chain_edges(graph)]
    components = nx.number_connected_components(graph)
    assert components == 1, (name, components)
    assert graph.number_of_edges() - graph.number_of_nodes() + components == cycles, name
    assert shp.covers(polygon, lines).all(), name
    if name == "straight":
        assert Counter(dict(graph.degree()).values())[1] == 2
    print(name, len(lines), round(sum(line.length for line in lines), 2), flush=True)
