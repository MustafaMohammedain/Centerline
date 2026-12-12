# Centerline

## Run Centerline

Install the ZIP through **Plugins → Manage and Install Plugins → Install from ZIP**. Enable **Centerline** and search the Processing Toolbox for **Extract polygon centerlines**.

Select a polygon layer in a projected CRS with metre units. The Mutrah example uses EPSG:32640. Each polygon is processed independently. Dissolve adjoining or overlapping road footprints first if they form one network.

Start with the 1.5 m boundary sampling interval. A smaller interval captures more detail and takes longer. Leave pruning enabled to trim short corner branches. Choose a GeoPackage or a temporary layer for the result.

## Generalize centerlines

Tick **Generalize centerlines** in the main dialog to apply the preset in one click. It uses L-shaped corners, 1.25 m straightening, a 0.10 m² hole limit, a 50 m² loop limit, a 0.20 m notch width, a 2.50 m crossing length and a 2 m nudge limit. Sampling and corner spur pruning stay independent.

Clear the checkbox to bypass all seven settings. The advanced fields become inactive and keep your edits while the dialog stays open. The checkbox starts off.

## Advanced parameters

With generalization enabled, expand **Advanced Parameters** to edit just the settings you need. For line shaping alone, set both area limits and all three repair distances to zero.

**Corner style** defaults to L-shaped. Straight approaches meet at a sharp corner where the geometry permits. Oblique bends keep their street directions. Automatic uses the same sharp treatment when straightening is active.

**Rounded bow** joins approaches with a tangent arc. Centerline fits the radius to the available segment lengths and tolerance. The arc uses short LineString segments and keeps junctions connected.

**Straightening tolerance (m)** controls line simplification, corner shape and junction alignment. Higher values allow more displacement. Set it to zero to skip these three operations while keeping the area controls available.

**Ignore polygon holes up to (m²)** fills small gaps in a working copy before extraction. Lines can cross these gaps. Set it to zero to preserve all polygon holes.

**Collapse empty junction loops up to (m²)** merges compact empty loops with at least three junctions into one shared node. A high threshold can remove real small loops. Set it to zero to skip this step.

**Bridge V-shaped notches up to (m)** Closes triangular cuts in the working copy when the tip lies between the shoulders and the depth exceeds six times the opening width. This can remove spurious branches. Lines can cross a repaired cut. Set NOTCH_WIDTH to zero to keep narrow barriers.

**Merge split crossings up to (m)** Looks for short links between three-way junctions where the four roads line up in opposite pairs. A match moves both junctions to the midpoint of the link. The tool rejects new crossings and overlaps. Check offset side streets and set CROSSING_LENGTH to zero if they must stay separate.

**Ignore small nudges up to (m)** NUDGE follows the main direction over stretches of at least 8 m, including clear continuations through T-junctions. It checks the heading, lateral offset and distance to the road edge. Side roads stay connected. Start with 2 m or use 0.5 m for gentler edits. Check gradual curves and set this to zero to skip the final alignment.

## How generalization changes road junctions

Read each row from left to right to compare the original extraction, the previous generalization and the result from Centerline 1.5.0. The maps use the same extent within each row.

[![A straighter main road through a T-junction, removal of false branches at a narrow cut, and two nearby junctions merged into a single four-way crossing](docs/Centerline-Comparison-1.5.0.png)](docs/Centerline-Comparison-1.5.0.png)

The right column uses 1.5 m boundary sampling, L-shaped corners and a 2 m nudge limit. Check the middle row before bridging notches where narrow gaps represent real barriers.

## Mutrah example

The comparison shows the original extraction and the L-shaped result at the same scale. Both use 2.5 m boundary sampling and pruning. Notch, crossing and nudge repairs are off in this example. The generalized version uses 1.25 m straightening, a 0.10 m² hole threshold and a 50 m² loop threshold.

![Mutrah centerlines before and after cleanup at a T-junction, a corner and a small loop](docs/Centerline-comparison.png)

With these settings, 20 lines crossed gaps filled in the working copy. Use zero for the hole threshold when all islands must be preserved.

## Output and compatibility

Centerline checks proposed edits against the working polygon and other lines in the same part. It can keep the original geometry where a change would cause a crossing or exceed the tolerance. The straightening tolerance applies after hole, notch and loop cleanup. Crossing repair and nudge suppression follow with their own distance limits. The limits can add up.

Output uses the input CRS. Lines split at junctions and can form closed loops. The fields **source_fid** and **length_m** record the source feature and final line length. Compare with reference data for accuracy-sensitive work.

The Processing algorithm ID is **centerline_extractor:extract_centerlines**. Pass **GENERALIZE=True** to apply the preset with optional overrides or **GENERALIZE=False** to bypass it. Calls that omit GENERALIZE keep the previous parameter behavior. QGIS needs Shapely 2.x, NumPy and NetworkX. Large polygons use up to eight workers.

CL-02A is the plugin icon. The package also includes CL-02 and CL-02B as alternative SVGs.
