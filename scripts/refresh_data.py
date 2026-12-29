"""Download public BTS and FAA files and rebuild the snapshot in data/.

Run: uv run python scripts/refresh_data.py [--force]
The old snapshot is replaced only when the new one passes validate().
"""
import argparse
import gzip
import json
import re
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.data import ALIASES, DATA  # noqa: E402

RAW = Path(__file__).parent.parent / ".cache" / "raw"
T100_URL = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45"
OTP_URL = "https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{}_{}.zip"
# shortcut: fixed to the 2025 edition, update the URL and years when the FAA publishes the next one
TAF_URL = "https://taf.faa.gov/Downloads/APO100_TAF_Final_2025.zip"
FORECAST_BASE, FORECAST_TARGET = 2026, 2035

T100_FIELDS = ["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS", "DISTANCE", "RAMP_TO_RAMP", "AIR_TIME", "ORIGIN",
               "ORIGIN_CITY_NAME", "ORIGIN_COUNTRY", "DEST", "CLASS", "MONTH", "YEAR"]
OTP_FIELDS = ["Origin", "Dest", "DepDel15", "TaxiOut", "NASDelay", "Cancelled"]
MIN_DELAY_FLIGHTS = 300    # fewer reported flights than this say little about an airport
SHORT_GATE_MIN = 210       # flights below this can never pass the 4-hour minimum threshold
HUB_SHARE = .0005


# ---------- download ----------

def client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=300, follow_redirects=True)


def save(path: Path, content: bytes) -> None:
    part = path.with_suffix(".part")
    part.write_bytes(content)
    if not zipfile.is_zipfile(part):
        part.unlink()
        raise RuntimeError(f"{path.name}: the server did not return a zip file")
    part.replace(path)


def t100_page(c: httpx.Client) -> str:
    return c.get(T100_URL).raise_for_status().text


def download_t100(year: int) -> None:
    with client() as c:
        page = t100_page(c)
        hidden = {}
        for tag in re.findall(r"<input[^>]*type=\"hidden\"[^>]*>", page):
            name, value = re.search(r'name="([^"]*)"', tag), re.search(r'value="([^"]*)"', tag)
            if name:
                hidden[unescape(name[1])] = unescape(value[1]) if value else ""
        form = hidden | {"cboGeography": "All", "cboYear": str(year), "cboPeriod": "All", "btnDownload": "Download"}
        form |= dict.fromkeys(T100_FIELDS, "on")
        save(RAW / f"t100_{year}.zip", c.post(T100_URL, data=form).raise_for_status().content)


def download_file(url: str, name: str) -> None:
    with client() as c:
        save(RAW / name, c.get(url).raise_for_status().content)


def twelve_months(end: tuple[int, int]) -> list[tuple[int, int]]:
    last = end[0] * 12 + end[1] - 1
    return [divmod(i, 12) for i in range(last - 11, last + 1)]


def download_all(force: bool) -> None:
    RAW.mkdir(parents=True, exist_ok=True)

    def fetch(jobs):
        jobs = [(name, fn) for name, fn in jobs if force or not (RAW / name).exists()]
        with ThreadPoolExecutor(4) as pool:
            for name, done in [(n, pool.submit(fn)) for n, fn in jobs]:
                done.result()
                print("downloaded", name, flush=True)

    with client() as c:
        select = re.search(r'name="cboYear".*?</select>', t100_page(c), re.S)[0]
    newest = max(map(int, re.findall(r'value="(\d{4})"', select)))
    fetch([(f"t100_{y}.zip", lambda y=y: download_t100(y)) for y in range(newest - 2, newest + 1)]
          + [("taf.zip", lambda: download_file(TAF_URL, "taf.zip"))])

    # The period ends with the newest month that both BTS sources have.
    year, month = newest, int(read_t100(newest).MONTH.max())
    with client() as c:
        while c.head(OTP_URL.format(year, month)).status_code != 200:
            year, month = (year, month - 1) if month > 1 else (year - 1, 12)
            if year < newest - 1:
                raise RuntimeError("No recent on-time file found")
    (RAW / "end.json").write_text(json.dumps([year, month]))
    fetch([(f"otp_{y}_{m + 1}.zip", lambda y=y, m=m: download_file(OTP_URL.format(y, m + 1), f"otp_{y}_{m + 1}.zip"))
           for y, m in twelve_months((year, month))])


