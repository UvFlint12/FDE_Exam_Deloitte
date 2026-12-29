import pandas as pd
import pytest

from app.data import load
from app.estimates import long_haul, unmet_demand, unserved_per_seat


def routes_frame(rows):
    return pd.DataFrame(rows, columns=["origin", "dest", "month", "passengers", "seats", "flights"])


def lh_frame(rows):
    return pd.DataFrame(rows, columns=["origin", "kind", "dest", "gate_min", "air_min", "estimated", "flights"])


@pytest.mark.parametrize("lf,k,expected", [
    (.5, .2, 0), (.8, .3, .0402), (.9, .2, .0566), (.9, .3, .1571), (.9, .4, .3435), (.97, .3, .533)])
def test_unserved_per_seat(lf, k, expected):
    assert unserved_per_seat(lf, k) == pytest.approx(expected, abs=.001)


def test_load_factor_is_capped():
    assert unserved_per_seat(1.0, .3) == unserved_per_seat(.97, .3)


def test_unmet_demand_skips_thin_routes_and_converts_to_flights():
    r = routes_frame([("SFO", "BOS", 1, 900, 1000, 10), ("SFO", "EUG", 1, 700, 700, 7), ("LAX", "BOS", 1, 9, 9, 9)])
    out = unmet_demand(r, "SFO")
    m = out["middle"]
    assert m["passengers"] == pytest.approx(157.1, abs=1)
    assert m["share"] == pytest.approx(157.1 / 1600, abs=.001)
    assert m["flights_per_day"] == pytest.approx(157.1 / (.85 * 100) / 365, abs=.001)
    assert out["low"]["passengers"] < m["passengers"] < out["high"]["passengers"]
    assert out["top_routes"] == [("BOS", pytest.approx(157.1, abs=1))]


def test_unmet_demand_adds_months_of_a_route():
    r = routes_frame([("SFO", "BOS", 1, 900, 1000, 10), ("SFO", "BOS", 2, 900, 1000, 10)])
    assert unmet_demand(r, "SFO")["top_routes"] == [("BOS", pytest.approx(314.2, abs=2))]


def test_airport_without_usable_routes_gives_none():
    r = routes_frame([("SFO", "EUG", 1, 70, 70, 7)])
    assert unmet_demand(r, "SFO") is None and unmet_demand(r, "XXX") is None
    empty_planes = routes_frame([("A52", "ANC", 1, 0, 90, 10)])    # seats offered, nobody on board
    assert unmet_demand(empty_planes, "A52") is None


def test_long_haul_shares():
    f = lh_frame([("ANC", "passenger", "", 0, 0, False, 90), ("ANC", "passenger", "LHR", 540, 510, True, 10),
                  ("ANC", "cargo", "", 0, 0, False, 20), ("ANC", "cargo", "ORD", 365, 340, False, 20),
                  ("ANC", "cargo", "HKG", 600, 570, False, 10), ("BOS", "cargo", "HKG", 900, 870, False, 99)])
    x = long_haul(f, "ANC")
    assert (x["passenger"]["share"], x["cargo"]["share"]) == (.10, .60)
    assert x["combined"]["share"] == pytest.approx(40 / 150)
    assert x["air_time_share"] == pytest.approx(20 / 150)
    assert x["cargo_part_of_long"] == .75 and x["estimated_part_of_long"] == .25
    assert x["top_dests"] == [("ORD", 20), ("LHR", 10), ("HKG", 10)]


def test_exactly_the_threshold_counts():
    f = lh_frame([("ANC", "cargo", "ORD", 360, 340, False, 1), ("ANC", "cargo", "MEM", 359.9, 340, False, 1)])
    assert long_haul(f, "ANC")["cargo"]["share"] == .5
    assert long_haul(f, "ANC", hours=5.5)["cargo"]["share"] == 1


def test_no_flights_gives_none_not_zero_division():
    x = long_haul(lh_frame([("ORH", "passenger", "", 0, 0, False, 5)]), "ORH")
    assert x["cargo"]["share"] is None and x["passenger"]["share"] == 0
    assert x["cargo_part_of_long"] is None and x["top_dests"] == []


@pytest.mark.parametrize("hours", [0, 3.9, 20.1, float("nan")])
def test_hours_outside_4_to_20_is_refused(hours):
    with pytest.raises(ValueError, match="4"):
        long_haul(lh_frame([]), "ANC", hours)


def test_real_estimates_are_plausible():
    snap = load()
    sfo, anc = unmet_demand(snap.routes, "SFO"), long_haul(snap.long_haul, "ANC")
    assert 0 < sfo["low"]["share"] < sfo["middle"]["share"] < sfo["high"]["share"] < .5
    assert anc["passenger"]["share"] < anc["combined"]["share"] < anc["cargo"]["share"]
