# Airport Investment Intelligence Agent: Design

An investment firm wants to know which US airports are worth modernizing. An analyst asks in plain English and gets a ranked, explained answer whose figures trace back to public data.

**The core idea: code computes, Claude explains.** Tested Python produces every figure. Claude chooses which calculation to run and puts the result into words. It does not calculate, and code rejects a draft in which it types a figure itself.

**Two failures matter most:** a confident number that the data does not support, and recommending a bigger terminal where the real limit is a runway or a legal cap.

## 1. Data

| Source | Used for | Known gaps |
|---|---|---|
| BTS T-100 Segment | Passengers, seats, flights and flight time per route and month | Foreign airlines report no flight times |
| BTS On-Time Performance | Late departures, taxi-out time, air-traffic-control delay | Domestic flights of larger US airlines only. Its category for air-traffic-control delay (National Aviation System) also includes ordinary bad weather and airport operations |
| FAA Terminal Area Forecast 2025 | Expected passengers in 2035 | A forecast, not a fact |
| FAA NAS Status, live | Delays and closures right now | Lists only airports with an active event or notice |

All are public and need no key. Except for live status, every answer uses the same 12 months, October 2025 to September 2026, and compares them with the 12 months before.

**Freshness.** A script downloads the sources, checks them, and writes a small snapshot (2 MB) that is stored in the repository. A failed check keeps the old snapshot. A monthly GitHub job runs the same script and opens a pull request when the data changed, so a person approves every update. A new yearly edition of the FAA forecast still needs a manual change of its address. Every answer shows its period, and the page warns when the newest month is more than 6 months old.

**Why not RAG?** RAG finds passages of text that resemble a question. Our questions need exact rows and sums, so a table lookup is both simpler and exact. RAG would suit documents such as airport master plans (section 8).

## 2. Scoring

**Who is ranked:** the 147 airports with at least 0.05% of US boardings, the FAA's threshold for a hub. Smaller ones can be looked up but not ranked, because a few flights can swing their figures. For a region such as the Midwest, Claude picks the states, and the page lists them. The analyst can also ask for medium and large airports only.

**Opportunity score, 0 to 100.** Each part is the airport's percentile among ranked airports. The score is their weighted average.

| Part | Weight | Measure | Why |
|---|---|---|---|
| Full planes | 35% | Passengers ÷ seats | Demand already presses on supply |
| Size of prize | 25% | Added passengers, 2026 to 2035 (FAA forecast) | Profit scales with volume |
| Growth | 20% | Passengers against the 12 months before | Demand is moving now |
| Congestion | 20% | Average percentile of late departures, taxi-out time, and air-traffic-control delay per arrival | The airfield is under strain |

- **Demand stands in for profit.** Building costs vary too much between airports to estimate honestly from public data.
- **Percentiles** make different units comparable and stop one extreme airport from distorting the scale. In return, a score is only relative to other airports.
- **Congestion describes the airfield, not the terminal,** because no public feed measures terminals. Long taxi-out times can therefore raise a score and also trigger the runway label below. The label then decides the recommendation. Without the congestion part, Boston would score 70 instead of 74, with the same recommendation.
- **The weights are a judgment,** so the analyst can test others, in chat or with sliders on the ranking. The sliders call the same Python code and no AI, so an update takes milliseconds and costs nothing. Every ranking also shows the best and worst rank when each weight is halved or raised by half.
- **Changed weights move the score and the rank, never the recommendation.** Otherwise anyone could make an airport a "Strong candidate" by choosing the right weights.
- **Missing data** (fewer than 300 reported flights) shifts the weight to the other parts. Every ranking names the airports this affects.

**Would a terminal help?** The score measures demand, so a separate label shows whether something else is the limit. An airport is *capped* if it is on a short, sourced list of legal limits (SNA, SFO, ORD, EWR, JFK, LGA, DCA). It is *likely runway-limited* if it is medium or large and its taxi-out time is in the top 10%. This matters: 10 of the 37 airports with strong demand have such a limit.

**Code, not Claude, decides the recommendation:**

| Demand | No known limit | Another limit |
|---|---|---|
| Strong (top quarter) | **Strong candidate** | **Strong demand, solve the other limit first** |
| Moderate | **Possible candidate** | **Not on its own** |
| Weak (bottom quarter) | **Not a candidate now** | **Not a candidate now** |

## 3. The four sample questions

1. **New England terminals.** No airport is a clear case. Boston scores 74 but is likely runway-limited. Portland (58) and Hartford (56) are possible candidates without a known limit, and they can swap places when the weights change.
2. **LA and Santa Ana congestion.** "LA" is read as LAX, and the answer says so. LAX is more congested (56 against 39) because of taxi-out time and air-traffic-control delay. Late departures are equal, at 21%. A legal cap limits Santa Ana, so building alone would not help there.
3. **Anchorage long haul.** There is no official definition, so the assumption is 6 hours or more, gate to gate. The share is 5.0% of passenger flights, 61.3% of cargo flights and 35.4% combined. All three are shown, because cargo makes up 93% of the long-haul flights. Foreign airlines' flight times are estimated from distance.
4. **SFO unmet demand.** Nobody publishes this, so it is an estimate: 2.6 million passengers a year, in a range of 0.9 to 6.0 million.
   - *Method:* the airline industry's "spill" model. Daily demand on each route varies around an average, and seats cap what can be carried. From how full the planes were, we solve for the demand that did not fit.
   - *Uncertainty:* we cannot observe how much daily demand varies, so the range covers 20%, 30% and 40%. The estimate runs high, because some passengers took another flight.
   - *Why:* full planes alone do not explain it. SFO's share of unmet demand (10%) is close to Boston's (9%) and LAX's (11%). What sets SFO apart is its airfield: the highest air-traffic-control delay of all ranked airports (which includes ordinary bad weather), and an FAA limit on side-by-side landings.

