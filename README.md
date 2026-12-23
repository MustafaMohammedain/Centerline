<p align="center">
  <img src="qgis_plugin/centerline_extractor/icon-animated.svg" alt="Centerline icon" width="96" height="96" />
</p>

<h1 align="center">Centerline</h1>

<p align="center">
  <b>Extract centrelines from polygons (roads, river channels, etc.).</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/QGIS-3.34%2B%20%7C%204.x-589632?style=flat-square&logo=qgis&logoColor=white" alt="QGIS 3.34+ and 4.x" />
  <img src="https://img.shields.io/badge/Qt-Qt5%20%7C%20Qt6-41CD52?style=flat-square&logo=qt&logoColor=white" alt="Qt5 and Qt6" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/License-GPL--3.0--or--later-b91c1c?style=flat-square" alt="GPL-3.0-or-later" />
  <img src="https://img.shields.io/badge/Version-1.1.0-155e75?style=flat-square" alt="Version 1.1.0" />
</p>

<p align="center">
  <a href="https://github.com/MustafaMohammedain/Centerline/raw/HEAD/dist/Centerline-1.1.0.zip"><b>Download QGIS Plugin</b></a> &nbsp;·&nbsp;
  <a href="https://github.com/MustafaMohammedain/Centerline/raw/HEAD/examples/simple_road.zip">Test Shapefile</a> &nbsp;·&nbsp;
  <a href="https://github.com/MustafaMohammedain/Centerline/issues">Report an Issue</a>
</p>

## Why Centerline?

A road polygon records the edges of the pavement. For a street map, you often need one line through the middle, split wherever roads meet. The difficult parts are the junctions. A narrow cut in the boundary can create two extra branches, and a single crossing can appear as two T-junctions a metre apart.

Generates connected centreline networks from polygons with width-aware geometric generalisation, corner-wedge spur pruning, junction refinement and corner smoothing.

Requires a projected CRS in metres.

[![Three road junctions with generalization off, straightening alone and the full preset](qgis_plugin/centerline_extractor/docs/junctions.png)](qgis_plugin/centerline_extractor/docs/junctions.png)

The middle row shows why straightening alone can leave extra branches. Bridging the narrow cut before extraction removes the branches at their source. In the last row, the dots mark the junctions on either side of a short link.

## Key Features

- **Network extraction** — follows the outer boundary and interior rings of each polygon part. Lines split at junctions.
- **Corner pruning** — trims short branches near corners and flat road ends independently of generalization.
- **Road alignment** — follows a clear through road across a T-junction while keeping the side street attached.
- **Corner styles** — extend straight approaches to a sharp corner or join them with a tangent arc.
- **Large polygons** — process overlapping tiles with up to eight workers.
- **QGIS Processing** — run from the Toolbox, a model, batch processing or the QGIS Python console.

## Installation

