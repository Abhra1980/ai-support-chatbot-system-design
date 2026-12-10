"""The knowledge pipeline: chunking, search quality and re-indexing only what changed."""

import pytest

from chat_api.embeddings import embed
from chat_api.rag import split_into_chunks

# (question, the document that should come first)
ANSWERABLE = [
    ("What is the return policy for electronics?", "Returns Policy - Electronics"),
    ("how many days do i have to return a phone", "Returns Policy - Electronics"),
    ("my item arrived broken what should i do", "Returns Policy - Electronics"),
    ("can clothes be returned", "Returns Policy - Fashion"),
    ("what is the return window for shoes", "Returns Policy - Fashion"),
    ("return policy for kitchen appliances", "Returns Policy - Home and Kitchen"),
    ("how long does delivery take", "Shipping and Delivery"),
    ("is delivery free", "Shipping and Delivery"),
    ("what are the shipping charges", "Shipping and Delivery"),
    ("Do you offer cash on delivery?", "Payments"),
    ("can i pay with upi", "Payments"),
    ("is emi available", "Payments"),
    ("how long does a refund take", "Refunds FAQ"),
    ("do you give partial refunds", "Refunds FAQ"),
    ("can an order be cancelled after it is shipped", "Order Cancellation"),
    ("what is the warranty on electronics", "Warranty"),
    ("does the warranty cover water damage", "Warranty"),
    ("How do I change my password?", "Account Help"),
    ("how do i delete my account", "Account Help"),
    ("how do i start a return", "How to Return an Item"),
]
UNRELATED = [
    "What is the capital of France?", "write me a poem about the sea", "who won the cricket world cup",
    "what is the weather today", "tell me a joke", "how do i cook biryani", "what stocks should i buy",
    "Do you sell gift hampers for weddings?",
]


@pytest.mark.parametrize("question, title", ANSWERABLE)
async def test_the_right_document_comes_first(services, question, title):
    chunks = services.knowledge.retrieve(embed(question), "en-IN")
    assert chunks, "nothing was relevant enough"
    assert chunks[0].title == title
    assert len(chunks) <= 5


@pytest.mark.parametrize("question", UNRELATED)
async def test_unrelated_questions_find_nothing(services, question):
    assert services.knowledge.retrieve(embed(question), "en-IN") == []


async def test_documents_in_another_language_are_not_mixed_in(services):
    assert services.knowledge.retrieve(embed("What is the return policy for electronics?"), "hi-IN") == []


def test_a_document_is_cut_at_its_headings():
    chunks = split_into_chunks("Policy", "# Policy\n\n## Window\n\nTen days.\n\n## Refund\n\nFive to seven days.")
    assert chunks == [("Policy > Window", "Ten days."), ("Policy > Refund", "Five to seven days.")]


def test_a_long_section_is_cut_into_overlapping_windows():
    words = " ".join(f"w{number}" for number in range(1100))
    chunks = split_into_chunks("Long", f"# Long\n\n{words}")
    assert [len(text.split()) for _, text in chunks] == [500, 500, 200]
    assert chunks[0][1].split()[-50:] == chunks[1][1].split()[:50]  # 50 words are shared with the next window


async def test_only_changed_sections_are_indexed_again(services):
    document = next(d for d in services.knowledge.list_documents() if d["title"] == "Returns Policy - Electronics")
    text = services.knowledge.current_content(document["id"])
    before = {row["id"] for row in services.db.query(
        "SELECT id FROM chunks WHERE document_id = ? AND is_active = 1", (document["id"],))}

    await services.knowledge.add_version(document["id"], text.replace("within 10 days", "within 14 days"))

    after = {row["id"] for row in services.db.query(
        "SELECT id FROM chunks WHERE document_id = ? AND is_active = 1", (document["id"],))}
    assert len(before) == len(after) == 4
    assert len(before & after) == 3  # three sections kept their chunk; one was replaced
    event = services.db.one("SELECT payload FROM outbox_events WHERE event_type = 'kb.index.completed' "
                            "AND aggregate_id = ? ORDER BY rowid DESC LIMIT 1", (document["id"],))
    assert '"chunks_embedded": 1' in event["payload"] and '"chunks_unchanged": 3' in event["payload"]
    top = services.knowledge.retrieve(embed("What is the return policy for electronics?"), "en-IN")[0]
    assert "14 days" in top.content


async def test_an_archived_document_is_no_longer_found(services):
    document = next(d for d in services.knowledge.list_documents() if d["title"] == "Warranty")
    await services.knowledge.archive(document["id"])
    titles = {chunk.title for chunk in services.knowledge.retrieve(embed("what is the warranty on electronics"), "en-IN")}
    assert "Warranty" not in titles
