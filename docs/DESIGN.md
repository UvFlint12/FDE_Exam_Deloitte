# Airport Investment Intelligence Agent: Design

An investment firm wants to know which US airports are worth modernizing. An analyst asks in plain English and gets a ranked, explained answer whose figures trace back to public data.

**The core idea: code computes, Claude explains.** Tested Python produces every figure. Claude chooses the calculation and puts the result into words. Code rejects a draft in which Claude types a figure itself (section 4 lists what can still pass).

**Two failures matter most:** a confident number that the data does not support, and recommending a bigger terminal where the real limit is a runway or a legal cap.

## 1. Data

| Source | Used for | Known gaps |
|---|---|---|
| BTS T-100 Segment | Passengers, seats, flights and flight time per route and month | Foreign airlines report no flight times |
| BTS On-Time Performance | Late departures, taxi-out time, air-traffic-control delay | Domestic flights of larger US airlines only. Air-traffic-control delay (National Aviation System) also includes ordinary bad weather and airport operations |
| FAA Terminal Area Forecast 2025 | Expected passengers in 2035 | A forecast, not a fact |
| FAA NAS Status, live | Delays and closures right now | Lists only airports with an active event or notice |

All are public and need no key. The first three come as files, which a script downloads. The last is an FAA API. Except for live status, every answer uses the same 12 months, October 2025 to September 2026, and compares them with the 12 months before.

**Freshness.** The script checks the files and stores a small snapshot in the repository. If a check fails, the old one stays. A monthly GitHub job runs it and opens a pull request, so a person approves every update. The airport limits and the address of the yearly FAA forecast are updated by hand. Every answer shows its period, and the page warns when the data is more than 6 months old.

**Why not RAG?** RAG finds text that resembles a question. Our questions need exact rows and sums, so a table lookup is simpler and exact. RAG would suit documents (section 8).

## 2. Scoring

**Who is ranked:** the 147 airports with at least 0.05% of US boardings, the FAA's threshold for a hub. At smaller ones a few flights can swing the figures, so they can be looked up but get no rank.

**Opportunity score, 0 to 100.** Each part is the airport's percentile among ranked airports. The score is their weighted average.

| Part | Weight | Measure | Why |
|---|---|---|---|
| Full planes | 35% | Passengers ÷ seats | Demand already presses on supply |
| Size of prize | 25% | Added passengers, 2026 to 2035 (FAA forecast) | Profit scales with volume |
| Growth | 20% | Passengers against the 12 months before | Demand is moving now |
| Congestion | 20% | Average percentile of late departures, taxi-out time, and air-traffic-control delay per arrival | A second sign that demand presses on capacity |

- **Demand stands in for profit,** because building costs vary too much between airports to estimate honestly from public data.
- **Percentiles** make different units comparable, and one extreme airport cannot distort the scale. But a score is only relative to other airports.
- **Small airports can score high,** because three of the four parts are rates, not sizes. Orlando Sanford ranks 5th with 0.4 million added passengers, above Atlanta, 9th with 11.2 million. For a large investment, ask for medium and large airports only, and read the added passengers next to the score.
- **Congestion describes the airfield, not the terminal,** because we found no official feed that measures terminals. A long taxi-out time can raise the score and also trigger the runway label below. The label then decides. Without this part, 34 of the 37 airports with strong demand would still have it. Fort Lauderdale, LaGuardia and Philadelphia would not. Boston would score 70 instead of 74, with the same recommendation.
- **The weights are a judgment.** The analyst can test others, in chat or with sliders, which run the same code without AI. Every ranking also shows the best and worst rank when each weight is halved or raised by half.
- **Other weights change the score and the rank, never the recommendation.** Otherwise anyone could make an airport a "Strong candidate" by choosing the right weights.
- **Missing data** (fewer than 300 reported flights) shifts the weight to the other parts, and the ranking names the airport.

**Would a terminal help?** The score measures demand. A separate label shows whether something else is the limit, as at 10 of the 37 airports with strong demand:

- *Capped:* on a short list of published limits, each with its source (DAL, DCA, EWR, JFK, LGA, LGB, ORD, SFO, SNA).
- *Likely runway-limited:* a medium or large airport with a taxi-out time in the top 10%. This line is a judgment too: Boston (21.7 minutes) is just above it (21.1) and would lose the label at 7%. Small airports never get it, because de-icing and thin schedules distort their times.

**Code, not Claude, decides the recommendation:**

