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
            "Extract a line network from polygons in a projected CRS with metre units. "
            "Each part is processed separately. Dissolve adjoining road polygons first "
            "if they should form one network.\n\n"
            "Start with 1.5 m boundary sampling. Smaller intervals capture more detail "
            "and take longer. Pruning trims short branches at road ends and corners.\n\n"
            "Generalize centerlines is enabled by default to remove Voronoi sawtooth "
            "jitter, align junctions and shape corners while clamping tolerances to "
            "local corridor width so narrow strips stay centered. Uncheck it to keep "
            "the raw Voronoi medial axis, or expand Advanced Parameters to choose "
            "L-shaped or rounded bends and adjust individual limits. Set a numeric "
            "limit to zero to disable that operation. Zero straightening also disables "
            "corner shaping.\n\n"
            "Check narrow barriers, islands and offset side streets before routing. "
            "Filling holes or bridging notches can take lines across gaps in the original "
            "polygon. Loop and crossing repairs can change connectivity.\n\n"
            "The line layer keeps the input CRS. Each line records its source polygon "
            "in source_fid and its length in metres in length_m."
        )

    def add_advanced(self, parameter):
        parameter.setFlags(parameter.flags() | QgsProcessingParameterDefinition.Flag.FlagAdvanced)
        self.addParameter(parameter)

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource("INPUT", "Input polygons", [QgsProcessing.SourceType.TypeVectorPolygon])
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                "SPACING", "Boundary sampling interval (m)",
                QgsProcessingParameterNumber.Type.Double, defaultValue=1.5, minValue=0.01,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean("PRUNE", "Prune short corner branches", defaultValue=True)
        )
        generalize = QgsProcessingParameterBoolean(
            "GENERALIZE", "Generalize centerlines", defaultValue=True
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
                    key, label, QgsProcessingParameterNumber.Type.Double,
                    defaultValue=CLEANUP_DEFAULTS[key], minValue=0.0,
                )
            )
        self.addParameter(QgsProcessingParameterFeatureSink("OUTPUT", "Centerlines", QgsProcessing.SourceType.TypeVectorLine))

    def cleanup_settings(self, parameters, context):
        cleanup_keys = ("CORNER_STYLE", *CLEANUP_DEFAULTS)
        # Older Processing calls specify independent thresholds and omit the switch.
        if "GENERALIZE" not in parameters and any(key in parameters for key in cleanup_keys):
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
        if not crs.isValid() or crs.isGeographic() or crs.mapUnits() != QgsUnitTypes.DistanceUnit.DistanceMeters:
            raise QgsProcessingException("Reproject the input polygons to a projected CRS in metres, such as UTM.")

        spacing = self.parameterAsDouble(parameters, "SPACING", context)
        prune = self.parameterAsBool(parameters, "PRUNE", context)
        from .cartography import (
            apply_rounding,
            close_notches,
            collapse_loops,
            fill_small_holes,
            merge_crossings,
            straighten,
        )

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
        sink, destination = self.parameterAsSink(parameters, "OUTPUT", context, fields, QgsWkbTypes.Type.LineString, crs)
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
                    lines = straighten(graph, part, tolerance, feedback, rounded=False)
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
                if tolerance and rounded and not feedback.isCanceled():
                    lines = apply_rounding(lines, part, tolerance, feedback)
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
                    if not sink.addFeature(result, QgsFeatureSink.Flag.FastInsert):
                        raise QgsProcessingException("Could not write a centerline to the output layer.")
                    lines_written += 1
        if not feedback.isCanceled():
            feedback.setProgress(100)
        feedback.pushInfo(f"Wrote {lines_written:,} centerline features.")
        del sink
        return {"OUTPUT": destination}