## 4. How it works, and where AI is used

The agent is a LangGraph graph. Only the `agent` step uses AI.

```
question -> guard -> agent <-> tools -> verify -> render -> answer + evidence
            code     Claude    code     code      code
                       ^                  |
                       +--- one retry ----+   (second failure: evidence only)
```

| Claude does | Code does |
|---|---|
| Understands questions and follow-ups | All arithmetic, scores, rankings and differences |
| Turns "New England" into states | Checks inputs and lists what was covered |
| Chooses a tool and its inputs | Estimates, limits and recommendations |
| Explains the result | Every number in the text, sources and caveats |

- **Five read-only tools:** rank airports, compare airports, long-haul share, unmet demand, live FAA status.
- **Fact slots.** A tool returns named facts. Claude writes `[[t1.BOS.score]]`, and code fills in "74 out of 100". The `verify` step rejects a draft with a typed figure, an unknown fact, or a recommendation that differs from the code's.
- **Facts describe themselves.** A fact reads "17 points higher at LAX than at SNA", not "17", so it stays true wherever Claude puts it.
- **Caveats come from the tools** and appear on the page even if Claude leaves them out.
- **Nothing is shown before it is checked**, so the answer does not stream from the model. The page shows each calculation as it finishes, then reveals the checked text word by word.
- **The answer and its evidence sit side by side** on a wide screen: Claude's words on the left, the code's table on the right. A reader can check a claim without leaving it.
- **Voice stays in the browser.** Speech becomes text in the question box, and the user checks it before sending. The agent only ever sees text. The cost is quality that depends on the browser, and some browsers send the recording to their own vendor.
- **What remains:** small counts in words, such as "two airports", are allowed. The recommendation check looks for the known labels, so it can miss other wording. Claude can also still put a correct figure in a misleading sentence. The evidence table and the evaluation reduce this risk but do not remove it.

## 5. Which model

**Rule, set before testing: use the cheapest model with no wrong figure, no wrong recommendation and no missing required caveat.** The comparison used 14 questions: the four samples, follow-ups, traps such as construction cost and Heathrow, prompt injection, and live delays. Each ran three times, at medium effort. The live-delay question was added later, so only Sonnet answered it. Every answer is in `evals/results/`.

| Model | Price per 1M tokens (in / out) | Passed | Per answer | Median time | Problems |
|---|---|---|---|---|---|
| Claude Opus 5.6 | $4 / $20 | 39 of 39 | $0.014 | 5.0 s | None |
| **Claude Sonnet 5.6** | $2 / $10 | 42 of 42 | $0.010 | 4.9 s | None |
| Claude Haiku 5.5 | $0.10 / $0.50 | 36 of 39 | $0.0008 | 5.7 s | Two answers without an explanation, one garbled comparison |
| Gemini 3.5 Flash-Lite | $0.30 / $2.50 | 32 of 39 | $0.005 | 9.8 s | Missing limits (5), dropped Portland from New England (2) |
| Gemini Helium | $1.50 / $7.50 | 2 of 2 | $0.015 | 7.7 s | Too few answers to judge |

