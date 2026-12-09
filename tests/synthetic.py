"""Build a synthetic video of a real person cut-out walking across the frame.

The cut-out comes from the sample photo that ships inside the ultralytics package
(bus.jpg), so the test needs no network access and no extra files.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def person_sprite(model, height: int = 260) -> np.ndarray:
    import ultralytics

    photo = Path(ultralytics.__file__).parent / "assets" / "bus.jpg"
    img = cv2.imread(str(photo))
    res = model.predict(img, classes=[0], conf=0.5, verbose=False, device="cpu")[0]
    boxes = res.boxes.xyxy.cpu().numpy()
    if len(boxes) == 0:
        raise RuntimeError("no person found in the sample photo")
    # The tallest box is a whole standing person.
    x1, y1, x2, y2 = max(boxes, key=lambda b: b[3] - b[1]).astype(int)
    pad = 12
    crop = img[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]
    scale = height / crop.shape[0]
    return cv2.resize(crop, (int(crop.shape[1] * scale), height), interpolation=cv2.INTER_AREA)


def background(w: int, h: int) -> np.ndarray:
    bg = np.zeros((h, w, 3), np.uint8)
    bg[:] = (170, 175, 180)                          # wall
    bg[int(h * 0.75):] = (95, 100, 105)              # floor
    for x in range(0, w, 80):                        # a little texture so it is not a flat field
        cv2.line(bg, (x, int(h * 0.75)), (x, h), (85, 90, 95), 2)
    return bg


def make_walk_video(path: Path, sprite: np.ndarray, *, left_to_right: bool,
                    w: int = 640, h: int = 400, frames: int = 50, fps: int = 10) -> Path:
    bg = background(w, h)
    sh, sw = sprite.shape[:2]
    top = h - sh - 20
    start, end = 10, w - sw - 10
    if not left_to_right:
        start, end = end, start
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    assert out.isOpened(), "could not open VideoWriter"
    for i in range(frames):
        x = int(round(start + (end - start) * i / (frames - 1)))
        frame = bg.copy()
        frame[top:top + sh, x:x + sw] = sprite
        out.write(frame)
    out.release()
    return path
