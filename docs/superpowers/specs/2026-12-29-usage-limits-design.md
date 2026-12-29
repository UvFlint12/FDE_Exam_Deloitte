# Model choice and usage limits: Design

Approved by the repository owner on 2026-12-29.

**Why:** Opus should be available to users who want it, but nobody should be able to spam the chat and waste the owner's API budget.

## Approaches for the limit

| Option | Good | Bad |
|---|---|---|
| Count questions per day, fewer for Opus | Easiest to explain | A long Opus chat counts the same as a short one |
| **Daily budget in dollars (chosen)** | Fair across models, uses the cost already measured | Known only afterwards, so a user can go over by one question |
| Only the vendor's spending limit | Hard stop, no code | One heavy user blocks everyone |

The vendor's limit stays as the outer safety net for the whole account.

## Decisions

- **Model menu** in the chat: Sonnet 5.6 (default) or Opus 5.6, with a warning that Opus uses the budget faster. The server accepts no other name. The model can change in the middle of a chat. The menu replaces the `MODEL` setting.
- **Budget:** $1.00 per user per day (UTC), set with `DAILY_BUDGET_USD`. The page shows what is used. When it is gone, the user sees when it starts again.
- **Lock:** one question at a time per user, not only per chat, or many tabs could pass the budget check together.
- **A question always runs to its end,** even if the page is closed. Its cost counts, the lock is released, and the chat history stays complete.
- **User** means the network address, and the count is kept in memory. Both are enough for one computer. Hosting needs a login and a shared store.

**Not included:** automatic change from Opus to Sonnet, an admin page.

## Tasks

- [x] `app/limits.py`, class `Limits(budget)`: `start(user) -> str | None` (the reason for a refusal, or None and the user is busy) and `finish(user, cost) -> float` (dollars used today). Tests: busy, budget, other user, new day, unknown cost, 20 threads at once.
- [x] `app/agent.py`: `build_graph(model, memory=None)`, so two models share one memory. `ask()` reports the cost of failed questions too.
- [x] `app/server.py`: `create_app(models=make_model)`, `model` in the request, work in its own thread. Tests: refusals, model change keeps the facts, unknown model, page closed during an answer.
- [x] `app/static/index.html`: menu, warning, use of the day. Check in a browser.
- [x] One real conversation: Sonnet, then Opus, then Sonnet again.
- [x] README, `.env.example`, `docs/DESIGN.md`, screenshot.
