"""The calculations the model can ask for. Each returns finished facts, a table, sources and caveats.

Texts for the model hold numbers only as fact slots, because the model may copy them into its answer.
"""
from datetime import UTC, date, datetime
from functools import cache
from itertools import combinations
from typing import Annotated, Literal, NotRequired, TypedDict

import pandas as pd
from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field

from app.data import is_stale, load, resolve
from app.estimates import VARIATION, long_haul, unmet_demand as estimate_unmet
from app.live import DAILY, PARTIAL, fetch, parse
from app.scoring import MEDIUM_HUB_SHARE, RANKED_SHARE, WEIGHTS, add_limits, merged_weights, rank_range, score_airports

TRAFFIC, DELAYS, FORECAST = 0, 1, 2    # positions in the manifest's source list
GROUPS = {"Strong candidate": "strong_candidate", "Strong demand, solve the other limit first": "solve_limit_first",
          "Possible candidate": "possible_candidate", "Not on its own": "not_on_its_own",
          "Not a candidate now": "not_now"}
CARGO_NOTE = .25    # say so when cargo is at least this part of the long-haul flights

# fact name: (column, kind of number)
METRICS = {
    "score": ("score", "points"), "congestion": ("congestion", "points"), "passengers": ("passengers", "count"),
    "seats": ("seats", "count"), "flights": ("flights", "count"), "load_factor": ("load_factor", "percent"),
    "prize": ("prize", "people"), "growth": ("growth", "change"), "late": ("late_share", "percent"),
    "taxi_out": ("taxi_out_min", "minutes"), "atc_delay": ("atc_delay_min", "minutes")}
# kind: (scale, decimals, format, wording of a difference)
KINDS = {"points": (1, 0, "{:.0f} out of 100", "{:.0f} points"), "count": (1, 0, "{:,.0f}", "{:,.0f}"),
         "percent": (100, 1, "{:.1f}%", "{:.1f} percentage points"),
         "change": (100, 1, "{:+.1f}%", "{:.1f} percentage points"),
         "minutes": (1, 1, "{:.1f} minutes", "{:.1f} minutes")}
MISSING = "not available"
BY_SCORE, PAST = " by score", " against the year before"    # a model mixed these up when the figure stood alone


class ToolResult(TypedDict):
    step: str
    facts: dict[str, str]
    table: dict
    sources: list[dict]
    assumptions: list[str]
    caveats: list[str]
    controls: NotRequired[dict]    # the inputs of a ranking, so the page can ask for it again with other weights


# ---------- numbers to text ----------

def people(x: float) -> str:
    return f"{x / 1e6:.1f} million" if abs(x) >= 999_500 else f"{round(x, -3):,.0f}"


def per_day(flights: float) -> str:
    n = round(flights)
    return "under 1 flight a day" if n == 0 else f"{n:,} flight{'' if n == 1 else 's'} a day"


def show(x, kind: str) -> str:
    if x is None or pd.isna(x):
        return MISSING
    if kind == "people":
        return people(x)
    scale, decimals, text, _ = KINDS[kind]
    return text.format(round(x * scale, decimals) + 0)


def difference(a, b, kind: str, one: str, other: str, noun: str = "") -> str:
    """Finished wording for a - b, taken from the rounded values so it agrees with the figures shown.

    It names both sides ("at LAX", "at SNA"), so it stays true wherever the model puts it in a sentence."""
    if pd.isna(a) or pd.isna(b):
        return MISSING
    more, less = ("more", "fewer") if kind in ("count", "people") else ("higher", "lower")
    if kind == "people":
        gap, amount = round(a - b, -3), people(abs(a - b))
    else:
        scale, decimals, _, text = KINDS[kind]
        gap = round(round(a * scale, decimals) - round(b * scale, decimals), decimals)
        amount = "1 point" if kind == "points" and abs(gap) == 1 else text.format(abs(gap))
    word = more if gap > 0 else less
    return f"{amount} {word}{noun and ' ' + noun} {one} than {other}" if gap else f"about the same {one} as {other}"


