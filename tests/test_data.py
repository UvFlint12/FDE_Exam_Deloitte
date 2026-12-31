from datetime import date

import pytest

from app.data import DATA, is_stale, load, resolve


@pytest.fixture(scope="module")
def snap():
    return load()


def test_resolve_accepts_old_new_and_lower_case(snap):
    assert resolve(" djt ", snap) == resolve("PBI", snap) == "PBI"


def test_resolve_names_the_unknown_code(snap):
    with pytest.raises(ValueError, match="LHR"):
        resolve("LHR", snap)


def test_is_stale():
    m = {"period": {"end": "2026-09"}}
    assert not is_stale(m, date(2027, 3, 31))
    assert is_stale(m, date(2027, 4, 1))


# Checks on the committed snapshot. They hold for any sane refresh.

def test_snapshot_covers_twelve_months_and_key_airports(snap):
    assert sorted(snap.routes.month.unique()) == list(range(1, 13))
    assert {"BOS", "SFO", "LAX", "SNA", "ANC", "PBI"} <= set(snap.airports.index)


def test_snapshot_shows_known_facts(snap):
    a = snap.airports
    assert a.loc["SFO", "atc_delay_min"] > a.loc["LAX", "atc_delay_min"]
    assert a.loc["PBI", "passengers"] / a.loc["PBI", "prev_passengers"] > .9   # the code change is joined
    assert set(snap.constraints.code) <= set(a.index)


def test_listed_limits_are_present(snap):    # without its limit, a capped airport looks free to grow
    assert set(snap.constraints.code) == {"DAL", "DCA", "EWR", "JFK", "LGA", "LGB", "ORD", "SFO", "SNA"}


def test_snapshot_stays_small():
    assert sum(f.stat().st_size for f in DATA.iterdir()) < 5_000_000
