import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("YOLO_CONFIG_DIR", "/tmp/Ultralytics")


def model_path() -> str:
    """Weights baked into the image, else a local copy, else let Ultralytics download them."""
    for p in (os.environ.get("YOLO_MODEL"), "/opt/models/yolo11n.pt", str(ROOT / "yolo11n.pt")):
        if p and Path(p).exists():
            return p
    return "yolo11n.pt"