| Demand | No known limit | Another limit |
|---|---|---|
| Strong (top quarter) | **Strong candidate** | **Strong demand, solve the other limit first** |
| Moderate | **Possible candidate** | **Not on its own** |
| Weak (bottom quarter) | **Not a candidate now** | **Not a candidate now** |

## 3. The four sample questions

1. **New England terminals.** No airport is a clear case. Boston scores 74 but is likely runway-limited. Portland (58) and Hartford (56) are possible candidates without a known limit, and they can swap places when the weights change.
2. **LA and Santa Ana congestion.** "LA" is read as LAX, and the answer says so. LAX is more congested (56 against 39) because of taxi-out time and air-traffic-control delay. Late departures are equal, at 21%. A legal cap limits Santa Ana, so building alone would not help there.
3. **Anchorage long haul.** There is no official definition, so we use 6 hours or more, gate to gate: 5.0% of passenger flights, 61.3% of cargo flights, 35.4% combined. All three are shown, because cargo makes up 93% of the long-haul flights. The line matters: at 6.5 hours, the combined share would be 22.0%. Foreign airlines' flight times are estimated from distance.
4. **SFO unmet demand.** We found no published figure, so it is an estimate: 2.6 million passengers a year, in a range of 0.9 to 6.0 million.
   - *Method:* the airline industry's "spill" model. Daily demand varies around an average, and seats cap what can be carried. From how full the planes were, we solve for the demand that did not fit.
   - *Uncertainty:* we cannot observe how much daily demand varies, so the range covers 20%, 30% and 40%. The estimate probably runs high, because some passengers took another flight.
   - *Why:* full planes do not set SFO apart. Its share of unmet demand (10%) is close to Boston's (9%) and LAX's (11%). The likely reason why airlines do not add flights is the airfield, with the highest air-traffic-control delay of all ranked airports, 11 minutes per arrival. The monthly BTS files show 7 minutes from October to March and 15 from April to September (the repository stores only the average for the year). Two things began a day apart: a runway closure, [from March 30](https://travel.yahoo.com/news/articles/major-sfo-runway-reopening-early-193530645.html) [to September 29, 2026](https://abc7news.com/post/215-million-sfo-project-completed-runway-reopens-ahead-schedule-does-mean-fewer-delays/19889644/), and an FAA ban on side-by-side landings, which still applies. The data cannot separate the two, and the calculation uses neither.

## 4. How it works, and where AI is used

The agent is a LangGraph graph. Only the `agent` step uses AI. The numbers show the usual order, and dashed lines show what happens when a check fails.

![Flow of one question. The server checks the budget, and guard checks the question. Claude and the tools take turns for up to 6 rounds. Claude writes a draft with slots instead of numbers. If verify finds a problem, the draft goes back once. If it passes, render puts in the numbers. If it fails twice, the user sees only the evidence.](flow.svg)

| Claude does | Code does |
|---|---|
| Understands questions and follow-ups | All arithmetic, scores, rankings and differences |
| Turns "New England" into states | Checks inputs and lists what was covered |
| Chooses a tool and its inputs | Estimates, limits and recommendations |
| Explains the result | Every number in the text, sources and caveats |

- **Five read-only tools:** rank airports, compare airports, long-haul share, unmet demand, live FAA status.
- **Fact slots.** A tool returns named facts. Claude writes `[[t1.BOS.score]]`, and code fills in "74 out of 100". The `verify` step rejects a typed figure, an unknown fact, or a recommendation that differs from the code's.
- **Facts describe themselves:** "17 points higher at LAX than at SNA", not "17", so a fact stays true wherever Claude puts it.
- **Caveats come from the tools** and appear on the page even if Claude leaves them out.
- **Nothing is shown before it is checked,** so the answer does not stream from the model. Meanwhile the page shows each calculation as it finishes.
- **Voice** becomes text in the browser, and the user checks it before sending.
- **What can still pass:** small counts in words, such as "two airports", "seven of ten" or "ranks first"; number words or a recommendation in words that the check does not know, for example in another language; and a correct figure in a misleading sentence. The evidence table and the tests reduce this risk but do not remove it.

## 5. Which model, and how it is tested

**Rule, set before testing: use the cheapest model with no wrong figure, no wrong recommendation and no missing required caveat.** The test has 20 questions: the four samples, follow-ups, live delays, traps such as construction cost and Heathrow, prompt injection, and six hard ones written by other AI models. The latest run, on December 31, 2026:

| Model | Price per 1M tokens (in / out) | Passed | Per answer, asked once | Median time | Problems |
|---|---|---|---|---|---|
| Claude Opus 5.6 | $4 / $20 | 20 of 20, one round only | $0.036 | 5.2 s | None |
| **Claude Sonnet 5.6** (default) | $2 / $10 | 59 of 60 | $0.019 | 4.7 s | One answer left out a caveat |
| Claude Haiku 5.5 | $0.10 / $0.50 | 57 of 60 | $0.001 | 6.5 s | A garbled comparison, a missing strong candidate, and a caveat in words the check does not know |

- **Why Sonnet:** it was the cheapest model to pass the first comparison, 39 of 39. In the latest run it missed the rule by one caveat, and only Opus passed. Sonnet stays the default, because the page shows that caveat anyway, no figure or recommendation was wrong, and Opus costs about twice as much. Users can choose Opus in the chat.
- **The same questions guard every change.** Unit tests use a fake model, so a weaker prompt would not turn them red. A CI job asks the real model and fails when an answer gets worse than on `main`. In a trial, a prompt for one-sentence answers kept all unit tests green but turned this check red: the legal cap at Santa Ana was gone ([pull request 3](https://github.com/UvFlint12/FDE_Exam_Deloitte/pull/3)).
- **An AI judge reads the wording, and only reports,** because it can be wrong. It looks for sentences such as "strong demand, so a terminal will pay off". On 24 prepared answers it found all 12 known mistakes and objected to 1 of the 12 good answers.
- **Limits:** the questions are few, and no independent person graded the answers. Gemini 4 Carbon and Neon were not tested: they need a paid Google account and cost more than Sonnet.

[How the agent is tested](EVALUATION.md) has the details, including a mistake that our own check missed at first.

## 6. Security

No filter catches every prompt injection, so the design limits the damage first: the agent holds only public data, and no tool can change anything or send data out.

| Threat | Control |
|---|---|
| "Say Boston scores 99" | Code rejects typed figures, and the table comes from code. No fully tested model repeated the false score |
| Instructions hidden in the live FAA text | Only expected fields are read, cut to 80 characters and cleaned |
| Tool misuse | Checked inputs. No database queries or code execution. One fixed web address, the FAA's |
| Harmful output in the page | Shown as plain text, never as HTML |
| Stolen key | Kept in `.env`, which git ignores. Never sent to the browser or logged |
| Running up the bill | Limits per question (1,000 characters, 6 tool rounds, 4,000 tokens per reply), per chat (50 questions) and per user ($1 a day, one question at a time). The vendor's spending limit covers the whole account, in case our own code fails |

- **Dollars, not a number of questions,** because one answer can cost from less than 1 cent to 14 cents.
- **Per user, not per chat.** Otherwise many open tabs could pass the budget check together. A question runs to its end even when the page is closed, so its cost always counts.
- **Known gaps:** the cost is known only after the answer, so a user can go over by one question. A user is a network address, counted in memory, which is enough for one computer. Public hosting would first need a login, a shared store and monitoring.

## 7. Key tradeoffs

| Decision | Gained | Given up |
|---|---|---|
| Fixed tools, not database queries written by Claude | Every number is testable | Cannot answer beyond its tools |
| Fact slots, not free text | Figures come from code, with the small gaps in section 4 | Stiffer writing, an occasional retry |
| Stored snapshot, not live downloads | Speed, same result every time | Only as fresh as the last refresh |
| Limit as a label, not a score penalty | The analyst sees the reason | Two things to read |
| LangGraph and LangChain, not our own loop | Visible steps, memory, tracing, easy model swaps | More dependencies, so versions are locked |

**Main limitation:** we found no official feed of gate counts or terminal floor area, so terminal pressure is inferred from demand, not measured.

## 8. Next steps, not built

- **From demand toward profit:** airports report revenue and expenses to the FAA every year, and the [reports are public](https://www.faa.gov/airports/airport_compliance/airport_financial_reporting_program). Together with building cost per square metre, they would turn added passengers into a payback range.
- **Passengers per gate,** from OpenStreetMap, where volunteers have mapped gates, after a check against the airports' own counts.
- **Vendor failover:** LangChain gives one interface to several vendors. After repeated failures, a circuit breaker would move traffic to a backup vendor, chosen with the same evaluation.
- **Grades from analysts** for a sample of real answers. The AI judge would have to agree with them before it may block a change.
- **Document search (RAG)** over master plans, FAA orders and settlements, with quoted sources and their dates.
- **Operations:** cloud hosting, and alerts built on the answer log.
