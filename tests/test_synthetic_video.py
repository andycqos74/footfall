"""End-to-end: a synthetic video of a person crossing the line raises the count by exactly 1."""
import cv2
import pytest

from app.config import LineConfig, Settings
from app.engine import FootfallEngine
from app.storage import EventStore

from .conftest import model_path
from .synthetic import make_walk_video, person_sprite

ultralytics = pytest.importorskip("ultralytics")


@pytest.fixture(scope="module")
def sprite():
    return person_sprite(ultralytics.YOLO(model_path()))


def run_video(tmp_path, video, flip=False):
    s = Settings(data_dir=tmp_path, conf=0.35, anchor="bottom", model_path=model_path())
    cfg = LineConfig(tmp_path / "config.json")
    # A vertical line down the middle. With flip=False the inside is the left half,
    # so walking right-to-left is an entry.
    cfg.update({"p1": [0.5, 0.05], "p2": [0.5, 0.98], "flip": flip})
    store = EventStore(tmp_path / "footfall.db", s.tz)
    engine = FootfallEngine(s, cfg, store, model=ultralytics.YOLO(s.model_path))

    before = store.stats()["today"]
    cap = cv2.VideoCapture(str(video))
    frames = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        engine.process(frame, annotate=(frames % 10 == 0))  # exercise the drawing code too
        frames += 1
    cap.release()
    assert frames > 30
    return store.stats()["today"] - before


def test_person_crossing_inwards_counts_exactly_one(tmp_path, sprite):
    video = make_walk_video(tmp_path / "in.mp4", sprite, left_to_right=False)
    assert run_video(tmp_path, video) == 1


def test_person_crossing_outwards_counts_nothing(tmp_path, sprite):
    video = make_walk_video(tmp_path / "out.mp4", sprite, left_to_right=True)
    assert run_video(tmp_path, video) == 0


def test_flip_makes_the_other_direction_count(tmp_path, sprite):
    video = make_walk_video(tmp_path / "flip.mp4", sprite, left_to_right=True)
    assert run_video(tmp_path, video, flip=True) == 1
