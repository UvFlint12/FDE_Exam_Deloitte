from itertools import product

import pandas as pd
import pytest

from app.data import load
from app.scoring import WEIGHTS, add_limits, merged_weights, percentile, rank_range, recommendation, score_airports

COLUMNS = ["passengers", "seats", "prev_passengers", "enpl_2026", "enpl_2035", "late_share", "taxi_out_min",
           "atc_delay_min"]


def frame(**rows):
    return pd.DataFrame.from_dict(rows, orient="index", columns=COLUMNS).astype(float).rename_axis("code")


FOUR = frame(AAA=[90, 100, 80, 100, 300, .30, 20, 10],
             BBB=[80, 100, 80, 100, 200, .20, 15, 5],
             CCC=[70, 100, 70, 100, 150, .10, 10, 1],
             DDD=[60, 100, 40, 100, 120, None, None, None])
NO_CAPS = pd.DataFrame(columns=["code", "text", "source_url"])


def test_percentile_shares_ties():
    assert percentile(pd.Series([10, 20, 20, 40])).tolist() == [12.5, 50, 50, 87.5]


def test_scores_and_missing_congestion_is_reweighted():
    s = score_airports(FOUR, us_passengers=300)
    assert s.score.round(2).to_dict() == {"AAA": 81.67, "BBB": 52.5, "CCC": 30.83, "DDD": 31.25}
    assert s.partial.to_dict() == {"AAA": False, "BBB": False, "CCC": False, "DDD": True}
    assert s.band.to_dict() == {"AAA": "strong", "BBB": "moderate", "CCC": "weak", "DDD": "moderate"}


def test_weights_change_the_order():
    assert score_airports(FOUR, 300, {**WEIGHTS, "growth": 1000}).score.idxmax() == "DDD"


def test_partial_weights_keep_the_other_defaults():
    pd.testing.assert_frame_equal(score_airports(FOUR, 300, {"growth": 50}),
                                  score_airports(FOUR, 300, {**WEIGHTS, "growth": 50}))


def test_weights_are_percentages_that_add_up_to_100():
    assert merged_weights({"congestion": 60}) == {"full_planes": 25, "prize": 18, "growth": 14, "congestion": 43}
    exact = {"full_planes": 26.25, "prize": 18.75, "growth": 15, "congestion": 40}
    assert merged_weights(exact) == exact
    for some in product((0, 1, 7, 35, 100), repeat=4):
        if any(some):
            assert sum(merged_weights(dict(zip(WEIGHTS, some))).values()) == 100


def test_rank_range_over_eight_variants():
    s = score_airports(FOUR, 300)
    assert rank_range(s, list(s.index)).loc["AAA"].tolist() == [1, 1, 1]
    assert rank_range(s, list(s.index)).loc["DDD"].tolist() == [3, 3, 4]
    assert rank_range(s, ["CCC", "DDD"]).loc["DDD", "rank"] == 1


def test_rank_range_follows_changed_weights():
    w = {"growth": 1000}
    s = score_airports(FOUR, 300, w)
    assert rank_range(s, list(s.index), w).loc["DDD", "rank"] == 1


@pytest.mark.parametrize("w", [{"growth": -1}, {"noise": 5}, dict.fromkeys(WEIGHTS, 0), {"growth": float("nan")},
                               {"growth": float("inf")}, dict.fromkeys(WEIGHTS, 1e308)])
def test_bad_weights_are_refused(w):
    with pytest.raises(ValueError):
        score_airports(FOUR, 300, w)


@pytest.mark.parametrize("band,limit,expected", [
    ("strong", "none known", "Strong candidate"),
    ("strong", "capped", "Strong demand, solve the other limit first"),
    ("moderate", "none known", "Possible candidate"),
    ("moderate", "likely runway-limited", "Not on its own"),
    ("weak", "none known", "Not a candidate now"),
    ("weak", "capped", "Not a candidate now")])
def test_recommendation(band, limit, expected):
    assert recommendation(band, limit) == expected


def test_small_airport_is_not_ranked():
    s = score_airports(FOUR, us_passengers=60 / .0004)   # DDD holds 0.04% of boardings, CCC 0.047%, BBB 0.053%
    assert list(s.index) == ["AAA", "BBB"]


def test_runway_label_needs_medium_hub():
    small, medium = 90 / .001, 90 / .003                 # AAA has the longest taxi-out
    limits = [add_limits(score_airports(FOUR, us), NO_CAPS, us).loc["AAA", "limit_kind"] for us in (small, medium)]
    assert limits == ["none known", "likely runway-limited"]


def test_cap_wins_over_runway_label():
    caps = pd.DataFrame([dict(code="AAA", text="A legal cap", source_url="https://example.org")])
    row = add_limits(score_airports(FOUR, 300), caps, 300).loc["AAA"]
    assert (row.limit_kind, row.limit_text, row.limit_url) == ("capped", "A legal cap", "https://example.org")
    assert row.recommendation == "Strong demand, solve the other limit first"


def test_real_snapshot_scores_every_ranked_airport():
    snap = load()
    us = snap.manifest["us_passengers"]
    s = add_limits(score_airports(snap.airports, us), snap.constraints, us)
    assert s.score.between(0, 100).all() and s.recommendation.notna().all()
    assert s.loc["SNA", "limit_kind"] == "capped"
