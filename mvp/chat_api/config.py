"""Settings and default values.

Everything that can be tuned lives here or in the feature flags, so no
number is hidden deep inside the code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
WEB_DIR = BASE_DIR / "web"

API_PREFIX = "/api/v1"

LOCALES = ("en-IN", "hi-IN")
CHANNELS = ("web", "mobile_app")

MESSAGE_MAX_CHARS = 2000
REPLY_MAX_TOKENS = 600
MONTHLY_BUDGET_INR = 300000.0
PENDING_ACTION_MINUTES = 15
HISTORY_MESSAGES = 6
# The design uses a real embedding model with 1,024 dimensions. The word-hashing
# stand-in used here gives each word its own position, so it needs far more
# positions to keep two different words from landing on the same one.
EMBEDDING_DIMENSIONS = 65536

# Chunking: 500 tokens with 50 tokens of overlap. A token is counted as one
# word here, which is close enough for plain English text.
CHUNK_TOKENS = 500
CHUNK_OVERLAP = 50

# Illustrative prices in rupees per one million tokens (input, output).
PRICES_INR_PER_MILLION = {
    "small-fast": (20.0, 60.0),
    "small-fast-fallback": (20.0, 60.0),
    "large-smart": (250.0, 1000.0),
    "large-smart-fallback": (250.0, 1000.0),
    "embed-default": (5.0, 0.0),
}

# How many calls may be in flight per model alias at one time.
MODEL_SLOTS = {
    "small-fast": 40,
    "small-fast-fallback": 40,
    "large-smart": 8,
    "large-smart-fallback": 8,
}

# The feature flags of the design, with their default values.
# The word-matching embedder used in this build gives lower scores between a
# short question and a longer passage than a real embedding model does, so
# `rag.min_relevance` starts lower here than the 0.55 of the design. The value
# sits between the two groups measured in `tests/test_retrieval.py`: questions
# the documents answer (lowest score 0.22) and unrelated questions (highest 0.09).
FLAG_DEFAULTS: dict[str, tuple[object, str]] = {
    "guardrails.input.enabled": (True, "run input guardrails"),
    "guardrails.input.l3_judge.enabled": (True, "allow the small-model judge on borderline input"),
    "guardrails.output.enabled": (True, "run output guardrails"),
    "cache.semantic.enabled": (True, "use the semantic cache"),
    "cache.semantic.threshold": (0.90, "similarity needed for a hit"),
    "cache.semantic.ttl_seconds": (86400, "lifetime of a cache entry"),
    "router.classifier.min_confidence": (0.70, "below this, escalate to T4"),
    "router.large_model.enabled": (True, "allow T4"),
    "rag.top_k": (5, "chunks retrieved per question"),
    "rag.min_relevance": (0.15, "below this, say \"I do not know\" (0.55 with a real embedding model)"),
    "tools.refund.enabled": (True, "allow the refund tool"),
    "tools.refund.auto_max_inr": (5000, "refunds above this go to a human"),
    "handoff.enabled": (True, "allow human handover"),
    "handoff.sentiment_trigger.enabled": (True, "open a handover for upset customers"),
    "streaming.enabled": (True, "stream replies"),
    "gateway.fallback.enabled": (True, "allow provider failover"),
    "gateway.overflow_queue.max_wait_ms": (10000, "longest wait when providers are busy"),
    "quota.enforce": (True, "enforce token budgets"),
    "eval.online_sample_rate": (0.05, "share of replies scored for quality"),
    "spend.daily_alert_inr": (8000, "warn when daily AI spend passes this"),
    "spend.daily_hard_cap_inr": (12000, "above this, T4 is switched off for the day"),
}

# Guardrail layer 2: score thresholds for the meaning match.
L2_ALLOW_BELOW = 0.75
L2_BLOCK_ABOVE = 0.88

# Model gateway behaviour.
PROVIDER_TIMEOUT_SECONDS = 8.0
BREAKER_FAILURES = 5
BREAKER_WINDOW_SECONDS = 30.0
BREAKER_OPEN_SECONDS = 60.0


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    """Values read once when the service starts."""

    db_path: str = field(default_factory=lambda: os.getenv("MVP_DB_PATH", str(BASE_DIR / "mvp.db")))
    # "local" needs no key and no network. "anthropic" calls real models.
    llm_provider: str = field(default_factory=lambda: os.getenv("MVP_LLM_PROVIDER", "local").strip().lower())
    small_model: str = field(default_factory=lambda: os.getenv("MVP_SMALL_MODEL", "claude-haiku-5-5"))
    large_model: str = field(default_factory=lambda: os.getenv("MVP_LARGE_MODEL", "claude-opus-5-5"))
    refusal_fallback: bool = field(default_factory=lambda: _env_bool("MVP_REFUSAL_FALLBACK", True))
    # Pause between words of the local model, so streaming is visible on screen.
    local_stream_delay: float = field(default_factory=lambda: float(os.getenv("MVP_LOCAL_STREAM_DELAY", "0.012")))
    provider_timeout: float = PROVIDER_TIMEOUT_SECONDS
    # Demo helpers (the pipeline trace and the outage switch). Off in real use.
    dev_tools: bool = field(default_factory=lambda: _env_bool("MVP_DEV_TOOLS", True))
    seed_demo_data: bool = True
