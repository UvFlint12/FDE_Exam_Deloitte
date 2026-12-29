import pandas as pd
import pytest

from scripts.refresh_data import (
    aggregate_delays,
    build_airports,
    build_long_haul,
    build_routes,
    fit_flight_time,
    main,
    validate,
)


def t100_frame(rows, **extra):
    """rows: (origin, year, month, passengers)"""
    base = dict(DEST="JFK", ORIGIN_CITY_NAME="Town, FL", CLASS="F", SEATS=200, DEPARTURES_PERFORMED=1,
                DISTANCE=1000, RAMP_TO_RAMP=170, AIR_TIME=140)
    return pd.DataFrame([base | dict(ORIGIN=o, YEAR=y, MONTH=m, PASSENGERS=p) | extra for o, y, m, p in rows])


def forecast_frame(**codes):
    return pd.DataFrame.from_dict(
        {c: dict(name=f"{c} airport", enpl_2026=a, enpl_2035=b) for c, (a, b) in codes.items()}, orient="index")


def delay_frame(rows):
    return pd.DataFrame([dict(Origin=o, Dest=d, NASDelay=n, DepDel15=1, TaxiOut=12, Cancelled=0) for o, d, n in rows])


def airports_frame(count=130, **special):
    good = dict(passengers=5_000_000, prev_passengers=5_000_000, enpl_2026=1.0, enpl_2035=2.0)
    rows = {f"A{i:02d}": good for i in range(count)} | {k: good | v for k, v in special.items()}
    return pd.DataFrame.from_dict(rows, orient="index")


EMPTY_DELAYS = pd.DataFrame(columns=["late_share", "taxi_out_min", "atc_delay_min"], dtype=float)
ROUTES_OK = pd.DataFrame({"month": range(1, 13)})


def test_renamed_airport_history_is_joined():
    t100 = t100_frame([("PBI", 2025, 10, 100), ("DJT", 2026, 9, 50)])
    out = build_airports(t100, EMPTY_DELAYS, forecast_frame(PBI=(4394881, 5255948)), end=(2026, 9))
    assert list(out.index) == ["PBI"]
    assert out.loc["PBI", "passengers"] == 150


def test_year_before_is_kept_apart():
    t100 = t100_frame([("BOS", 2024, 9, 7), ("BOS", 2024, 10, 100), ("BOS", 2025, 9, 20), ("BOS", 2025, 10, 300)])
    out = build_airports(t100, EMPTY_DELAYS, forecast_frame(BOS=(1, 2)), end=(2026, 9))
    assert (out.loc["BOS", "passengers"], out.loc["BOS", "prev_passengers"]) == (300, 120)


def test_cargo_flights_are_not_passenger_flights():
    t100 = pd.concat([t100_frame([("ANC", 2026, 1, 100)]), t100_frame([("ANC", 2026, 1, 0)], CLASS="G", SEATS=0)],
                     ignore_index=True)
    assert build_airports(t100, EMPTY_DELAYS, forecast_frame(ANC=(1, 2)), end=(2026, 9)).loc["ANC", "flights"] == 1
    assert build_routes(t100, end=(2026, 9)).flights.sum() == 1


def test_atc_delay_counts_at_the_arrival_airport():
    out = aggregate_delays(delay_frame([("LAX", "SFO", 20)] * 300))
    assert out.loc["SFO", "atc_delay_min"] == 20
    assert pd.isna(out.loc["LAX", "atc_delay_min"])


def test_cancelled_flights_do_not_count_as_on_time():
    d = delay_frame([("LAX", "SFO", 20)] * 600)
    d.loc[300:, ["Cancelled", "DepDel15", "TaxiOut", "NASDelay"]] = [1, None, None, None]
    out = aggregate_delays(d)
    assert out.loc["LAX", "late_share"] == 1 and out.loc["SFO", "atc_delay_min"] == 20


def test_thin_delay_data_is_missing():
    assert pd.isna(aggregate_delays(delay_frame([("HVN", "MCO", 0)] * 299)).loc["HVN", "taxi_out_min"])


def test_flight_time_fit_recovers_a_straight_line():
    rows = pd.concat([t100_frame([("LAX", 2026, 1, 1)], DISTANCE=mi, DEPARTURES_PERFORMED=2,
                                 RAMP_TO_RAMP=2 * (60 + .11 * mi), AIR_TIME=2 * (35 + .1 * mi))
                      for mi in (1500, 2500, 5000)], ignore_index=True)
    fit = fit_flight_time(rows)
    assert fit["gate"] == pytest.approx([60, .11]) and fit["air"] == pytest.approx([35, .1])