def cell(text: str) -> str:
    """A fact for the evidence table, where the column or row name already says what it is."""
    return text.removesuffix(BY_SCORE).removesuffix(PAST)


def highest_of(ranks: pd.Series, code: str) -> str:
    if code not in ranks.index:
        return "not ranked"
    if pd.isna(ranks[code]):
        return MISSING
    n = int(ranks[code])
    if n == 1:
        return f"highest of {ranks.count()}"
    ending = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{ending} highest of {ranks.count()}"


# ---------- shared parts ----------

@cache
def standard_scores() -> pd.DataFrame:
    snap = load()
    us = snap.manifest["us_passengers"]
    return add_limits(score_airports(snap.airports, us), snap.constraints, us)


@cache
def unmet_shares() -> pd.Series:
    """Middle estimate of unmet demand for every ranked airport, as a share of passengers carried."""
    routes = {code: rows for code, rows in load().routes.groupby("origin")}
    found = {code: estimate_unmet(routes[code], code) for code in standard_scores().index}
    return pd.Series({code: u["middle"]["share"] if u else None for code, u in found.items()}, dtype=float)


def place(code: str) -> str:
    a = load().airports.loc[code]
    return f"{a.city}, {a.state} ({code})"


def figures(code: str, scored: pd.DataFrame) -> pd.Series:
    """The ranked row, or the same columns for an airport that is too small to rank."""
    if code in scored.index:
        return scored.loc[code]
    snap = load()
    a = snap.airports.loc[code].copy()
    a["load_factor"] = a.passengers / a.seats if a.seats else None
    a["growth"] = a.passengers / a.prev_passengers - 1 if a.prev_passengers else None
    a["prize"] = a.enpl_2035 - a.enpl_2026
    a["score"] = a["congestion"] = None
    cap = snap.constraints[snap.constraints.code == code]
    a["limit_text"] = cap.text.iloc[0] if len(cap) else "None known"
    a["limit_url"] = cap.source_url.iloc[0] if len(cap) else ""
    a["partial"] = False
    return a


def airport_facts(code: str, scored: pd.DataFrame, names: list[str]) -> dict[str, str]:
    row, ranked = figures(code, scored), code in scored.index
    out = {"name": place(code), "limit": row.limit_text, "size": "small"}
    if row.passengers >= MEDIUM_HUB_SHARE * load().manifest["us_passengers"]:
        out["size"] = "medium or large"
    for name in names:
        column, kind = METRICS[name]
        out[name] = show(row[column], kind)
    if "growth" in out and out["growth"] != MISSING:
        out["growth"] += PAST
    if ranked:
        out |= {"band": row.band, "recommendation": row.recommendation,
                "us_rank": f"{scored.index.get_loc(code) + 1} of {scored.score.count()}{BY_SCORE}"}
    else:
        out |= {"score": "not ranked", "band": "not ranked", "recommendation": "not ranked", "us_rank": "not ranked"}
    return {f"{code}.{k}": v for k, v in out.items()}


def weights_text(weights: dict) -> str:
    names = {"full_planes": "full planes", "prize": "size of prize", "growth": "growth", "congestion": "congestion"}
    return ", ".join(f"{names[k]} {v:g}%" for k, v in weights.items())


def notes_on_airports(codes: list[str], scored: pd.DataFrame) -> tuple[list[str], dict[str, str]]:
    """Caveats that depend on which airports are shown."""
    notes, facts = [], {}
    for code in codes:
        if code not in scored.index:
            notes.append(f"[[{code}.name]] is not ranked, because it handles less than [[ranked_minimum]] of US "
                         "boardings and a few flights can swing its figures.")
            facts["ranked_minimum"] = f"{RANKED_SHARE:.2%}"
        elif scored.partial[code]:
            notes.append(f"[[{code}.name]] has partial data: some figures are missing, so the other parts of its "
                         "score weigh more.")
    if any(figures(c, scored).limit_text == "None known" for c in codes):
        notes.append("No known limit does not prove that there is none. Only a short list of published limits and "
                     "long taxi-out times are checked.")
    return notes, facts


