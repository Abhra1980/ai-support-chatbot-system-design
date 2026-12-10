"""Limits per user: how fast they may send, and how many tokens they may use.

* The speed limit (messages per minute) belongs to the API gateway in the
  design. Here a small in-memory counter plays that part.
* Token budgets (per day and per month) are checked before a reply starts
  and counted after it ends, because only then is the token count known.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .config import MONTHLY_BUDGET_INR
from .db import Database
from .util import TIME_FORMAT, money, now

WINDOW_SECONDS = 60.0


@dataclass
class BudgetStatus:
    plan: dict
    daily_used: int
    monthly_used: int
    exceeded: str | None  # "daily", "monthly" or None
    large_model_allowed: bool


class RateLimiter:
    """At most N messages per user in any 60 seconds."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._sent: dict[str, deque[float]] = {}

    def check(self, user_id: str, limit: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining, seconds until the count starts again)."""
        current = self._clock()
        sent = self._sent.setdefault(user_id, deque())
        while sent and current - sent[0] >= WINDOW_SECONDS:
            sent.popleft()
        if len(sent) >= limit:
            return False, 0, max(1, round(WINDOW_SECONDS - (current - sent[0])))
        sent.append(current)
        reset = max(1, round(WINDOW_SECONDS - (current - sent[0])))
        return True, limit - len(sent), reset


class Quota:
    def __init__(self, db: Database, get_flag: Callable[[str], object]) -> None:
        self._db = db
        self._get_flag = get_flag

    def plan_of(self, user: dict) -> dict:
        return self._db.one("SELECT * FROM plans WHERE id = ?", (user["plan_id"],))

    @staticmethod
    def _today() -> str:
        return now().strftime("%Y-%m-%d")  # days are counted in UTC

    def _used(self, user_id: str, since: str) -> int:
        return self._db.scalar(
            "SELECT SUM(prompt_tokens + completion_tokens) FROM usage_daily WHERE user_id = ? AND usage_date >= ?",
            (user_id, since),
        )

    def spend_today(self) -> float:
        return float(self._db.scalar("SELECT SUM(cost_inr) FROM usage_daily WHERE usage_date = ?", (self._today(),)))

    def spend_month(self) -> float:
        return float(self._db.scalar(
            "SELECT SUM(cost_inr) FROM usage_daily WHERE usage_date >= ?", (self._today()[:8] + "01",)))

    def check_budget(self, user: dict) -> BudgetStatus:
        """Stage S3: is any budget left, and may the large model be used today?"""
        plan = self.plan_of(user)
        today = self._today()
        daily = self._used(user["id"], today)
        monthly = self._used(user["id"], today[:8] + "01")
        exceeded = None
        if self._get_flag("quota.enforce"):
            if daily >= plan["daily_token_limit"]:
                exceeded = "daily"
            elif monthly >= plan["monthly_token_limit"]:
                exceeded = "monthly"
        large_ok = self.spend_today() <= float(self._get_flag("spend.daily_hard_cap_inr"))
        return BudgetStatus(plan, daily, monthly, exceeded, large_ok)

    def record_usage(self, user_id: str, prompt_tokens: int, completion_tokens: int, cost: float) -> None:
        """Stage S11: add this reply to the user's daily totals."""
        self._db.execute(
            "INSERT INTO usage_daily (user_id, usage_date, messages, prompt_tokens, completion_tokens, cost_inr) "
            "VALUES (?, ?, 1, ?, ?, ?) "
            "ON CONFLICT (user_id, usage_date) DO UPDATE SET messages = messages + 1, "
            "prompt_tokens = prompt_tokens + excluded.prompt_tokens, "
            "completion_tokens = completion_tokens + excluded.completion_tokens, "
            "cost_inr = cost_inr + excluded.cost_inr",
            (user_id, self._today(), prompt_tokens, completion_tokens, cost),
        )

    def usage(self, user: dict) -> dict:
        """The Usage object of `GET /me/usage`."""
        status = self.check_budget(user)
        plan = status.plan
        moment = now()
        tomorrow = (moment + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        next_month = datetime(moment.year + (moment.month == 12), moment.month % 12 + 1, 1, tzinfo=timezone.utc)

        def part(used: int, limit: int, resets: datetime) -> dict:
            return {"used_tokens": used, "limit_tokens": limit, "remaining_tokens": max(0, limit - used),
                    "resets_at": resets.strftime(TIME_FORMAT)}

        return {
            "plan": plan["code"],
            "messages_per_minute": plan["messages_per_minute"],
            "daily": part(status.daily_used, plan["daily_token_limit"], tomorrow),
            "monthly": part(status.monthly_used, plan["monthly_token_limit"], next_month),
        }

    def summary(self, date_from: str, date_to: str) -> dict:
        """The usage and spend summary of `GET /admin/usage`."""
        days = self._db.query(
            "SELECT usage_date, SUM(messages) AS messages, SUM(prompt_tokens) AS prompt_tokens, "
            "SUM(completion_tokens) AS completion_tokens, SUM(cost_inr) AS cost_inr FROM usage_daily "
            "WHERE usage_date BETWEEN ? AND ? GROUP BY usage_date ORDER BY usage_date", (date_from, date_to),
        )
        # Replies that came out of the pipeline (they carry a latency), grouped by the tier that answered.
        # Confirmation and hand-over notices are written outside the pipeline and are left out.
        tiers = self._db.query(
            "SELECT m.route_tier AS tier, COUNT(*) AS messages, "
            "COALESCE(SUM((SELECT SUM(c.cost_inr) FROM llm_calls c WHERE c.message_id = m.id)), 0) AS cost_inr "
            "FROM messages m WHERE m.role = 'assistant' AND m.route_tier IS NOT NULL AND m.latency_ms IS NOT NULL "
            "AND substr(m.created_at, 1, 10) BETWEEN ? AND ? GROUP BY m.route_tier ORDER BY m.route_tier",
            (date_from, date_to),
        )
        total_messages = sum(day["messages"] for day in days)
        total_cost = sum(day["cost_inr"] for day in days)
        replies = sum(tier["messages"] for tier in tiers)
        return {
            "from": date_from,
            "to": date_to,
            "totals": {
                "messages": total_messages,
                "prompt_tokens": sum(day["prompt_tokens"] for day in days),
                "completion_tokens": sum(day["completion_tokens"] for day in days),
                "cost_inr": money(total_cost),
                "cost_per_message_inr": money(total_cost / total_messages) if total_messages else "0.00",
            },
            "by_day": [{**day, "cost_inr": money(day["cost_inr"])} for day in days],
            "by_tier": [
                {"tier": tier["tier"], "messages": tier["messages"],
                 "share": round(tier["messages"] / replies, 2) if replies else 0.0, "cost_inr": money(tier["cost_inr"])}
                for tier in tiers
            ],
            "spend": {
                "today_inr": money(self.spend_today()),
                "daily_alert_inr": money(float(self._get_flag("spend.daily_alert_inr"))),
                "daily_hard_cap_inr": money(float(self._get_flag("spend.daily_hard_cap_inr"))),
                "month_to_date_inr": money(self.spend_month()),
                "monthly_budget_inr": money(MONTHLY_BUDGET_INR),
            },
        }
