# Airport Investment Intelligence Agent

A chat agent that helps an investment firm find US airports where a terminal project is most promising, based on expected passenger demand. **Code calculates every figure from public data. Claude only chooses the calculation and explains the result.**

![A question about New England, the answer and its evidence table](docs/screenshot.png)

The reasoning is in the [design document](docs/DESIGN.md): scoring method, tradeoffs, and where AI is used. A second page tells [how the agent is tested](docs/EVALUATION.md).

## Run it

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and an [Anthropic API key](https://platform.claude.com/).

```bash
git clone https://github.com/UvFlint12/FDE_Exam_Deloitte.git
cd FDE_Exam_Deloitte
cp .env.example .env        # then put your key after ANTHROPIC_API_KEY=
uv run python -m app.server
```

Open <http://127.0.0.1:8000>. The data is already in the repository, so nothing else needs downloading. Only questions about delays right now call the FAA.

**Weights.** Each ranking has four sliders. Move one, and the scores and ranks change at once. This uses no AI and costs nothing. The recommendation always uses the standard weights.

**Voice.** "Speak" writes your spoken question in the box, so you can correct it before you send it. "Read aloud" speaks an answer. Both use the browser's own speech features and are hidden where a browser lacks them. Some browsers, such as Chrome, send the recording to their own vendor to turn it into text, so do not speak confidential information.

**Model.** Claude Sonnet 5.6 answers by default. The menu above the question box changes to Opus 5.6, which costs about twice as much.

**Cost and limits.** An answer takes about 5 seconds and costs 1 to 2 cents on average. Each user can spend $1 a day (`DAILY_BUDGET_USD` in `.env`) and ask one question at a time. Also set a spending limit in your Anthropic account: it is the only limit that a bug in this app cannot pass.

## Sample answers

Copied from real answers of Claude Sonnet 5.6. The page also shows a table, sources, assumptions and caveats next to each answer.

<details open>
<summary><b>Which airports in New England are strong candidates for terminal expansion?</b></summary>

> No New England airport gets a clear "strong candidate" recommendation on the standard weights. The most promising is Boston, MA (BOS), rated "Strong demand, solve the other limit first".
>
> Boston ranks 1 of 7 by score in the region, with a score of 74 out of 100 and 5.4 million added passengers forecast by 2035. Its seats filled are 80.9% and its congestion score is 90 out of 100. The catch: Likely runway-limited: taxi-out time is in the top tenth of ranked airports. A terminal alone might not add flights.
>
> The next options, both rated "Possible candidate" with no known limit, are:
>
> Portland, ME (PWM): score 58 out of 100, added passengers 268,000, seats filled 81.7%.
>
> Hartford, CT (BDL): score 56 out of 100, added passengers 555,000, but traffic growth of -4.3% against the year before.
>
> Caveats: added passengers are FAA projections. Terminal crowding is inferred from demand, not measured from gates or floor space. Building cost and returns aren't covered, and an unlisted limit could still exist.

</details>

<details>
<summary><b>Compare LA and Santa Ana airport congestion levels.</b></summary>

> Los Angeles (LAX) is more congested than Santa Ana. I read "LA" as LAX. Its congestion index is 56 out of 100, against 39 out of 100 at SNA, or 17 points higher at LAX than at SNA.
>
> Taxi-out time: 18.3 minutes at LAX and 16.1 minutes at SNA, 2.2 minutes higher at LAX than at SNA.  
> Air-traffic-control delay per arriving flight: 2.3 minutes and 1.9 minutes, 0.4 minutes higher at LAX than at SNA.  
> Late departures: 21.0% and 21.0%, about the same at LAX as at SNA.
>
> Caveats: The figures cover Oct 2025 to Sep 2026, and delays include only domestic flights of the larger US airlines. The index ranks airports relative to each other, so it isn't an absolute measure. Air-traffic-control delay also includes ordinary bad weather and airport operations.
>
> Lower congestion at SNA doesn't mean it has room to grow. Its limit: Settlement cap of 11.8 million passengers a year (arrivals and departures together), plus a night curfew. LAX's listed limit is "None known", which doesn't prove there is none.

</details>

<details>
<summary><b>What is the percentage of long haul flights out of Anchorage airport?</b></summary>

> At Anchorage, AK (ANC), the long-haul share of departing flights depends heavily on whether you count cargo:
>
> Passenger flights: 5.0% (2,040 of 40,454 flights)  
> Cargo flights: 61.3% (29,030 of 47,319 flights)  
> All flights combined: 35.4% (31,070 of 87,773 flights)
>
> The high combined figure is mostly a cargo story: cargo makes up 93.4% of the long-haul flights. For a passenger terminal, the passenger share is the relevant one.
>
> This covers Oct 2025 to Sep 2026 and takes long haul to mean 6 hours or more, gate to gate, which is an assumption since there is no official definition. Foreign airlines don't report flight times, so 37.6% of the long-haul flights are judged by distance (about 2,741 miles). Measured by time in the air instead, the combined share would be 21.8%.

</details>

<details>
<summary><b>What is the unmet flight demand in SFO airport and why?</b></summary>

> San Francisco, CA (SFO) has an estimated unmet demand of 870,000 passengers a year to 6.0 million passengers a year, with a middle case of 2.6 million passengers a year (9.9%, about 49 flights a day). The period is Oct 2025 to Sep 2026.
>
> Why: planes are fuller than typical, at 81.5% of seats filled against 78.4% (21st highest of 147). The likely reasons airlines don't add flights are airfield constraints:
>
> Air-traffic-control delay: 11.2 minutes per arrival against a typical 2.6 minutes (highest of 146). This also includes ordinary bad weather.  
> Taxi-out time: 23.6 minutes against 16.6 minutes (5th highest of 146).  
> Limit: FAA bans side-by-side landings (since March 31, 2026). Runway work until September 29, 2026 also added delay.
>
> Caveats: this is a model estimate based only on how full planes were, so the link to delays is an inference. The real loss is probably lower, since some travelers took other flights. For investment screening, SFO is rated "Strong demand, solve the other limit first", so a terminal alone may not unlock this demand.

</details>

Good follow-ups: "What if growth mattered most?", "Leave out small airports", "Why does Portland rank above Hartford?", "Are there delays at SFO right now?"

## Tests, evaluation and data

| Task | Command | Needs |
|---|---|---|
| Unit tests | `uv run pytest` | No key |
| Evaluation, 20 questions | `uv run python -m evals.run` | API key, about $0.45 |
| Evaluation against `main` | `uv run python -m evals.gate` | API key and LangSmith key, about $0.50 |
| Test the AI judge of the wording | `uv run python -m evals.wording` | API key, about $0.60 |
| Compare models | `uv run python -m evals.run --models claude-sonnet-5-6,claude-opus-5-6 --repeats 3` | API key, about $3 |
| Rebuild the data | `uv run python scripts/refresh_data.py` | About 400 MB of downloads |

- **Regression check:** a GitHub Actions job (`evaluation.yml`) runs the evaluation on pull requests that can change an answer, on `main`, and every Monday. It fails when a question gets a worse answer than on `main`. It needs the repository secrets `ANTHROPIC_API_KEY` and `LANGSMITH_API_KEY`, and the address of your LangSmith region in the job file. A LangSmith key for a whole organization also needs `LANGSMITH_WORKSPACE_ID`; without it LangSmith answers 403. Pull requests from forks get no keys, so they skip it. An AI judge also lists sentences with doubtful wording in the report, but never makes the job fail.
- **Monthly refresh:** a GitHub Actions job (`refresh.yml`) downloads the data on the 5th of each month, checks it, runs the tests and opens a pull request if something changed. In a new repository, first allow it under Settings, Actions, General: "Allow GitHub Actions to create and approve pull requests". GitHub pauses scheduled jobs in a public repository after 60 days without activity.
- **Gemini:** only the evaluation can run Gemini models. It needs `GEMINI_API_KEY`.
- **LangSmith (optional):** set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to trace every step, or add `--langsmith` to an evaluation. An account outside the default US region also needs `LANGSMITH_ENDPOINT` (see `.env.example`); without it LangSmith answers 403. It is off by default because LangSmith stores the questions and answers.
- **Log:** each answer adds one line to `logs/`: tools used, time, tokens and cost, but not the question.

## How it was built

Claude Code wrote most of the code and tests. The main decisions are mine: demand stands in for profit, long haul means 6 hours, the model never calculates, the cheapest model that passes is the default, and each user has a daily budget.

## Where things are

| Path | What it holds |
|---|---|
| `app/scoring.py`, `app/estimates.py` | The formulas. No AI |
| `app/tools.py`, `app/live.py` | The calculations and the live FAA check that Claude may request |
| `app/facts.py`, `app/agent.py` | The check on Claude's text, and the LangGraph flow |
| `app/server.py`, `app/limits.py` | The web server, the daily budget and the one-question lock |
| `data/` | Public data, already aggregated, with sources in `manifest.json` |
| `evals/` | Test questions, checks and saved results, explained in `docs/EVALUATION.md` |

This is a prototype for one user on one computer. The server accepts local connections only and has no login.
