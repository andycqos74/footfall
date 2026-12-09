"""Fast unit tests for the line geometry (no model needed)."""
from app.counter import LineCounter, anchor_point

# Vertical line at x=100 from top to bottom. With flip=False the inside is x < 100.
def make(flip=False):
    return LineCounter((100, 0), (100, 200), flip=flip, deadband=3)


def walk(c, xs, tid=1, y=100):
    hits = []
    for x in xs:
        hits += c.update({tid: (x, y)})
    return hits


def test_outside_to_inside_counts_once():
    c = make()
    assert walk(c, [160, 130, 105, 95, 70, 40]) == [1]


def test_inside_to_outside_does_not_count():
    assert walk(make(), [40, 70, 95, 105, 160]) == []


def test_flip_swaps_direction():
    assert walk(make(flip=True), [40, 70, 95, 105, 160]) == [1]


def test_back_and_forth_counts_once_per_track():
    c = make()
    assert walk(c, [150, 50, 150, 50, 150, 50]) == [1]


def test_jitter_on_the_line_does_not_count():
    assert walk(make(), [101, 99, 102, 98, 101, 99]) == []


def test_crossing_beyond_the_end_of_the_line_is_ignored():
    c = make()
    assert walk(c, [150, 50], y=400) == []


def test_separate_tracks_count_separately():
    c = make()
    c.update({1: (150, 50), 2: (150, 150)})
    assert sorted(c.update({1: (50, 50), 2: (50, 150)})) == [1, 2]


def test_anchor_points():
    box = (10, 20, 30, 100)
    assert anchor_point(box, "bottom") == (20, 100)
    assert anchor_point(box, "center") == (20, 60)
