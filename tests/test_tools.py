import re
from datetime import date

import pytest

import app.tools as tools
from app.data import load
from app.facts import verify
from app.tools import TOOLS, difference

NEW_ENGLAND = ["MA", "ME", "NH", "VT", "CT", "RI"]


def call(tool, **kw):
    return next(t for t in TOOLS if t.name == tool).invoke(kw)


def assert_sound(r):
    assert r["facts"]["period"] and r["sources"] and r["assumptions"] and r["table"]["rows"] and r["step"]
    assert all(s["url"].startswith("https://") for s in r["sources"])
    cells = [str(v) for row in r["table"]["rows"] for v in row]
    assert not [v for v in [*r["facts"].values(), *cells] if "nan" in v.lower() or v in ("", "None")]
    assert all(len(row) == len(r["table"]["columns"]) for row in r["table"]["rows"])
    for text in r["assumptions"] + r["caveats"]:
        assert verify(text, r["facts"]) == []


@pytest.mark.parametrize("name,args", [
    ("rank_airports", dict(states=NEW_ENGLAND)), ("rank_airports", {}), ("rank_airports", dict(weights={"growth": 60})),
    ("rank_airports", dict(size="medium_large", limit=25)), ("airport_metrics", dict(airports=["LAX", "SNA"])),
    ("airport_metrics", dict(airports=["BOS"])), ("long_haul_share", dict(airport="ANC")),
    ("long_haul_share", dict(airport="BOS", hours=8.5)), ("unmet_demand", dict(airport="SFO"))])
def test_every_result_is_complete_and_its_own_text_passes_verify(name, args):
    assert_sound(call(name, **args))


def test_new_england_groups_match_the_table():
    r = call("rank_airports", states=NEW_ENGLAND)
    f, c = r["facts"], r["table"]["columns"]
    group = {"Strong candidate": "strong_candidate", "Strong demand, solve the other limit first": "solve_limit_first",
             "Possible candidate": "possible_candidate", "Not on its own": "not_on_its_own",
             "Not a candidate now": "not_now"}
    assert len(r["table"]["rows"]) >= 5
    for row in r["table"]["rows"]:
        code = row[c.index("Airport")][-4:-1]
        assert code in f["group." + group[f[f"{code}.recommendation"]]]
        assert "of" in f[f"{code}.us_rank"]


def test_metrics_return_finished_differences():
    f = call("airport_metrics", airports=["LAX", "SNA"])["facts"]
    a = load().airports.passengers
    assert f["LAX_vs_SNA.passengers"] == f"{a['LAX'] - a['SNA']:,.0f} more passengers at LAX than at SNA"
    assert f["LAX_vs_SNA.flights"].endswith(" more flights at LAX than at SNA")
    assert f["LAX_vs_SNA.taxi_out"].endswith("minutes higher at LAX than at SNA")
    assert "11.8 million" in f["SNA.limit"]


def test_differences_agree_with_the_figures_shown():
    f = call("airport_metrics", airports=["LAX", "SNA"])["facts"]
    shown = [float(f[f"{c}.taxi_out"].split()[0]) for c in ("LAX", "SNA")]
    assert float(f["LAX_vs_SNA.taxi_out"].split()[0]) == pytest.approx(shown[0] - shown[1])


def test_a_rank_says_what_it_ranks():    # a model once wrote that San Francisco "ranks 2 of 147 for scale"
    f = call("rank_airports", states=NEW_ENGLAND)["facts"]
    assert all(re.fullmatch(r"\d+ of \d+ by score", f[k]) for k in ("BOS.rank", "BOS.us_rank"))


def test_growth_says_that_it_is_past():    # a model once called the past growth of Worcester a forecast
    r = call("airport_metrics", airports=["BOS", "ORH"])
    assert re.fullmatch(r"[+-]\d+\.\d% against the year before", r["facts"]["ORH.growth"])
    [row] = [row for row in r["table"]["rows"] if row[0].startswith("Growth")]
    assert re.fullmatch(r"[+-]\d+\.\d%", row[2])               # the table says it once, in the row name
    r = call("rank_airports", states=NEW_ENGLAND)
    assert r["facts"]["BOS.growth"].endswith("before") and not [c for row in r["table"]["rows"] for c in row
                                                                if "before" in c or "by score" in c]


# "39 at SNA, which is 17 points higher than SNA": the fact named one airport, so the sentence depended on its place.
def test_a_difference_names_both_airports():
    f = call("airport_metrics", airports=["LAX", "SNA", "BOS"])["facts"]
    pairs = {k: v for k, v in f.items() if "_vs_" in k}
    assert len(pairs) > 30
    for name, value in pairs.items():
        assert re.search("at {} (than|as) at {}$".format(*re.findall("[A-Z]{3}", name)), value), (name, value)


