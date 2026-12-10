"""Tools: the only way the chatbot reads from or writes to commerce systems.

The real systems (Order Management, Pricing and Catalogue, Payments and
Refunds) are replaced by `CommerceBackend`, a small in-memory stand-in filled
from the files in `data/`.

The safety rules from the design are kept:

* one door: every call goes through `Tools.call_tool`;
* the server chooses the customer: the signed-in customer's ID is added
  here, and any customer ID found in the arguments is thrown away;
* arguments are checked before the call;
* every call is recorded.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from .util import Stopwatch, format_inr, now, uuid7

ORDER_ID = re.compile(r"\bOD\d{4,10}\b", re.IGNORECASE)

RETURN_WINDOW_DAYS = {"electronics": 10, "fashion": 30, "home": 15}

STATUS_WORDS = {
    "processing": "being packed",
    "shipped": "shipped",
    "out_for_delivery": "out for delivery",
    "delivered": "delivered",
    "partially_delivered": "partly delivered",
}


class ToolError(Exception):
    """A tool call was rejected or the commerce system failed."""

    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status  # rejected | error


def find_order_id(text: str) -> str | None:
    match = ORDER_ID.search(text or "")
    return match.group(0).upper() if match else None


def _day(days_from_today: int) -> str:
    moment = now() + timedelta(days=days_from_today)
    return f"{moment.day} {moment.strftime('%B')}"


class CommerceBackend:
    """Stand-in for the Order, Pricing and Payments systems."""

    def __init__(self, data_dir: Path) -> None:
        self.orders = {o["order_id"]: o for o in json.loads((data_dir / "orders.json").read_text())}
        self.products = json.loads((data_dir / "products.json").read_text())
        self.refunds: dict[str, dict] = {}  # idempotency key -> refund

    def orders_of(self, customer_id: str) -> list[dict]:
        mine = [o for o in self.orders.values() if o["customer_id"] == customer_id]
        return sorted(mine, key=lambda o: o["placed_days_ago"])

    def order(self, customer_id: str, order_id: str) -> dict | None:
        order = self.orders.get(order_id.upper())
        # Another customer's order looks exactly like an order that does not exist.
        return order if order and order["customer_id"] == customer_id else None

    def product(self, query: str) -> dict | None:
        text = query.lower()
        best, best_length = None, 0
        for product in self.products:
            for name in [product["name"].lower(), *product.get("aliases", [])]:
                if re.search(rf"\b{re.escape(name)}s?\b", text) and len(name) > best_length:
                    best, best_length = product, len(name)
        return best


class Tools:
    NAMES = (
        "get_order_status",
        "list_recent_orders",
        "get_product_price",
        "check_return_eligibility",
        "create_refund_request",
    )

    def __init__(self, backend: CommerceBackend) -> None:
        self._backend = backend

    async def call_tool(self, customer_id: str, tool_name: str, arguments: dict, records: list[dict]) -> dict:
        """Run one tool for the signed-in customer and record the call."""
        watch = Stopwatch()
        arguments = dict(arguments or {})
        dropped = arguments.pop("customer_id", None)  # never trust a customer ID from outside
        record = {
            "id": uuid7(),
            "tool_name": tool_name,
            "arguments": arguments,
            "status": "ok",
            "latency_ms": 0,
            "result": None,
            "dropped_customer_id": dropped is not None,
        }
        records.append(record)
        try:
            if tool_name not in self.NAMES:
                raise ToolError("rejected", f"unknown tool: {tool_name}")
            if not customer_id:
                raise ToolError("rejected", "no customer is signed in")
            result = getattr(self, f"_{tool_name}")(customer_id, **self._validated(tool_name, arguments))
            record["result"] = result
            return result
        except ToolError as error:
            record["status"] = error.status
            record["result"] = {"error": str(error)}
            raise
        finally:
            record["latency_ms"] = watch.ms()

    @staticmethod
    def _validated(tool_name: str, arguments: dict) -> dict:
        clean: dict = {}
        if tool_name in ("get_order_status", "check_return_eligibility", "create_refund_request"):
            order_id = str(arguments.get("order_id", "")).upper()
            if not ORDER_ID.fullmatch(order_id):
                raise ToolError("rejected", "the order number is not valid")
            clean["order_id"] = order_id
        if tool_name == "list_recent_orders":
            clean["limit"] = max(1, min(int(arguments.get("limit", 3)), 10))
        if tool_name == "get_product_price":
            query = str(arguments.get("query", "")).strip()
            if not query:
                raise ToolError("rejected", "no product was named")
            clean["query"] = query[:200]
        if tool_name == "create_refund_request":
            amount = float(arguments.get("amount_inr", 0))
            key = str(arguments.get("idempotency_key", ""))
            if amount <= 0 or not key:
                raise ToolError("rejected", "a refund needs a positive amount and a key")
            clean["amount_inr"], clean["idempotency_key"] = amount, key
        return clean

    # ----- the tools ------------------------------------------------------------

    def _get_order_status(self, customer_id: str, order_id: str) -> dict:
        order = self._backend.order(customer_id, order_id)
        if not order:
            return {"found": False, "order_id": order_id}
        result = {
            "found": True,
            "order_id": order["order_id"],
            "item": order["item"],
            "status": order["status"],
            "total_inr": order["total_inr"],
            "placed_on": _day(-order["placed_days_ago"]),
        }
        if "delivered_days_ago" in order:
            result["delivered_on"] = _day(-order["delivered_days_ago"])
        if "expected_in_days" in order:
            result["expected_by"] = _day(order["expected_in_days"])
        if order.get("note"):
            result["note"] = order["note"]
        return result

    def _list_recent_orders(self, customer_id: str, limit: int = 3) -> dict:
        orders = self._backend.orders_of(customer_id)[:limit]
        return {
            "orders": [
                {
                    "order_id": o["order_id"],
                    "item": o["item"],
                    "status": o["status"],
                    "total_inr": o["total_inr"],
                    "placed_on": _day(-o["placed_days_ago"]),
                }
                for o in orders
            ]
        }

    def _get_product_price(self, customer_id: str, query: str) -> dict:
        product = self._backend.product(query)
        if not product:
            return {"found": False}
        return {
            "found": True,
            "sku": product["sku"],
            "name": product["name"],
            "price_inr": product["price_inr"],
            "in_stock": product["in_stock"],
        }

    def _check_return_eligibility(self, customer_id: str, order_id: str) -> dict:
        order = self._backend.order(customer_id, order_id)
        if not order:
            return {"found": False, "order_id": order_id}
        window = RETURN_WINDOW_DAYS.get(order["category"], 10)
        result = {
            "found": True,
            "order_id": order["order_id"],
            "item": order["item"],
            "category": order["category"],
            "return_window_days": window,
            "refundable_amount_inr": order["total_inr"],
        }
        if any(r["order_id"] == order["order_id"] for r in self._backend.refunds.values()):
            return {**result, "eligible": False, "reason": "already_refunded"}
        if order["status"] != "delivered":
            return {**result, "eligible": False, "reason": "not_delivered"}
        days = order["delivered_days_ago"]
        result["days_since_delivery"] = days
        if days > window:
            return {**result, "eligible": False, "reason": "outside_return_window"}
        return {**result, "eligible": True, "reason": "inside_return_window"}

    def _create_refund_request(self, customer_id: str, order_id: str, amount_inr: float, idempotency_key: str) -> dict:
        existing = self._backend.refunds.get(idempotency_key)
        if existing:
            return existing  # the same key never pays twice
        order = self._backend.order(customer_id, order_id)
        if not order:
            raise ToolError("rejected", "the order was not found for this customer")
        if amount_inr > order["total_inr"]:
            raise ToolError("rejected", "the refund is larger than the order")
        refund = {
            "reference": f"RF{len(self._backend.refunds) + 10001}",
            "order_id": order_id,
            "amount_inr": amount_inr,
            "status": "created",
        }
        self._backend.refunds[idempotency_key] = refund
        return refund

    # ----- helpers for handlers ---------------------------------------------------

    def latest_delivered_order_id(self, customer_id: str) -> str | None:
        delivered = [o for o in self._backend.orders_of(customer_id) if o["status"] == "delivered"]
        return min(delivered, key=lambda o: o["delivered_days_ago"])["order_id"] if delivered else None


def render_result(tool_name: str, result: dict) -> str:
    """A tool result as one or two plain sentences for the customer."""
    if tool_name == "get_order_status":
        if not result.get("found"):
            return f"I could not find order {result.get('order_id', '')} on your account. Please check the order number."
        head = f"Order {result['order_id']} ({result['item']})"
        status = result["status"]
        if status == "delivered":
            return f"{head} was delivered on {result['delivered_on']}."
        if status == "partially_delivered":
            return f"{head} is partly delivered: {result.get('note', 'one parcel has arrived')}."
        if status in ("shipped", "out_for_delivery"):
            return f"{head} is {STATUS_WORDS[status]} and should reach you by {result.get('expected_by', 'the promised date')}."
        return f"{head} is {STATUS_WORDS.get(status, status)}."
    if tool_name == "list_recent_orders":
        orders = result.get("orders", [])
        if not orders:
            return "I could not find any orders on your account."
        lines = [f"{o['order_id']}: {o['item']}, {STATUS_WORDS.get(o['status'], o['status'])}" for o in orders]
        return "Here are your recent orders. " + ". ".join(lines) + "."
    if tool_name == "get_product_price":
        if not result.get("found"):
            return "I could not find that product in our catalogue. Could you give me the exact product name?"
        stock = "is in stock" if result["in_stock"] else "is out of stock right now"
        return f"{result['name']} costs {format_inr(result['price_inr'])} and {stock}."
    if tool_name == "check_return_eligibility":
        if not result.get("found"):
            return f"I could not find order {result.get('order_id', '')} on your account. Please check the order number."
        head = f"Order {result['order_id']} ({result['item']})"
        window = f"the return window for {result['category']} is {result['return_window_days']} days"
        reason = result["reason"]
        if reason == "inside_return_window":
            return (
                f"{head} can be returned: it was delivered {result['days_since_delivery']} days ago and {window}. "
                f"The refundable amount is {format_inr(result['refundable_amount_inr'])}."
            )
        if reason == "outside_return_window":
            return f"{head} can no longer be returned: it was delivered {result['days_since_delivery']} days ago and {window}."
        if reason == "already_refunded":
            return f"{head} has already been refunded."
        return f"{head} has not been fully delivered yet, so it cannot be returned yet."
    if tool_name == "create_refund_request":
        return f"Your refund of {format_inr(result['amount_inr'])} has been started. The reference is {result['reference']}."
    return ""
