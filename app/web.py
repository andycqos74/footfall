"""Flask web UI: live preview, line setup, today's stats and CSV export."""
from __future__ import annotations

import time
from datetime import date, datetime

import cv2
import numpy as np
from flask import Flask, Response, abort, jsonify, render_template, request

BOUNDARY = b"frame"


def _placeholder_jpeg(text: str) -> bytes:
    img = np.full((360, 640, 3), 40, np.uint8)
    cv2.putText(img, text, (30, 190), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (200, 200, 200), 2, cv2.LINE_AA)
    return cv2.imencode(".jpg", img)[1].tobytes()


def create_app(settings, line_cfg, store, worker=None, camera=None) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/stream.mjpg")
    def stream():
        def gen():
            seq = 0
            waiting = _placeholder_jpeg("Waiting for camera...")
            while True:
                jpeg = None
                if worker is not None:
                    seq, jpeg = worker.next_jpeg(seq, timeout=5.0)
                    # No new frame in 5s: show the placeholder so the browser knows we are alive.
                    if worker.last_frame_at < time.time() - 5:
                        jpeg = waiting
                else:
                    time.sleep(1)
                jpeg = jpeg or waiting
                yield (b"--" + BOUNDARY + b"\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")

        return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=" + BOUNDARY.decode(),
                        headers={"Cache-Control": "no-store"})

    @app.get("/api/line")
    def get_line():
        return jsonify(line_cfg.get())

    @app.post("/api/line")
    def set_line():
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(line_cfg.update(body))
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return jsonify({"error": str(e)}), 400

    @app.get("/api/stats")
    def stats():
        return jsonify(store.stats())

    @app.get("/api/status")
    def status():
        return jsonify({
            "camera_connected": bool(camera and camera.connected),
            "camera_error": getattr(camera, "last_error", ""),
            "camera_fps": round(getattr(camera, "fps", 0.0), 1),
            "processing_fps": round(getattr(worker, "proc_fps", 0.0), 1),
            "anchor": settings.anchor,
            "conf": settings.conf,
            "frame_stride": settings.frame_stride,
            "timezone": str(settings.tz),
        })

    @app.get("/healthz")
    def healthz():
        fresh = worker is not None and worker.last_frame_at > time.time() - 30
        return (jsonify({"ok": fresh}), 200 if fresh else 503)

    @app.get("/export.csv")
    def export_csv():
        today = datetime.now(settings.tz).date()
        try:
            start = date.fromisoformat(request.args.get("from") or today.isoformat())
            end = date.fromisoformat(request.args.get("to") or start.isoformat())
        except ValueError:
            abort(400, "Dates must be YYYY-MM-DD")
        if end < start:
            start, end = end, start
        body = store.export_csv(start, end)
        name = f"footfall_{start.isoformat()}_{end.isoformat()}.csv"
        return Response(body, mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return app
