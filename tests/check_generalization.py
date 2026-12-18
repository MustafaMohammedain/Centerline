"""Check the generalization switch and the Processing result in a QGIS environment."""
from pathlib import Path

from qgis.core import (
    QgsApplication,
    QgsFeature,
    QgsGeometry,
    QgsProcessingContext,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QUrl

from centerline_extractor import classFactory


def check_settings(algorithm):
    from processing.gui.AlgorithmDialog import AlgorithmDialog

    dialog = AlgorithmDialog(algorithm)
    wrappers = dialog.mainWidget().wrappers
    switch = wrappers["GENERALIZE"].wrappedWidget()
    context = QgsProcessingContext()
    keys = ("CORNER_STYLE", "STRAIGHTEN", "HOLE_AREA", "LOOP_AREA",
            "NOTCH_WIDTH", "CROSSING_LENGTH", "NUDGE")

    def settings():
        for key in keys:
            assert wrappers[key].wrappedWidget().isEnabled() == switch.isChecked()
        parameters = {key: wrappers[key].parameterValue() for key in ("GENERALIZE", *keys)}
        return algorithm.cleanup_settings(parameters, context)

    assert settings() == (1.25, 0.10, 50, False, 0.20, 2.5, 2.0)
    assert algorithm.cleanup_settings({"STRAIGHTEN": 1}, context) == (1, 0, 0, False, 0, 0, 0)
    switch.click()
    assert settings() == (0, 0, 0, False, 0, 0, 0)
    switch.click()
    assert settings() == (1.25, 0.10, 50, False, 0.20, 2.5, 2.0)
    for key, value in zip(keys, (2, 0.75, 0, 8, 0.05, 1, 0.8)):
        wrappers[key].setParameterValue(value, context)
    assert settings() == (0.75, 0, 8, True, 0.05, 1, 0.8)
    switch.click()
    assert settings() == (0, 0, 0, False, 0, 0, 0)
    switch.click()
    assert settings() == (0.75, 0, 8, True, 0.05, 1, 0.8)
    dialog.close()


def check_corner(algorithm_id):
    import processing
    import shapely as shp

    layer = QgsVectorLayer("Polygon?crs=EPSG:32640", "Bend", "memory")
    footprint = shp.LineString([(0, 40), (0, 0), (40, 0)]).buffer(4.5, cap_style="flat")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromWkt(footprint.wkt))
    assert layer.dataProvider().addFeatures([feature])[0]

    def run(**options):
        parameters = {"INPUT": layer, "SPACING": 1.0, "OUTPUT": "memory:", **options}
        output = processing.run(algorithm_id, parameters)["OUTPUT"]
        assert output.crs() == layer.crs()
        assert output.featureCount() == 1
        result = next(output.getFeatures())
        line = shp.from_wkb(bytes(result.geometry().asWkb()))
        assert line.is_simple and footprint.covers(line)
        assert abs(line.length - result["length_m"]) < 1e-6
        return line

    default_line = run()
    raw = run(GENERALIZE=False)
    assert raw.equals_exact(run(GENERALIZE=False, STRAIGHTEN=2), 0)
    sharp = run(GENERALIZE=True)
    assert default_line.equals_exact(sharp, 0)
    assert sharp.equals_exact(run(STRAIGHTEN=1.25, CORNER_STYLE=1), 0)
    rounded = run(GENERALIZE=True, CORNER_STYLE=2)
    assert len(rounded.coords) > len(sharp.coords)
    assert rounded.coords[0] == sharp.coords[0]
    assert rounded.coords[-1] == sharp.coords[-1]


def main():
    app = QgsApplication([], False)
    app.initQgis()
    from processing.core.Processing import Processing

    Processing.initialize()
    plugin = classFactory(None)
    plugin.initGui()
    try:
        algorithm_id = "centerline_extractor:extract_centerlines"
        algorithm = app.processingRegistry().createAlgorithmById(algorithm_id)
        assert algorithm is not None
        assert Path(QUrl(algorithm.helpUrl()).toLocalFile()).is_file()
        check_settings(algorithm)
        check_corner(algorithm_id)
        print("Generalization checks passed")
    finally:
        plugin.unload()


if __name__ == "__main__":
    main()
