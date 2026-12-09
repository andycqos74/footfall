"""Settings from environment variables, plus the line config saved in /data/config.json."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    camera_source: str = "/dev/video0"
    conf: float = 0.35
    frame_stride: int = 1
    anchor: str = "bottom"  # "bottom" (side-on camera) or "center" (overhead camera)
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("Europe/London"))
    data_dir: Path = Path("/data")
    model_path: str = "/opt/models/yolo11n.pt"
    imgsz: int = 640
    port: int = 8080

    def __post_init__(self):
        anchor = (self.anchor or "").strip().lower()
        anchor = {"centre": "center"}.get(anchor, anchor)
        object.__setattr__(self, "anchor", anchor if anchor in ("bottom", "center") else "bottom")

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ
        return cls(
            camera_source=e.get("CAMERA_SOURCE", "/dev/video0"),
            conf=_env_float("CONF", 0.35),
            frame_stride=_env_int("FRAME_STRIDE", 1),
            anchor=e.get("ANCHOR", "bottom"),
            tz=ZoneInfo(e.get("TZ") or "Europe/London"),
            data_dir=Path(e.get("DATA_DIR", "/data")),
            model_path=e.get("YOLO_MODEL", "/opt/models/yolo11n.pt"),
            imgsz=_env_int("IMGSZ", 640),
            port=_env_int("PORT", 8080),
        )


# Line endpoints are stored normalised (0..1) so they survive a change of camera resolution.
DEFAULT_LINE = {"p1": [0.5, 0.1], "p2": [0.5, 0.9], "flip": False}


class LineConfig:
    """Thread-safe holder for the counting line, persisted as JSON."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._data = dict(DEFAULT_LINE)
        self.version = 0
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text())
            self._data = self._validate(raw)
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            # A broken file should not stop counting; keep the default line.
            pass

    @staticmethod
    def _validate(raw: dict) -> dict:
        def pt(v):
            x, y = float(v[0]), float(v[1])
            return [min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)]

        p1, p2 = pt(raw["p1"]), pt(raw["p2"])
        if p1 == p2:
            raise ValueError("line endpoints must differ")
        return {"p1": p1, "p2": p2, "flip": bool(raw.get("flip", False))}

    def get(self) -> dict:
        with self._lock:
            return {"p1": list(self._data["p1"]), "p2": list(self._data["p2"]), "flip": self._data["flip"]}

    def update(self, raw: dict) -> dict:
        merged = self.get()
        merged.update({k: v for k, v in raw.items() if k in ("p1", "p2", "flip")})
        data = self._validate(merged)
        with self._lock:
            self._data = data
            self.version += 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2))
            os.replace(tmp, self.path)
        return self.get()
