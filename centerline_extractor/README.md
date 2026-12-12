# Centerline

## Run Centerline

Install the ZIP through **Plugins → Manage and Install Plugins → Install from ZIP**. Enable **Centerline** and search the Processing Toolbox for **Extract polygon centerlines**.

Select a polygon layer in a projected CRS with metre units. The Mutrah example uses EPSG:32640. Each polygon is processed independently. Dissolve adjoining or overlapping road footprints first if they form one network.

Start with the 1.5 m boundary sampling interval. A smaller interval captures more detail and takes longer. Leave pruning enabled to trim short corner branches. Choose a GeoPackage or a temporary layer for the result.

## Generalize centerlines

Tick **Generalize centerlines** in the main dialog to apply the preset in one click. It uses L-shaped corners, 1.25 m straightening, a 0.10 m² hole limit and a 50 m² loop limit. Sampling and corner spur pruning stay independent.

Clear the checkbox to bypass all four settings. The advanced fields become inactive and keep your edits while the dialog stays open. The checkbox starts off.

## Advanced parameters

With generalization enabled, expand **Advanced Parameters** to edit just the settings you need. To straighten roads and keep islands and loops, set both area limits to zero.

**Corner style** defaults to L-shaped. Straight approaches meet at a sharp corner where the geometry permits. Oblique bends keep their street directions. Automatic uses the same sharp treatment when straightening is active.

**Rounded bow** joins approaches with a tangent arc. Centerline fits the radius to the available segment lengths and tolerance. The arc uses short LineString segments and keeps junctions connected.

**Straightening tolerance (m)** controls line simplification, corner shape and junction alignment. Higher values allow more displacement. Set it to zero to skip these three operations while keeping the area controls available.

**Ignore polygon holes up to (m²)** fills small gaps in a working copy before extraction. Lines can cross these gaps. Set it to zero to preserve all polygon holes.

**Collapse empty junction loops up to (m²)** merges compact empty loops with at least three junctions into one shared node. A high threshold can remove real small loops. Set it to zero to skip this step.

## Mutrah example

The comparison shows the original extraction and the L-shaped result at the same scale. Both use 2.5 m boundary sampling and pruning. The generalized version uses 1.25 m straightening, a 0.10 m² hole threshold and a 50 m² loop threshold.

![Mutrah centerlines before and after cleanup at a T-junction, a corner and a small loop](docs/Centerline-comparison.png)

With these settings, 20 lines crossed gaps filled in the working copy. Use zero for the hole threshold when all islands must be preserved.

## Output and compatibility

Centerline checks proposed edits against the working polygon and other lines in the same part. It can keep the original geometry where a change would cause a crossing or exceed the tolerance. The straightening tolerance applies after hole and loop cleanup.

Output uses the input CRS. Lines split at junctions and can form closed loops. The fields **source_fid** and **length_m** record the source feature and final line length. Compare with reference data for accuracy-sensitive work.

The Processing algorithm ID is **centerline_extractor:extract_centerlines**. Pass **GENERALIZE=True** to apply the preset with optional overrides or **GENERALIZE=False** to bypass it. Calls that omit GENERALIZE keep the previous parameter behavior. QGIS needs Shapely 2.x, NumPy and NetworkX. Large polygons use up to eight workers.

CL-02B is the plugin icon. The package also contains the CL-02 and CL-02A SVG alternatives.
