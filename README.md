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

Open <http://127.0.0.1:8000>. The data is already in the repository, so nothing else needs downloading. Only questions about delays right now call the FAA.

**Voice.** "Speak" writes your spoken question in the box, so you can correct it before you send it. "Read aloud" speaks an answer. Both use the browser's own speech features and are hidden where a browser lacks them. Some browsers, such as Chrome, send the recording to their own vendor to turn it into text, so do not speak confidential information.

An answer takes about 5 seconds and costs 1 to 2 cents. Set a spending limit in your Anthropic account before you share the app with anyone.

## Sample answers

Copied from the saved evaluation run (`evals/results/`, Claude Sonnet 5.6). The page also shows a table, sources, assumptions and caveats below each answer.

<details open>
<summary><b>Which airports in New England are strong candidates for terminal expansion?</b></summary>

> No New England airport is rated a strong candidate outright. Boston, MA (BOS) comes closest, and Portland, ME (PWM) is the leading possible candidate without a known limit.
>
> Boston, MA (BOS): "Strong demand, solve the other limit first". It scores 74 out of 100, with 80.9% of seats filled, 5.4 million added passengers forecast by 2035, and congestion of 90 out of 100. Its limit: Likely runway-limited: taxi-out time is in the top tenth of ranked airports. A terminal alone may therefore not deliver the gain.
>
> Possible candidates:
> Portland, ME (PWM): score 58 out of 100, seats filled 81.7%, added passengers 268,000.
> Hartford, CT (BDL): score 56 out of 100, added passengers 555,000, but growth of -4.3% against the year before.
> Burlington, VT (BTV): score 52 out of 100, congestion 81 out of 100, added passengers 132,000.
>
> Caveats: Forecasts are FAA projections. Terminal pressure is inferred from demand, since gate and floor-area data aren't available. "No known limit" doesn't prove there is none. Building cost and returns aren't covered.

</details>

<details>
<summary><b>Compare LA and Santa Ana airport congestion levels.</b></summary>

> LAX is more congested than Santa Ana (SNA): its congestion index is 56 out of 100, against 39 out of 100 for SNA, which is 17 points higher than SNA. I read "LA" as LAX.
>
> Taxi-out time: 18.3 minutes at LAX and 16.1 minutes at SNA (2.2 minutes higher than SNA).
> Air-traffic-control delay per arriving flight: 2.3 minutes and 1.9 minutes (0.4 minutes higher than SNA).
> Late departures: 21.0% and 21.0% (about the same as SNA).
>
> The index ranks airports on these measures, and higher is worse. The data covers Oct 2025 to Sep 2026, for domestic flights of the larger US airlines only. It measures airfield and flight delays, not crowding inside terminals.
>
> For investment, LAX is rated "Strong candidate" and SNA "Not on its own". SNA also has a limit on growth: Settlement cap of 11.8 million passengers a year (arrivals and departures together), plus a night curfew.

</details>

<details>
<summary><b>What is the percentage of long haul flights out of Anchorage airport?</b></summary>

> At Anchorage, AK (ANC), long-haul flights make up these shares of departures, with long haul defined as 6 hours or more, gate to gate (Oct 2025 to Sep 2026):
>
> Passenger flights: 5.0% (2,040 of 40,454 flights)
> Cargo flights: 61.3% (29,030 of 47,319 flights)
> All flights combined: 35.4% (31,070 of 87,773 flights)
>
> For passenger terminal investment, use the passenger share. The combined figure is driven by cargo, which makes up 93.4% of long-haul flights.
>
> Caveats: There is no official definition of long haul. Foreign airlines don't report flight times, so 37.6% of the long-haul flights are judged by distance, with 6 hours taken as about 2,741 miles. Measured by time in the air instead, the combined share would be 21.8%.

</details>

<details>
<summary><b>What is the unmet flight demand in SFO airport and why?</b></summary>

> SFO's unmet demand is an estimated 2.6 million passengers a year (9.9%, about 49 flights a day), with a range from 870,000 passengers a year to 6.0 million passengers a year. It covers Oct 2025 to Sep 2026.
>
> Why:
> Airfield and air traffic limits are the clearest pressure. Air-traffic-control delay is 11.2 minutes per arriving flight (highest of 146; typical 2.6 minutes). Taxi-out time is 23.6 minutes (5th highest of 146; typical 16.6 minutes). The known limit: FAA requires staggered landings instead of side-by-side ones (statement of March 31, 2026).
>
> Planes are also fuller than typical: 81.5% of seats filled (21st highest of 147; typical 78.4%). The model infers unmet demand from how full flights are, so the link to delays is my interpretation, not a measured cause.
>
> For investment, the rating is "Strong demand, solve the other limit first": a terminal alone would not remove that limit.
>
> Caveats: this is not a published figure, and the real loss is probably lower because some travelers took another flight.

</details>

Good follow-ups: "What if growth mattered most?", "Leave out small airports", "Why does Portland rank above Hartford?", "Are there delays at SFO right now?"

## Tests, evaluation and data

| Task | Command | Needs |
|---|---|---|
| Unit tests | `uv run pytest` | No key |
| Evaluation, 14 questions | `uv run python -m evals.run` | API key, about $0.14 |
| Compare models | `uv run python -m evals.run --models claude-sonnet-5-6,claude-opus-5-6 --repeats 3` | API key, about $1 |
| Rebuild the data | `uv run python scripts/refresh_data.py` | About 400 MB of downloads |

- **Monthly refresh:** a GitHub Actions job (`refresh.yml`) downloads the data on the 5th of each month, checks it, runs the tests and opens a pull request if something changed. In a new repository, first allow it under Settings, Actions, General: "Allow GitHub Actions to create and approve pull requests". GitHub pauses scheduled jobs in a public repository after 60 days without activity.
- **Another model:** start the server with `MODEL=claude-opus-5-6` in front of the command. Gemini models also need `GEMINI_API_KEY`.
- **LangSmith (optional):** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to trace every step, or add `--langsmith` to an evaluation. It is off by default because LangSmith stores the questions and answers.
- **Log:** each answer adds one line to `logs/`: tools used, time, tokens and cost, but not the question.

## Where things are

| Path | What it holds |
|---|---|
| `app/scoring.py`, `app/estimates.py` | The formulas. No AI |
| `app/tools.py`, `app/live.py` | The calculations and the live FAA check that Claude may request |
| `app/facts.py`, `app/agent.py` | The check on Claude's text, and the LangGraph flow |
| `data/` | Public data, already aggregated, with sources in `manifest.json` |
| `evals/` | Test questions, checks and saved results |

This is a prototype for one user on one computer. The server accepts local connections only and has no login.
