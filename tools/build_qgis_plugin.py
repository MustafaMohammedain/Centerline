"""Validate the plugin and write a reproducible QGIS installer."""
from configparser import ConfigParser
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "qgis_plugin" / "centerline_extractor"


def main():
    metadata = ConfigParser(interpolation=None)
    metadata.read(PACKAGE / "metadata.txt", encoding="utf-8")
    info = metadata["general"]
    version = info["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a three-part version in metadata.txt")
    license_path = ROOT / "LICENSE"
    if not license_path.is_file() or not license_path.read_text(encoding="utf-8").strip():
        raise ValueError("Missing or empty repository LICENSE")
    for field in ("license", "author", "email", "homepage", "repository", "tracker"):
        if not info.get(field, "").strip():
            raise ValueError(f"Missing {field} in metadata.txt")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", info["email"]):
        raise ValueError("Invalid contact email in metadata.txt")
    output = ROOT / "dist" / f"Centerline-{version}.zip"
    files = [p for p in PACKAGE.rglob("*") if p.is_file()
             and not any(part.startswith((".", "__pycache__")) for part in p.relative_to(PACKAGE).parts)
             and p.suffix in {".py", ".txt", ".svg", ".png", ".html"}
             and not (p.parent == PACKAGE and p.suffix in {".svg", ".png"} and p.name != info["icon"])]
    for required in ("__init__.py", "plugin.py", info["icon"], "docs/index.html"):
        if PACKAGE / required not in files:
            raise ValueError(f"Missing {required}")
    for path in files:
        if path.suffix == ".py":
            compile(path.read_bytes(), str(path), "exec")
    help_page = PACKAGE / "docs/index.html"
    for src in re.findall(r'src="([^"]+)"', help_page.read_text(encoding="utf-8")):
        if (help_page.parent / src).resolve() not in files:
            raise ValueError(f"Missing help image {src}")

    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        target = Path(temp) / output.name
        with ZipFile(target, "w") as archive:
            # QGIS checks for an extensionless LICENSE next to metadata.txt.
            entries = {p.relative_to(PACKAGE.parent).as_posix(): p for p in files}
            entries[f"{PACKAGE.name}/LICENSE"] = license_path
            for name, path in sorted(entries.items()):
                entry = ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                data = path.read_bytes()
                if path.suffix != ".png":
                    data = data.replace(b"\r\n", b"\n")
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
        with ZipFile(target) as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP integrity check failed")
            if not archive.read(f"{PACKAGE.name}/LICENSE").strip():
                raise ValueError("Missing license text in plugin ZIP")
        target.replace(output)
    print(f"{info['name']} {version} - {output}")


if __name__ == "__main__":
    main()
