import csv
import io
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import LineConfig, Settings
from app.storage import EventStore
from app.web import create_app


def make_app(tmp_path):
    s = Settings(data_dir=tmp_path)
    cfg = LineConfig(tmp_path / "config.json")
    store = EventStore(tmp_path / "footfall.db", s.tz)
    return create_app(s, cfg, store), cfg, store


def test_line_is_saved_to_config_json(tmp_path):
    app, cfg, _ = make_app(tmp_path)
    c = app.test_client()
    r = c.post("/api/line", json={"p1": [0.2, 0.3], "p2": [0.8, 0.3]})
    assert r.status_code == 200
    r = c.post("/api/line", json={"flip": True})
    assert r.get_json() == {"p1": [0.2, 0.3], "p2": [0.8, 0.3], "flip": True}
    assert LineConfig(tmp_path / "config.json").get()["flip"] is True
    assert c.post("/api/line", json={"p1": [0.5, 0.5], "p2": [0.5, 0.5]}).status_code == 400


def test_stats_and_csv(tmp_path):
    app, _, store = make_app(tmp_path)
    now = time.time()
    store.add("in", 7, ts=now - 30)
    store.add("in", 8, ts=now - 7200)
    c = app.test_client()
    s = c.get("/api/stats").get_json()
    assert s["last_hour"] == 1
    assert sum(s["hourly"]) == s["today"]
    today = datetime.now(ZoneInfo("Europe/London")).date().isoformat()
    r = c.get(f"/export.csv?from={today}&to={today}")
    rows = list(csv.reader(io.StringIO(r.get_data(as_text=True))))
    assert rows[0] == ["timestamp_local", "timestamp_utc", "direction", "track_id"]
    assert [r[3] for r in rows[1:]][-1] == "7"