def limit_sources(codes: list[str], scored: pd.DataFrame) -> list[dict]:
    return [{"name": f"Limit at {c}" + (f" ({n})" if n > 1 else ""), "url": u}
            for c in codes for n, u in enumerate(figures(c, scored).limit_url.split(), 1)]


def finish(step, facts, columns, rows, sources, assumptions, caveats, extra_sources=()) -> ToolResult:
    m = load().manifest
    facts = facts | {"period": m["period"]["label"], "previous_period": m["previous_label"],
                     "forecast_base": str(m["forecast"]["base"]), "forecast_target": str(m["forecast"]["target"])}
    caveats = list(caveats)
    if is_stale(m, date.today()):
        caveats.append("The data may be out of date: it covers [[period]]. Run the refresh script.")
    return ToolResult(step=step, facts=facts, table={"columns": columns, "rows": rows}, assumptions=assumptions,
                      sources=[{k: m["sources"][i][k] for k in ("name", "url")} for i in sources]
                      + list(extra_sources), caveats=caveats)


SCORE_ASSUMPTIONS = [
    "Passenger demand stands in for profit. Building cost, financing and fares are not included.",
    "The score compares airports with each other. It is not an absolute measure.",
    "Added passengers are the FAA forecast for [[forecast_target]] minus [[forecast_base]]. It is a projection, "
    "not a fact."]
ATC_ASSUMPTION = ("Air-traffic-control delay is what airlines report as National Aviation System delay. It also "
                  "includes ordinary bad weather and airport operations.")
TERMINAL_CAVEAT = ("Terminal pressure is inferred from demand and not measured, because we found no official feed of "
                   "gate counts or terminal floor area.")


# ---------- tools ----------

class Weights(BaseModel):
    """Relative weights. Parts left out keep their standard weight."""
    model_config = ConfigDict(extra="forbid")
    full_planes: float | None = Field(None, description="Standard 35")
    prize: float | None = Field(None, description="Added passengers by the forecast year. Standard 25")
    growth: float | None = Field(None, description="Standard 20")
    congestion: float | None = Field(None, description="Standard 20")


