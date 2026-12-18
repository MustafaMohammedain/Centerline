"""Run the distributed ZIP against the bundled example in a QGIS Python shell."""
from configparser import ConfigParser
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from qgis.core import QgsApplication, QgsVectorLayer
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]


def main():
    app = QgsApplication([], False)
    app.initQgis()
    import processing
    from processing.core.Processing import Processing

    Processing.initialize()
    with TemporaryDirectory() as folder:
        source = ConfigParser(interpolation=None)
        source.read(ROOT / "qgis_plugin/centerline_extractor/metadata.txt", encoding="utf-8")
        version = source["general"]["version"]
        with ZipFile(ROOT / "dist" / f"Centerline-{version}.zip") as installer:
            assert installer.testzip() is None
            license_text = installer.read("centerline_extractor/LICENSE").decode("utf-8")
            assert license_text.strip() and license_text == (ROOT / "LICENSE").read_text(encoding="utf-8")
            assert all(name.startswith("centerline_extractor/") for name in installer.namelist())
            installer.extractall(folder)
        sys.path.insert(0, folder)
        import centerline_extractor

        package = Path(centerline_extractor.__file__).resolve().parent
        assert package.parent == Path(folder).resolve()
        metadata = ConfigParser(interpolation=None)
        metadata.read(package / "metadata.txt", encoding="utf-8")
        assert metadata["general"]["license"].strip()
        assert "@" in metadata["general"]["email"]
        plugin = centerline_extractor.classFactory(None)
        plugin.initGui()
        try:
            algorithm_id = "centerline_extractor:extract_centerlines"
            algorithm = app.processingRegistry().algorithmById(algorithm_id)
            assert algorithm and not algorithm.icon().pixmap(32, 32).isNull()
            help_file = Path(QUrl(algorithm.helpUrl()).toLocalFile())
            assert metadata["general"]["version"] == version
            assert version in help_file.read_text(encoding="utf-8")
            for image in ("junctions.png", "mutrah.png", "corners.png", "narrow_strips.png"):
                assert not QImage(str(help_file.parent / image)).isNull()

            sample = (ROOT / "examples" / "simple_road.zip").as_posix()
            layer = QgsVectorLayer(f"/vsizip/{sample}/Simple_Road.shp", "Road", "ogr")
            assert layer.isValid() and layer.featureCount() == 1
            counts = []
            for enabled, style, limit in [(False, 1, 2), (True, 1, 0), (True, 1, 2), (True, 2, 2)]:
                result = processing.run(algorithm_id, {
                    "INPUT": layer, "GENERALIZE": enabled, "CORNER_STYLE": style,
                    "NUDGE": limit, "OUTPUT": "memory:",
                })["OUTPUT"]
                assert result.crs() == layer.crs() and result.featureCount() == 3
                count = 0
                for feature in result.getFeatures():
                    geometry = feature.geometry()
                    assert geometry.isGeosValid()
                    assert abs(feature["length_m"] - geometry.length()) < 1e-6
                    count += sum(1 for _ in geometry.vertices())
                counts.append(count)
            raw, sharp, aligned, rounded = counts
            assert raw > sharp > aligned and rounded > aligned, counts
            print("Installer and sample checks passed", counts)
        finally:
            plugin.unload()
            sys.path.pop(0)
        assert app.processingRegistry().providerById("centerline_extractor") is None


if __name__ == "__main__":
    main()