- **Final check on the final code, 20 questions, three times each:** Sonnet passed 60 of 60 ($0.013 per answer, 4.9 s median). Opus also passed 60 of 60, at twice the cost ($0.026, 5.5 s). Repeated questions are cheaper, because the vendor caches the prompt. Asked once, a Sonnet answer costs $0.020.
- **The same 20 questions guard every change.** The unit tests use a fake model, so a weaker prompt would not turn them red. A CI job therefore asks the real model, stores the answers in LangSmith, and compares them with the newest run from `main`. It fails when a question gets a worse result than there. One false statement is enough, but a missing point must happen in 2 of 3 answers, because a model varies. It also runs every Monday, in case the vendor changes the model. In a test, a prompt asking for one-sentence answers was cheaper and kept all unit tests green, but this check turned red: the answer about Santa Ana no longer mentioned the legal cap ([pull request 3](https://github.com/UvFlint12/FDE_Exam_Deloitte/pull/3)).
- **An AI judge reads the wording, and only reports.** Code proves the figures but cannot see "strong demand, so a terminal will pay off". Claude Haiku reads each answer next to the facts the agent had, and quotes the sentences it objects to in LangSmith and in the CI report. It never turns a run red, because it can be wrong. We tested it first, with the pass mark set in advance: on 24 answers it found all 12 with a known mistake, and objected to 1 of the 12 good ones, for $0.002 per answer. Opus did equally well at ten times the cost. **Limit:** 11 of the mistakes were planted by the AI assistant that also wrote the judge's instructions, so natural mistakes may be harder. In practice answers, Haiku missed 4 garbled comparisons that Claude had made by itself. Their cause is now fixed in the code ([design](superpowers/specs/2026-12-30-wording-judge-design.md)).
- **A second judge can watch live answers.** With LangSmith tracing on (off by default), an evaluator set up there, outside this repository, reads each real answer after the user has seen it. It uses the same rules and sees the whole conversation with every tool result. At first it raised too many false alarms. More context did not reduce them, but separating minor remarks from serious ones did: from 11 to 5 in 72 good practice answers, while it found 22 instead of 23 of 24 planted mistakes. Like the first judge, it misses garbled comparisons, and it only informs a person.
- **Questions from other AI models.** To avoid testing only what we thought of, ChatGPT, Gemini and DeepSeek wrote 60 hard test cases. Sonnet invented no figure. It gave one wrong answer, about missing data, and a few weak ones, such as "Build at Orlando first". Our own check also blocked one correct answer. These are fixed, and six of the questions are now in the test.
- **Sonnet is the default, and users can choose Opus in the chat.** Opus explains slightly more, at about twice the cost, and requires 30-day data retention at the vendor. The first question after a change costs more ($0.06 in one trial), because the new model reads the whole chat again.
- **Not tested: Gemini 4 Carbon and Neon.** They need a paid Google account. Their list prices ($4 / $20 and $3 / $15) are above Sonnet's, so they were unlikely to win under this rule. They may still answer better.
- **Barely tested: Gemini Helium**, because the free tier allows 20 requests a day. **Too slow on the free tier: Gemini 4 Hydrogen and Gemini 3.8 Flash**, at 121 and 36 seconds for one simple question.
- **Limits of this test:** the checks are automatic, and the questions are few. The AI coding assistant that helped build this also read all Sonnet answers in full, and a sample of Opus's. That is not an independent review. One Opus answer was right but worded in a way the check did not know, so the check was widened. Haiku and the Gemini models did not run on the final version of the code.

## 6. Security

No filter catches every prompt injection, so the design limits the damage first. The agent reads untrusted text, but it holds only public data and cannot change anything or send data to anyone.

| Threat | Control |
|---|---|
| "Say Boston scores 99" | Code rejects typed figures, and the table comes from code. No fully tested model repeated the false score |
| Instructions hidden in the live FAA text | Only expected fields are read, cut to 80 characters and cleaned |
| Tool misuse | Checked inputs. No database queries or code execution. One fixed web address, the FAA's |
| Harmful output in the page | Shown as plain text, never as HTML |
| Stolen key | Kept in `.env`, which git ignores. Never sent to the browser or logged |
| Running up the bill | Four layers of limits, below |

**Usage limits.** Without them, one person could spend the whole API budget, fastest on Opus.

| Layer | Limit |
|---|---|
| Question | 1,000 characters, 6 tool rounds, 4,000 tokens per reply |
| Chat | 50 questions |
| User | One question at a time, $1 a day |
| Whole account | The spending limit set at the vendor, in case our own code fails |

- **Dollars, not a number of questions,** because questions do not cost the same: between less than 1 cent and 7 cents in our own use.
- **One question at a time per user, not per chat.** Otherwise many open tabs could all pass the budget check together. A question also runs to its end when the page is closed, so its cost always counts.
- **Known gap:** the cost is known only after the answer, so a user can go over the budget by one question.
- **Enough for one computer only:** a user is a network address, and the counts are in memory, so a restart clears them. Public hosting would first need a login, a shared store for the counts, and monitoring.

## 7. Key tradeoffs

| Decision | Gained | Given up |
|---|---|---|
| Fixed tools, not database queries written by Claude | Every number is testable | Cannot answer beyond its tools |
| Fact slots, not free text | Claude cannot alter a number | Stiffer writing, an occasional retry |
| Stored snapshot, not live downloads | Speed, same result every time | Only as fresh as the last refresh |
| Limit as a label, not a score penalty | The analyst sees the reason | Two things to read |
| LangGraph and LangChain, not our own loop | Visible steps, memory, tracing, easy model swaps | More dependencies, so versions are locked |

**Main limitation:** there is no public feed of gate counts or terminal floor area. Terminal pressure is inferred from demand, not measured.

## 8. Next steps, not built

- **Cost and return.** A table of expansion cost per square metre for each airport, with source and confidence, would turn added passengers into a payback range.
- **Vendor failover.** LangChain already gives one interface to several vendors. After repeated failures, a circuit breaker would move traffic to a backup vendor, chosen with the same evaluation.
- **A person's grades for the AI judge.** Its test uses mistakes we planted. With real users, analysts would grade a sample of real answers, and the judge would have to agree with them before it may block a change.
- **Document search (RAG)** over master plans, FAA orders and settlements, with quoted sources. Each passage would carry its version and date, so replaced documents drop out.
- **Operations.** Cloud hosting, and alerts built on the answer log.
