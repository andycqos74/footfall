"""Entry point: start the camera reader and detector, then serve the web UI with waitress."""
from __future__ import annotations

import logging
import os

from waitress import serve

from .camera import LatestFrameCamera
from .config import LineConfig, Settings
from .engine import FootfallEngine, Worker
from .storage import EventStore
from .web import create_app


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("footfall")
    s = Settings.from_env()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    log.info("Starting: source=%s conf=%.2f stride=%d anchor=%s tz=%s",
             s.camera_source, s.conf, s.frame_stride, s.anchor, s.tz)

    line_cfg = LineConfig(s.data_dir / "config.json")
    store = EventStore(s.data_dir / "footfall.db", s.tz)
    engine = FootfallEngine(s, line_cfg, store)
    camera = LatestFrameCamera(s.camera_source).start()
    worker = Worker(engine, camera, s.frame_stride).start()

    app = create_app(s, line_cfg, store, worker=worker, camera=camera)
    # Each open preview holds one thread, so leave plenty spare for the API.
    serve(app, host="0.0.0.0", port=s.port, threads=int(os.environ.get("WEB_THREADS", "12")))


if __name__ == "__main__":
    main()
