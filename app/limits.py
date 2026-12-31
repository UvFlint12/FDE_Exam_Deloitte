"""Usage limits for each user: one question at a time, and a daily budget in dollars."""
from datetime import UTC, date, datetime
from threading import Lock

UNKNOWN_COST = .15    # for a reply without a known price: more than any answer has cost so far


def today() -> date:
    return datetime.now(UTC).date()


class Limits:
    # shortcut: kept in memory, so a restart starts again; use a shared store with more than one server

    def __init__(self, budget: float):
        self.budget, self.day, self.spent, self.busy, self.lock = budget, today(), {}, set(), Lock()

    def start(self, user: str) -> str | None:
        """The reason to refuse a question. None accepts it, and the user is busy until finish()."""
        with self.lock:
            if user in self.busy:
                return "Your previous question is still being answered. Please wait a moment and send this one again."
            if self.used(user) >= self.budget:
                return (f"You have used your daily budget of ${self.budget:.2f}. "
                        "It starts again at midnight UTC.")
            self.busy.add(user)

    def finish(self, user: str, cost: float | None) -> float:
        """Adds the cost, which is only known now, and returns what the user spent today."""
        with self.lock:
            self.spent[user] = self.used(user) + (UNKNOWN_COST if cost is None else cost)
            self.busy.discard(user)
            return self.spent[user]

    def used(self, user: str) -> float:
        if self.day != today():
            self.day, self.spent = today(), {}
        return self.spent.get(user, 0)
