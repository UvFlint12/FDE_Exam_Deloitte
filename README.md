# Airport Investment Intelligence Agent

A chat agent that helps an investment firm find US airports where a terminal project is most promising, based on expected passenger demand. **Code calculates every figure from public data. Claude only chooses the calculation and explains the result.**

![A question about New England, the answer and its evidence table](docs/screenshot.png)

The reasoning is in the [design document](docs/DESIGN.md): scoring method, tradeoffs, and where AI is used.

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and an [Anthropic API key](https://platform.claude.com/).

```bash
git clone https://github.com/UvFlint12/FDE_Exam_Deloitte.git
cd FDE_Exam_Deloitte
cp .env.example .env        # then put your key after ANTHROPIC_API_KEY=
uv run python -m app.server
```

Open <http://127.0.0.1:8000>. The data is already in the repository, so nothing else needs downloading.

An answer takes about 5 seconds and costs 1 to 2 cents. Set a spending limit in your Anthropic account before you share the app with anyone.

## Sample answers

Copied from the saved evaluation run (`evals/results/`, Claude Sonnet 5.6). The page also shows a table, sources, assumptions and caveats below each answer.

<details open>
<summary><b>Which airports in New England are strong candidates for terminal expansion?</b></summary>

> No New England airport gets a clear "strong candidate" recommendation. Boston has the strongest case on demand, and Portland is the leading possible candidate without a known limit.
>
> Boston, MA (BOS): score 74 out of 100, rated "Strong demand, solve the other limit first". Added passengers by 2035: 5.4 million (FAA forecast). Seats filled: 80.9%. Limit: Likely runway-limited: taxi-out time is in the top tenth of ranked airports.
>
> Portland, ME (PWM): score 58 out of 100, "Possible candidate". Seats filled: 81.7%; added passengers: 268,000; growth: +0.0% against the year before.
>
> Next are Hartford, CT (BDL) and Burlington, VT (BTV), also possible candidates. Hartford offers 555,000 added passengers, but its growth was -4.3% against the year before. Burlington's congestion measure is 81 out of 100.
>
> Caveats: terminal crowding is inferred, since gate and floor-area data aren't available. Building cost and returns aren't covered. "No known limit" doesn't prove there is none.

</details>

<details>
<summary><b>Compare LA and Santa Ana airport congestion levels.</b></summary>

> Los Angeles (LAX) is more congested than Santa Ana (SNA). I read "LA" as LAX. Its congestion index is 56 out of 100, against 39 out of 100 for SNA, which is 17 points higher than SNA. Higher means worse.
>
> Taxi-out time: 18.3 minutes at LAX and 16.1 minutes at SNA (2.2 minutes higher than SNA).
> Air-traffic-control delay per arriving flight: 2.3 minutes and 1.9 minutes (0.4 minutes higher than SNA).
> Late departures: 21.0% and 21.0%, so LAX is about the same as SNA.
>
> For investment, LAX is rated "Strong candidate" and SNA "Not on its own". SNA's limit matters: Settlement cap of 11.8 million passengers a year (arrivals and departures together), plus a night curfew. LAX's listed limit is "None known", which does not prove there is none.
>
> Caveats: delay figures cover only domestic flights of the larger US airlines, for Oct 2025 to Sep 2026. The index ranks airports against each other and does not measure terminal crowding.

</details>

<details>
<summary><b>What is the percentage of long haul flights out of Anchorage airport?</b></summary>

> At Anchorage, AK (ANC), the long-haul share of departures depends heavily on whether you count cargo. Long haul here means 6 hours or more, gate to gate, which is an assumption since there is no official definition. The period is Oct 2025 to Sep 2026.
>
> Passenger flights: 5.0% (2,040 of 40,454 flights)
> Cargo flights: 61.3% (29,030 of 47,319 flights)
> All flights combined: 35.4% (31,070 of 87,773 flights)
>
> Cargo makes up 93.4% of the long-haul flights, so for a passenger terminal decision, use the passenger figure.
>
> Caveats: Foreign airlines don't report flight times, so 37.6% of long-haul flights are judged by distance, with 6 hours taken as about 2,741 miles. Measured by time in the air instead, the combined share would be 21.8%.

</details>

<details>
<summary><b>What is the unmet flight demand in SFO airport and why?</b></summary>

> San Francisco, CA (SFO) turned away an estimated 2.6 million passengers a year in the middle case (9.9%), or about 49 flights a day. The range runs from 870,000 passengers a year to 6.0 million passengers a year for Oct 2025 to Sep 2026.
>
> Why:
> Planes are fairly full. Seats filled were 81.5%, 21st highest of 147 airports, against a typical 78.4%. The estimate is derived from how full flights were on each route.
>
> The airfield is congested. Air-traffic-control delay per arriving flight is 11.2 minutes, the highest of 146 (typical: 2.6 minutes). Taxi-out takes 23.6 minutes, 5th highest of 146.
>
> The known limit is this: FAA requires staggered landings instead of side-by-side ones (statement of March 31, 2026). This likely restricts added flights, though the data doesn't measure how much of the unmet demand it causes.
>
> For investment, the rating is "Strong demand, solve the other limit first". A terminal alone would not remove the airfield limit.
>
> Caveats: this is a model estimate, not a published figure. The real loss is probably lower because some travelers took other flights.

</details>

Good follow-ups: "What if growth mattered most?", "Leave out small airports", "Why does Portland rank above Hartford?"

## Tests, evaluation and data

| Task | Command | Needs |
|---|---|---|
| Unit tests | `uv run pytest` | No key |
| Evaluation, 13 questions | `uv run python -m evals.run` | API key, about $0.13 |
| Compare models | `uv run python -m evals.run --models claude-sonnet-5-6,claude-opus-5-6 --repeats 3` | API key, about $1 |
| Rebuild the data | `uv run python scripts/refresh_data.py` | About 400 MB of downloads |

- **Another model:** start the server with `MODEL=claude-opus-5-6` in front of the command. Gemini models also need `GEMINI_API_KEY`.
- **LangSmith (optional):** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to trace every step, or add `--langsmith` to an evaluation. It is off by default because LangSmith stores the questions and answers.
- **Log:** each answer adds one line to `logs/`: tools used, time, tokens and cost, but not the question.

## Where things are

| Path | What it holds |
|---|---|
| `app/scoring.py`, `app/estimates.py` | The formulas. No AI |
| `app/tools.py` | The calculations Claude may request |
| `app/facts.py`, `app/agent.py` | The check on Claude's text, and the LangGraph flow |
| `data/` | Public data, already aggregated, with sources in `manifest.json` |
| `evals/` | Test questions, checks and saved results |

This is a prototype for one user on one computer. The server accepts local connections only and has no login.
