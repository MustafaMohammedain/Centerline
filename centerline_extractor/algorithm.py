from pathlib import Path

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsUnitTypes,
    QgsWkbTypes,
)


CLEANUP_DEFAULTS = {
    "STRAIGHTEN": 1.25,
    "HOLE_AREA": 0.10,
    "LOOP_AREA": 50.0,
    "NOTCH_WIDTH": 0.20,
    "CROSSING_LENGTH": 2.50,
    "NUDGE": 2.0,
}


def centerline_icon():
    return QIcon(str(Path(__file__).with_name("icon.svg")))


def polygon_parts(geometry):
    if geometry.geom_type == "Polygon" and not geometry.is_empty:
        yield geometry
    elif geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        for part in geometry.geoms:
            yield from polygon_parts(part)


class ExtractCenterlines(QgsProcessingAlgorithm):
    def icon(self):
        return centerline_icon()

    def name(self):
        return "extract_centerlines"

    def displayName(self):
        return "Extract polygon centerlines"

    def createInstance(self):
        return ExtractCenterlines()

    def helpUrl(self):
        return (Path(__file__).resolve().parent / "docs" / "index.html").as_uri()

    def shortHelpString(self):
        return (
            "Extracts a centerline network from each polygon independently, including its "
            "interior rings. Use a projected CRS with metre units, such as UTM. Dissolve "
            "overlapping road polygons first if their shared boundaries should be ignored. "
            "Smaller sampling intervals retain more detail and take longer to process. "
            "Enable pruning to trim short branches caused by corners. The output retains "
            "the input CRS and records the source feature ID and line length in metres.\n\n"
            "Tick Generalize centerlines to straighten lines, align junctions and clean "
            "small holes and loops. The preset uses L-shaped corners, 1.25 m straightening, "
            "0.10 m² for holes and 50 m² for loops. It also bridges narrow V-shaped cuts "
            "up to 0.20 m wide and merges likely split crossings up to 2.50 m long. "
            "Small nudges up to 2 m can be aligned with the main direction of a road. "
            "Clear the checkbox to bypass all seven "
            "settings.\n\n"
            "Expand Advanced Parameters to customize the preset. Choose Rounded bow for "
            "curved bends. Set either area limit to zero to preserve those features. "
            "Set a distance limit to zero to disable that repair. Zero straightening "
            "turns off corner shaping and initial alignment. Nudge and crossing repairs "
            "are independent and may move junctions further.\n\n"
            "Use the hole area threshold only for unwanted gaps. The working polygon fills "
            "holes up to this area, so the output can cross those gaps. The loop area threshold "
            "merges compact, empty junction loops with at least three connections. Both area "
            "settings can change network topology. Lines can also cross repaired notches. "
            "Review narrow barriers and staggered junctions before using the result for routing."
        )

    def add_advanced(self, parameter):
        parameter.setFlags(parameter.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(parameter)

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource("INPUT", "Input polygons", [QgsProcessing.TypeVectorPolygon])
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                "SPACING", "Boundary sampling interval (m)",
                QgsProcessingParameterNumber.Double, defaultValue=1.5, minValue=0.01,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean("PRUNE", "Prune short corner branches", defaultValue=True)
        )
        generalize = QgsProcessingParameterBoolean(
            "GENERALIZE", "Generalize centerlines", defaultValue=False
        )
        generalize.setMetadata({
            "widget_wrapper": {"class": f"{__package__}.widgets.GeneralizeWidget"}
        })
        self.addParameter(generalize)
        self.add_advanced(
            QgsProcessingParameterEnum(
                "CORNER_STYLE", "Corner style",
                options=["Automatic", "L-shaped", "Rounded bow"], defaultValue=1,
            )
        )
        for key, label in (
            ("STRAIGHTEN", "Straightening tolerance (m)"),
            ("HOLE_AREA", "Ignore polygon holes up to (m²)"),
            ("LOOP_AREA", "Collapse empty junction loops up to (m²)"),
            ("NOTCH_WIDTH", "Bridge V-shaped notches up to (m)"),
            ("CROSSING_LENGTH", "Merge split crossings up to (m)"),
            ("NUDGE", "Ignore small nudges up to (m)"),
        ):
            self.add_advanced(
                QgsProcessingParameterNumber(
                    key, label, QgsProcessingParameterNumber.Double,
                    defaultValue=CLEANUP_DEFAULTS[key], minValue=0.0,
                )
            )
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "Centerlines", QgsProcessing.TypeVectorLine))

    def cleanup_settings(self, parameters, context):
        # Older Processing calls specify independent thresholds and omit the switch.
        if "GENERALIZE" not in parameters:
            values = {key: 0.0 for key in CLEANUP_DEFAULTS}
            values["CORNER_STYLE"] = 0
            values.update(parameters)
        elif self.parameterAsBool(parameters, "GENERALIZE", context):
            values = parameters
        else:
            return 0.0, 0.0, 0.0, False, 0.0, 0.0, 0.0

        style = self.parameterAsEnum(values, "CORNER_STYLE", context)
        tolerance = self.parameterAsDouble(values, "STRAIGHTEN", context)
        if "GENERALIZE" not in parameters and style and not tolerance:
            tolerance = 1.0
        holes = self.parameterAsDouble(values, "HOLE_AREA", context)
        loops = self.parameterAsDouble(values, "LOOP_AREA", context)
        notches = self.parameterAsDouble(values, "NOTCH_WIDTH", context)
        crossings = self.parameterAsDouble(values, "CROSSING_LENGTH", context)
        nudges = self.parameterAsDouble(values, "NUDGE", context)
        return tolerance, holes, loops, style == 2, notches, crossings, nudges

    def processAlgorithm(self, parameters, context, feedback):
        try:
            from .engine import build_graph, chain_edges, remove_corner_spurs, shp

            if not hasattr(shp, "voronoi_polygons"):
                raise ImportError("Shapely 2 is required")
        except ImportError as error:
            raise QgsProcessingException(
                f"Install Shapely 2.x and NetworkX in the Python environment used by QGIS. {error}"
            ) from error

        source = self.parameterAsSource(parameters, "INPUT", context)
        if source is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, "INPUT"))
        crs = source.sourceCrs()
        if not crs.isValid() or crs.isGeographic() or crs.mapUnits() != QgsUnitTypes.DistanceMeters:
            raise QgsProcessingException("Reproject the input polygons to a projected CRS in metres, such as UTM.")

        spacing = self.parameterAsDouble(parameters, "SPACING", context)
        prune = self.parameterAsBool(parameters, "PRUNE", context)
        from .cartography import close_notches, collapse_loops, fill_small_holes, merge_crossings, straighten

        from .orientation import suppress_nudges

        (tolerance, hole_area, loop_area, rounded,
         notches, crossings, nudges) = self.cleanup_settings(parameters, context)
        if tolerance or hole_area or loop_area or notches or crossings or nudges:
            corners = ("Rounded bow" if rounded else "L-shaped") if tolerance else "Off"
            feedback.pushInfo(
                f"Generalization — corners {corners}, straightening {tolerance:g} m, "
                f"holes {hole_area:g} m², loops {loop_area:g} m², "
                f"notches {notches:g} m, split crossings {crossings:g} m, nudges {nudges:g} m."
            )
        fields = QgsFields()
        fields.append(QgsField("source_fid", QVariant.LongLong))
        fields.append(QgsField("length_m", QVariant.Double))
        sink, destination = self.parameterAsSink(parameters, "OUTPUT", context, fields, QgsWkbTypes.LineString, crs)
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, "OUTPUT"))

        count = source.featureCount()
        lines_written = 0
        for index, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break
            if count > 0:
                feedback.setProgress(100 * index / count)
            if not feature.hasGeometry():
                continue
            geometry = feature.geometry()
            geometry.convertToStraightSegment()
            polygon = shp.from_wkb(bytes(geometry.asWkb()))
            if not shp.is_valid(polygon):
                feedback.pushWarning(f"Repaired invalid polygon geometry for feature {feature.id()}.")
                polygon = shp.make_valid(polygon)
            for part in polygon_parts(polygon):
                if feedback.isCanceled():
                    break
                part = fill_small_holes(part, hole_area, feedback)
                part = close_notches(part, notches, feedback)
                graph = build_graph(part, spacing, feedback)
                if feedback.isCanceled():
                    break
                if prune:
                    remove_corner_spurs(graph, part, spacing)
                if loop_area:
                    collapse_loops(graph, part, loop_area, feedback)
                if feedback.isCanceled():
                    break
                if tolerance:
                    feedback.setProgressText("Straightening lines and aligning junctions")
                    lines = straighten(graph, part, tolerance, feedback, rounded=rounded)
                else:
                    lines = (shp.LineString(chain) for chain in chain_edges(graph))
                if not tolerance and (crossings or nudges):
                    lines = list(lines)
                if crossings and not feedback.isCanceled():
                    feedback.setProgressText("Checking split four-way crossings")
                    lines = merge_crossings(lines, part, crossings, feedback)
                if nudges and not feedback.isCanceled():
                    feedback.setProgressText("Aligning roads to their main direction")
                    lines = suppress_nudges(lines, part, nudges, feedback)
                for line in lines:
                    if feedback.isCanceled():
                        break
                    result = QgsFeature(fields)
                    result.setAttributes([feature.id(), line.length])
                    result_geometry = QgsGeometry()
                    result_geometry.fromWkb(shp.to_wkb(line))
                    if result_geometry.isNull():
                        raise QgsProcessingException(f"Could not convert a line for feature {feature.id()}.")
                    result.setGeometry(result_geometry)
                    if not sink.addFeature(result, QgsFeatureSink.FastInsert):
                        raise QgsProcessingException("Could not write a centerline to the output layer.")
                    lines_written += 1
        if not feedback.isCanceled():
            feedback.setProgress(100)
        feedback.pushInfo(f"Wrote {lines_written:,} centerline features.")
        del sink
        return {"OUTPUT": destination}
