"""Detection + tracking + counting for one frame, and the worker loop that feeds it from the camera."""
from __future__ import annotations

import logging
import threading
import time

import cv2
import numpy as np

from .config import LineConfig, Settings
from .counter import LineCounter, anchor_point
from .storage import EventStore

log = logging.getLogger("footfall.engine")

PERSON = 0
GREEN, ORANGE, YELLOW, WHITE, BLACK = (80, 200, 80), (0, 150, 255), (0, 230, 255), (255, 255, 255), (0, 0, 0)


class FootfallEngine:
    """Runs YOLO + ByteTrack on a frame, updates the line counter and records entries."""

    def __init__(self, settings: Settings, line_cfg: LineConfig, store: EventStore, model=None):
        self.s = settings
        self.line_cfg = line_cfg
        self.store = store
        if model is None:
            from ultralytics import YOLO
            model = YOLO(settings.model_path, task="detect")
        self.model = model
        self.counter = LineCounter((0, 0), (1, 1))
        self._line_version = -1
        self._frame_size: tuple[int, int] | None = None
        self.entries_since_start = 0

    def _sync_line(self, w: int, h: int) -> None:
        if self._line_version == self.line_cfg.version and self._frame_size == (w, h):
            return
        cfg = self.line_cfg.get()
        p1 = (cfg["p1"][0] * w, cfg["p1"][1] * h)
        p2 = (cfg["p2"][0] * w, cfg["p2"][1] * h)
        self.counter.set_line(p1, p2, cfg["flip"])
        # Deadband scales with the image so it means the same at 640px and 1920px.
        self.counter.deadband = max(2.0, 0.006 * max(w, h))
        self._line_version, self._frame_size = self.line_cfg.version, (w, h)

    def process(self, frame: np.ndarray, annotate: bool = True) -> tuple[list[int], np.ndarray | None]:
        h, w = frame.shape[:2]
        self._sync_line(w, h)
        result = self.model.track(
            frame, persist=True, tracker="bytetrack.yaml", classes=[PERSON],
            conf=self.s.conf, imgsz=self.s.imgsz, device="cpu", verbose=False,
        )[0]

        boxes: list[tuple[int, tuple[float, float, float, float]]] = []
        if result.boxes is not None and result.boxes.id is not None:
            ids = result.boxes.id.int().tolist()
            xyxy = result.boxes.xyxy.tolist()
            boxes = list(zip(ids, [tuple(b) for b in xyxy]))
        points = {tid: anchor_point(box, self.s.anchor) for tid, box in boxes}

        entered = self.counter.update(points)
        for tid in entered:
            self.store.add("in", tid)
            self.entries_since_start += 1
            log.info("Entry counted (track %d)", tid)

        if not annotate:
            return entered, None
        return entered, self.annotate(frame, result, boxes, points)

    def annotate(self, frame, result, boxes, points) -> np.ndarray:
        out = frame.copy()
        scale = max(1.0, max(out.shape[:2]) / 720)
        th = max(1, int(round(2 * scale)))
        # Untracked detections (not yet confirmed by the tracker) as thin grey boxes.
        if result.boxes is not None and result.boxes.id is None:
            for b in result.boxes.xyxy.tolist():
                cv2.rectangle(out, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (160, 160, 160), 1)
        for tid, (x1, y1, x2, y2) in boxes:
            colour = GREEN if self.counter.is_counted(tid) else ORANGE
            cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), colour, th)
            label = f"#{tid}"
            cv2.putText(out, label, (int(x1), max(12, int(y1) - 6)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.5 * scale, colour, th, cv2.LINE_AA)
            px, py = points[tid]
            cv2.circle(out, (int(px), int(py)), max(3, th * 2), colour, -1)

        p1, p2 = self.counter.p1, self.counter.p2
        a, b = (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1]))
        cv2.line(out, a, b, BLACK, th + 3, cv2.LINE_AA)
        cv2.line(out, a, b, YELLOW, th + 1, cv2.LINE_AA)
        # Arrow from the middle of the line towards the "inside" (entry) side.
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        n = (-dy, dx) if not self.counter.flip else (dy, -dx)
        norm = (n[0] ** 2 + n[1] ** 2) ** 0.5 or 1.0
        L = 40 * scale
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        tip = (int(mid[0] + n[0] / norm * L), int(mid[1] + n[1] / norm * L))
        cv2.arrowedLine(out, (int(mid[0]), int(mid[1])), tip, YELLOW, th + 1, cv2.LINE_AA, tipLength=0.35)
        (tw, tht), _ = cv2.getTextSize("IN", cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale, th)
        lx = int(mid[0] + n[0] / norm * (L + tw)) - tw // 2
        ly = int(mid[1] + n[1] / norm * (L + tht)) + tht // 2
        cv2.putText(out, "IN", (lx, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale, BLACK, th + 2, cv2.LINE_AA)
        cv2.putText(out, "IN", (lx, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale, YELLOW, th, cv2.LINE_AA)
        return out


class Worker:
    """Pulls the newest camera frame, runs the engine and keeps the latest preview JPEG."""

    PREVIEW_MAX_WIDTH = 960

    def __init__(self, engine: FootfallEngine, camera, stride: int):
        self.engine = engine
        self.camera = camera
        self.stride = max(1, stride)
        self._jpeg_cond = threading.Condition()
        self._jpeg: bytes | None = None
        self._jpeg_seq = 0
        self._running = False
        self.proc_fps = 0.0
        self.last_frame_at = 0.0

    def start(self) -> "Worker":
        self._running = True
        threading.Thread(target=self._run, name="worker", daemon=True).start()
        return self

    def stop(self) -> None:
        self._running = False

    def _run(self) -> None:
        seq = 0
        t_count, n_count = time.monotonic(), 0
        while self._running:
            # Ask for a frame at least `stride` frames newer than the last one we used.
            new_seq, frame = self.camera.latest(after_seq=seq + self.stride - 1, timeout=1.0)
            if frame is None:
                continue
            seq = new_seq
            try:
                _, annotated = self.engine.process(frame)
            except Exception:  # keep counting even if one frame fails
                log.exception("Frame processing failed")
                continue
            self.last_frame_at = time.time()
            self._publish(annotated)
            n_count += 1
            if time.monotonic() - t_count >= 5:
                self.proc_fps = n_count / (time.monotonic() - t_count)
                t_count, n_count = time.monotonic(), 0

    def _publish(self, img: np.ndarray) -> None:
        h, w = img.shape[:2]
        if w > self.PREVIEW_MAX_WIDTH:
            img = cv2.resize(img, (self.PREVIEW_MAX_WIDTH, int(h * self.PREVIEW_MAX_WIDTH / w)),
                             interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if not ok:
            return
        with self._jpeg_cond:
            self._jpeg = buf.tobytes()
            self._jpeg_seq += 1
            self._jpeg_cond.notify_all()

    def next_jpeg(self, after_seq: int, timeout: float = 5.0) -> tuple[int, bytes | None]:
        with self._jpeg_cond:
            self._jpeg_cond.wait_for(lambda: self._jpeg_seq > after_seq, timeout=timeout)
            return self._jpeg_seq, self._jpeg