@tool
def rank_airports(
    states: Annotated[list[str] | None, Field(description="Two-letter codes, such as MA. Turn a region into its "
                                                          "states. Leave out for the whole US")] = None,
    airports: Annotated[list[str] | None, Field(description="Three-letter codes, to rank only these")] = None,
    weights: Annotated[Weights | None, Field(description="Only when the question changes what counts. To make one "
                                                         "part matter most, set it to 60. To rank on one part alone, "
                                                         "such as the most congested airports, set the others to 0"
                                                         )] = None,
    size: Annotated[Literal["all", "medium_large"], Field(description="medium_large drops small airports")] = "all",
    limit: Annotated[int, Field(ge=1, le=25, description="How many airports to return")] = 10,
) -> ToolResult:
    """Rank US airports as candidates for terminal investment, with score, recommendation and other limits.

    The score (0 to 100) combines full planes, added passengers by 2035, growth and congestion. Use it for "which
    airports", "best", "strong candidates" and "what if" questions. The recommendation is decided here, not by you. It
    always uses the standard weights, so in a what-if only the score and the rank change. An airport below the FAA's hub
    threshold for its share of US boardings never gets a score or a rank. airport_metrics still shows its figures.
    """
    snap = load()
    us = snap.manifest["us_passengers"]
    chosen = weights.model_dump(exclude_none=True) if weights else {}
    used = merged_weights(chosen)
    changed, scored = used != WEIGHTS, standard_scores()
    if changed:    # the recommendation stays, or anyone could make a strong candidate by choosing the weights
        judged = scored[["band", "limit_kind", "limit_text", "limit_url", "recommendation"]]
        scored = score_airports(snap.airports, us, used).drop(columns="band").join(judged)

    pool = scored
    if states:
        wanted = [s.strip().upper() for s in states]
        if any(len(s) != 2 for s in wanted):
            raise ValueError(f"States must be two-letter codes, got {states}")
        unknown = set(wanted) - set(snap.airports.state)
        if unknown:
            raise ValueError(f"Unknown state codes: {', '.join(sorted(unknown))}")
        pool = pool[pool.state.isin(wanted)]
    left_out = []
    if airports:
        codes = list(dict.fromkeys(resolve(a, snap) for a in airports))
        left_out = [c for c in codes if c not in scored.index]
        pool = pool[pool.index.isin(codes)]
    if size == "medium_large":
        pool = pool[pool.passengers >= MEDIUM_HUB_SHARE * us]
    no_data = list(pool.index[pool.score.isna()])
    pool = pool.drop(no_data)
    if pool.empty:
        raise ValueError("No airport here is ranked. "
                         + (f"{', '.join(no_data)}: no data for the chosen weights. " if no_data else "")
                         + (f"{', '.join(left_out)}: too small to rank. " if left_out else "")
                         + "Use airport_metrics to see the figures of a single airport.")

    ranks = rank_range(pool, list(pool.index), used)
    shown = pool.head(limit)
    names = ["score", "congestion", "load_factor", "prize", "growth", "late", "taxi_out", "atc_delay"]
    facts = {}
    for code in shown.index:
        r = ranks.loc[code]
        facts |= airport_facts(code, scored, names)
        facts[f"{code}.rank"] = f"{r['rank']} of {len(pool)}{BY_SCORE}"
        facts[f"{code}.rank_range"] = (f"number {r.best} of {len(pool)} under every weighting tested"
                                       if r.best == r.worst else
                                       f"between {r.best} and {r.worst} of {len(pool)} as the weights change")
        if changed:
            facts[f"{code}.score_change"] = difference(scored.score[code], standard_scores().score[code], "points",
                                                       "with the chosen weights", "with the standard weights")
    for text, key in GROUPS.items():
        facts[f"group.{key}"] = "; ".join(place(c) for c in shown.index[shown.recommendation == text]) or "none"
    facts |= {"compared_count": str(len(pool)), "shown_count": str(len(shown)),
              "ranked_count": str(scored.score.count()), "weights": weights_text(used),
              "standard_weights": weights_text(WEIGHTS), "ranked_minimum": f"{RANKED_SHARE:.2%}",
              "weight_change": "50%",
              "partial_data": "; ".join(place(c) for c in pool.index[pool.partial]) or "none"}
    facts |= {f"weight.{k}": f"{v:g}%" for k, v in used.items()}

    region = []
    if states:    # the model turns a region into states, so the page shows which ones it chose
        facts["states"] = ", ".join(wanted)
        region = ["Region: airports in [[states]]."]
    notes, more = notes_on_airports([*shown.index, *left_out], scored)
    facts |= more | {f"{c}.name": place(c) for c in left_out + no_data}
    caveats = [TERMINAL_CAVEAT, *notes,
               *[f"[[{c}.name]] is left out, because it has no data for the chosen weights." for c in no_data]]
    if changed:
        caveats.insert(0, "This ranking uses changed weights: [[weights]]. The standard weights are "
                          "[[standard_weights]]. The recommendations always use the standard weights.")
    if len(shown) < len(pool):
        caveats.append("Only the top [[shown_count]] of [[compared_count]] airports are shown.")
    if ((shown.score >= scored.score.quantile(.75)) & (shown.passengers < MEDIUM_HUB_SHARE * us)).any():
        caveats.append("Small airports can score high, because full planes and growth are compared as percentages. "
                       "Check the added passengers next to the score, or rank medium and large airports only.")

    f = lambda code, name: cell(facts[f"{code}.{name}"])    # noqa: E731
    columns = ["Airport", "Score", "Rank", "Recommendation", "Rank range", "US rank", "Other limit", "Seats filled",
               f"Added passengers by {snap.manifest['forecast']['target']}", "Growth, past year", "Late departures",
               "Taxi-out", "Air-traffic-control delay"]
    rows = [[f(c, "name"), f"{pool.score[c]:.0f}", str(ranks.loc[c, "rank"]), f(c, "recommendation"),
             f"{ranks.best[c]}-{ranks.worst[c]}", f(c, "us_rank"), f(c, "limit"), f(c, "load_factor"), f(c, "prize"),
             f(c, "growth"), f(c, "late"), f(c, "taxi_out"), f(c, "atc_delay")] for c in shown.index]
    enough = " and data for these weights" if scored.score.isna().any() else ""
    if changed:
        columns.insert(2, "Change")
        for c, row in zip(shown.index, rows):
            gap = round(scored.score[c]) - round(standard_scores().score[c])
            row.insert(2, f"{gap:+d}" if gap else "0")
    return finish(
        f"Ranked {len(pool)} airports", facts, columns, rows, [TRAFFIC, DELAYS, FORECAST],
        region + SCORE_ASSUMPTIONS + [ATC_ASSUMPTION,
                             "Ranked are the [[ranked_count]] US airports with at least [[ranked_minimum]] of US "
                             f"boardings{enough}. Weights: [[weights]].",
                             "The rank range shows the best and worst rank when each weight in turn is lowered or "
                             "raised by [[weight_change]].",
                             "Airports with partial data in this ranking: [[partial_data]]. A missing part of a score "
                             "shifts its weight to the other parts."],
        caveats, limit_sources(list(shown.index), scored)) | {"controls": {
            "states": states, "airports": airports, "size": size, "limit": limit, "weights": used}}


