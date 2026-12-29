"""Opportunity score, limits and recommendation. Pure functions over the snapshot, no AI."""
import pandas as pd

WEIGHTS = {"full_planes": 35, "prize": 25, "growth": 20, "congestion": 20}
RANKED_SHARE = .0005    # share of US boardings the FAA uses for a hub
MEDIUM_HUB_SHARE = .0025
CONGESTION_PARTS = ["late_share", "taxi_out_min", "atc_delay_min"]


def percentile(s: pd.Series) -> pd.Series:
    """0 to 100. Equal values share the middle position, and missing values stay missing."""
    return (s.rank() - .5) / s.count() * 100


def merged_weights(weights: dict | None) -> dict:
    """Percentages that add up to 100: as given if they already do, or whole numbers. So the weights shown are exactly
    the weights used."""
    out = WEIGHTS | (weights or {})
    if set(out) != set(WEIGHTS):
        raise ValueError(f"Unknown weight. Use only: {', '.join(WEIGHTS)}")
    if any(not 0 <= w <= 1000 for w in out.values()) or sum(out.values()) == 0:
        raise ValueError("At least one weight must be above 0, and none may be below 0 or above 1000")
    total = sum(out.values())
    if total == 100:
        return out
    exact = {k: w / total * 100 for k, w in out.items()}
    whole = {k: int(x) for k, x in exact.items()}
    for k in sorted(exact, key=lambda k: whole[k] - exact[k])[:100 - sum(whole.values())]:
        whole[k] += 1
    return whole


def weighted_score(parts: pd.DataFrame, weights: dict) -> pd.Series:
    """Weighted average of the parts that exist, so a missing part shifts its weight to the others."""
    w = pd.Series(weights, dtype=float)
    p = parts[[f"{k}_pct" for k in weights]].set_axis(list(weights), axis=1)
    return (p * w).sum(axis=1) / (p.notna() * w).sum(axis=1)


def score_airports(airports: pd.DataFrame, us_passengers: float, weights: dict | None = None) -> pd.DataFrame:
    weights = merged_weights(weights)
    s = airports[airports.passengers >= RANKED_SHARE * us_passengers].copy()
    s["load_factor"] = s.passengers / s.seats
    s["prize"] = s.enpl_2035 - s.enpl_2026
    s["growth"] = s.passengers / s.prev_passengers - 1
    s["congestion"] = s[CONGESTION_PARTS].apply(percentile).mean(axis=1)
    s["full_planes_pct"] = percentile(s.load_factor)
    s["prize_pct"] = percentile(s.prize)
    s["growth_pct"] = percentile(s.growth)
    s["congestion_pct"] = s.congestion    # already an average of percentiles
    s["score"] = weighted_score(s, weights)
    s["partial"] = s[[f"{k}_pct" for k in WEIGHTS]].isna().any(axis=1)
    low, high = s.score.quantile([.25, .75])
    s["band"] = ["strong" if x >= high else "weak" if x <= low else "moderate" for x in s.score]
    return s.sort_values("score", ascending=False, kind="stable")


def rank_range(scored: pd.DataFrame, codes: list[str], weights: dict | None = None) -> pd.DataFrame:
    """Rank among `codes`, and the best and worst rank when each weight is halved or raised by half."""
    weights, some = merged_weights(weights), scored.loc[codes]

    def rank(w):
        return weighted_score(some, w).rank(ascending=False, method="min").astype(int)

    now = rank(weights)
    variants = pd.concat([now] + [rank(weights | {k: weights[k] * f}) for k in weights for f in (.5, 1.5)], axis=1)
    return pd.DataFrame({"rank": now, "best": variants.min(axis=1), "worst": variants.max(axis=1)})


def recommendation(band: str, limit_kind: str) -> str:
    if band == "weak":
        return "Not a candidate now"
    free = limit_kind == "none known"
    if band == "strong":
        return "Strong candidate" if free else "Strong demand, solve the other limit first"
    return "Possible candidate" if free else "Not on its own"


def add_limits(scored: pd.DataFrame, constraints: pd.DataFrame, us_passengers: float) -> pd.DataFrame:
    """Label airports where something other than the terminal looks like the limit."""
    out, caps = scored.copy(), constraints.set_index("code")
    # Smaller airports are left out: de-icing and thin schedules distort their taxi-out times.
    long_queue = (scored.taxi_out_min >= scored.taxi_out_min.quantile(.9)) & (
        scored.passengers >= MEDIUM_HUB_SHARE * us_passengers)
    out["limit_kind"] = ["capped" if c in caps.index else "likely runway-limited" if long_queue[c] else "none known"
                         for c in out.index]
    out["limit_text"] = [caps.text[c] if c in caps.index
                         else "Likely runway-limited: taxi-out time is in the top tenth of ranked airports"
                         if long_queue[c] else "None known" for c in out.index]
    out["limit_url"] = [caps.source_url[c] if c in caps.index else "" for c in out.index]
    out["recommendation"] = [recommendation(b, k) for b, k in zip(out.band, out.limit_kind)]
    return out
