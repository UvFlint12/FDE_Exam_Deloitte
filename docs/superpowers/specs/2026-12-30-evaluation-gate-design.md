# Evaluation pipeline and regression gate: Design

Approved by the repository owner on 2026-12-30.

**Why:** the unit tests use a fake model, so they stay green when someone weakens the prompt. The evaluation with the real model finds that, but it ran only by hand and compared with nothing.

## Approaches

| Option | Good | Bad |
|---|---|---|
| **LangSmith experiments and our own gate (chosen)** | Compares with `main`, handles random failures, every failed answer has its full trace | About 170 more lines in `evals/` |
| LangSmith's pytest plugin | Less code | No comparison with `main`, no answer to random failures |
| Baseline file in git | No second service in CI | Shows what failed, but not why |

## Decisions

- **When it runs.** Pull requests that change the app, the data, the questions or the dependencies. Pushes of the same files to `main`, which save the new baseline. Every Monday, because the vendor can change the model while our code stays the same. By hand.
- **The baseline is the newest complete experiment from `main`** with the same questions and the same model. New questions have no baseline, so then every failed question blocks.
- **Five scores in LangSmith:** right tool, required facts, caveats, explained (no fallback), nothing false. Code gives them all.
- **A question has one of three results:** passes, misses something, or says something false.
  - A false statement in one answer is enough: a wrong recommendation or forbidden text.
  - Something missing must happen twice. A failed question is asked two more times. If 1 answer in 100 failed by chance, a run of 20 single answers would be red about 1 time in 5.
- **A pull request is red when a question has a worse result than on `main`.** An older failure is listed but does not block. On `main` every failure is red, so an old failure is never forgotten.
- **Answers with over 1.25 times the tokens or 1.5 times the time are a warning,** because both vary between runs. The cost is shown but gives no warning: a run just after another one costs half, thanks to the vendor's cache.
- **Claude or LangSmith not reachable means "not judged",** which is also red. An unknown result never counts as a pass.

## Safety in a public repository

- GitHub does not give the keys to pull requests from forks, so the job skips them.
- Only the evaluation step receives the keys. The actions are pinned to a commit, not to a tag that can move.
- The CI log is public, so it leaves out the LangSmith link, which contains the organization's id.
- The keys belong to CI only, and the Claude key should have its own spending limit.

**Known limits**

- A red check is a warning. GitHub refuses the merge only if the repository settings require the check, and that would also block pull requests that skip it, such as a change to the documents.
- A pull request can also change the questions or the gate itself. A person has to notice that in the review.
- The checks are text patterns, so a correct answer in unexpected words can turn the gate red. This happened once in the first 80 answers ("whether London Heathrow is a good investment") and not in 100 answers after the fix. The report quotes the text, so a person can judge it.

**Not included:** an AI judge for misleading wording (it first needs testing against answers that people graded), evaluation of live questions, alerts.
