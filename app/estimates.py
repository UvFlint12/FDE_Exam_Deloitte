"""Estimates of unmet demand and long-haul share. Pure functions, no AI."""
from functools import cache
from statistics import NormalDist

import numpy as np
import pandas as pd

VARIATION = {"low": .2, "middle": .3, "high": .4}    # how much daily demand varies around its average
MAX_LOAD = .97         # above this the formula is unstable, so fuller planes count as 97% full
MIN_LOAD = .30         # below this nobody is left behind
MIN_FLIGHTS = 8        # a route-month with fewer flights says little about daily demand
TARGET_LOAD = .85      # how full an added flight is assumed to be
HOURS = (4, 20)

NORMAL = NormalDist()


def expected_load(demand: float, k: float) -> float:
    """Average share of seats filled when daily demand per seat is normal(demand, k * demand) and stops at 1."""
    s = k * demand
    z = (1 - demand) / s
    return demand * NORMAL.cdf(z) - s * NORMAL.pdf(z) + 1 - NORMAL.cdf(z)


@cache
def spill_table(k: float) -> tuple[np.ndarray, np.ndarray]:
    loads = np.linspace(MIN_LOAD, MAX_LOAD, 671)
    unserved = []
    for load in loads:
        low, high = load, 5.0
        for _ in range(50):
            mid = (low + high) / 2
            low, high = (mid, high) if expected_load(mid, k) < load else (low, mid)
        unserved.append(low - load)
    return loads, np.array(unserved)


def unserved_per_seat(load_factor, k: float):
    """Demand that did not fit, per seat offered, given how full the flights were."""
    return np.interp(load_factor, *spill_table(k), left=0)


def unmet_demand(routes: pd.DataFrame, origin: str) -> dict | None:
    """Low, middle and high estimate for a year, or None without passengers or a route with enough flights."""
    mine = routes[routes.origin == origin]
    r = mine[mine.flights >= MIN_FLIGHTS]
    if r.empty or not mine.passengers.sum():
        return None
    seats_per_flight = r.seats.sum() / r.flights.sum()
    out = {}
    for case, k in VARIATION.items():
        left = pd.Series(unserved_per_seat(r.passengers / r.seats, k) * r.seats, index=r.index)
        out[case] = {"passengers": left.sum(), "share": left.sum() / mine.passengers.sum(),
                     "flights_per_day": left.sum() / (TARGET_LOAD * seats_per_flight) / 365}
        if case == "middle":
            out["top_routes"] = list(left.groupby(r.dest).sum().nlargest(5).items())
    return out


def long_haul(frame: pd.DataFrame, origin: str, hours: float = 6) -> dict:
    """Share of departures that take `hours` or more, gate to gate, for passenger and cargo flights."""
    if not HOURS[0] <= hours <= HOURS[1]:
        raise ValueError(f"hours must be between {HOURS[0]} and {HOURS[1]}")
    f = frame[frame.origin == origin]
    is_long = f.gate_min >= hours * 60

    def share(part, whole):
        return part / whole if whole else None

    def count(rows):
        total, over = rows.flights.sum(), rows.flights[is_long[rows.index]].sum()
        return {"flights": total, "long": over, "share": share(over, total)}

    far = f[is_long]
    return {
        "passenger": count(f[f.kind == "passenger"]), "cargo": count(f[f.kind == "cargo"]), "combined": count(f),
        "air_time_share": share(f.flights[f.air_min >= hours * 60].sum(), f.flights.sum()),
        "cargo_part_of_long": share(far.flights[far.kind == "cargo"].sum(), far.flights.sum()),
        "estimated_part_of_long": share(far.flights[far.estimated].sum(), far.flights.sum()),
        "top_dests": list(far.groupby("dest", sort=False).flights.sum().nlargest(5).items())}
