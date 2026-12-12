"""Build the QGIS installer from the Centerline package."""
from configparser import ConfigParser
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "centerline_extractor"


def main():
    metadata = ConfigParser(interpolation=None)
    metadata.read(PACKAGE / "metadata.txt", encoding="utf-8")
    version = metadata["general"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a three-part version in metadata.txt")

    output = ROOT / "dist" / f"Centerline-{version}.zip"
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as staging:
        temporary = Path(staging) / output.name
        with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
            for path in sorted(PACKAGE.rglob("*")):
                relative = path.relative_to(ROOT)
                if not path.is_file() or path.suffix in {".pyc", ".pyo"}:
                    continue
                if "__pycache__" in relative.parts or path.name.startswith("."):
                    continue
                archive.write(path, relative)
        with ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP integrity check failed")
        temporary.replace(output)
    print(output)


if __name__ == "__main__":
    main()
