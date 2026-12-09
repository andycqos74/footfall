"""SQLite store for crossing events. Only timestamp, direction and track id: no images, no video."""
from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL    NOT NULL,          -- unix epoch seconds (UTC)
    direction TEXT    NOT NULL,          -- 'in' (entries only for now)
    track_id  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


class EventStore:
    def __init__(self, path: Path, tz: ZoneInfo):
        self.path = Path(path)
        self.tz = tz
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)

    def add(self, direction: str, track_id: int, ts: float | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (ts, direction, track_id) VALUES (?, ?, ?)",
                (time.time() if ts is None else ts, direction, int(track_id)),
            )

    def _day_bounds(self, d: date) -> tuple[float, float]:
        """Epoch bounds of a local calendar day (handles the 23h/25h clock-change days)."""
        start = datetime.combine(d, datetime.min.time(), tzinfo=self.tz)
        end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=self.tz)
        return start.timestamp(), end.timestamp()

    def count(self, start: float, end: float, direction: str = "in") -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM events WHERE ts >= ? AND ts < ? AND direction = ?",
                (start, end, direction),
            ).fetchone()
        return int(row[0])

    def stats(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        local_now = datetime.fromtimestamp(now, self.tz)
        today = local_now.date()
        start, end = self._day_bounds(today)
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts FROM events WHERE ts >= ? AND ts < ? AND direction = 'in'", (start, end)
            ).fetchall()
        hourly = [0] * 24
        for (ts,) in rows:
            hourly[datetime.fromtimestamp(ts, self.tz).hour] += 1
        return {
            "date": today.isoformat(),
            "hour": local_now.hour,
            "today": len(rows),
            "last_hour": self.count(now - 3600, now + 1),
            "hourly": hourly,
        }

    def export_csv(self, start_day: date, end_day: date) -> str:
        """CSV of every event between two local dates, inclusive."""
        start, _ = self._day_bounds(start_day)
        _, end = self._day_bounds(end_day)
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, direction, track_id FROM events WHERE ts >= ? AND ts < ? ORDER BY ts",
                (start, end),
            ).fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["timestamp_local", "timestamp_utc", "direction", "track_id"])
        for ts, direction, tid in rows:
            local = datetime.fromtimestamp(ts, self.tz)
            utc = datetime.fromtimestamp(ts, ZoneInfo("UTC"))
            w.writerow([local.isoformat(timespec="seconds"), utc.isoformat(timespec="seconds"), direction, tid])
        return buf.getvalue()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
