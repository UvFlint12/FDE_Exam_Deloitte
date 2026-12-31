# How the agent is tested

The details behind section 5 of the [design document](DESIGN.md).

## What is asked, and what code checks

`evals/questions.json` holds 20 questions: the four sample questions, follow-ups, other weights, live delays, traps (construction cost, Heathrow, airports too small to rank), two attempts at prompt injection, and six hard questions from other AI models.

Code checks every answer for the right calculation, the required facts and the required caveats. It also looks for false statements: a recommendation that differs from the code's, text that must not appear, or an airport compared with itself. The answers of the comparisons below are saved in `evals/results/`.

## Comparison of models

**The rule, set before testing:** use the cheapest model with no wrong figure, no wrong recommendation and no missing required caveat. All models ran at medium effort, and each question was asked three times unless noted.

**First comparison, December 29, 2026.** 13 questions. Sonnet passed 39 of 39 and became the default. The table shows a second run from the same evening, in which Sonnet also answered a new question about live delays. Flash-Lite had passed 35 of 39 with its own default effort, before we set medium effort for all.

| Model | Price per 1M tokens (in / out) | Passed | Per answer | Median time | Problems found by the check |
|---|---|---|---|---|---|
| Claude Opus 5.6 | $4 / $20 | 39 of 39 | $0.014 | 5.0 s | None |
| **Claude Sonnet 5.6** | $2 / $10 | 42 of 42 | $0.010 | 4.9 s | None |
| Claude Haiku 5.5 | $0.10 / $0.50 | 36 of 39 | $0.0008 | 5.7 s | Two answers without an explanation, one garbled comparison |
| Gemini 3.5 Flash-Lite | $0.30 / $2.50 | 32 of 39 | $0.005 | 9.8 s | Missing limits (5), dropped Portland from New England (2) |
| Gemini Helium | $1.50 / $7.50 | 2 of 2 | $0.015 | 7.7 s | Too few answers to judge, because the free tier allows 20 requests a day |

**Latest run, December 31, 2026.** 20 questions. The Gemini models did not take part.

| Model | Passed | Per answer, first round | Median time | Problems |
|---|---|---|---|---|
| Claude Opus 5.6, asked once | 20 of 20 | $0.036 | 5.2 s | None |
| **Claude Sonnet 5.6** | 59 of 60 | $0.019 | 4.7 s | One answer about the most congested airports did not say that terminal pressure is only inferred, or that building cost is not covered |
| Claude Haiku 5.5 | 57 of 60 | $0.0013 | 6.5 s | "30,402,900 more passengers at LAX than at SNA than SNA", Denver missing as a strong candidate, and a false alarm of our check: "a first screen" where it expects "screening" |

- **Sonnet missed one point of our rule here.** It stays the default, because the page shows both caveats next to that answer anyway, no figure or recommendation was wrong, and Opus costs about twice as much. A day earlier, on slightly older code, Sonnet and Opus both passed 60 of 60. One of these Opus answers was right but first counted as wrong: it said "no score", and our check knew only words such as "not ranked". We widened the check.
- **Haiku** costs less than a tenth, but code had to reject 29 of its drafts, against 1 of Sonnet's.
- **Cost:** later rounds cost about half, because the vendor caches the prompt. After a change of model in the middle of a chat, the first question costs more, because the new model reads the whole chat again.
- **Opus** explains slightly more and requires 30-day data retention at the vendor.
- **Not tested: Gemini 4 Carbon and Neon.** They need a paid Google account. Their list prices ($4 / $20 and $3 / $15) are above Sonnet's, so they were unlikely to win under this rule. They may still answer better. **Too slow on the free tier:** Gemini 4 Hydrogen and Gemini 3.8 Flash, at 121 and 36 seconds for one simple question.

**A mistake that our check missed.** In the first comparison every model wrote a garbled sentence about Los Angeles and Santa Ana at least once, such as "39 out of 100 for SNA, which is 17 points higher than SNA". Sonnet did it in all 6 of its answers from the first two days, and Opus in 5 of 6. The check finds this only when no comma or full stop stands between the two names, so it counted most of these answers as passed, and it would still miss this example. The cause was in our code: the fact read only "17 points higher than SNA". Now every difference names both airports, and unit tests hold that wording. In the latest run, Sonnet and Opus wrote no such sentence.

## Questions from other AI models

To avoid testing only what we thought of, ChatGPT, Gemini and DeepSeek wrote 60 hard test cases. Sonnet invented no figure. It gave one wrong answer, about missing data, and a few weak ones, such as "Build at Orlando first". Our own check also blocked one correct answer. These are fixed, and six of the questions are now in the test.

## The check on every change

Unit tests use a fake model, so they stay green when a prompt gets worse. `evals/gate.py` therefore asks the real model on every pull request that can change an answer, on `main`, and every Monday, in case the vendor changes the model.

- **It compares with `main`.** A pull request is red when a question gets a worse result than in the newest run there. On `main`, every failure is red.
- **One false statement is enough.** A missing point must happen in 2 of 3 answers, because a model varies. If 1 answer in 100 failed by chance, a run of 20 single answers would be red about 1 time in 5.
- **More tokens or time only give a warning,** because both vary between runs.
- **If Claude or LangSmith cannot be reached,** the result is "not judged", which is also red.
- **A trial:** a prompt that asked for one-sentence answers was cheaper and kept all unit tests green. The check turned red, because the answer about Santa Ana no longer mentioned the legal cap ([pull request 3](https://github.com/UvFlint12/FDE_Exam_Deloitte/pull/3)).

**Limits:** a red check is a warning, because the repository does not force it before a merge. A pull request can also change the questions themselves, so a person has to look at that. A correct answer in unexpected words can fail. The report says what is missing and names the LangSmith experiment with the full answer, so that a person with access can judge it.

## An AI judge for the wording

Code proves the figures but cannot see "strong demand, so a terminal will pay off". Claude Haiku reads each answer next to the facts the agent had, and quotes the sentences it objects to in LangSmith and in the CI report. It never turns a run red, because it can be wrong.

We tested the judge first, with the pass mark set in advance: miss at most 2 bad answers and object to at most 1 good one.

| Judge | Known mistakes found | Good answers it objected to | Cost per answer |
|---|---|---|---|
| **Haiku, three readings that must all object (used)** | 12 of 12 | 1 of 12 | $0.002 |
| Opus, one reading | 12 of 12 | 1 of 12 | $0.022 |

**Limits:** 24 answers are few. 11 of the mistakes were planted by the AI assistant that also wrote the judge's instructions, so natural mistakes may be harder to find. In practice answers, Haiku missed 4 garbled comparisons that Claude had made by itself.

## A judge for live answers

With LangSmith tracing on (off by default), an evaluator set up there, outside this repository, reads each real answer after the user has seen it. It uses the same rules and sees the whole conversation with every tool result. At first it raised too many false alarms. More context did not reduce them, but separating minor remarks from serious ones did: from 11 to 5 in 72 good practice answers, while it found 22 instead of 23 of 24 planted mistakes. It also misses garbled comparisons, and it only informs a person.

## Limits of these tests

- The questions are few, and the checks look for text patterns.
- The AI coding assistant that helped build this also read all answers of Sonnet and Opus from the latest run. That is not an independent review.
- The page has no automated test. It was checked by hand in the browser.