def test_long_haul_estimates_missing_times_and_collapses_short_flights():
    def row(**kw):
        return dict(ORIGIN="ANC", YEAR=2026, MONTH=1, PASSENGERS=1, SEATS=1, ORIGIN_CITY_NAME="Anchorage, AK") | kw
    t100 = pd.DataFrame([
        row(DEST="SEA", CLASS="F", DEPARTURES_PERFORMED=5, DISTANCE=1448, RAMP_TO_RAMP=5 * 205, AIR_TIME=5 * 180),
        row(DEST="FAI", CLASS="F", DEPARTURES_PERFORMED=4, DISTANCE=261, RAMP_TO_RAMP=4 * 60, AIR_TIME=4 * 45),
        row(DEST="HKG", CLASS="G", SEATS=0, DEPARTURES_PERFORMED=3, DISTANCE=5000, RAMP_TO_RAMP=0, AIR_TIME=0)])
    out = build_long_haul(t100, {"gate": [60, .1], "air": [40, .1]}, end=(2026, 9)).set_index("kind")
    assert out.loc["passenger", ["dest", "gate_min", "flights"]].tolist() == ["", 0, 9]
    assert out.loc["cargo", ["dest", "gate_min", "air_min", "estimated", "flights"]].tolist() == ["HKG", 560, 540, True, 3]


def test_validation_accepts_good_data():
    assert validate(airports_frame(), ROUTES_OK, us_passengers=9e8, previous={"us_passengers": 9.2e8}) == []


def test_validation_blocks_a_hub_without_forecast():
    bad = airports_frame(XXX=dict(enpl_2035=None))
    assert any("XXX" in p and "forecast" in p for p in validate(bad, ROUTES_OK, us_passengers=9e8, previous=None))


def test_validation_blocks_a_large_total_change():
    problems = validate(airports_frame(), ROUTES_OK, us_passengers=6e8, previous={"us_passengers": 9e8})
    assert any("US total" in p for p in problems)


def test_validation_blocks_missing_months_and_odd_hub_counts():
    assert any("month" in p for p in validate(airports_frame(), ROUTES_OK.iloc[:11], 9e8, None))
    assert any("ranked airports" in p for p in validate(airports_frame(count=50), ROUTES_OK, 9e8, None))


def test_failed_refresh_leaves_the_old_snapshot_untouched(tmp_path, monkeypatch):
    import scripts.refresh_data as r
    (tmp_path / "manifest.json").write_text('{"us_passengers": 1}')
    empty = pd.DataFrame()
    monkeypatch.setattr(r, "download_all", lambda force: None)
    monkeypatch.setattr(r, "build", lambda: {"airports": empty, "routes": empty, "long_haul": empty,
                                             "manifest": {"us_passengers": 9e8}})
    monkeypatch.setattr(r, "validate", lambda *a: ["the US total moved"])
    with pytest.raises(SystemExit) as stop:
        main([], folder=tmp_path)
    assert stop.value.code == 1
    assert [p.name for p in tmp_path.iterdir()] == ["manifest.json"]
    assert (tmp_path / "manifest.json").read_text() == '{"us_passengers": 1}'


def test_the_same_data_leaves_the_snapshot_untouched(tmp_path, monkeypatch):
    """Otherwise the monthly job would propose a change of nothing but the download date."""
    import gzip

    import scripts.refresh_data as r

    def refresh(day, passengers):
        frame = pd.DataFrame({"code": ["BOS"], "passengers": [passengers]})
        monkeypatch.setattr(r, "build", lambda: {
            "airports": frame.set_index("code"), "routes": frame, "long_haul": frame,
            "manifest": {"us_passengers": 1, "period": {"label": "x"}, "sources": [{"downloaded": day}]}})
        main([], folder=tmp_path)
        return (tmp_path / "manifest.json").read_text()

    monkeypatch.setattr(r, "download_all", lambda force: None)
    monkeypatch.setattr(r, "validate", lambda *a: [])
    first = refresh("2026-12-29", 5)
    routes = tmp_path / "routes.csv.gz"
    routes.write_bytes(gzip.compress(gzip.decompress(routes.read_bytes()), 1))    # same data, packed by another computer
    assert refresh("2027-01-05", 5) == first
    assert "2027-01-05" in refresh("2027-01-05", 6)
