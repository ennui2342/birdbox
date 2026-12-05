"""Renderer logic that doesn't need a database or files."""
from datetime import date, datetime

from birdbox_watcher import render as R


def ts(d, hm):
    h, m = hm.split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m), tzinfo=R.TZ).timestamp()


D = date(2026, 12, 5)


def ep(kind, start, secs=4, entrance=0.5, floor=0.0, i=1):
    s = ts(D, start)
    return dict(id=i, start=s, end=s + secs, kind=kind, entrance=entrance, floor=floor)


def test_actogram_row_night_known_and_visits():
    ir = {m: m < 465 or m >= 960 for m in range(1440)}          # night to 07:45 and from 16:00
    row = R.actogram_row(D, [ep("entrance", "09:24"), ep("lighting", "10:00"), ep("inside", "11:30")], ir)
    assert row["night"] == [[0, 465], [960, 1440]]
    assert row["known"] == [[0, 1440]]
    assert row["visits"] == [564.0] and row["inside"] == [690.0]  # lighting is never shown


def test_actogram_row_blank_without_data():
    ir = {m: False for m in range(720, 1440)}                   # recording began at noon
    assert R.actogram_row(D, [], ir)["known"] == [[720, 1440]]


def test_day_summary_counts_and_light_switches():
    ir = {m: m < 465 or m >= 960 for m in range(1440)}
    s = R.day_summary(D, [ep("entrance", "09:24"), ep("entrance", "09:31"), ep("box", "07:45"), ep("inside", "12:00")], ir)
    assert (s["visits"], s["inside"], s["first_visit"], s["last_visit"]) == (2, 1, "09:24", "12:00")
    assert s["light"] == ["07:45", "16:00"]


def test_best_visits_prefers_going_in_then_longer():
    eps = [ep("entrance", "09:00", secs=20, i=1), ep("inside", "10:00", secs=3, floor=0.4, i=2),
           ep("entrance", "11:00", secs=5, i=3), ep("lighting", "12:00", secs=60, i=4), ep("entrance", "13:00", secs=2, i=5)]
    best = R.best_visits(eps, n=3)
    assert [e["id"] for e in best] == [1, 2, 3]   # in time order; the lighting episode never counts
