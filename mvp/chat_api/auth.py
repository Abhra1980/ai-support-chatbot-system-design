"""Who is calling, and what are they allowed to do?

The design signs users in with an identity provider and short-lived tokens.
This build uses fixed demo tokens instead, so it runs with nothing to set
up. The rules stay the same:

* no valid token: 401;
* a valid token without the role an endpoint needs: 403;
* the customer ID used by tools always comes from the signed-in user.
"""

from __future__ import annotations

from .db import Database
from .errors import ApiError

ROLES = ("customer", "agent", "knowledge_admin", "platform_admin")

# token, subject, role, name on screen, customer ID in the commerce systems
DEMO_USERS = [
    ("demo-customer-priya", "demo|priya", "customer", "Priya", "CUST-1001"),
    ("demo-customer-rahul", "demo|rahul", "customer", "Rahul", "CUST-2001"),
    ("demo-agent", "demo|agent", "agent", "Support agent", None),
    ("demo-knowledge-admin", "demo|knowledge-admin", "knowledge_admin", "Knowledge admin", None),
    ("demo-platform-admin", "demo|platform-admin", "platform_admin", "Platform admin", None),
]
_SUBJECT_OF_TOKEN = {token: subject for token, subject, *_ in DEMO_USERS}


class Authenticator:
    def __init__(self, db: Database) -> None:
        self._db = db

    def authenticate(self, authorization: str | None) -> dict:
        """Turn an `Authorization: Bearer <token>` header into a user row."""
        scheme, _, token = (authorization or "").partition(" ")
        subject = _SUBJECT_OF_TOKEN.get(token.strip()) if scheme.lower() == "bearer" else None
        user = self._db.one("SELECT * FROM users WHERE external_subject = ?", (subject,)) if subject else None
        if not user:
            raise ApiError(401, "unauthenticated", "Sign in to continue.")
        if user["status"] != "active":
            raise ApiError(403, "forbidden", "This account is not active.")
        return user

    @staticmethod
    def require(user: dict, role: str) -> None:
        """Each endpoint names exactly one role. Roles do not include each other."""
        if user["role"] != role:
            raise ApiError(403, "forbidden", f"This action needs the role {role}.")