def test_difference_wording():
    at = "at PVD", "at PWM"
    assert difference(0.0391, 0.0382, "percent", *at) == "0.1 percentage points higher at PVD than at PWM"
    assert difference(39, 38, "points", *at) == "1 point higher at PVD than at PWM"
    assert difference(38, 39.4, "points", *at) == "1 point lower at PVD than at PWM"
    assert difference(39, 39.2, "points", *at) == "about the same at PVD as at PWM"
    assert difference(242_000, 555_000, "people", *at) == "313,000 fewer at PVD than at PWM"


def test_equal_values_are_about_the_same():
    f = call("airport_metrics", airports=["LAX", "LAX"])["facts"]
    assert not [k for k in f if "_vs_" in k]          # a repeated airport is counted once


def test_size_filter_removes_small_airports():
    everyone = call("rank_airports", limit=25)
    big = call("rank_airports", limit=25, size="medium_large")
    assert "small" in {v for k, v in everyone["facts"].items() if k.endswith(".size")}
    assert {v for k, v in big["facts"].items() if k.endswith(".size")} == {"medium or large"}
    assert any("small airports" in c.lower() for c in everyone["caveats"])
    assert int(big["facts"]["compared_count"]) < int(everyone["facts"]["compared_count"])


def test_what_if_does_not_hide_the_weights():
    r = call("rank_airports", weights={"growth": 60})
    assert "growth 43%" in r["facts"]["weights"] and r["facts"]["weight.growth"] == "43%"
    assert any("weights" in c for c in r["caveats"])
    assert not any("changed weights" in c for c in call("rank_airports")["caveats"])


def test_changed_weights_move_the_score_but_never_the_recommendation():
    only_growth = dict(full_planes=0, prize=0, growth=100, congestion=0)
    before, after = call("rank_airports", airports=["CAK", "BOS"]), call("rank_airports", airports=["CAK", "BOS"],
                                                                         weights=only_growth)
    for code in ("CAK", "BOS"):
        for fact in ("recommendation", "band", "limit"):
            assert after["facts"][f"{code}.{fact}"] == before["facts"][f"{code}.{fact}"]
        points = [int(r["facts"][f"{code}.score"].split()[0]) for r in (before, after)]
        assert f"{abs(points[1] - points[0])} point" in after["facts"][f"{code}.score_change"]
        row = dict(zip(after["table"]["columns"], next(r for r in after["table"]["rows"] if code in r[0])))
        assert int(row["Change"]) == points[1] - points[0]
    assert "Change" not in before["table"]["columns"] and "CAK.score_change" not in before["facts"]
    assert any("recommendation" in c and "standard weights" in c for c in after["caveats"])
    # Akron is small and its score is high only because growth is a percentage.
    assert any("Small airports" in c for c in after["caveats"])


def test_ranking_names_every_airport_with_partial_data():    # also when it is not among the rows shown
    a = load().airports
    [code] = a.index[(a.passengers >= .0005 * load().manifest["us_passengers"]) & a.late_share.isna()]
    r = call("rank_airports")
    assert f"{code}.name" not in r["facts"] and code in r["facts"]["partial_data"]
    assert any("[[partial_data]]" in t for t in r["assumptions"])
    assert call("rank_airports", states=["CA"])["facts"]["partial_data"] == "none"


def test_long_haul_destinations_show_their_flights():    # San Jose has a few with only 4 or 5 a year
    top = call("long_haul_share", airport="SJC")["facts"]["SJC.top_destinations"].split("; ")
    assert len(top) == 5 and all(re.fullmatch(r"\S+: [\d,]+ flights?", t) for t in top)


def test_cargo_caveat_only_when_cargo_dominates():
    assert any("cargo" in c.lower() for c in call("long_haul_share", airport="ANC")["caveats"])
    assert not any("cargo" in c.lower() for c in call("long_haul_share", airport="BOS")["caveats"])


def test_atc_delay_says_what_it_includes():    # the source counts ordinary weather and airport operations too
    for r in (call("unmet_demand", airport="SFO"), call("airport_metrics", airports=["LAX"]), call("rank_airports")):
        assert any("National Aviation System" in t and "weather" in t for t in r["assumptions"])


def test_unmet_demand_is_called_an_estimate():
    r = call("unmet_demand", airport="SFO")
    assert any("estimate" in c and "not a published figure" in c for c in r["caveats"])
    assert "highest of" in r["facts"]["SFO.atc_delay_rank"]
    assert any("not part of the calculation" in t for t in r["assumptions"])    # delay may explain it, but no input
    links = [s["url"] for s in r["sources"] if "Limit at SFO" in s["name"]]    # one for the rule, one for the date
    assert len(links) == 2 and all(re.fullmatch(r"https://\S+", u) for u in links)


