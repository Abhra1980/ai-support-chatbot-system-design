"""Stage S6: the cheapest handler that can do the job."""

import pytest

from chat_api.router import IntentGuess


@pytest.mark.parametrize("text, intent, tier", [
    ("hi", "greeting", "T0"),
    ("Thanks a lot!", "thanks", "T0"),
    ("bye", "goodbye", "T0"),
    ("Where is my order?", "order_status", "T1"),
    ("track OD1003", "order_status", "T1"),
    ("show my recent orders", "order_history", "T1"),
    ("how much is the laptop", "product_price", "T1"),
    ("I want to cancel my order OD1001", "cancel_order", "T5"),
    ("I was charged twice for my order", "dispute", "T5"),
    ("let me talk to a human please", "human_request", "T5"),
])
async def test_rules_decide_without_a_model(services, text, intent, tier):
    calls = []
    guess = await services.router.detect_intent(text, {}, "en-IN", False, calls)
    decision = services.router.choose_tier(guess, large_model_allowed=True)
    assert (guess.intent, guess.decided_by, decision.tier) == (intent, "rule", tier)
    assert calls == []  # rules are free


@pytest.mark.parametrize("text, intent, tier", [
    ("What is the return policy for electronics?", "policy_question", "T3"),
    ("How do I change my password?", "how_to", "T3"),
    ("Can I return order OD1004?", "return_eligibility", "T3"),
    ("I want a refund for OD1002", "refund_request", "T3"),
    ("I got only one of two parcels, can I get a partial refund?", "refund_complex", "T4"),
    ("this is the worst service ever, I am furious", "complaint", "T5"),
    ("What is the capital of France?", "out_of_scope", "T0"),
])
async def test_classifier_sorts_what_the_rules_cannot(services, text, intent, tier):
    from chat_api.embeddings import embed

    calls = []
    guess = await services.router.detect_intent(text, embed(text), "en-IN", False, calls)
    decision = services.router.choose_tier(guess, large_model_allowed=True)
    assert (guess.intent, guess.decided_by, decision.tier) == (intent, "classifier", tier)
    assert [call.purpose for call in calls] == ["classify"]  # T2: one small-model call that only sorts


def test_low_confidence_goes_to_the_large_model(services):
    decision = services.router.choose_tier(IntentGuess("policy_question", 0.55, "classifier"), True)
    assert (decision.tier, decision.decided_by, decision.model_alias) == ("T4", "escalation", "large-smart")


def test_when_the_large_model_is_off_a_person_decides(services, monkeypatch):
    guess = IntentGuess("refund_complex", 0.95, "classifier")
    assert services.router.choose_tier(guess, large_model_allowed=False).tier == "T5"  # daily spend cap reached
    monkeypatch.setenv("FLAG_ROUTER_LARGE_MODEL_ENABLED", "false")
    decision = services.router.choose_tier(guess, large_model_allowed=True)
    assert (decision.tier, decision.reason_code) == ("T5", "low_confidence")


def test_human_only_intents_ignore_confidence(services):
    decision = services.router.choose_tier(IntentGuess("cancel_order", 0.2, "classifier"), True)
    assert (decision.tier, decision.reason_code) == ("T5", "cancel_order")


def test_refund_flag_off_sends_refunds_to_a_person(services, monkeypatch):
    monkeypatch.setenv("FLAG_TOOLS_REFUND_ENABLED", "false")
    decision = services.router.choose_tier(IntentGuess("refund_request", 0.95, "classifier"), True)
    assert (decision.tier, decision.reason_code) == ("T5", "policy_limit")


def test_handover_switched_off_falls_back_to_a_fixed_reply(services, monkeypatch):
    monkeypatch.setenv("FLAG_HANDOFF_ENABLED", "false")
    assert services.router.choose_tier(IntentGuess("dispute", 1.0, "rule"), True).tier == "T0"


async def test_yes_after_an_unsolved_turn_means_connect_me(services):
    guess = await services.router.detect_intent("yes please", {}, "en-IN", True, [])
    assert guess.intent == "human_request"


def test_an_unreadable_classifier_reply_counts_as_no_confidence(services):
    assert services.router._read_classifier_reply("I think it is a refund") == ("out_of_scope", 0.0)
    assert services.router._read_classifier_reply('{"intent": "made_up", "confidence": 0.9}') == ("out_of_scope", 0.0)
    assert services.router._read_classifier_reply('Sure: {"intent": "how_to", "confidence": 0.8}') == ("how_to", 0.8)