# ---------- read ----------

def read_zip_csv(path: Path, fields: list[str]) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        with z.open(name) as f:
            return pd.read_csv(f, usecols=fields, encoding="latin1", keep_default_na=False, na_values=[""],
                               low_memory=False)


def read_t100(year: int) -> pd.DataFrame:
    df = read_zip_csv(RAW / f"t100_{year}.zip", T100_FIELDS)
    return df[(df.ORIGIN_COUNTRY == "US") & (df.DEPARTURES_PERFORMED > 0)]


def read_forecast() -> pd.DataFrame:
    with zipfile.ZipFile(RAW / "taf.zip") as z:
        airports, boardings = (pd.read_excel(z.open(n), keep_default_na=False)
                               for n in ("Airports.xlsx", "Enplanements.xlsx"))
    airports.columns, boardings.columns = airports.columns.str.lower(), boardings.columns.str.lower()
    names = airports.set_index(airports.locid.astype(str).str.strip()).aport_name.str.strip()
    boardings["code"] = boardings.locid.astype(str).str.strip()
    boardings["total"] = boardings[["aac", "aat", "commuter", "us_flag", "frgn_flag"]].astype(float).sum(axis=1)
    wide = boardings.pivot_table(index="code", columns="ayear", values="total", aggfunc="sum")
    return pd.DataFrame({"name": names[~names.index.duplicated()], f"enpl_{FORECAST_BASE}": wide[FORECAST_BASE],
                         f"enpl_{FORECAST_TARGET}": wide[FORECAST_TARGET]})


# ---------- build ----------

def months_back(t100: pd.DataFrame, end: tuple[int, int]) -> pd.Series:
    return end[0] * 12 + end[1] - (t100.YEAR * 12 + t100.MONTH)


def current(t100: pd.DataFrame, end: tuple[int, int]) -> pd.DataFrame:
    return t100[months_back(t100, end).between(0, 11)]


def carries_passengers(t100: pd.DataFrame) -> pd.Series:
    return t100.CLASS.isin(["F", "L"]) & (t100.SEATS > 0)


def build_airports(t100, delays, forecast, end) -> pd.DataFrame:
    t100 = t100.assign(code=t100.ORIGIN.replace(ALIASES))
    now, before = months_back(t100, end).between(0, 11), months_back(t100, end).between(12, 23)
    people = carries_passengers(t100)
    place = t100[now].groupby("code").ORIGIN_CITY_NAME.last().str.rsplit(", ", n=1, expand=True)
    totals = (t100[now & people].groupby("code")[["PASSENGERS", "SEATS", "DEPARTURES_PERFORMED"]].sum()
              .set_axis(["passengers", "seats", "flights"], axis=1))
    out = pd.DataFrame({"city": place[0], "state": place[1]}).join(totals).fillna(
        {"passengers": 0, "seats": 0, "flights": 0})
    out["prev_passengers"] = t100[before & people].groupby("code").PASSENGERS.sum()
    out["prev_passengers"] = out.prev_passengers.fillna(0)
    out = out.join(forecast).join(delays)
    out.insert(0, "name", out.pop("name").fillna(out.city))
    return out.rename_axis("code").sort_index()


