# <img src="centerline_extractor/icon.svg" width="40" align="absmiddle" alt=""> Centerline for QGIS

Extract a connected line network from road footprints, alleys and other narrow polygons. Centerline follows bends, splits lines at junctions and preserves routes around polygon holes. An optional generalization step straightens the linework for mapping.

**[Download Centerline 1.5.1](https://github.com/MustafaMohammedain/Centerline/raw/HEAD/dist/Centerline-1.5.1.zip)** · [User guide](centerline_extractor/README.md) · [Report an issue](https://github.com/MustafaMohammedain/Centerline/issues)

## Quick start

1. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**. Select `Centerline-1.5.1.zip` and enable **Centerline**.
2. In the **Processing Toolbox**, search for **Extract polygon centerlines**.
3. Choose a polygon layer in a projected CRS with metre units. Dissolve adjoining or overlapping polygons first if they form a single network.
4. Start with **1.5 m** boundary sampling and corner pruning enabled. Select a GeoPackage destination or use a temporary layer.
5. For cleaner map linework, tick **Generalize centerlines**. Expand **Advanced Parameters** to adjust individual settings, then run the tool.

Centerline processes polygon parts independently. The output keeps the input CRS and records the source feature ID in `source_fid` and the final line length in `length_m`.

## Generalization

The checkbox starts off. Enabling it applies all seven settings together. Clearing it bypasses the edits and retains your values while the dialog is open.

| Advanced parameter | Preset | Effect |
| --- | ---: | --- |
| Corner style | L-shaped | Extends approaches to a sharp bend. Choose **Rounded bow** for tangent arcs. |
| Straightening tolerance | 1.25 m | Simplifies small deviations and aligns connected junctions. |
| Ignore polygon holes up to | 0.10 m² | Fills tiny gaps in a working copy before extraction. |
| Collapse empty junction loops up to | 50 m² | Merges compact, empty junction loops into a shared node. |
| Bridge V-shaped notches up to | 0.20 m | Closes deep, narrow cuts that can produce false branches. |
| Merge split crossings up to | 2.50 m | Replaces a short link between two three-way junctions with a single four-way node when the approaches align. |
| Ignore small nudges up to | 2.00 m | Uses the main road direction through local offsets and T-junctions. Side streets follow their shared node. |

**For ordinary straightening alone, set both area limits and all three repair distances to zero.** Filling a hole lets a line cross the original gap. Collapsing a loop can remove a real route. Review traffic islands, narrow barriers and offset side streets before using the result for routing. A line may cross a repaired notch. Merging a crossing can move each junction by up to half the connector length, in addition to straightening.

Nudge suppression runs last. The 2 m limit applies to this step only. It favors a longer straight alignment where local headings agree. Use a lower value on gently curving roads. A value of zero disables it.

### How generalization changes road junctions

Read each row from left to right to compare the original extraction, the previous generalization and the result from Centerline 1.5.0. The maps use the same extent within each row.

[![A straighter main road through a T-junction, removal of false branches at a narrow cut, and two nearby junctions merged into a single four-way crossing](centerline_extractor/docs/Centerline-Comparison-1.5.0.png)](centerline_extractor/docs/Centerline-Comparison-1.5.0.png)

The right column uses 1.5 m boundary sampling, L-shaped corners and a 2 m nudge limit. Check the middle row before bridging notches where narrow gaps represent real barriers.

### Example from Mutrah, Oman

The two columns use the same road polygons and 2.5 m sampling interval. The right column uses the original four settings with all three new repairs off. The examples show a T-junction, a bend and a loop around a small gap.

![Original and generalized centerlines at three locations in Mutrah](centerline_extractor/docs/Centerline-comparison.png)

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the Open Database License.

## Processing and dependencies

Tested with QGIS 4.0.3 on Windows. The plugin metadata specifies QGIS 3.34 through 4.x. The Python environment used by QGIS needs Shapely 2.x, NumPy and NetworkX.

Centerline samples the polygon boundary and builds an interior Voronoi network. Large polygons use overlapping tiles and up to eight workers. Smaller sampling intervals increase detail and processing time. The result is an estimate of the centerline, especially where road widths change or several streets meet.

Run this example in the QGIS Python console with a projected polygon layer selected.

```python
import processing

result = processing.run(
    "centerline_extractor:extract_centerlines",
    {
        "INPUT": iface.activeLayer(),
        "SPACING": 1.5,
        "PRUNE": True,
        "GENERALIZE": True,
        "HOLE_AREA": 0.0,
        "LOOP_AREA": 0.0,
        "NOTCH_WIDTH": 0.0,
        "CROSSING_LENGTH": 0.0,
        "NUDGE": 0.0,
        "OUTPUT": "TEMPORARY_OUTPUT",
    },
)
QgsProject.instance().addMapLayer(result["OUTPUT"])
```

## Development

Run the checks from the repository root in a QGIS Python environment with the Processing plugin available.

```shell
python -m tests.check_engine
python -m tests.check_repairs
python -m tests.check_generalization
```

Build the installer with `python tools/build_zip.py`. The script reads the version from [metadata.txt](centerline_extractor/metadata.txt) and packages the plugin folder under `dist/`. Use the versioned installer for QGIS. GitHub’s source archive contains the full development project.