@pytest.mark.parametrize("name,args,word", [
    ("airport_metrics", dict(airports=["LHR"]), "LHR"), ("airport_metrics", dict(airports=[]), "one to five"),
    ("airport_metrics", dict(airports=["BOS", "LAX", "SFO", "SNA", "ANC", "JFK"]), "one to five"),
    ("rank_airports", dict(states=["New England"]), "two-letter"), ("rank_airports", dict(states=["ZZ"]), "ZZ"),
    ("rank_airports", dict(weights={"noise": 3}), "noise"), ("rank_airports", dict(airports=["ORH"]), "too small"),
    ("rank_airports", dict(limit=0), "limit"), ("long_haul_share", dict(airport="ANC", hours=2), "4")])
def test_bad_input_gives_a_useful_error(name, args, word):
    with pytest.raises(ValueError, match=word):
        call(name, **args)


def test_small_and_partial_airports():
    a = load().airports
    cutoff = .0005 * load().manifest["us_passengers"]
    cargo_only = a.index[(a.passengers == 0)][0]
    tiny = a.index[a.passengers.between(1, 2000)][0]
    small = "ORH"
    for code in (cargo_only, tiny, small):
        r = call("airport_metrics", airports=[code, "BOS"])
        assert_sound(r)
        assert r["facts"][f"{code}.score"] == "not ranked"
        assert any("not ranked" in c for c in r["caveats"])
        assert_sound(call("long_haul_share", airport=code))
    with pytest.raises(ValueError, match="too few passenger flights"):
        call("unmet_demand", airport=cargo_only)
    assert_sound(call("unmet_demand", airport=small))
    for code in a.index[(a.passengers >= cutoff) & a.late_share.isna()]:
        r = call("airport_metrics", airports=[code])
        assert_sound(r)
        assert any("partial data" in c for c in r["caveats"])


def test_airport_without_data_for_the_chosen_weights_is_left_out():    # New Haven has no delay data
    a = load().airports
    [code] = a.index[(a.passengers >= .0005 * load().manifest["us_passengers"]) & a.late_share.isna()]
    only = dict(full_planes=0, prize=0, growth=0, congestion=100)
    r = call("rank_airports", weights=only, states=[a.state[code]])
    assert_sound(r)
    assert f"{code}.score" not in r["facts"] and any(f"[[{code}.name]] is left out" in c for c in r["caveats"])
    assert r["facts"]["partial_data"] == "none" and any("data for these weights" in t for t in r["assumptions"])
    assert any("data for these weights" in t    # the count covers the whole country, not only this region
               for t in call("rank_airports", weights=only, states=["CA"])["assumptions"])
    assert not any("data for these weights" in t for t in call("rank_airports")["assumptions"])
    assert_sound(call("rank_airports", weights=only))
    with pytest.raises(ValueError, match=f"{code}: no data for the chosen weights"):
        call("rank_airports", weights=only, airports=[code])


def test_either_code_works():
    assert call("airport_metrics", airports=["djt"])["facts"] == call("airport_metrics", airports=["PBI"])["facts"]


def test_old_snapshot_adds_a_warning(monkeypatch):
    class Later(date):
        @classmethod
        def today(cls):
            return cls(2035, 1, 1)
    monkeypatch.setattr(tools, "date", Later)
    r = call("unmet_demand", airport="SFO")
    assert_sound(r)
    assert any("out of date" in c for c in r["caveats"])


def test_positions_read_as_words():
    import pandas as pd
    ranks = pd.Series([1, 2, 3, 11, 22, None], index=list("abcdef"))
    assert [tools.highest_of(ranks, c) for c in "abcdefz"] == [
        "highest of 5", "2nd highest of 5", "3rd highest of 5", "11th highest of 5", "22nd highest of 5",
        "not available", "not ranked"]


def test_one_flight_a_day_is_singular_and_flights_are_not_a_position():
    r = call("unmet_demand", airport="OAK")
    assert [tools.per_day(n) for n in (.2, 1.4, 5.0)] == ["under 1 flight a day", "1 flight a day", "5 flights a day"]
    low = r["table"]["rows"][0]
    assert "flights a day" in r["table"]["rows"][2][1] and low[2:] == ["-", "-"]


def test_ranking_names_its_states_and_the_size_of_the_group():
    r = call("rank_airports", states=["co", "UT"])
    assert r["facts"]["states"] == "CO, UT" and any("[[states]]" in t for t in r["assumptions"])
    assert r["facts"]["DEN.rank_range"] == f"number 1 of {r['facts']['compared_count']} under every weighting tested"
    whole = call("rank_airports")
    assert "states" not in whole["facts"] and not any("[[states]]" in t for t in whole["assumptions"])
    assert re.fullmatch(r"between \d+ and \d+ of \d+ as the weights change", whole["facts"]["MCO.rank_range"])


def test_unmet_demand_names_the_shape_of_the_distribution():
    assert any("normal distribution" in t for t in call("unmet_demand", airport="MCO")["assumptions"])
