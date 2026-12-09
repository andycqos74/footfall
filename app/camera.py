"""Camera reader that always hands out the newest frame and reconnects when the stream drops.

A background thread reads frames as fast as the camera delivers them and keeps only the
latest one. The detector asks for "a frame newer than the last one I saw", so however slow
inference is, it never works through a backlog of old frames.
"""
from __future__ import annotations

import logging
import os
import threading
import time

import cv2
import numpy as np

log = logging.getLogger("footfall.camera")

OPEN_TIMEOUT_MS = 10_000
READ_TIMEOUT_MS = 10_000
MAX_BACKOFF_S = 30.0


def _parse_source(source: str):
    s = source.strip()
    if s.isdigit():
        return int(s), cv2.CAP_V4L2
    if s.startswith("/dev/video"):
        return s, cv2.CAP_V4L2
    return s, cv2.CAP_FFMPEG


class LatestFrameCamera:
    def __init__(self, source: str):
        self.source = source
        self._src, self._api = _parse_source(source)
        self._is_file = isinstance(self._src, str) and os.path.isfile(self._src)
        self._cond = threading.Condition()
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._running = False
        self._thread: threading.Thread | None = None
        self.connected = False
        self.last_error = ""
        self.fps = 0.0

    # -- lifecycle -------------------------------------------------------------
    def start(self) -> "LatestFrameCamera":
        self._running = True
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._running = False
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout=5)

    # -- consumer side -----------------------------------------------------------
    def latest(self, after_seq: int, timeout: float = 1.0) -> tuple[int, np.ndarray | None]:
        """Wait up to ``timeout`` for a frame newer than ``after_seq``; return (seq, frame)."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq > after_seq or not self._running, timeout=timeout)
            if self._seq > after_seq:
                return self._seq, self._frame
            return after_seq, None

    # -- reader thread -----------------------------------------------------------
    def _open(self) -> cv2.VideoCapture:
        params = []
        if self._api == cv2.CAP_FFMPEG:
            params = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS,
                      cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS]
        cap = cv2.VideoCapture(self._src, self._api, params)
        if cap.isOpened():
            # Keep the driver-side queue as short as possible (honoured by V4L2, ignored by some backends).
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self) -> None:
        backoff = 1.0
        while self._running:
            cap = self._open()
            if not cap.isOpened():
                self.connected = False
                self.last_error = f"could not open {self.source}"
                log.warning("Camera: %s; retrying in %.0fs", self.last_error, backoff)
                cap.release()
                self._sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue

            log.info("Camera connected: %s", self.source)
            self.connected, self.last_error, backoff = True, "", 1.0
            file_fps = cap.get(cv2.CAP_PROP_FPS) if self._is_file else 0
            frame_gap = 1.0 / file_fps if file_fps and file_fps > 0 else 0.0
            failures, t_count, n_count = 0, time.monotonic(), 0
            while self._running:
                t0 = time.monotonic()
                ok, frame = cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures >= 5 or self._is_file:
                        break
                    time.sleep(0.05)
                    continue
                failures = 0
                with self._cond:
                    self._frame = frame
                    self._seq += 1
                    self._cond.notify_all()
                n_count += 1
                if time.monotonic() - t_count >= 5:
                    self.fps = n_count / (time.monotonic() - t_count)
                    t_count, n_count = time.monotonic(), 0
                if frame_gap:  # play a video file at its own speed, like a live camera
                    time.sleep(max(0.0, frame_gap - (time.monotonic() - t0)))

            cap.release()
            self.connected = False
            if self._running:
                self.last_error = "end of file" if self._is_file else "stream dropped"
                log.warning("Camera: %s; reconnecting", self.last_error)
                self._sleep(0.2 if self._is_file else 1.0)

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.1)
