"""Errors in the problem-details format (`application/problem+json`)."""

from __future__ import annotations

TITLES = {
    "validation_error": "The request is not valid",
    "unauthenticated": "Sign-in is needed",
    "forbidden": "Not allowed",
    "not_found": "Not found",
    "conflict": "Conflict",
    "input_blocked": "The message was not accepted",
    "rate_limited": "Too many messages",
    "quota_exceeded": "Usage limit reached",
    "upstream_unavailable": "A service we depend on is not available",
}

RATE_LIMIT_MESSAGE = "You are sending messages too quickly. Please wait {seconds} seconds."
QUOTA_MESSAGES = {
    "daily": "You have reached today's usage limit. You can still ask to talk to a person.",
    "monthly": "You have reached this month's usage limit. You can still ask to talk to a person.",
}
UNAVAILABLE_MESSAGE = "Sorry, I am having trouble answering right now. Please try again in a moment, or ask to talk to a person."


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers or {}

    def body(self, trace_id: str) -> dict:
        return {
            "type": f"https://chat.example.com/problems/{self.code.replace('_', '-')}",
            "title": TITLES.get(self.code, "Error"),
            "status": self.status,
            "code": self.code,
            "detail": self.detail,
            "trace_id": trace_id,
        }


def not_found(what: str = "resource") -> ApiError:
    return ApiError(404, "not_found", f"No such {what}.")
