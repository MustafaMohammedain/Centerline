"""Make the QGIS plugin package importable when running python -m tests.<check>."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qgis_plugin"))
