"""Weekly budget for Claude usage, so JARVIS stays inside a Claude Pro weekly limit.

Usage is counted in the API-equivalent cost that Claude Code reports for each request
(`total_cost_usd`), or that the API usage implies. The weekly budget is split into pools:

- `primary`: Claude's own stages (task planning, final answers, online vision tasks).
- `review`: Claude checking and correcting the local model. Kept apart so that there is
  always budget left for the checks that teach the local model.

Each pool is paced over the week: by any moment it may have spent its share of the week
that has passed, plus a one-day head start. A pool that is ahead of its pace is closed
until time catches up, and the work goes to the local model instead. So the budget
lasts the whole week instead of running out on Monday.

Anthropic does not publish the Pro weekly limit as a number. `weekly_budget_usd` starts
as a guess. When Claude reports a weekly usage limit, the budget is set to what was
actually used that week, minus a safety margin, so it calibrates itself.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta

WEEK = 7 * 24 * 3600
DAY = 24 * 3600


class ClaudeBudget:
    def __init__(self, settings, logger):
        settings = settings or {}
        self.enabled = settings.get("enabled", True)
        self.weekly_budget = float(settings.get("weekly_budget_usd", 25.0))
        self.review_share = float(settings.get("review_share", 0.4))
        self.safety_margin = float(settings.get("safety_margin", 0.1))
        self.head_start = float(settings.get("head_start_days", 1.0)) * DAY
        self.week_start_weekday = int(settings.get("week_start_weekday", 0))  # 0 = Monday
        self.week_start_hour = int(settings.get("week_start_hour", 0))
        self.state_file = settings.get("state_file", "data/claude_budget.json")
        self.logger = logger
        self.lock = threading.Lock()
        self.state = self._load()

    # --- state -----------------------------------------------------------------------
    def _load(self):
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r") as f:
                    state = json.load(f)
                if state.get("calibrated_budget"):
                    self.weekly_budget = state["calibrated_budget"]
                return state
            except (OSError, ValueError):
                self.logger.warning(f"Cannot read {self.state_file}, starting the Claude budget again.")
        return {"week_start": self._current_week_start(), "spent": {"primary": 0.0, "review": 0.0}}

    def _save(self):
        os.makedirs(os.path.dirname(self.state_file) or ".", exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f, indent=2)
        os.replace(tmp, self.state_file)

    def _current_week_start(self, now=None):
        now = datetime.fromtimestamp(now or time.time())
        start = now.replace(hour=self.week_start_hour, minute=0, second=0, microsecond=0)
        start -= timedelta(days=(start.weekday() - self.week_start_weekday) % 7)
        if start > now:
            start -= timedelta(days=7)
        return start.timestamp()

    def _roll_week(self):
        if time.time() >= self.state["week_start"] + WEEK:
            self.state["week_start"] = self._current_week_start()
            self.state["spent"] = {"primary": 0.0, "review": 0.0}
            self._save()

    # --- budget ----------------------------------------------------------------------
    def pool_budget(self, pool):
        usable = self.weekly_budget * (1 - self.safety_margin)
        share = self.review_share if pool == "review" else 1 - self.review_share
        return usable * share

    def pool_allowance_now(self, pool):
        elapsed = min(time.time() - self.state["week_start"] + self.head_start, WEEK)
        return self.pool_budget(pool) * elapsed / WEEK

    def allow(self, pool):
        if not self.enabled:
            return True
        with self.lock:
            self._roll_week()
            spent = self.state["spent"].get(pool, 0.0)
            if spent < self.pool_allowance_now(pool):
                return True
            # Work the other pool does not need this week can be lent out.
            other = "review" if pool == "primary" else "primary"
            spare = self.pool_allowance_now(other) - self.state["spent"].get(other, 0.0)
            return spare > self.pool_budget(other) * 0.25 and spent < self.pool_allowance_now(pool) + spare / 2

    def record(self, pool, cost):
        if not self.enabled or not cost:
            return
        with self.lock:
            self._roll_week()
            self.state["spent"][pool] = round(self.state["spent"].get(pool, 0.0) + cost, 6)
            self._save()

    def on_limit_hit(self, retry_at):
        """Claude reported a usage limit. A reset more than a day away is the weekly limit:
        calibrate the budget to what this week actually used."""
        if not self.enabled or not retry_at or retry_at - time.time() < DAY:
            return  # the 5-hour session limit; the routing cooldown handles it
        with self.lock:
            used = sum(self.state["spent"].values())
            if used > 0:
                self.weekly_budget = used
                self.state["calibrated_budget"] = used
                self.logger.warning(f"Claude weekly limit reached after about ${used:.2f} of usage; the weekly budget is now set to that.")
            self.state["week_start"] = retry_at - WEEK  # the limit resets at retry_at
            self._save()

    def status(self):
        with self.lock:
            self._roll_week()
            return {
                pool: {"spent": round(self.state["spent"].get(pool, 0.0), 2),
                       "allowed_now": round(self.pool_allowance_now(pool), 2),
                       "week_budget": round(self.pool_budget(pool), 2)}
                for pool in ["primary", "review"]
            }