1. Download [Centerline-1.1.0.zip](https://github.com/MustafaMohammedain/Centerline/raw/HEAD/dist/Centerline-1.1.0.zip). Keep the installer zipped.
2. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**. Select the installer and enable **Centerline**.
3. Open **Processing → Toolbox** and search for **Extract polygon centerlines**.

The plugin uses Python 3.10+, NumPy, NetworkX and Shapely 2.x with GEOS 3.10+. If a dependency is missing, install it in the Python environment used by QGIS. The plugin has been tested with QGIS 4.0.3 on Windows.

## Usage

1. Choose a polygon layer in a **projected CRS with metre units**. Dissolve adjoining road polygons first if they should form one network.
2. Start with **1.5 m** boundary sampling, **Prune short corner branches**, and **Generalize centerlines** enabled (the defaults). Smaller intervals capture finer detail and take longer.
3. Uncheck **Generalize centerlines** if you need the raw Voronoi medial axis, or expand **Advanced Parameters** to adjust individual settings.
4. Save the result to a GeoPackage or use a temporary layer.

**Try the [sample road](examples/simple_road.zip).** Extract the ZIP and open `Simple_Road.shp` in QGIS. It contains one synthetic polygon in EPSG:32640. With L-shaped corners selected, compare nudge limits of **0 m** and **2 m** on the left arm. Then try **Rounded bow** at the right-hand bend.

### Advanced Parameters

**Generalize centerlines** starts enabled and applies all seven settings, clamping straightening locally to corridor width so narrow strips stay centered while preserving smooth curves. Uncheck it to bypass generalization, or set any numeric limit to zero to skip that operation.

| Parameter | Default | What it controls |
| --- | ---: | --- |
| Corner style | L-shaped | Choose Automatic, L-shaped or Rounded bow. Automatic uses sharp bends when straightening is active. |
| Straightening tolerance | 1.25 m | Simplifies lines and aligns junction approaches. Zero also disables corner shaping. |
| Ignore polygon holes up to | 0.10 m² | Fills small holes in a working copy before extraction. |
| Collapse empty junction loops up to | 50 m² | Replaces a compact, empty loop with a shared junction. |
| Bridge V-shaped notches up to | 0.20 m | Closes deep cuts with narrow openings along polygon edges. |
| Merge split crossings up to | 2.50 m | Combines a pair of close T-junctions when their four approaches line up. |
| Ignore small nudges up to | 2.00 m | Reduces local offsets along a longer stretch of road. |

**Check traffic islands and staggered crossings before routing.** Hole and notch repairs can carry lines across gaps in the source polygon. Loop and crossing repairs can change connectivity. Each step has its own limit, so the straightening tolerance alone does not bound total displacement.

### Mutrah, Muscat

Both columns use 2.5 m boundary sampling and corner pruning. The right column uses L-shaped corners, 1.25 m straightening, a 0.10 m² hole limit and a 50 m² loop limit. The other three repairs are off.

[![A T-junction, a corner and a small loop in Mutrah before and after generalization](qgis_plugin/centerline_extractor/docs/mutrah.png)](qgis_plugin/centerline_extractor/docs/mutrah.png)

### Corners, Rings & Narrow Corridors

Corner-wedge pruning removes sharp outer-corner spurs on wide bends and closed rings while preserving genuine side branches. Width-aware straightening aligns wide T-junctions and clamps simplification to local half-width so smooth arcs, ultra-thin slivers and pinched bottlenecks remain centered.

[![Sharp 90-degree corners, closed ring and wide T-junction comparing raw extraction with L-shaped and rounded generalization](qgis_plugin/centerline_extractor/docs/corners.png)](qgis_plugin/centerline_extractor/docs/corners.png)

[![Circular arc, 2.4 m winding sliver and 3.8 m pinched bottleneck comparing raw extraction with L-shaped and rounded generalization](qgis_plugin/centerline_extractor/docs/narrow_strips.png)](qgis_plugin/centerline_extractor/docs/narrow_strips.png)

## Output Attributes

Each output feature is a 2D line in the input CRS. A polygon can produce multiple lines. Disconnected polygon parts remain separate.

| Field | Type | Description |
| --- | --- | --- |
| `source_fid` | Integer (64-bit) | Feature ID of the input polygon |
| `length_m` | Double | Final line length in metres |

## QGIS Python Console

Select a projected polygon layer and run the following example to straighten bends while preserving holes, notches and separate junctions.

```python
import processing
from qgis.core import QgsProject

result = processing.run("centerline_extractor:extract_centerlines", {
    "INPUT": iface.activeLayer(),
    "SPACING": 1.5,
    "PRUNE": True,
    "GENERALIZE": True,
    "CORNER_STYLE": 1,
    "STRAIGHTEN": 1.25,
    "HOLE_AREA": 0,
    "LOOP_AREA": 0,
    "NOTCH_WIDTH": 0,
    "CROSSING_LENGTH": 0,
    "NUDGE": 0,
    "OUTPUT": "TEMPORARY_OUTPUT",
})
QgsProject.instance().addMapLayer(result["OUTPUT"])
```

## How It Works

Centerline samples the polygon edges, constructs a Voronoi diagram and keeps the line segments covered by the working polygon. It joins these segments into a graph, prunes corner branches when requested and traces lines between network nodes. Generalization checks proposed edits against the working polygon and other lines in the same part.

The result estimates the geometric centre of a footprint. Wide intersections, changing road widths and overlapping roads at different elevations need a visual check.

## Network edge matching (R&D idea)

Extracting centrelines separately in adjacent digitizing blocks can leave a gap or a sideways offset at the shared edge. The current algorithm keeps disconnected parts separate. This idea would add an optional review step after extraction.

[![Two neighbouring blocks before and after review. A gap and an offset are resolved, while pipes with conflicting diameters stay separate.](docs/network-edge-matching.svg)](docs/network-edge-matching.svg)

The pipe example shows why distance alone is unreliable. A change from DN 100 to DN 250 might indicate a reducer or a labelling error. For road centrelines, similar risks include a service road beside a carriageway and a bridge above another road.

### Proposed workflow

1. Select neighbouring blocks and their common edge. Search only for open endpoints on opposite sides within a user-defined tolerance in metres.
2. Compare endpoint distance, approach directions and local corridor widths. Use asset class, level or diameter where supplied by the source data. Flag conflicting attributes and competing matches for review.
3. Preview candidate links. Let the reviewer accept, reject or relink each pair, or preserve a genuine dead end. For approved pairs, offer a shared boundary vertex, a midpoint, a fixed reference endpoint or a bounded extension to an intersection.
4. Write a new layer and an edit log with original block and feature IDs, displacement and decision. Recheck connectivity, crossings and affected lengths. Leave source layers unchanged.

**How to evaluate it.** Extract a whole polygon network, then repeat on two clipped blocks. Compare both results against manually verified crossings. Include parallel roads, cul-de-sacs and grade-separated crossings. Record missed links, false connections, unresolved pairs and maximum displacement. Reject any method that silently joins known separate networks.

## Project Structure

| Path | Contents |
| --- | --- |
| [qgis_plugin/centerline_extractor](qgis_plugin/centerline_extractor/) | QGIS provider, Processing algorithm, geometry engine and offline help |
| [examples](examples/) | Synthetic road polygon for testing |
| [tests](tests/) | Geometry, dialog and Processing checks |
| [tools](tools/) | Installer build and validation script |
| [dist](dist/) | Installable QGIS ZIP |

## Development & Testing

Run from the repository root. The first two checks use the geometry dependencies. The dialog and installer checks need a QGIS Python environment with Processing available.

```bash
python -m pip install -r requirements.txt
python -m tests.check_engine
python -m tests.check_repairs
python -m tests.check_generalization
python tools/build_qgis_plugin.py
python -m tests.check_installer
```

## Credits & License

Centerline is licensed under the [GNU General Public License v3.0 or later](LICENSE).

Developed by **Mustafa Mohammedain**. Geometry operations use [Shapely](https://shapely.readthedocs.io/) and [NetworkX](https://networkx.org/).

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License.
