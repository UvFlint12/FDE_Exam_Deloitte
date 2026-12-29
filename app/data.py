"""Load the committed snapshot of public airport data."""
import json
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path

import pandas as pd

DATA = Path(__file__).parent.parent / "data"

# BTS code -> FAA forecast code. Without this, an airport's history is split or its forecast is lost.
ALIASES = {"DJT": "PBI", "FCA": "GPI", "AZA": "IWA"}


@dataclass(frozen=True)
class Snapshot:
    airports: pd.DataFrame
    routes: pd.DataFrame
    long_haul: pd.DataFrame
    constraints: pd.DataFrame
    manifest: dict


@cache
def load(folder: Path = DATA) -> Snapshot:
    def read(name, **kw):
        # An airport code such as "NAN" must not be read as a missing value.
        return pd.read_csv(folder / name, keep_default_na=False, na_values=[""], **kw)

    return Snapshot(
        airports=read("airports.csv", index_col="code"),
        routes=read("routes.csv.gz"),
        long_haul=read("long_haul.csv.gz").fillna({"dest": ""}),
        constraints=read("constraints.csv"),
        manifest=json.loads((folder / "manifest.json").read_text()),
    )


def resolve(code: str, snap: Snapshot) -> str:
    clean = code.strip().upper()
    clean = ALIASES.get(clean, clean)
    if clean not in snap.airports.index:
        raise ValueError(f"Unknown airport code '{code}'. Only US airports with passenger or cargo flights in the "
                         "data period are covered. Use the three-letter code, such as BOS.")
    return clean


def is_stale(manifest: dict, today: date) -> bool:
    year, month = map(int, manifest["period"]["end"].split("-"))
    return (today.year * 12 + today.month) - (year * 12 + month) > 6