@tool
def airport_metrics(
    airports: Annotated[list[str], Field(description="One to five three-letter codes. LA means LAX unless the user "
                                                     "says otherwise, Santa Ana is SNA")],
) -> ToolResult:
    """Show one to five US airports side by side: traffic, seats filled, growth, congestion, score and limits.

    Use it to compare airports, for congestion questions and for any question about a single airport. For each pair
    it returns finished differences, such as LAX_vs_SNA.taxi_out, so never subtract yourself. Late departures are
    15 minutes or more. Air-traffic-control delay is per arriving flight.
    """
    snap = load()
    codes = list(dict.fromkeys(resolve(a, snap) for a in airports))
    if not 1 <= len(codes) <= 5:
        raise ValueError("Give one to five airports")
    scored = standard_scores()
    facts = {}
    for code in codes:
        facts |= airport_facts(code, scored, list(METRICS))
    for a, b in combinations(codes, 2):
        for name, (column, kind) in METRICS.items():
            facts[f"{a}_vs_{b}.{name}"] = difference(figures(a, scored)[column], figures(b, scored)[column], kind,
                                                     f"at {a}", f"at {b}", name if kind == "count" else "")
    notes, more = notes_on_airports(codes, scored)
    rows = {"Score": "score", "US rank": "us_rank", "Recommendation": "recommendation", "Other limit": "limit",
            "Late departures": "late", "Taxi-out": "taxi_out", "Air-traffic-control delay": "atc_delay",
            "Congestion index": "congestion", "Passengers": "passengers", "Seats": "seats", "Flights": "flights",
            "Seats filled": "load_factor", "Growth, past year": "growth",
            f"Added passengers by {snap.manifest['forecast']['target']}": "prize"}
    return finish(
        f"Compared {', '.join(codes)}" if len(codes) > 1 else f"Looked up {codes[0]}", facts | more,
        ["Measure", *[place(c) for c in codes]],
        [[label, *[cell(facts[f"{c}.{name}"]) for c in codes]] for label, name in rows.items()],
        [TRAFFIC, DELAYS, FORECAST],
        SCORE_ASSUMPTIONS + [ATC_ASSUMPTION,
                             "Passengers, seats and flights count departures only.",
                             "The congestion index is the average position among ranked airports for late departures, "
                             "taxi-out time and air-traffic-control delay. Higher is worse."],
        ["Delay figures cover domestic flights of the larger US airlines only.", TERMINAL_CAVEAT, *notes],
        limit_sources(codes, scored))


