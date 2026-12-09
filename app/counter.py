"""Line-crossing logic. Pure geometry, no camera or model, so it is easy to test."""
from __future__ import annotations

from dataclasses import dataclass, field

Point = tuple[float, float]


def anchor_point(box: tuple[float, float, float, float], anchor: str) -> Point:
    """Tracking point for an xyxy box: bottom-centre (feet, side-on camera) or centre (overhead)."""
    x1, y1, x2, y2 = box
    cx = (x1 + x2) / 2.0
    if anchor == "center":
        return cx, (y1 + y2) / 2.0
    return cx, y2


def _cross(a: Point, b: Point, p: Point) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


@dataclass
class _Track:
    side: int = 0          # last confident side: -1 outside, +1 inside, 0 unknown
    last_pt: Point | None = None
    last_seen: int = 0
    counted: bool = False


@dataclass
class LineCounter:
    """Counts tracks that cross a line from the outside to the inside, once per track.

    The line runs p1 -> p2 in pixel coordinates. Points to the right of that direction
    (positive cross product, in image coordinates with y pointing down) are "inside";
    ``flip`` swaps the sides. Points within ``deadband`` pixels of the line keep their
    previous side, so jitter on the line cannot trigger a count.
    """

    p1: Point
    p2: Point
    flip: bool = False
    deadband: float = 4.0
    segment_margin: float = 0.05   # how far past each end of the line a crossing still counts
    forget_after: int = 150        # frames without a sighting before a track is dropped
    _tracks: dict[int, _Track] = field(default_factory=dict)
    _frame: int = 0

    def set_line(self, p1: Point, p2: Point, flip: bool) -> None:
        self.p1, self.p2, self.flip = p1, p2, flip
        # Sides are relative to the line, so start every track afresh.
        for t in self._tracks.values():
            t.side, t.last_pt = 0, None

    def side_of(self, p: Point) -> int:
        length = ((self.p2[0] - self.p1[0]) ** 2 + (self.p2[1] - self.p1[1]) ** 2) ** 0.5 or 1.0
        dist = _cross(self.p1, self.p2, p) / length
        if abs(dist) <= self.deadband:
            return 0
        s = 1 if dist > 0 else -1
        return -s if self.flip else s

    def _within_segment(self, a: Point, b: Point) -> bool:
        """Does the movement a -> b cross the line between its endpoints (plus a margin)?"""
        dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        ca, cb = _cross(self.p1, self.p2, a), _cross(self.p1, self.p2, b)
        if ca == cb:
            t = 0.5
        else:
            t = ca / (ca - cb)
        ix, iy = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
        u = ((ix - self.p1[0]) * dx + (iy - self.p1[1]) * dy) / (dx * dx + dy * dy or 1.0)
        return -self.segment_margin <= u <= 1.0 + self.segment_margin

    def update(self, tracks: dict[int, Point]) -> list[int]:
        """Feed this frame's {track_id: point}. Returns the track ids that just entered."""
        self._frame += 1
        entered: list[int] = []
        for tid, pt in tracks.items():
            tr = self._tracks.setdefault(tid, _Track())
            tr.last_seen = self._frame
            side = self.side_of(pt)
            if side == 0:
                continue  # in the deadband: wait until it is clearly on one side
            if (tr.side == -1 and side == 1 and not tr.counted
                    and tr.last_pt is not None and self._within_segment(tr.last_pt, pt)):
                tr.counted = True
                entered.append(tid)
            tr.side, tr.last_pt = side, pt
        stale = [tid for tid, t in self._tracks.items() if self._frame - t.last_seen > self.forget_after]
        for tid in stale:
            del self._tracks[tid]
        return entered

    def is_counted(self, tid: int) -> bool:
        t = self._tracks.get(tid)
        return bool(t and t.counted)
