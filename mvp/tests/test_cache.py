"""Stage S5: answer a repeated general question without calling a model."""

from conftest import API, KNOWLEDGE_ADMIN, PLATFORM_ADMIN, Chat, headers

from chat_api.cache import is_personal_or_live

QUESTION = "What is the return policy for electronics?"


def test_personal_and_live_questions_are_never_cached():
    for text in ("where is my order", "I want a refund for OD1002", "how much is the laptop",
                 "is the speaker in stock", "can I return my order"):
        assert is_personal_or_live(text), text
    for text in (QUESTION, "how long does a refund take", "do you offer cash on delivery"):
        assert not is_personal_or_live(text), text


def test_a_repeated_question_is_served_from_the_cache(chat):
    first = chat.ask(QUESTION)
    assert first["message"]["cache_hit"] is False and first["usage"]["total_tokens"] > 0

    second = chat.ask("what's the electronics return policy")  # same meaning, other words
    assert second["message"]["cache_hit"] is True
    assert second["message"]["route_tier"] == "T3"
    assert second["message"]["content"] == first["message"]["content"]
    assert second["usage"]["total_tokens"] == 0  # no model was called
    assert second["message"]["sources"] == first["message"]["sources"]


def test_another_customer_gets_the_cached_answer_too(client):
    first = Chat(client).ask(QUESTION)
    other = Chat(client, "demo-customer-rahul").ask(QUESTION)
    assert other["message"]["cache_hit"] is True and other["message"]["content"] == first["message"]["content"]


def test_a_different_question_does_not_hit(chat):
    chat.ask(QUESTION)
    assert chat.ask("What is the return policy for clothes?")["message"]["cache_hit"] is False


def test_answers_that_used_a_tool_are_not_stored(chat):
    chat.ask("Can I return order OD1002?")
    chat.ask("I want a refund for OD1002")
    assert chat.services.db.scalar("SELECT COUNT(*) FROM cache_entries") == 0


def test_changing_a_document_clears_only_the_answers_built_from_it(client, chat):
    chat.ask(QUESTION)
    chat.ask("Do you offer cash on delivery?")
    assert chat.services.db.scalar("SELECT COUNT(*) FROM cache_entries WHERE invalidated_at IS NULL") == 2

    documents = client.get(f"{API}/admin/documents", headers=headers(KNOWLEDGE_ADMIN)).json()["data"]
    document = next(d for d in documents if d["title"] == "Returns Policy - Electronics")
    text = client.get(f"{API}/dev/documents/{document['id']}/content", headers=headers(KNOWLEDGE_ADMIN)).json()["content"]
    updated = client.put(f"{API}/admin/documents/{document['id']}", headers=headers(KNOWLEDGE_ADMIN),
                         json={"content": text.replace("within 10 days", "within 14 days")})
    assert updated.status_code == 200 and updated.json()["versions"][0]["version_no"] == 2

    fresh = chat.ask(QUESTION)
    assert fresh["message"]["cache_hit"] is False  # the old saved answer is gone
    assert "14 days" in fresh["message"]["content"] and "10 days" not in fresh["message"]["content"]
    assert chat.ask("Do you offer cash on delivery?")["message"]["cache_hit"] is True  # untouched


def test_an_admin_can_clear_the_cache_by_hand(client, chat):
    chat.ask(QUESTION)
    reply = client.post(f"{API}/admin/cache/invalidate", headers=headers(PLATFORM_ADMIN),
                        json={"target": "all", "reason": "test"})
    assert reply.status_code == 202 and reply.json()["matched_entries"] == 1 and reply.json()["status"] == "queued"
    assert chat.ask(QUESTION)["message"]["cache_hit"] is False


def test_cache_statistics(client, chat):
    chat.ask(QUESTION)
    chat.ask(QUESTION)
    stats = client.get(f"{API}/admin/cache/stats", headers=headers(PLATFORM_ADMIN)).json()
    assert (stats["entries_active"], stats["lookups"], stats["hits"], stats["hit_rate"]) == (1, 2, 1, 0.5)
    assert stats["by_scope"][0]["intent"] == "policy_question"


def test_the_cache_can_be_switched_off(chat, monkeypatch):
    monkeypatch.setenv("FLAG_CACHE_SEMANTIC_ENABLED", "false")
    chat.ask(QUESTION)
    assert chat.ask(QUESTION)["message"]["cache_hit"] is False
