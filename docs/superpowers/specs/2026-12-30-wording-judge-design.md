# AI judge for misleading wording: Design

Approved by the repository owner on 2026-12-30. The rule and the judge's instructions were committed before any answer was graded.

**Why:** code proves every figure and every recommendation in an answer. It cannot see a sentence that puts a right figure to a wrong use, such as "more passengers, so a terminal will pay off". Only a reader can, and nobody reads every answer of every test run.

## Approaches

| Option | Good | Bad |
|---|---|---|
| **One judge in this repository, first compared with a person (chosen)** | Versioned with the code, sees all facts the agent had, and we know how often it is wrong | A person has to grade answers once |
| The ready-made judges in LangSmith | Set up in minutes | General rules, no view of our tools' definitions, and nobody knows how often they are wrong |
| Several judges (tone, helpfulness, length) | More scores | Nobody would act on them |

## Decisions

- **The judge only reports.** Its result appears in LangSmith and in the CI report, and never turns a run red. Code decides pass or fail, because its result does not change between two runs on the same answer.
- **It sees what the agent saw:** the question, all facts, the notes and the descriptions of the tools. In a first try without the descriptions it objected to 56 of 76 good answers, for example to "per arriving flight", which only the tool description says.
- **It must quote the sentence and say what is wrong.** It has a "minor" category for small remarks, which do not count.
- **Two candidates:** Claude Haiku 5.5 with three readings that must all object, and Claude Opus 5.6 with one. Haiku objected to good answers at random, but to planted mistakes every time. Sonnet does not take part, because it would judge its own answers.

## The test, and the rule set before it

1. A person grades 24 answers as good or bad, without knowing which is which: 12 real ones that we consider good, and 12 bad ones. 11 of these have a planted mistake, and 1 went wrong by itself. All 24 pass today's code checks.
2. Where the person's grade differs from our label, the person looks again, without seeing what a judge said. The second decision counts, and the number of such answers is reported.
3. Each judge reads the 24 answers once, with these instructions.
4. **A judge is good enough if it misses at most 2 of the bad answers and objects to at most 1 of the good ones.** The cheapest good one is used. If none is, we do not use a judge, and the design document says so.

**Practice answers, not part of the 24:** 24 other planted mistakes and 76 other real answers. Four of the 76 contain a comparison that went wrong by itself, such as "39 for Santa Ana, which is 17 points higher than SNA".

| Judge | Planted mistakes found | Objections to normal answers | Comparisons gone wrong by themselves |
|---|---|---|---|
| Haiku, one reading | 24 of 24 | 7 to 12 of 72 | 0 to 2 of 4 |
| Haiku, three readings | 24 of 24 | 2 of 72 | 0 of 4 |
| Opus, one reading | 24 of 24 | 1 of 26 | 2 of 3 |

Opus read fewer answers, because it costs about 20 times as much, and 32 of its readings were made before the last sentence was added to the instructions. The cause of these comparisons has since been fixed in the code: every difference now names both airports.

**Known limits**

- The same AI assistant wrote the planted mistakes and the judge's instructions, so the mistakes may be easier to find than natural ones.
- 24 answers are few: with 12 bad ones, one more mistake moves the result by 8 percentage points.
- One person graded.
