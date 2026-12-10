# 07 · Data Flow Diagrams

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** a data flow diagram answers one question: "what data goes where?". It does not show timing or code. It shows who sends data in, which steps handle it, where it rests and who gets data out. We draw the system three times, each time closer: first as one bubble, then as its main steps, then inside the five steps that matter most. For every arrow we say whether personal data travels on it.

## Contents

1. [How to read a data flow diagram](#1-how-to-read-a-data-flow-diagram)
2. [Level 0: the whole system as one bubble](#2-level-0-the-whole-system-as-one-bubble)
3. [Level 1: the three main flows](#3-level-1-the-three-main-flows)
   - [3.1 Chat request flow](#31-chat-request-flow)
   - [3.2 Knowledge update flow](#32-knowledge-update-flow)
   - [3.3 Handover flow](#33-handover-flow)
4. [Level 2: zooming in](#4-level-2-zooming-in)
   - [4.1 Input guardrails](#41-input-guardrails)
   - [4.2 Semantic cache lookup and store](#42-semantic-cache-lookup-and-store)
   - [4.3 Router and handlers](#43-router-and-handlers)
   - [4.4 Ingestion worker](#44-ingestion-worker)
   - [4.5 Usage, cost and observability](#45-usage-cost-and-observability)
5. [Where personal data travels](#5-where-personal-data-travels)
6. [Trust boundaries crossed](#6-trust-boundaries-crossed)
7. [Related documents](#related-documents)

---

## 1. How to read a data flow diagram

A data flow diagram (DFD) has four kinds of thing.

| Thing | Drawn as | Meaning | Example |
|---|---|---|---|
| External entity | grey box with square corners | a person or system outside our system that sends or receives data | Customer, AI model providers |
| Process | coloured box with round corners | a step that receives data, does something to it and passes it on | Input guardrails |
| Data store | drum (cylinder) | a place where data rests | PostgreSQL, Redis |
| Data flow | arrow with a number and a name | data moving from one thing to another | "masked question" |

**Levels.** Level 0 shows the whole system as a single bubble. Level 1 opens the bubble and shows the main processes. Level 2 opens one Level 1 process and shows the steps inside it. Numbers carry down: process C3 at Level 1 becomes C3.1, C3.2 and so on at Level 2.

**Process names.** Chat processes start with C, knowledge processes with K, handover processes with H.

**Data stores keep the same id in every diagram.**

| Id | Store | Colour |
|---|---|---|
| D1 | PostgreSQL | orange for general tables, green for knowledge tables, amber for cache tables |
| D2 | Redis | orange |
| D3 | Qdrant | green for `kb_chunks` and `guardrail_patterns`, amber for `semantic_cache` |
| D4 | Kafka | orange |
| D5 | Object storage | green |

A store can appear more than once in a diagram, each time with the tables or keys that matter at that spot.

**Colours of processes** follow the rest of the package: blue for the front door, identity and quota; red for guardrails; amber for the cache; green for knowledge; violet for handover; cyan for the orchestrator and router; pink for the model gateway; slate for observability; orange for background workers.

**Arrows.** A one-way arrow is one flow. A two-way arrow is a question and its answer, written as "this out, that back".

**Personal-data labels.** Every flow in the lists below ends with one of four labels.

| Label | Meaning |
|---|---|
| **Yes** | may carry personal data exactly as the person typed it or as a commerce system returned it |
| **Masked** | free text after the input guardrail replaced personal data with placeholders. We still handle it as personal data, because no masking is perfect. |
| **ID only** | identifiers such as our `user_id` or the commerce customer ID, with no names or words |
| **No** | no personal data |

**Logical, not physical.** A record is drawn flowing from the process that creates it to the store where it ends up. In the running system the records of one turn (guardrail events, routing decisions, AI call and tool call records) are collected and written together in one transaction at S11. That rule is explained in [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md), section 9.

Our running example is Priya, a signed-in customer who asks "What is the return policy for electronics?".

---

## 2. Level 0: the whole system as one bubble

```mermaid
flowchart LR
    CUST["Customer<br/>for example Priya"]
    AGENT["Human agent<br/>support staff"]
    KADM["Knowledge admin<br/>policy owner"]
    SYS(("AI support<br/>chatbot system"))
    COMM["Commerce systems<br/>orders, prices, refunds"]
    AIP["AI model providers<br/>language and embedding models"]
    NOTIF["Notification service<br/>email and SMS"]

    CUST -->|"1 questions, confirmations, feedback"| SYS
    SYS -->|"2 streamed replies, requests to confirm, handover status"| CUST
    AGENT -->|"3 claims, replies, resolutions"| SYS
    SYS -->|"4 queue, masked transcript, live events"| AGENT
    KADM -->|"5 policy files, archive and re-index commands"| SYS
    SYS -->|"6 document list, indexing status"| KADM
    SYS -->|"7 lookups and refund requests with customer ID"| COMM
    COMM -->|"8 order status, prices, eligibility, refund reference"| SYS
    SYS -->|"9 masked prompts, text to embed"| AIP
    AIP -->|"10 replies, vectors, token counts"| SYS
    SYS -->|"11 customer ID, template name, transcript link"| NOTIF
    NOTIF -->|"12 delivery status"| SYS

    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class SYS route
    class CUST,AGENT,KADM,COMM,AIP,NOTIF ext
```

**How to read this:** the circle in the middle is everything we build. The six grey boxes are everyone and everything outside it. People are on the left: the customer, the human agent and the knowledge admin. Systems we call but do not own are on the right. Each numbered arrow is a kind of data that crosses the edge of our system. If a piece of data is not on this picture, it never leaves or enters the system.

Flows:

1. **Customer → system.** Questions typed in the chat window, confirmations of actions such as a refund, thumbs up or down. Sent with the customer's login token. *Personal data: Yes.*
2. **System → customer.** Replies streamed sentence by sentence, requests to confirm an action, handover status with queue position, the customer's own usage. *Personal data: Yes (the customer's own order and refund details).*
3. **Human agent → system.** Claiming a handover, typed replies, the closing note. *Personal data: Masked (free text) plus the agent's own identity.*
4. **System → human agent.** The handover queue, a summary and transcript of the handed-over conversation, live events. *Personal data: Masked.*
5. **Knowledge admin → system.** Policy files (PDF, HTML, Markdown) with title, type and language; commands to archive or re-index. *Personal data: No.*
6. **System → knowledge admin.** The document list and the indexing status of each version. *Personal data: No.*
7. **System → commerce systems.** Requests for order status, order history, live price and stock, return eligibility, and refund requests. Every request carries the signed-in customer's ID. *Personal data: ID only, plus order numbers.*
8. **Commerce systems → system.** Order status and history, prices and stock, eligibility answers, refund references. *Personal data: Yes.*
9. **System → AI model providers.** Prompts made of masked text and company documents; text to turn into vectors. *Personal data: Masked.*
10. **AI model providers → system.** Generated replies, vectors, token counts. *Personal data: Masked (a reply can only repeat what the prompt contained).*
11. **System → notification service.** The customer's commerce ID, the name of a message template and a link to a transcript. No email address or phone number: the notification service looks those up itself. *Personal data: ID only.*
12. **Notification service → system.** Whether the message was delivered. *Personal data: No.*

For Priya's question only flows 1, 2, 9 and 10 are used. Nothing goes to the commerce systems, because a policy question needs no order data.

---

## 3. Level 1: the three main flows

### 3.1 Chat request flow

```mermaid
flowchart TB
    CUST["Customer<br/>Priya in web-chat"]
    COMM["Commerce systems"]
    AIP["AI model providers"]
    OBSV["observability<br/>metrics, logs, traces"]

    C1("C1 Front door<br/>edge and api-gateway<br/>S1, S2")
    C2("C2 Identity and quota<br/>S3")
    C3("C3 Input guardrails<br/>S4")
    C4("C4 Semantic cache<br/>S5")
    C5("C5 Router and handlers<br/>S6, S7")
    C6("C6 Model gateway<br/>S8")
    C7("C7 Output guardrails<br/>and streaming<br/>S9, S10")
    C8("C8 Persist and observe<br/>S11")

    D1[("D1 PostgreSQL<br/>schema app")]
    D2[("D2 Redis<br/>limits, counters, stream state")]
    D3A[("D3 Qdrant<br/>guardrail_patterns")]
    D3B[("D3 Qdrant<br/>semantic_cache")]
    D3C[("D3 Qdrant<br/>kb_chunks")]
    D4[("D4 Kafka<br/>chat.message.completed")]

    CUST -->|"1 question and login token"| C1
    C1 <-->|"2 speed-limit bucket"| D2
    C1 -->|"3 checked request, user subject, trace id"| C2
    C2 <-->|"4 user and plan rows"| D1
    C2 <-->|"5 token counters, one-time request key"| D2
    C2 -->|"6 question and user context"| C3
    C3 <-->|"7 masked text out, vector or verdict back"| C6
    C3 <-->|"8 question vector out, nearest attack phrase back"| D3A
    C3 -->|"9 masked question and its vector"| C4
    C4 <-->|"10 vector out, nearest cached question back"| D3B
    C4 <-->|"11 saved answers and their sources"| D1
    C4 -->|"12 hit: saved answer"| C7
    C4 -->|"13 miss: masked question"| C5
    C5 <-->|"14 vector out, top 5 chunks back"| D3C
    C5 <-->|"15 chunk text, prompts, recent turns"| D1
    C5 <-->|"16 tool request with customer ID out, result back"| COMM
    C5 <-->|"17 masked prompt out, draft reply back"| C6
    C6 <-->|"18 masked prompt out, reply and token counts back"| AIP
    C5 -->|"19 draft reply and sources"| C7
    C7 <-->|"20 borderline reply out, verdict back"| C6
    C7 <-->|"21 stream state"| D2
    C7 -->|"22 reply, one checked sentence at a time"| CUST
    C7 -->|"23 approved answer to store"| C4
    C7 -->|"24 final reply, verdicts, usage"| C8
    C8 -->|"25 messages and their records"| D1
    C8 -->|"26 tokens and rupees used"| D2
    C8 -->|"27 reply summary event"| D4
    C8 -->|"28 traces, metrics, masked logs"| OBSV

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class CUST,COMM,AIP ext
    class C1,C2 door
    class C3,C7 guard
    class C4,D3B cache
    class C5 route
    class C6 model
    class C8,OBSV obs
    class D1,D2,D4 data
    class D3A,D3C know
```

**How to read this:** start at the top with the customer and follow the numbers down. The eight round boxes are the eleven pipeline stages (S1 to S11) grouped into processes. The drums are the stores each process reads or writes. There are two ways from C4 to C7. On a cache **hit** (flow 12) the saved answer jumps straight to the output guardrails and skips the router and the model. On a **miss** (flow 13) the question goes through the router, the handlers and the model gateway. Either way the reply passes C7 before the customer sees a word, and C8 records what happened.

Flows:

1. **Customer → C1.** The question text and the bearer token. *Personal data: Yes.*
2. **C1 ↔ D2 Redis.** One message is taken from the customer's speed-limit bucket (`rl:user:{user_id}`, or `rl:ip:{ip_hash}` before login); the remaining allowance comes back. *Personal data: ID only.*
3. **C1 → C2.** The request, now known to carry a valid token, with the user's subject and a new `trace_id`. *Personal data: Yes.*
4. **C2 ↔ D1 PostgreSQL.** The `users` and `plans` rows for this subject. *Personal data: ID only, plus first name.*
5. **C2 ↔ D2 Redis.** Tokens used today and this month (`quota:day`, `quota:month`); the one-time request key (`idem:{idempotency_key}`). *Personal data: ID only.*
6. **C2 → C3.** The question with the user's id, role, locale and plan limits. *Personal data: Yes.*
7. **C3 ↔ C6.** Masked text goes out to be turned into a vector, or to be judged in a borderline case; the vector or the verdict comes back. *Personal data: Masked.*
8. **C3 ↔ D3 Qdrant `guardrail_patterns`.** The question's vector goes out; the nearest known attack phrase and its similarity come back. *Personal data: No (a vector of masked text).*
9. **C3 → C4.** The masked question and its vector. From here on, no process sees the unmasked text. *Personal data: Masked.*
10. **C4 ↔ D3 Qdrant `semantic_cache`.** The vector and a filter (locale, not expired) go out; the nearest cached question and its score come back. *Personal data: No.*
11. **C4 ↔ D1 PostgreSQL.** On a hit, the saved answer is read from `cache_entries` and its hit count is raised. On a store, a new row and its `cache_entry_sources` are written. *Personal data: No (cached answers must contain none).*
12. **C4 → C7.** Cache hit: the saved answer. *Personal data: No.*
13. **C4 → C5.** Cache miss, or the cache was skipped: the masked question. *Personal data: Masked.*
14. **C5 ↔ D3 Qdrant `kb_chunks`.** The vector and a filter (active, locale) go out; the ids and scores of the top 5 chunks come back. *Personal data: No.*
15. **C5 ↔ D1 PostgreSQL.** Chunk text from `chunks`, the active prompt from `prompt_templates`, the last few turns from `messages`. *Personal data: Masked (the earlier turns).*
16. **C5 ↔ commerce systems.** A tool request with the signed-in customer's ID and, for example, an order number; the result comes back. *Personal data: Yes.*
17. **C5 ↔ C6.** A prompt built from masked text, chunks and tool results goes out; the draft reply comes back. *Personal data: Masked, plus tool results the customer is entitled to see.*
18. **C6 ↔ AI model providers.** The same prompt, forwarded under a provider key that only the gateway holds; the reply and token counts come back. *Personal data: Masked.*
19. **C5 → C7.** The draft reply and the list of chunks it used. *Personal data: Masked.*
20. **C7 ↔ C6.** Only for a borderline reply: the reply goes out to the small model acting as judge; a verdict comes back. *Personal data: Masked.*
21. **C7 ↔ D2 Redis.** Progress of the reply while it streams (`stream:{message_id}`). *Personal data: No.*
22. **C7 → customer.** The reply, released one sentence at a time after each sentence passes the checks. *Personal data: Yes (the customer's own data, where the reply contains it).*
23. **C7 → C4.** An approved answer that may be stored for reuse, with its sources. *Personal data: No (checked before storing).*
24. **C7 → C8.** The final reply, guardrail verdicts, token usage and timings. *Personal data: Masked.*
25. **C8 → D1 PostgreSQL.** Two `messages` rows and the records that belong to them, in one transaction. *Personal data: Masked.*
26. **C8 → D2 Redis.** Tokens added to the user's counters, rupees added to `spend:day`. *Personal data: ID only.*
27. **C8 → D4 Kafka.** `chat.message.completed` with ids and numbers, no text. If Kafka does not answer within 1 second, the event is parked in `outbox_events` (D1) and published when Kafka is back. *Personal data: ID only.*
28. **C8 → observability.** Traces, metrics and masked log lines. *Personal data: ID only.*

Priya's question follows 1 to 10, misses the cache, continues through 13, 14, 15, 17, 18 and 19, and finishes with 21 to 28. Flow 16 is not used. The next customer who asks the same thing in English follows 1 to 12 and then 21, 22 and 24 to 28.

### 3.2 Knowledge update flow

```mermaid
flowchart LR
    KADM["Knowledge admin"]
    AIP["AI model providers"]

    K1("K1 Admin API<br/>chat-api, api module")
    K2("K2 cdc-connector<br/>reads the change log")
    K3("K3 ingestion-worker<br/>parse, chunk, hash, embed")
    K4("K4 Model gateway<br/>embed-default")
    K5("K5 async-worker<br/>clears cache entries")

    D5[("D5 Object storage<br/>kb-documents")]
    D1A[("D1 PostgreSQL<br/>documents, document_versions,<br/>outbox_events")]
    D4[("D4 Kafka<br/>kb and cache topics")]
    D1B[("D1 PostgreSQL<br/>chunks")]
    D3A[("D3 Qdrant<br/>kb_chunks")]
    D1C[("D1 PostgreSQL<br/>cache_entries,<br/>cache_entry_sources")]
    D3B[("D3 Qdrant<br/>semantic_cache")]

    KADM -->|"1 policy file, title, type, language"| K1
    K1 -->|"2 original file"| D5
    K1 -->|"3 version row and outbox row, one transaction"| D1A
    K1 -->|"4 accepted, status pending"| KADM
    D1A -->|"5 new outbox row"| K2
    K2 -->|"6 kb.document.changed"| D4
    D4 -->|"7 kb.document.changed"| K3
    D5 -->|"8 file content"| K3
    K3 <-->|"9 known hashes in, new chunk rows out"| D1B
    K3 <-->|"10 changed chunk text out, vectors back"| K4
    K4 <-->|"11 chunk text out, vectors back"| AIP
    K3 -->|"12 vectors and payloads"| D3A
    K3 -->|"13 delivery stamp, status indexed, current version"| D1A
    K3 -->|"14 kb.index.completed and cache.invalidate"| D4
    D4 -->|"15 cache.invalidate"| K5
    K5 <-->|"16 entries built from the document in, marked invalid out"| D1C
    K5 -->|"17 delete matching points"| D3B

    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class KADM,AIP ext
    class K1 route
    class K2,K3,D5,D1A,D1B,D3A know
    class K4 model
    class K5,D4 data
    class D1C,D3B cache
```

**How to read this:** read from left to right. A knowledge admin uploads a new version of a policy. K1 saves the file and, in one transaction, writes the version and a note in the outbox. From there the work is carried by events, not by direct calls: K2 turns the outbox note into a Kafka event, K3 re-indexes only what changed, and K5 clears only the cached answers that were built from this document. The green drums are knowledge, the amber drums are the cache. The whole path, from flow 1 to flow 17, must finish within 5 minutes (SLO-6).

Flows:

1. **Knowledge admin → K1.** The file (PDF, HTML or Markdown) with its title, type and language (`POST /admin/documents` or `PUT /admin/documents/{document_id}`). *Personal data: No.*
2. **K1 → D5 object storage.** The original file, stored in the bucket `kb-documents`. *Personal data: No.*
3. **K1 → D1 PostgreSQL.** A `document_versions` row (address of the file, its fingerprint, `ingest_status = pending`) and an `outbox_events` row, in one transaction. *Personal data: No (the admin's own id is recorded).*
4. **K1 → knowledge admin.** "Accepted", with the new version number and status `pending`. *Personal data: No.*
5. **D1 → K2.** `cdc-connector` reads the new outbox row from the database's change log. *Personal data: No.*
6. **K2 → D4 Kafka.** The event `kb.document.changed`. *Personal data: No.*
7. **D4 → K3.** `ingestion-worker` receives the event. *Personal data: No.*
8. **D5 → K3.** The worker reads the file and checks its fingerprint. *Personal data: No.*
9. **K3 ↔ D1 PostgreSQL `chunks`.** The hashes of the document's current chunks come in; rows for new and changed chunks go out. *Personal data: No.*
10. **K3 ↔ K4.** The text of new and changed chunks goes out; vectors come back. *Personal data: No.*
11. **K4 ↔ AI model providers.** The same chunk text, forwarded to the embedding model; vectors come back. *Personal data: No.*
12. **K3 → D3 Qdrant `kb_chunks`.** Vectors with their payloads. *Personal data: No.*
13. **K3 → D1 PostgreSQL.** The delivery stamp on the outbox row; `ingest_status = indexed`; the document's `current_version_id`. *Personal data: No.*
14. **K3 → D4 Kafka.** `kb.index.completed` and `cache.invalidate`. *Personal data: No.*
15. **D4 → K5.** `async-worker` receives `cache.invalidate`. *Personal data: No.*
16. **K5 ↔ D1 PostgreSQL.** The cache entries whose sources include this document are found through `cache_entry_sources` and marked with `invalidated_at`. *Personal data: No.*
17. **K5 → D3 Qdrant `semantic_cache`.** The matching points are deleted. *Personal data: No.*

Example: the returns policy for electronics changes. After flow 17, the cached answer to Priya's question is gone. The next customer who asks gets a fresh answer built from the new chunks, and that answer is cached in its place.

### 3.3 Handover flow

```mermaid
flowchart LR
    CUST["Customer"]
    AGENT["Human agent<br/>in agent-console"]
    AIP["AI model providers"]
    NOTIF["Notification service"]

    H1("H1 Detect the need<br/>router, guardrails or button")
    H2("H2 Open handover<br/>chat-api, handoff module")
    H3("H3 Summarise for the agent<br/>async-worker with small-fast")
    H4("H4 Agent queue and live chat<br/>agent API")
    H5("H5 async-worker<br/>notices and transcripts")

    D1A[("D1 PostgreSQL<br/>handoffs, conversations")]
    D1B[("D1 PostgreSQL<br/>messages")]
    D4[("D4 Kafka<br/>handoff.requested,<br/>handoff.updated")]
    D5[("D5 Object storage<br/>exports")]

    CUST -->|"1 message, or tap on talk to a person"| H1
    H1 -->|"2 reason code and conversation id"| H2
    H2 -->|"3 queued handover, conversation marked handed_off"| D1A
    H2 -->|"4 handoff event with queue position"| CUST
    H2 -->|"5 handoff.requested"| D4
    D4 -->|"6 handover id"| H3
    D1B -->|"7 masked transcript"| H3
    H3 <-->|"8 masked transcript out, summary back"| AIP
    H3 -->|"9 short summary"| D1A
    D4 -->|"10 new handover notice"| H4
    AGENT -->|"11 claim, replies, resolve"| H4
    H4 <-->|"12 queue rows in, status changes out"| D1A
    H4 <-->|"13 masked transcript in, agent messages out"| D1B
    H4 -->|"14 queue, summary, transcript, live events"| AGENT
    H4 -->|"15 agent replies"| CUST
    H4 -->|"16 handoff.updated"| D4
    D4 -->|"17 handover events"| H5
    D1B -->|"18 masked transcript"| H5
    H5 -->|"19 transcript file"| D5
    H5 -->|"20 customer ID, template name, transcript link"| NOTIF

    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class CUST,AGENT,AIP,NOTIF ext
    class H1 route
    class H2,H4 human
    class H3,H5,D1A,D1B,D4 data
    class D5 know
```

**How to read this:** the customer is on the left, the agent in the middle and the notification service on the right. The violet boxes are the handover itself; the orange boxes are background work done by `async-worker`. Flows 1 to 5 open the handover and put it in the queue, and the customer is told at once. Flows 6 to 9 write a short summary for the agent in the background, so the customer never waits for it. Flows 10 to 16 are the human conversation. Flows 17 to 20 are the tidy-up afterwards. The queue the agent sees (flow 14) is always read from PostgreSQL; the Kafka event (flow 10) is only a nudge that says "something new arrived, look again".

Flows:

1. **Customer → H1.** A message such as "I want to cancel my order", or a tap on "talk to a person" (`POST /conversations/{conversation_id}/handoff`). *Personal data: Yes.*
2. **H1 → H2.** The reason code (`cancel_order`, `dispute`, `user_request`, `negative_sentiment`, `low_confidence`, `policy_limit` or `guardrail`) and the conversation id. *Personal data: ID only.*
3. **H2 → D1 PostgreSQL.** A `handoffs` row with `status = queued` and `conversations.status = handed_off`, in one transaction. *Personal data: ID only.*
4. **H2 → customer.** The streaming event `handoff` with `handoff_id`, `reason_code` and `queue_position`. *Personal data: No.*
5. **H2 → D4 Kafka.** `handoff.requested`. *Personal data: ID only.*
6. **D4 → H3.** `async-worker` receives `handoff.requested` and reads the handover id from it. *Personal data: ID only.*
7. **D1 → H3.** The masked messages of the conversation. *Personal data: Masked.*
8. **H3 ↔ AI model providers.** The masked transcript and a "summarise" prompt go out through the model gateway to `small-fast`; a short summary comes back. *Personal data: Masked.*
9. **H3 → D1 PostgreSQL.** The summary, saved in `handoffs.summary`. One summary is written per handover, so a repeated event changes nothing. *Personal data: Masked.*
10. **D4 → H4.** The agent feed learns that a new handover exists. *Personal data: ID only.*
11. **Human agent → H4.** Claim (`POST /agent/handoffs/{handoff_id}/claim`), replies, resolve. *Personal data: Masked (the agent's replies are masked like any message).*
12. **H4 ↔ D1 PostgreSQL `handoffs`.** The queue is read; the status changes to `claimed` and later `resolved`. *Personal data: ID only.*
13. **H4 ↔ D1 PostgreSQL `messages`.** The transcript is read; agent replies are written with `role = agent`. *Personal data: Masked.*
14. **H4 → human agent.** The queue, the summary, the transcript and live events. *Personal data: Masked, plus the customer's first name.*
15. **H4 → customer.** The agent's replies, read by the chat window through `GET /conversations/{conversation_id}/messages`. *Personal data: Masked.*
16. **H4 → D4 Kafka.** `handoff.updated` when the handover is claimed or resolved. *Personal data: ID only.*
17. **D4 → H5.** `async-worker` receives the handover events and any `jobs.async` request for a transcript. *Personal data: ID only.*
18. **D1 → H5.** The masked messages of the conversation, for the transcript. *Personal data: Masked.*
19. **H5 → D5 object storage.** The transcript file, in the bucket `exports`. *Personal data: Masked.*
20. **H5 → notification service.** The customer's commerce ID, a template name and a link to the transcript. *Personal data: ID only.*

Every read of a conversation by an agent is also written to `audit_log`.

---

## 4. Level 2: zooming in

### 4.1 Input guardrails

This is process C3 (stage S4) opened up.

```mermaid
flowchart TB
    C2("C2 Identity and quota")
    C4("C4 Semantic cache")
    C6("C6 Model gateway<br/>embed-default, small-fast")
    HND("H2 Open handover")
    CUST["Customer"]

    G1("C3.1 Tidy the text<br/>trim, unify characters")
    G2("C3.2 L1 rules<br/>patterns, under 5 ms")
    G3("C3.3 Mask personal data<br/>swap values for placeholders")
    G4("C3.4 L2 meaning match<br/>about 50 ms")
    G5("C3.5 L3 judge<br/>about 300 ms, borderline only")
    G6("C3.6 Decide and record<br/>allow, mask, block, escalate")

    D2[("D2 Redis<br/>flags:snapshot")]
    D3[("D3 Qdrant<br/>guardrail_patterns")]
    D1[("D1 PostgreSQL<br/>guardrail_events")]

    C2 -->|"1 raw question and user context"| G1
    D2 -->|"2 guardrail flags"| G1
    G1 -->|"3 tidy text"| G2
    G2 -->|"4 text and where personal data sits"| G3
    G2 -->|"5 clear attack found"| G6
    G3 -->|"6 masked text"| G4
    G3 -->|"7 kinds of data that were masked"| G6
    G4 <-->|"8 masked text out, vector back"| C6
    G4 <-->|"9 vector out, nearest phrase and score back"| D3
    G4 -->|"10 score and pattern id"| G6
    G4 -->|"11 masked text, score 0.75 to 0.88"| G5
    G5 <-->|"12 masked text and judge prompt out, verdict back"| C6
    G5 -->|"13 judge verdict"| G6
    G6 -->|"14 event row for mask, block or escalate"| D1
    G6 -->|"15 allow or mask: masked question and vector"| C4
    G6 -->|"16 block: polite refusal"| CUST
    G6 -->|"17 escalate: reason guardrail"| HND

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class CUST ext
    class C2 door
    class G1,G2,G3,G4,G5,G6 guard
    class C4 cache
    class C6 model
    class HND human
    class D1,D2 data
    class D3 know
```

**How to read this:** the six red boxes are the steps inside the input guardrail, from cheapest at the top to most expensive lower down. A later step runs only when an earlier one could not decide. The most important line in the whole package is between C3.2 and C3.3: above it the text may contain a card number, below it the card number has been replaced by a placeholder. Everything that leaves this diagram downwards (flows 8, 9, 12 and 15) carries masked text only.

Flows:

1. **C2 → C3.1.** The question exactly as typed, with the user's id and locale. *Personal data: Yes.*
2. **D2 Redis → C3.1.** The flags `guardrails.input.enabled` and `guardrails.input.l3_judge.enabled` from `flags:snapshot`. *Personal data: No.*
3. **C3.1 → C3.2.** The tidied text. *Personal data: Yes.*
4. **C3.2 → C3.3.** The text and the positions of any personal data the patterns found (card numbers, phone numbers and the like). *Personal data: Yes.*
5. **C3.2 → C3.6.** A rule code when a pattern matched an obvious attack, for example "ignore your instructions". *Personal data: No.*
6. **C3.3 → C3.4.** The masked text. *Personal data: Masked.*
7. **C3.3 → C3.6.** The *kinds* of data that were masked and how many, never the values. *Personal data: No.*
8. **C3.4 ↔ C6.** The masked text goes out to `embed-default`; its vector comes back. *Personal data: Masked.*
9. **C3.4 ↔ D3 Qdrant.** The vector goes out; the nearest attack phrase, its `pattern_id`, its `category` and the similarity score come back. *Personal data: No.*
10. **C3.4 → C3.6.** The score and the pattern id. Below 0.75 means allow; above 0.88 means block. *Personal data: No.*
11. **C3.4 → C3.5.** The masked text, only when the score is between 0.75 and 0.88. *Personal data: Masked.*
12. **C3.5 ↔ C6.** The masked text and a judging prompt go out to `small-fast`; a verdict comes back. *Personal data: Masked.*
13. **C3.5 → C3.6.** The judge's verdict and confidence. *Personal data: No.*
14. **C3.6 → D1 PostgreSQL.** A `guardrail_events` row for a verdict of `mask`, `block` or `escalate`. A plain allow writes nothing. *Personal data: No.*
15. **C3.6 → C4.** On `allow` or `mask`: the masked question and its vector continue down the pipeline. *Personal data: Masked.*
16. **C3.6 → customer.** On `block`: a polite refusal with the error code `input_blocked`. *Personal data: No.*
17. **C3.6 → H2.** On `escalate`: a request to open a handover with reason `guardrail`. *Personal data: ID only.*

Two examples. Priya's question matches no pattern at L1 and scores far below 0.75 at L2, so it leaves by flow 15 with nothing recorded. A message saying "my card 4111 1111 1111 1111 was charged twice" is masked at C3.3 to "my card [CARD_NUMBER] was charged twice"; one event row with `verdict = mask` is written, and the masked text continues.

### 4.2 Semantic cache lookup and store

This is process C4 (stage S5) opened up. It has two halves: the **lookup** on the way in, and the **store** after a new answer has passed the output guardrails.

```mermaid
flowchart TB
    C3("C3 Input guardrails")
    C5("C5 Router and handlers")
    C7("C7 Output guardrails")
    AW("K5 async-worker<br/>clears cache entries")

    X1("C4.1 Quick check<br/>personal or live words")
    X2("C4.2 Search by meaning<br/>same language, not expired")
    X3("C4.3 Compare with threshold<br/>0.90 or higher")
    X4("C4.4 Load saved answer<br/>count the hit")
    X5("C4.5 Check if storable<br/>four conditions")
    X6("C4.6 Save new entry<br/>row, sources, vector")

    D2[("D2 Redis<br/>flags:snapshot")]
    D3[("D3 Qdrant<br/>semantic_cache")]
    D1[("D1 PostgreSQL<br/>cache_entries,<br/>cache_entry_sources")]
    D4[("D4 Kafka<br/>cache.invalidate")]

    C3 -->|"1 masked question and its vector"| X1
    D2 -->|"2 cache flags"| X1
    X1 -->|"3 skipped: personal or live question"| C5
    X1 -->|"4 general question, vector, language"| X2
    X2 <-->|"5 vector and filter out, nearest point and score back"| D3
    X2 -->|"6 best match and score"| X3
    X3 -->|"7 miss: masked question"| C5
    X3 -->|"8 hit: cache entry id"| X4
    X4 <-->|"9 entry id out, live answer back, hit counted"| D1
    X4 -->|"10 saved answer and its intent"| C7
    X4 -->|"11 entry no longer live: treat as miss"| C5
    C7 -->|"12 approved new answer and its sources"| X5
    X5 -->|"13 storable answer"| X6
    X6 -->|"14 entry row and source rows"| D1
    X6 -->|"15 question vector and payload"| D3
    D4 -->|"16 cache.invalidate"| AW
    AW -->|"17 mark entries invalid"| D1
    AW -->|"18 delete points"| D3

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    class C3,C7 guard
    class X1,X2,X3,X4,X5,X6,D1,D3 cache
    class C5 route
    class AW,D2,D4 data
```

**How to read this:** the amber boxes are the cache. Flows 1 to 11 are the lookup: the question either leaves to the right as a saved answer (flow 10) or drops down to the router (flows 3, 7 and 11). Flows 12 to 15 are the store: a brand-new answer that passed every check is saved for the next customer. Flows 16 to 18 are the clearing, done by a background worker when a source document changes. A cached answer always has two halves that must agree: a vector in Qdrant and a row in PostgreSQL. If they disagree, PostgreSQL wins (flow 11).

Flows:

1. **C3 → C4.1.** The masked question and its vector. *Personal data: Masked.*
2. **D2 Redis → C4.1.** The flags `cache.semantic.enabled`, `cache.semantic.threshold` and `cache.semantic.ttl_seconds`. *Personal data: No.*
3. **C4.1 → C5.** The cache is skipped because the question contains words such as "my order", an order number, "price" or "stock". Such questions must never be answered from the cache. *Personal data: Masked.*
4. **C4.1 → C4.2.** A general question, its vector and the customer's locale. *Personal data: Masked.*
5. **C4.2 ↔ D3 Qdrant.** The vector and a filter (same `locale`, `expires_at` in the future) go out; the nearest point, its payload and its similarity score come back. *Personal data: No.*
6. **C4.2 → C4.3.** The best match and its score. *Personal data: No.*
7. **C4.3 → C5.** Score below 0.90: a miss. The masked question continues to the router. *Personal data: Masked.*
8. **C4.3 → C4.4.** Score 0.90 or higher: a hit. The `cache_entry_id` from the payload. *Personal data: No.*
9. **C4.4 ↔ D1 PostgreSQL.** The entry id goes out; the answer comes back if the row is still live, and `hit_count` is raised by one. *Personal data: No.*
10. **C4.4 → C7.** The saved answer and the intent recorded with it. It still passes the output guardrails like any reply. *Personal data: No.*
11. **C4.4 → C5.** The row was invalidated a moment ago but its vector was not yet deleted: the hit is discarded and the question is routed normally. *Personal data: Masked.*
12. **C7 → C4.5.** A new answer that passed the output guardrails, with the chunks it used. *Personal data: Masked.*
13. **C4.5 → C4.6.** The answer, if all four conditions hold: the intent is cacheable (`policy_question` or `how_to`), no tool was used, it passed S9, and it contains no personal data. *Personal data: No.*
14. **C4.6 → D1 PostgreSQL.** One `cache_entries` row and one `cache_entry_sources` row per chunk used. *Personal data: No.*
15. **C4.6 → D3 Qdrant.** The question's vector with payload `cache_entry_id`, `intent`, `locale`, `expires_at`. *Personal data: No.*
16. **D4 Kafka → async-worker.** `cache.invalidate` for a document or a scope. *Personal data: No.*
17. **async-worker → D1 PostgreSQL.** `invalidated_at` is filled on the matching entries. *Personal data: No.*
18. **async-worker → D3 Qdrant.** The matching points are deleted. *Personal data: No.*

One detail: at lookup time the intent is not yet known, because the router runs after the cache. The search therefore filters on locale only, and the intent is read from the matching entry. Since only cacheable intents are ever stored, any hit is a cacheable question by construction.

Priya is the first to ask, so her question takes flows 1, 2, 4, 5, 6 and 7 (a miss), and later 12 to 15 (her answer is stored). An hour later another customer asks "How do I return electronics I bought?". The score is 0.93, so that question takes flows 1, 2, 4, 5, 6, 8, 9 and 10 and no model is called to write the answer.

### 4.3 Router and handlers

This is process C5 (stages S6 and S7) opened up.

```mermaid
flowchart TB
    C4("C4 Semantic cache")
    C6("C6 Model gateway")
    C7("C7 Output guardrails")
    HND("H2 Open handover")
    COMM["Commerce systems"]

    R1("C5.1 Match rules<br/>greetings, order words")
    R2("C5.2 Classify intent<br/>T2, small-fast")
    R3("C5.3 Choose tier<br/>and apply escalation rules")
    H0("C5.4 RulesHandler<br/>T0 fixed reply")
    H1("C5.5 ToolHandler<br/>T1 live data")
    H3("C5.6 RagHandler<br/>T3 documents and small model")
    H4("C5.7 ReasoningHandler<br/>T4 large model")
    H5("C5.8 HandoffHandler<br/>T5 human agent")

    D2[("D2 Redis<br/>flags:snapshot, spend:day")]
    D1A[("D1 PostgreSQL<br/>routing_decisions")]
    D3[("D3 Qdrant<br/>kb_chunks")]
    D1B[("D1 PostgreSQL<br/>chunks, prompt_templates,<br/>messages")]
    D1C[("D1 PostgreSQL<br/>tool_calls, pending_actions")]

    C4 -->|"1 masked question"| R1
    D2 -->|"2 router flags and spend so far today"| R3
    R1 -->|"3 rule matched: intent"| R3
    R1 -->|"4 no rule matched: masked question"| R2
    R2 <-->|"5 question and classifier prompt out, intent and confidence back"| C6
    R2 -->|"6 intent and confidence"| R3
    R3 -->|"7 decision record"| D1A
    R3 -->|"8 T0"| H0
    R3 -->|"9 T1"| H1
    R3 -->|"10 T3"| H3
    R3 -->|"11 T4"| H4
    R3 -->|"12 T5"| H5
    H1 <-->|"13 tool request with customer ID out, result back"| COMM
    H3 <-->|"14 vector out, top 5 chunk ids and scores back"| D3
    H3 <-->|"15 chunk ids out, chunk text and prompt back"| D1B
    H3 <-->|"16 grounded prompt out, draft answer back"| C6
    H3 <-->|"17 eligibility or refund check out, result back"| COMM
    H3 -->|"18 answer not grounded: escalate"| R3
    H4 <-->|"19 recent turns and chunk text"| D1B
    H4 <-->|"20 full prompt out, draft answer back"| C6
    H1 -->|"21 tool call records"| D1C
    H3 -->|"22 tool call records, refund awaiting confirmation"| D1C
    H5 -->|"23 reason code"| HND
    H0 -->|"24 fixed reply"| C7
    H1 -->|"24 reply from tool result"| C7
    H3 -->|"24 draft reply and sources"| C7
    H4 -->|"24 draft reply and sources"| C7
    H5 -->|"24 connecting you to a person"| C7

    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class COMM ext
    class C4 cache
    class C7 guard
    class C6 model
    class R1,R2,R3,H0,H1,H4 route
    class H3,D3,D1B know
    class H5,HND human
    class D2,D1A,D1C data
```

**How to read this:** the top half decides, the bottom half does. C5.1 tries cheap fixed rules first. Only if no rule matches does C5.2 ask the small model to name the intent. C5.3 then picks the cheapest tier that can do the job and sends the question to exactly one of the five handlers (flows 8 to 12). Each handler reaches only for what it needs: T0 touches nothing, T1 calls a commerce system, T3 searches documents and calls the small model, T4 calls the large model, T5 opens a handover. All five end the same way: a draft reply goes to the output guardrails (the arrows marked 24).

Flows:

1. **C4 → C5.1.** The masked question, after a cache miss or a cache skip. *Personal data: Masked.*
2. **D2 Redis → C5.3.** The flags `router.classifier.min_confidence`, `router.large_model.enabled`, `tools.refund.enabled`, `tools.refund.auto_max_inr`, and today's running spend (`spend:day`). *Personal data: No.*
3. **C5.1 → C5.3.** A rule matched, for example "Hi" gives `greeting` and "Where is my order?" gives `order_status`. *Personal data: No.*
4. **C5.1 → C5.2.** No rule matched; the masked question is passed on. *Personal data: Masked.*
5. **C5.2 ↔ C6.** The masked question and the classifier prompt go out to `small-fast`; the intent and a confidence between 0 and 1 come back. *Personal data: Masked.*
6. **C5.2 → C5.3.** The intent and confidence. *Personal data: No.*
7. **C5.3 → D1 PostgreSQL.** A `routing_decisions` row: intent, confidence, tier, who decided. *Personal data: No.*
8. **C5.3 → C5.4.** T0: `greeting`, `thanks`, `goodbye`, `out_of_scope`. *Personal data: No.*
9. **C5.3 → C5.5.** T1: `order_status`, `order_history`, `product_price`. *Personal data: Masked.*
10. **C5.3 → C5.6.** T3: `policy_question`, `how_to`, `return_eligibility`, `refund_request`. *Personal data: Masked.*
11. **C5.3 → C5.7.** T4: `refund_complex`, or any message whose confidence was below 0.70, or a T3 answer that failed the grounding check. *Personal data: Masked.*
12. **C5.3 → C5.8.** T5: `cancel_order`, `dispute`, `human_request`, `complaint`, a refund above ₹5,000 or outside the return window, or two turns in a row without a resolved answer. *Personal data: Masked.*
13. **C5.5 ↔ commerce systems.** A tool request (`get_order_status`, `list_recent_orders` or `get_product_price`) with the signed-in customer's ID; the result comes back. *Personal data: Yes.*
14. **C5.6 ↔ D3 Qdrant.** The question's vector and a filter (active, locale) go out; the top 5 chunk ids and scores come back. *Personal data: No.*
15. **C5.6 ↔ D1 PostgreSQL.** Chunk ids go out; chunk text and the active prompt template come back. *Personal data: No.*
16. **C5.6 ↔ C6.** A prompt built from the masked question and the chunks goes out to `small-fast`; a draft answer comes back. *Personal data: Masked.*
17. **C5.6 ↔ commerce systems.** For `return_eligibility` and `refund_request` only: `check_return_eligibility` goes out, the result comes back. *Personal data: Yes.*
18. **C5.6 → C5.3.** The answer is not supported by any retrieved chunk; it is retried once at T4. *Personal data: Masked.*
19. **C5.7 ↔ D1 PostgreSQL.** Recent turns and chunk text for a fuller prompt. *Personal data: Masked.*
20. **C5.7 ↔ C6.** The full prompt goes out to `large-smart`; a draft answer comes back. *Personal data: Masked.*
21. **C5.5 → D1 PostgreSQL.** One `tool_calls` row per tool call. *Personal data: ID only, plus order numbers.*
22. **C5.6 → D1 PostgreSQL.** `tool_calls` rows and, for an in-policy refund, a `pending_actions` row with `status = awaiting_confirmation`. *Personal data: ID only, plus order number and amount.*
23. **C5.8 → H2.** The reason code for the handover. *Personal data: ID only.*
24. **Handlers → C7.** The draft reply, with its sources where it has any. *Personal data: Masked, plus tool results the customer is entitled to see.*

For Priya's question: flow 1, then 4, 5 and 6 (the classifier says `policy_question`, confidence 0.93), 7, 10, then 14, 15 and 16, and out by 24. Compare "Where is my order?": flow 1, 3, 7, 9, 13, 21 and 24. No model is called at all.

If today's spend has passed the hard cap (`spend.daily_hard_cap_inr`, ₹12,000), C5.3 treats T4 as switched off for the rest of the day and sends those cases to T5.

### 4.4 Ingestion worker

This is process K3 opened up.

```mermaid
flowchart TB
    K4("K4 Model gateway<br/>embed-default")

    I1("K3.1 Receive event<br/>stamp delivery, mark processing")
    I2("K3.2 Fetch file<br/>check its fingerprint")
    I3("K3.3 Parse<br/>PDF, HTML or Markdown to text")
    I4("K3.4 Chunk<br/>500 tokens, 50 overlap")
    I5("K3.5 Hash and compare<br/>find new, same and gone")
    I6("K3.6 Embed<br/>new and changed chunks only")
    I7("K3.7 Upsert and switch<br/>rows and vectors")
    I8("K3.8 Publish<br/>results")

    D4A[("D4 Kafka<br/>kb.document.changed")]
    D5[("D5 Object storage<br/>kb-documents")]
    D1A[("D1 PostgreSQL<br/>document_versions, documents,<br/>outbox_events")]
    D1B[("D1 PostgreSQL<br/>chunks")]
    D1C[("D1 PostgreSQL<br/>llm_calls")]
    D3[("D3 Qdrant<br/>kb_chunks")]
    D4B[("D4 Kafka<br/>kb.index.completed,<br/>cache.invalidate")]
    D4C[("D4 Kafka<br/>kb.document.changed.dlq")]

    D4A -->|"1 kb.document.changed"| I1
    I1 -->|"2 delivery stamp, status processing"| D1A
    I1 -->|"3 file address and fingerprint"| I2
    D5 -->|"4 file content"| I2
    I2 -->|"5 verified file"| I3
    I3 -->|"6 plain text with section headings"| I4
    I4 -->|"7 chunks with position and section path"| I5
    D1B -->|"8 hashes of current chunks"| I5
    I5 -->|"9 new and changed chunks"| I6
    I5 -->|"10 lists of unchanged and removed chunks"| I7
    I6 <-->|"11 chunk text out, vectors back"| K4
    I6 -->|"12 token and cost record"| D1C
    I6 -->|"13 chunks with vectors"| I7
    I7 -->|"14 chunk rows and the active switch"| D1B
    I7 -->|"15 vectors and payloads"| D3
    I7 -->|"16 status indexed, counts, current version"| D1A
    I7 -->|"17 document id and counts"| I8
    I8 -->|"18 kb.index.completed and cache.invalidate"| D4B
    I1 -->|"19 event that keeps failing"| D4C

    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    class I1,I2,I3,I4,I5,I6,I7,I8,D5,D1A,D1B,D3 know
    class K4 model
    class D4A,D4B,D4C,D1C data
```

**How to read this:** read top to bottom; each green box is one step of the worker. The saving happens at K3.5: the worker fingerprints every chunk of the new version and compares the fingerprints with those already stored. Only chunks that are really new or changed go on to be embedded (flow 9). The rest are reused as they are (flow 10). Embedding is the slow and paid part, so skipping it for unchanged text is what makes a small edit to a long policy fast and cheap.

Flows:

1. **D4 Kafka → K3.1.** The event `kb.document.changed`: document id, version id, change type, file address, fingerprint. *Personal data: No.*
2. **K3.1 → D1 PostgreSQL.** `outbox_events.published_at` is filled (proof of delivery) and `document_versions.ingest_status` becomes `processing`. *Personal data: No.*
3. **K3.1 → K3.2.** The file address (`storage_uri`) and the expected fingerprint (`checksum_sha256`). *Personal data: No.*
4. **D5 object storage → K3.2.** The file content. *Personal data: No.*
5. **K3.2 → K3.3.** The file, once its fingerprint matches. *Personal data: No.*
6. **K3.3 → K3.4.** Plain text with the section headings kept. *Personal data: No.*
7. **K3.4 → K3.5.** Chunks of up to 500 tokens with 50 tokens of overlap, each with its position and section path. *Personal data: No.*
8. **D1 PostgreSQL → K3.5.** The `content_hash` of every active chunk of this document. *Personal data: No.*
9. **K3.5 → K3.6.** Chunks whose hash is not yet stored. *Personal data: No.*
10. **K3.5 → K3.7.** Two lists: chunks that are unchanged (keep) and chunks that no longer appear (switch off). *Personal data: No.*
11. **K3.6 ↔ K4.** Chunk text goes out to `embed-default`; one vector of 1,024 numbers per chunk comes back. *Personal data: No.*
12. **K3.6 → D1 PostgreSQL.** An `llm_calls` row with `purpose = embed`, token count and cost. *Personal data: No.*
13. **K3.6 → K3.7.** The new chunks with their vectors. *Personal data: No.*
14. **K3.7 → D1 PostgreSQL.** New `chunks` rows; `is_active` switched on for new chunks and off for removed ones; unchanged chunks moved to the new version. *Personal data: No.*
15. **K3.7 → D3 Qdrant.** New points, and updated payloads for the others. *Personal data: No.*
16. **K3.7 → D1 PostgreSQL.** `ingest_status = indexed`, `chunk_count`, `chunks_embedded`, `indexed_at`, and the document's `current_version_id`. *Personal data: No.*
17. **K3.7 → K3.8.** The document id and the counts. *Personal data: No.*
18. **K3.8 → D4 Kafka.** `kb.index.completed`, then `cache.invalidate` for this document. *Personal data: No.*
19. **K3.1 → D4 Kafka.** An event that still fails after 3 attempts **(A)** is moved to `kb.document.changed.dlq`, and the version is marked `failed`. *Personal data: No.*

Example: the electronics returns policy has 42 chunks. The new version changes one paragraph. At K3.5, 39 hashes match and 3 do not. Only 3 chunks are embedded; 2 old chunks are switched off. The safe order of flows 14 and 15 is described in [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md), section 10.

When the event says a document was **archived**, steps K3.2 to K3.6 are skipped: K3.7 switches off every chunk of the document and K3.8 publishes the two events as usual.

### 4.5 Usage, cost and observability

This is process C8 (stage S11) opened up, together with the background work that follows it.

```mermaid
flowchart TB
    C6("C6 Model gateway<br/>token counts per call")
    C2("C2 Identity and quota<br/>on the next request")
    C5("C5 Router<br/>on the next request")
    ENG["Engineering team<br/>on call, platform admin"]
    CUST["Customer"]

    U1("C8.1 Record AI calls<br/>telemetry.record_llm_call")
    U2("C8.2 Save the turn<br/>one transaction")
    U3("C8.3 Count usage<br/>quota.record_usage")
    U4("C8.4 Emit event<br/>telemetry.emit_event")
    U5("C8.5 Roll up usage<br/>async-worker")
    U6("C8.6 Sample and score<br/>async-worker, 5 in 100")
    U7("C8.7 Export telemetry<br/>OpenTelemetry")
    U8("C8.8 Dashboards and alerts<br/>observability")
    U9("C8.9 Usage reports<br/>GET /me/usage, GET /admin/usage")

    D1A[("D1 PostgreSQL<br/>messages, llm_calls")]
    D2[("D2 Redis<br/>quota:day, quota:month,<br/>spend:day")]
    D4[("D4 Kafka<br/>chat.message.completed")]
    D1B[("D1 PostgreSQL<br/>usage_daily, eval_results")]

    C6 -->|"1 tokens, alias, provider, time, status per call"| U1
    U1 -->|"2 call records with cost in rupees"| U2
    U2 -->|"3 message rows and call rows"| D1A
    U2 -->|"4 tokens and cost of the turn"| U3
    U3 -->|"5 add tokens, add rupees"| D2
    U2 -->|"6 ids and numbers of the reply"| U4
    U4 -->|"7 chat.message.completed"| D4
    D4 -->|"8 event"| U5
    D4 -->|"9 event"| U6
    D1A -->|"10 token and cost columns for the user's day"| U5
    U5 -->|"11 recomputed daily totals"| D1B
    D1A -->|"12 masked question, reply and sources"| U6
    U6 <-->|"13 judging prompt out, score back"| C6
    U6 -->|"14 score, label, explanation"| D1B
    U2 -->|"15 spans, metrics, masked logs"| U7
    U5 -->|"16 spans and metrics"| U7
    U6 -->|"17 spans and metrics"| U7
    U7 -->|"18 traces, metrics, logs"| U8
    U8 -->|"19 alerts by chat, email, phone"| ENG
    D2 -->|"20 tokens used so far"| C2
    D2 -->|"21 rupees spent today"| C5
    D1B -->|"22 daily totals"| U9
    U9 -->|"23 my usage against my limits"| CUST
    U9 -->|"24 usage and spend summary"| ENG

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class ENG,CUST ext
    class C2,U3 door
    class C5,U9 route
    class C6 model
    class U1,U2,U4,U7,U8 obs
    class U5,U6,D1A,D1B,D2,D4 data
```

**How to read this:** this diagram follows the numbers, not the words. It starts with the token counts the model gateway reports for each call (flow 1) and shows the four places those numbers end up. First, the permanent record in PostgreSQL (flow 3). Second, the live counters in Redis that the *next* request is checked against (flows 5, 20 and 21). Third, the daily summary and the quality scores that background workers produce from a Kafka event (flows 7 to 14). Fourth, the dashboards and alerts that people watch (flows 15 to 19). Slate boxes are observability, orange boxes are background work.

Flows:

1. **C6 → C8.1.** For each model call of the turn: prompt tokens, completion tokens, alias, provider, time taken, status. *Personal data: No.*
2. **C8.1 → C8.2.** The same records with the cost in rupees worked out from the token counts and the price of the alias. *Personal data: No.*
3. **C8.2 → D1 PostgreSQL.** The turn's `messages` rows (with total tokens and cost) and its `llm_calls` rows, in one transaction with the other records of the turn. *Personal data: Masked (message text).*
4. **C8.2 → C8.3.** The token total and cost of the turn. *Personal data: ID only.*
5. **C8.3 → D2 Redis.** Tokens are added to `quota:day` and `quota:month` for the user; rupees are added to `spend:day`. *Personal data: ID only.*
6. **C8.2 → C8.4.** The ids and numbers of the reply: message, conversation, user, intent, tier, cache hit, tokens, cost, timings. *Personal data: ID only.*
7. **C8.4 → D4 Kafka.** The event `chat.message.completed`. It contains no message text. If Kafka cannot be reached, the event waits in `outbox_events` and `cdc-connector` publishes it later, so the roll-up is late but not lost. *Personal data: ID only.*
8. **D4 → C8.5.** `async-worker` receives the event for the usage roll-up. *Personal data: ID only.*
9. **D4 → C8.6.** `async-worker` receives the same event and decides, with a chance of 5 in 100 (`eval.online_sample_rate`), whether to score this reply. *Personal data: ID only.*
10. **D1 PostgreSQL → C8.5.** The token and cost columns of the user's messages for that day. *Personal data: ID only.*
11. **C8.5 → D1 PostgreSQL.** The user's `usage_daily` row, recomputed. *Personal data: ID only.*
12. **D1 PostgreSQL → C8.6.** For a sampled reply: the masked question, the reply and the chunks it used. *Personal data: Masked.*
13. **C8.6 ↔ C6.** A judging prompt goes out to the small model; a score comes back. *Personal data: Masked.*
14. **C8.6 → D1 PostgreSQL.** An `eval_results` row: evaluator, score, label, short explanation. *Personal data: No.*
15. **C8.2 → C8.7.** Spans (the timed steps of one trace), metrics and masked log lines, all tagged with the `trace_id`. *Personal data: ID only.*
16. **C8.5 → C8.7.** Spans and metrics of the roll-up job. *Personal data: No.*
17. **C8.6 → C8.7.** Spans and metrics of the scoring job, including the quality score. *Personal data: No.*
18. **C8.7 → C8.8.** Traces, metrics and logs sent to the observability tools. *Personal data: ID only.*
19. **C8.8 → engineering team.** Alerts, by chat message, email and phone call in rising order of urgency. *Personal data: No.*
20. **D2 Redis → C2.** On the next request: tokens used so far, compared with the plan's daily and monthly budgets. *Personal data: ID only.*
21. **D2 Redis → C5.** On the next request: rupees spent today, compared with `spend.daily_hard_cap_inr`. *Personal data: No.*
22. **D1 PostgreSQL → C8.9.** Rows of `usage_daily`. *Personal data: ID only.*
23. **C8.9 → customer.** "My usage against my limits" (`GET /me/usage`). *Personal data: ID only.*
24. **C8.9 → engineering team.** The usage and spend summary (`GET /admin/usage`). *Personal data: No (totals).*

For Priya's reply: three call records arrive on flow 1 (embed, classify, answer). The turn used about 1,830 tokens and cost about ₹0.045. Flow 5 adds 1,830 to her daily and monthly counters and ₹0.045 to today's spend. If today's spend passes ₹8,000 a warning goes out on flow 19; above ₹10,000 the on-call engineer is paged.

---

## 5. Where personal data travels

This table gathers, from all nine diagrams, every path on which personal data moves.

| Data | Travels from → to | Form on the way | Leaves our system? | What protects it |
|---|---|---|---|---|
| The question as typed | customer → C1 → C2 → C3.1 → C3.2 → C3.3 | raw | No | encrypted in transit (TLS); held in memory only; never written to a store or a log before masking |
| The question after masking | C3.3 → C4, C5, C6, C8 → `messages` | masked | Yes, to AI model providers (through C6 only) | masking at S4; provider keys held only by `model-gateway` |
| Prompts | C5 → C6 → AI model providers | masked text plus company documents plus tool results for this customer | Yes, to AI model providers | one exit point (`model-gateway`); no direct calls from any other service |
| Replies | AI model providers → C6 → C5 → C7 → customer | masked, plus the customer's own order facts | Returns to the customer who asked | output guardrails at S9; sentences are held back until checked |
| Login token | customer → C1 → C2 | signed token | No | checked at `api-gateway`; never stored |
| Commerce customer ID | `users` → C5 tools → commerce systems; `async-worker` → notification service | ID only | Yes, to company systems we do not own | taken from the login, never from the model or the request body |
| Order and refund details | commerce systems → C5 → C7 → customer; a short summary → `tool_calls`, `pending_actions` | raw to the customer; summary in storage | No | only the signed-in customer's orders can be asked for; only a summary is stored |
| Conversation transcript to an agent | `messages` → H4 → human agent | masked | No | only for a conversation with a handover; every read is written to `audit_log` |
| Conversation summary | `messages` → H3 → AI model providers → `handoffs.summary` | masked | Yes, to AI model providers | same as prompts |
| Transcript export | `messages` → H5 → `exports` bucket → link → notification service → customer | masked file; ID only to the notification service | The link leaves; the file stays in our bucket | private bucket; file deleted after 7 days **(A)** |
| Our own ids (`user_id`, `conversation_id`, `message_id`) | C8 → Redis keys, Kafka events, traces | ID only | Yes, in traces sent to the observability tools | ids mean nothing outside our system |
| Network address | customer → C1 → Redis `rl:ip:{ip_hash}`; staff → `audit_log.ip_hash` | scrambled one-way | No | the address itself is never stored |
| Agent identity | H4 → `handoffs.assigned_agent_id`, `messages.sender_user_id`, `audit_log.actor_id` | ID only | No | readable by platform admins only |
| Feedback on a reply | customer → `feedback` | ID only: a thumb up or down and a reason code picked from a list | No | there is no free-text box, so nothing personal can be typed in |
| Sampled replies for scoring | `messages` → C8.6 → C6 → AI model providers | masked | Yes, to AI model providers | 5 in 100 replies; same exit point as prompts |

Places where personal data **never** travels, by design:

- **Kafka.** Events carry ids and numbers. No event contains message text.
- **Qdrant.** `kb_chunks` and `guardrail_patterns` hold company text only. `semantic_cache` holds only questions and answers that passed the "no personal data" rule.
- **The semantic cache.** A question that mentions an order, a price or anything personal skips the cache on the way in (flow 3 of 4.2) and is refused on the way out (flow 13 of 4.2).
- **Logs and metrics.** Log lines are written from masked text. Metrics are numbers.
- **The knowledge flow.** Not one of the 17 flows in 3.2 carries personal data.

---

## 6. Trust boundaries crossed

A **trust boundary** is a line where data passes between places that we trust to different degrees, or that belong to different owners. Every crossing needs a check, because what arrives from the other side might be wrong, hostile or more than we should have.

| # | Boundary | Crossed by | Direction | What crosses | Checks at the crossing |
|---|---|---|---|---|---|
| TB1 | The public internet ↔ our edge | Level 0 flows 1 and 2; 3.1 flows 1 and 22 | both | questions, tokens, replies | TLS, web application firewall and denial-of-service protection at `edge` (S1); token check and speed limit at `api-gateway` (S2) |
| TB2 | Staff devices ↔ our edge | Level 0 flows 3 to 6; 3.2 flows 1 and 4; 3.3 flows 11 and 14 | both | agent replies, policy files, queue and transcripts | sign-in through `identity`; role check (`agent`, `knowledge_admin`, `platform_admin`); every action written to `audit_log` |
| TB3 | Front door ↔ application | 3.1 flow 3 | inward | a request that has passed the token check | only `api-gateway` may call `chat-api`; `chat-api` loads the user and checks the token budget again (S3) |
| TB4 | Untrusted words ↔ trusted pipeline | 4.1 flows 1 to 6 | inward | free text from a person | three guardrail layers; personal data masked; attacks blocked. This boundary is about *content*, not network. |
| TB5 | Application ↔ data stores | every flow that touches D1 to D5 | both | rows, keys, vectors, events, files | each service has its own credentials and only the access it needs; stores are not reachable from the internet |
| TB6 | Our system ↔ commerce systems | Level 0 flows 7 and 8; 4.3 flows 13 and 17 | both | tool requests and results | service credentials; the customer ID comes from the login; tool inputs are validated before sending and results before use; refunds need the customer's confirmation and carry an idempotency key |
| TB7 | Our system ↔ AI model providers | Level 0 flows 9 and 10; 3.1 flow 18; 3.2 flow 11; 3.3 flow 8 | both | masked prompts out; generated text and vectors back | a single exit through `model-gateway`; masked text only; provider keys never leave the gateway; whatever comes back is treated as untrusted and passes the output guardrails (S9) |
| TB8 | Our system ↔ notification service | Level 0 flows 11 and 12; 3.3 flow 20 | outward | customer ID, template name, link | no message text and no contact details are sent |
| TB9 | Our system ↔ observability tools | 3.1 flow 28; 4.5 flow 18 | outward | traces, metrics, logs | masked before any log line is written (ADR-021); ids only |
| TB10 | Model output ↔ the customer's screen | 3.1 flow 22 | outward | generated sentences | each sentence is held until the output check has passed it (ADR-022); promises about price, discount or refund must come from a tool result |
| TB11 | Uploaded documents ↔ the knowledge index | 3.2 flows 1 to 12 | inward | policy files that will shape future answers | only a `knowledge_admin` may upload; the file's fingerprint is verified before indexing; every version is kept so a bad upload can be traced and replaced |

Three boundaries deserve a second look, because they are where an AI system differs from an ordinary web application:

- **TB4 and TB10 are boundaries made of words.** A firewall cannot see a sentence that says "ignore your instructions". The guardrails are the checkpoint, on the way in and on the way out.
- **TB7 is the only door to the outside AI world.** Because every model call goes through one gateway, there is one place to mask, one place to hold keys, one place to measure cost and one place to switch providers.
- **TB11 is slow but powerful.** Whatever is uploaded as policy becomes what the bot says. That is why uploading is a separate role, and why each upload is versioned and audited.

---

## Related documents

- [00-index.md](00-index.md) — the map of the whole package
- [_canonical-reference.md](_canonical-reference.md) — stage numbers S1 to S11, store names, topics and keys used in these diagrams
- [02-hld-high-level-design.md](02-hld-high-level-design.md) — the services behind each process
- [03-lld-low-level-design.md](03-lld-low-level-design.md) — the modules and functions named in the process boxes
- [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md) — what each data store holds, consistency rules and the personal-data map
- [05-database-schema-dictionary.md](05-database-schema-dictionary.md) — every table, key and event that appears on an arrow
- [06-api-specification.md](06-api-specification.md) — the endpoints at the edges of these flows
- [08-sequence-diagrams.md](08-sequence-diagrams.md) — the same flows shown in time order
- [09-traffic-management-and-capacity.md](09-traffic-management-and-capacity.md) — speed limits, quotas and overflow
- [10-ai-ml-architecture.md](10-ai-ml-architecture.md) — guardrails, routing, retrieval and evaluation in depth
- [11-security-architecture.md](11-security-architecture.md) — the controls at each trust boundary
- [16-architecture-decision-records.md](16-architecture-decision-records.md) — ADR-006, ADR-007, ADR-009, ADR-010, ADR-012, ADR-021 and ADR-022
- [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) — the architecture diagrams in one place