def build_routes(t100, end) -> pd.DataFrame:
    t = current(t100, end)
    t = t[carries_passengers(t)].replace({"ORIGIN": ALIASES, "DEST": ALIASES})
    return (t.groupby(["ORIGIN", "DEST", "MONTH"], as_index=False)[["PASSENGERS", "SEATS", "DEPARTURES_PERFORMED"]]
            .sum().set_axis(["origin", "dest", "month", "passengers", "seats", "flights"], axis=1))


def fit_flight_time(t100) -> dict:
    """Straight line: minutes = a + b * miles, on longer flights that report a time."""
    t = t100[(t100.DISTANCE >= 1500) & (t100.RAMP_TO_RAMP > 0) & (t100.AIR_TIME > 0)]
    flights = t.DEPARTURES_PERFORMED.astype(float)

    def line(minutes):
        b, a = np.polyfit(t.DISTANCE.astype(float), minutes.astype(float) / flights, 1, w=np.sqrt(flights))
        return [round(float(a), 4), round(float(b), 6)]

    return {"gate": line(t.RAMP_TO_RAMP), "air": line(t.AIR_TIME)}


def build_long_haul(t100, fit, end) -> pd.DataFrame:
    t = current(t100, end)
    people, cargo = carries_passengers(t), t.CLASS.isin(["G", "P"])
    t = t[people | cargo].replace({"ORIGIN": ALIASES, "DEST": ALIASES})
    missing = ~((t.RAMP_TO_RAMP > 0) & (t.AIR_TIME > 0))

    def minutes(total, line):
        return (total / t.DEPARTURES_PERFORMED).where(~missing, line[0] + line[1] * t.DISTANCE).astype(float).round(1)

    out = pd.DataFrame({"origin": t.ORIGIN, "kind": np.where(t.CLASS.isin(["G", "P"]), "cargo", "passenger"),
                        "dest": t.DEST, "gate_min": minutes(t.RAMP_TO_RAMP, fit["gate"]),
                        "air_min": minutes(t.AIR_TIME, fit["air"]), "estimated": missing,
                        "flights": t.DEPARTURES_PERFORMED})
    short = out.gate_min < SHORT_GATE_MIN
    out.loc[short, ["dest", "gate_min", "air_min", "estimated"]] = ["", 0, 0, False]
    keys = ["origin", "kind", "dest", "gate_min", "air_min", "estimated"]
    return out.groupby(keys, as_index=False).flights.sum()


def aggregate_delays(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df.Cancelled == 0]
    df = df.assign(NASDelay=df.NASDelay.astype(float).fillna(0), Origin=df.Origin.replace(ALIASES),
                   Dest=df.Dest.replace(ALIASES))
    leaving, landing = df.groupby("Origin"), df.groupby("Dest")
    out = pd.DataFrame({
        "late_share": leaving.DepDel15.mean().where(leaving.size() >= MIN_DELAY_FLIGHTS),
        "taxi_out_min": leaving.TaxiOut.mean().where(leaving.size() >= MIN_DELAY_FLIGHTS),
        # BTS records this delay on arrival, and the arrival airport usually causes it.
        "atc_delay_min": landing.NASDelay.mean().where(landing.size() >= MIN_DELAY_FLIGHTS)})
    return out.astype(float).rename_axis("code")