@tool
def long_haul_share(
    airport: Annotated[str, Field(description="Three-letter code")],
    hours: Annotated[float, Field(description="Long haul means this many hours or more, gate to gate. From 4 to 20. "
                                              "Keep 6 unless the user names another threshold")] = 6,
) -> ToolResult:
    """Percentage of departing flights that are long haul, for passenger, cargo and all flights together.

    Always report all of these shares, because cargo can change the picture.
    """
    snap = load()
    code = resolve(airport, snap)
    x = long_haul(snap.long_haul, code, hours)
    start, per_mile = snap.manifest["flight_time_fit"]["gate"]

    def share(part):
        if part["share"] is None:
            return "no such flights"
        return f"{part['share']:.1%} ({part['long']:,.0f} of {part['flights']:,.0f} flights)"

    def percent(v):
        return "no such flights" if v is None else f"{v:.1%}"

    known = snap.airports.index
    facts = {f"{code}.name": place(code), f"{code}.passenger": share(x["passenger"]), f"{code}.cargo": share(x["cargo"]),
             f"{code}.combined": share(x["combined"]), f"{code}.air_time": percent(x["air_time_share"]),
             f"{code}.cargo_part": percent(x["cargo_part_of_long"]),
             f"{code}.estimated_part": percent(x["estimated_part_of_long"]),
             f"{code}.top_destinations": "; ".join(
                 f"{place(d) if d in known else d}: {n:,.0f} flight{'' if n == 1 else 's'}"
                 for d, n in x["top_dests"]) or "none",
             "hours": f"{hours:g} hours", "miles": f"{(hours * 60 - start) / per_mile:,.0f} miles"}
    caveats = []
    if (x["cargo_part_of_long"] or 0) >= CARGO_NOTE:
        caveats.append(f"Cargo flights make up [[{code}.cargo_part]] of the long-haul flights, so the combined share "
                       f"says little about passenger travel. For passenger flights alone it is [[{code}.passenger]].")
    if x["estimated_part_of_long"]:
        caveats.append(f"Foreign airlines do not report flight times, so [[{code}.estimated_part]] of the long-haul "
                       "flights are judged by distance: [[hours]] is about [[miles]].")
    if x["combined"]["long"]:
        caveats.append(f"Measured by time in the air instead of gate to gate, the combined share would be "
                       f"[[{code}.air_time]].")
    return finish(
        f"Calculated the long-haul share at {code}", facts, ["Flights", "All departures", "Long haul", "Share"],
        [[label, f"{x[k]['flights']:,.0f}", f"{x[k]['long']:,.0f}", percent(x[k]["share"])] for label, k in
         (("Passenger", "passenger"), ("Cargo", "cargo"), ("Combined", "combined"))],
        [TRAFFIC],
        ["Long haul means [[hours]] or more, gate to gate. There is no official definition.",
         "The test uses the average time of each airline, aircraft type, route and month."], caveats)


