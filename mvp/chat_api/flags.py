"""Feature flags: switches and tunable numbers that can change without a deploy.

Flags live in the `feature_flags` table. A snapshot is kept in memory for
30 seconds so that reading a flag does not touch the database every time.
An environment variable such as `FLAG_CACHE_SEMANTIC_ENABLED=false` wins
over the table, which is handy in tests.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from .config import FLAG_DEFAULTS
from .db import Database
from .util import iso

SNAPSHOT_SECONDS = 30.0


class Flags:
    def __init__(self, db: Database) -> None:
        self._db = db
        self._snapshot: dict[str, Any] = {}
        self._loaded_at = 0.0
        self._seed()

    def _seed(self) -> None:
        for key, (value, description) in FLAG_DEFAULTS.items():
            self._db.execute(
                "INSERT OR IGNORE INTO feature_flags (key, value, description, updated_by, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, json.dumps(value), description, None, iso()),
            )

    def load_snapshot(self, force: bool = False) -> dict[str, Any]:
        if force or not self._snapshot or time.monotonic() - self._loaded_at > SNAPSHOT_SECONDS:
            rows = self._db.query("SELECT key, value FROM feature_flags")
            self._snapshot = {row["key"]: json.loads(row["value"]) for row in rows}
            self._loaded_at = time.monotonic()
        return self._snapshot

    def get_flag(self, key: str) -> Any:
        if key not in FLAG_DEFAULTS:
            raise KeyError(f"unknown flag: {key}")
        default = FLAG_DEFAULTS[key][0]
        override = os.getenv("FLAG_" + key.upper().replace(".", "_"))
        if override is not None:
            return _coerce(override, default)
        return self.load_snapshot().get(key, default)

    def set_flag(self, key: str, value: Any, updated_by: str) -> dict:
        if key not in FLAG_DEFAULTS:
            raise KeyError(f"unknown flag: {key}")
        default = FLAG_DEFAULTS[key][0]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ValueError("this flag needs true or false")
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("this flag needs a number")
        self._db.execute(
            "UPDATE feature_flags SET value = ?, updated_by = ?, updated_at = ? WHERE key = ?",
            (json.dumps(value), updated_by, iso(), key),
        )
        self.load_snapshot(force=True)
        return self.describe(key)

    def describe(self, key: str) -> dict:
        row = self._db.one("SELECT * FROM feature_flags WHERE key = ?", (key,))
        return {
            "key": row["key"],
            "value": json.loads(row["value"]),
            "description": row["description"],
            "updated_by": row["updated_by"],
            "updated_at": row["updated_at"],
        }

    def describe_all(self) -> list[dict]:
        return [self.describe(key) for key in FLAG_DEFAULTS]


def _coerce(raw: str, default: Any) -> Any:
    if isinstance(default, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(float(raw))
    if isinstance(default, float):
        return float(raw)
    return raw