def build() -> dict:
    end = tuple(json.loads((RAW / "end.json").read_text()))
    years = sorted(int(p.stem[-4:]) for p in RAW.glob("t100_*.zip"))[-3:]
    with ThreadPoolExecutor(4) as pool:
        t100 = pd.concat(pool.map(read_t100, years), ignore_index=True)
        delays = aggregate_delays(pd.concat(
            pool.map(lambda ym: read_zip_csv(RAW / f"otp_{ym[0]}_{ym[1] + 1}.zip", OTP_FIELDS), twelve_months(end)),
            ignore_index=True))
    fit = fit_flight_time(current(t100, end))
    airports = build_airports(t100, delays, read_forecast(), end)
    last = pd.Period(year=end[0], month=end[1], freq="M")

    def label(final):
        return f"{(final - 11).strftime('%b %Y')} to {final.strftime('%b %Y')}"

    def downloaded(name):
        return date.fromtimestamp((RAW / name).stat().st_mtime).isoformat()

    return {
        "airports": airports.round({"late_share": 4, "taxi_out_min": 2, "atc_delay_min": 2}),
        "routes": build_routes(t100, end),
        "long_haul": build_long_haul(t100, fit, end),
        "manifest": {
            "period": {"start": str(last - 11), "end": str(last), "label": label(last)},
            "previous_label": label(last - 12),
            "forecast": {"base": FORECAST_BASE, "target": FORECAST_TARGET},
            "us_passengers": int(airports.passengers.sum()),
            "flight_time_fit": fit,
            "sources": [
                {"name": "BTS T-100 Segment (all carriers)", "url": T100_URL,
                 "downloaded": downloaded(f"t100_{years[-1]}.zip")},
                {"name": "BTS On-Time Performance", "url": OTP_URL.format(*end),
                 "downloaded": downloaded(f"otp_{end[0]}_{end[1]}.zip")},
                {"name": "FAA Terminal Area Forecast 2025", "url": TAF_URL, "downloaded": downloaded("taf.zip")}]},
    }


# ---------- validate and write ----------

def same_data(a: Path, b: Path) -> bool:
    """Compares what the files hold, because another computer may pack the same data differently."""
    def text(p):
        return gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()

    return b.exists() and text(a) == text(b)


def validate(airports, routes, us_passengers, previous) -> list[str]:
    problems = []
    hubs = airports[airports.passengers >= HUB_SHARE * us_passengers]
    if not 120 <= len(hubs) <= 170:
        problems.append(f"{len(hubs)} ranked airports, expected 120 to 170")
    if routes.month.nunique() != 12:
        problems.append(f"only {routes.month.nunique()} of 12 months present")
    if previous and abs(us_passengers / previous["us_passengers"] - 1) > .15:
        problems.append(f"US total moved from {previous['us_passengers']:,.0f} to {us_passengers:,.0f}")
    lost = hubs.index[hubs[f"enpl_{FORECAST_TARGET}"].isna() | hubs[f"enpl_{FORECAST_BASE}"].isna()]
    problems += [f"{code} has no FAA forecast. Did the airport change its code? See ALIASES." for code in lost]
    growth = hubs.passengers / hubs.prev_passengers - 1
    for code, g in growth[~growth.between(-.4, .6)].items():
        print(f"warning: {code} passengers changed by {g:+.0%}, check for a code change")
    return problems


def main(argv=None, folder: Path = DATA) -> None:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--force", action="store_true", help="download again even if raw files are cached")
    download_all(args.parse_args(argv).force)
    new = build()
    manifest = new["manifest"]
    old = folder / "manifest.json"
    problems = validate(new["airports"], new["routes"], manifest["us_passengers"],
                        json.loads(old.read_text()) if old.exists() else None)
    if problems:
        print("Snapshot NOT replaced:", *problems, sep="\n- ")
        raise SystemExit(1)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        tmp = Path(tmp)
        gz = {"method": "gzip", "mtime": 0}    # no timestamp, so unchanged data gives an unchanged file
        new["airports"].to_csv(tmp / "airports.csv", float_format="%.10g")
        new["routes"].to_csv(tmp / "routes.csv.gz", index=False, float_format="%.10g", compression=gz)
        new["long_haul"].to_csv(tmp / "long_haul.csv.gz", index=False, float_format="%.10g", compression=gz)
        if all(same_data(f, folder / f.name) for f in tmp.iterdir()):
            print(f"No new data since {manifest['period']['label']}")
            return
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        for f in tmp.iterdir():
            f.replace(folder / f.name)
    print(f"Snapshot replaced: {manifest['period']['label']}, {len(new['airports'])} airports")


if __name__ == "__main__":
    main()