@tool
def unmet_demand(airport: Annotated[str, Field(description="Three-letter code")]) -> ToolResult:
    """Estimate how many more passengers wanted to fly from an airport than its flights could carry, and why.

    Report the range from low to high, say that it is an estimate, and explain the likely cause with the limit and the
    ranks against other airports (seats filled, taxi-out time, air-traffic-control delay).
    """
    snap = load()
    code = resolve(airport, snap)
    u = estimate_unmet(snap.routes, code)
    if u is None:
        raise ValueError(f"{code} has too few passenger flights per route to estimate unmet demand")
    scored, shares = standard_scores(), unmet_shares()
    row = figures(code, scored)
    facts = airport_facts(code, scored, ["load_factor", "taxi_out", "atc_delay", "late"])
    for case in VARIATION:
        c = u[case]
        facts |= {f"{code}.{case}": f"{people(c['passengers'])} passengers a year",
                  f"{code}.share_{case}": f"{c['share']:.1%}",
                  f"{code}.flights_{case}": per_day(c["flights_per_day"]),
                  f"variation_{case}": f"{VARIATION[case]:.0%}"}
    facts[f"{code}.top_routes"] = "; ".join(
        f"{place(d) if d in snap.airports.index else d}" for d, _ in u["top_routes"])
    ranks = {"load_factor": scored.load_factor, "taxi_out": scored.taxi_out_min, "atc_delay": scored.atc_delay_min,
             "unmet_share": shares}
    kinds = {"load_factor": "percent", "taxi_out": "minutes", "atc_delay": "minutes", "unmet_share": "percent"}
    for name, values in ranks.items():
        facts[f"{code}.{name}_rank"] = highest_of(values.rank(ascending=False, method="min"), code)
        facts[f"typical.{name}"] = show(values.median(), kinds[name])

    notes, more = notes_on_airports([code], scored)
    evidence = [[label, show(value, kinds[name]), facts[f"typical.{name}"], facts[f"{code}.{name}_rank"]]
                for label, name, value in (
                    ("Unmet demand, middle case", "unmet_share", u["middle"]["share"]),
                    ("Seats filled", "load_factor", row.load_factor), ("Taxi-out", "taxi_out", row.taxi_out_min),
                    ("Air-traffic-control delay", "atc_delay", row.atc_delay_min))]
    return finish(
        f"Estimated unmet demand at {code}", facts | more, ["Measure", "This airport", "Typical", "Position"],
        [[f"{case.capitalize()} case", f"{facts[f'{code}.{case}']}, {facts[f'{code}.flights_{case}']}, "
          f"{facts[f'{code}.share_{case}']} of those carried", "-", "-"] for case in VARIATION]
        + evidence + [["Other limit", row.limit_text, "-", "-"]],
        [TRAFFIC, DELAYS],
        ["Daily demand on each route is assumed to vary around an average, as a normal distribution (a bell curve). "
         "From how full the planes were, the model solves for the demand that did not fit.",
         "The low, middle and high cases assume that daily demand varies by [[variation_low]], [[variation_middle]] "
         "and [[variation_high]] around its average.",
         "The estimate uses only how full the planes were. Delay and other limits are likely reasons why airlines do "
         "not add flights, but they are not part of the calculation.",
         "Typical means the middle value of all ranked airports.", ATC_ASSUMPTION],
        ["This is an estimate and not a published figure. Nobody reports how many people could not get a seat.",
         "The real loss is probably lower, because some of these passengers took another flight.", *notes],
        limit_sources([code], scored))


@tool
def live_status(airport: Annotated[str, Field(description="One three-letter code")]) -> ToolResult:
    """Show FAA delays, ground stops and closures at one US airport at this moment.

    Use it only for questions about right now or today. It says nothing about long-term congestion or investment: use
    airport_metrics for those.
    """
    code = resolve(airport, load())
    events = parse(fetch()).get(code, [])
    now = datetime.now(UTC)
    checked = f"{now:%H:%M} UTC on {now:%B} {now.day}, {now.year}"
    active = [e for e in events if e["kind"] not in (PARTIAL, DAILY)]
    facts = {f"{code}.name": place(code), "checked": checked, "period": f"now, checked at {checked}",
             f"{code}.status": f"{len(active)} active FAA event{'' if len(active) == 1 else 's'}" if active
             else "no active FAA delay event"}
    for i, e in enumerate(events, 1):
        # A closure notice is written in codes, so its text is only shown in the table.
        reason = "" if e["kind"].startswith("Closed") else f". FAA reason: {e['reason'] or 'none given'}"
        facts[f"{code}.event{i}"] = f"{e['kind']}: {e['detail']}{reason}"
    return ToolResult(
        step=f"Checked the FAA status of {code}", facts=facts,
        table={"columns": ["Airport", "Event", "Details", "FAA reason or notice"],
               "rows": [[place(code), e["kind"], e["detail"], e["reason"] or "none given"] for e in events]
               or [[place(code), "No active FAA delay event", "-", "-"]]},
        sources=[{"name": "FAA National Airspace System Status", "url": "https://nasstatus.faa.gov/"}],
        assumptions=["The FAA lists only airports with an active event or notice, so an airport that is not listed "
                     "counts as having none."],
        caveats=["This is the status at [[checked]] and it changes quickly. A delay now is not evidence of long-term "
                 "congestion.", "Delays of single airlines or flights are not included."])


TOOLS = [rank_airports, airport_metrics, long_haul_share, unmet_demand, live_status]
