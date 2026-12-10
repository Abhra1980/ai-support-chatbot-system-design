# 04 · Data Architecture and ERD

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** a chatbot remembers many kinds of things: who the customer is, what was said, what it cost, which policy document an answer came from. We keep each kind of thing in the store that suits it best, and we draw clear lines between them. This document shows the five stores, the 22 tables grouped into ten domains, the pictures of how tables relate (entity-relationship diagrams, or ERDs), and the rules that keep the data correct, private and recoverable.

## Contents

1. [The five stores and why each exists](#1-the-five-stores-and-why-each-exists)
2. [One fact, four stores: following a chat message](#2-one-fact-four-stores-following-a-chat-message)
3. [Data domains](#3-data-domains)
4. [Entity-relationship diagrams](#4-entity-relationship-diagrams)
5. [Keys and indexing strategy](#5-keys-and-indexing-strategy)
6. [Partitioning](#6-partitioning)
7. [Data lifecycle and retention](#7-data-lifecycle-and-retention)
8. [Personal-data map](#8-personal-data-map)
9. [Consistency rules](#9-consistency-rules)
10. [How Qdrant points map to rows](#10-how-qdrant-points-map-to-rows)
11. [Backup and recovery](#11-backup-and-recovery)
12. [Related documents](#related-documents)

---

## 1. The five stores and why each exists

No single database is good at everything. We use five stores, and each one has one job.

One idea runs through the whole design: **PostgreSQL is the system of record**. That means it is the store we trust when two stores disagree. Every other store holds a searchable copy, a short-lived counter, an announcement or a file, and each can be rebuilt from PostgreSQL (or, for files, from the original upload).

| Store | Holds | Why this store | What would go wrong with a different store |
|---|---|---|---|
| **PostgreSQL 16** (`postgres`) | the 22 tables in schema `app`: users, conversations, messages, routing and guardrail records, AI call costs, refunds waiting for confirmation, handovers, documents and chunks, cache entries, usage, settings, audit | It supports **transactions**: a group of changes that either all happen or none happen. It checks links between tables and refuses bad values. | In Redis, a restart could lose a confirmed refund, and there are no links between records. In Qdrant, there are no transactions, so a reply could be saved without its cost record. On Kafka alone, "show me conversation X" would mean replaying the whole stream. |
| **Redis 7** (`redis`) | speed-limit buckets, token counters, running daily spend, one-time request keys, the state of a reply that is still streaming, a 30-second copy of the feature flags | It lives in memory, so a read or an add takes well under a millisecond. Adding to a counter is one safe step even when many requests arrive together. Keys delete themselves when their time is up. | In PostgreSQL, every message would update the same few counter rows. Those rows would become a traffic jam, and the 30 ms gateway budget would be gone. We would also need clean-up jobs for millions of expired counters. |
| **Qdrant** (`vector-db`) | three collections of vectors: `kb_chunks`, `semantic_cache`, `guardrail_patterns`, each with 1,024 dimensions and cosine distance | It finds the nearest vectors among many, quickly, and can filter at the same time (only active chunks, only the customer's language). | A plain table would have to compare the question with every stored vector one by one. A vector add-on inside PostgreSQL would work at this size, but search load and transaction load would then compete for the same machine (see ADR-008). |
| **Kafka** (`kafka`) | seven topics of events plus one dead-letter topic each | It keeps events in order, keeps them for days, lets several workers read the same event, and lets a worker that was down catch up. | With a simple broadcast (publish and forget), an event sent while `async-worker` was restarting would vanish, and a stale cached answer would outlive a policy change. With a database table polled as a queue, freshness would depend on how often we poll, and polling often loads the database. |
| **Object storage** (`object-store`) | buckets `kb-documents` (original policy files, versioning on) and `exports` (conversation transcripts) | It stores large files cheaply and durably and keeps old versions of a file. | Files inside PostgreSQL would bloat every backup and slow down replication to the standby. Files on a server's own disk would disappear when that server is replaced. |

A quick way to remember it: PostgreSQL **remembers**, Redis **counts**, Qdrant **searches**, Kafka **announces**, object storage **keeps files**.

---

## 2. One fact, four stores: following a chat message

Priya types "What is the return policy for electronics?". It is one question, but it leaves a trace in four stores. Each trace exists for a different reason.

```mermaid
flowchart LR
    Q["Priya asks<br/>What is the return policy<br/>for electronics?"]
    GW["api-gateway<br/>stage S2"]
    API["chat-api<br/>stages S3 to S11"]
    AW["async-worker<br/>background roll-up"]

    subgraph PGB["PostgreSQL · the permanent record"]
        PG1[("messages<br/>question and reply, 2 rows")]
        PG2[("routing_decisions<br/>policy_question to T3, 1 row")]
        PG3[("llm_calls<br/>embed, classify, answer, 3 rows")]
        PG4[("cache_entries and<br/>cache_entry_sources")]
        PG5[("usage_daily<br/>totals for Priya today")]
    end
    subgraph RDB["Redis · fast and short-lived"]
        RD1[("rl:user<br/>speed limit bucket")]
        RD2[("quota:day and quota:month<br/>tokens used")]
        RD3[("spend:day<br/>rupees spent today")]
        RD4[("stream<br/>reply in progress")]
    end
    subgraph QDB["Qdrant · search by meaning"]
        QD1[("kb_chunks<br/>5 policy chunks are read")]
        QD2[("semantic_cache<br/>vector of the question is saved")]
    end
    subgraph KFB["Kafka · announcements"]
        KF1[("chat.message.completed<br/>ids and numbers only")]
    end

    Q -->|"1 question"| GW
    GW -->|"2 takes one from the bucket"| RD1
    GW -->|"3 passes the request on"| API
    API <-->|"4 checks the budget, later adds tokens"| RD2
    QD1 -->|"5 the 5 nearest chunks"| API
    API -->|"6 tracks the reply while it streams"| RD4
    API -->|"7 saves both messages"| PG1
    API -->|"7 saves the routing reason"| PG2
    API -->|"7 saves 3 model calls"| PG3
    API -->|"8 adds the cost in rupees"| RD3
    API -->|"9 saves the answer for reuse"| PG4
    API -->|"9 saves the question vector"| QD2
    API -->|"10 announces the reply"| KF1
    KF1 -->|"11 is read by"| AW
    AW -->|"12 recomputes daily totals"| PG5

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class Q ext
    class GW door
    class API route
    class AW,PG1,PG2,PG3,PG5,RD1,RD2,RD3,RD4,KF1 data
    class QD1 know
    class PG4,QD2 cache
```

**How to read this:** follow the numbers from left to right. The grey box is Priya, blue is the front door, cyan is the orchestrator. Each drum shape is a place where data rests. The four large boxes are the four stores; orange drums are general data, the green drum is knowledge and the amber drums are the cache. All three arrows marked 7 belong to one transaction, so they succeed or fail together. Notice the drum on Kafka: it carries ids and numbers but never the words Priya typed.

The same journey as a list:

| Step | Store | What is written or read | Why there |
|---|---|---|---|
| 2 | Redis | one message is taken from Priya's bucket `rl:user:{user_id}` | must be answered in about a millisecond, forgotten after 60 seconds |
| 4 | Redis | `quota:day` and `quota:month` are read before the work and increased after it | checked on every request, so it must be fast |
| 5 | Qdrant | the question's vector is compared with `kb_chunks`; the 5 nearest active English chunks come back | search by meaning is what Qdrant is for |
| 6 | Redis | `stream:{message_id}` tracks which sentences have been released | useful for at most 10 minutes |
| 7 | PostgreSQL | 2 rows in `messages`, 1 in `routing_decisions`, 3 in `llm_calls`, all in one transaction | this is the permanent record; it must be complete or absent, never half-written |
| 8 | Redis | the cost of the turn is added to `spend:day` | the daily budget alarm needs a running total |
| 9 | PostgreSQL and Qdrant | the answer goes to `cache_entries`, its sources to `cache_entry_sources`, the question's vector to `semantic_cache` | the next customer who asks the same thing gets the answer without a model call |
| 10 | Kafka | `chat.message.completed` | lets background work happen without slowing Priya's reply |
| 12 | PostgreSQL | Priya's row in `usage_daily` is recomputed | a small table that makes usage reports cheap |

Priya's question passed every guardrail with a plain allow, so nothing is written to `guardrail_events`. No commerce system was called, so nothing is written to `tool_calls`.

---

## 3. Data domains

A **domain** is a group of tables that describe one subject and usually change together. Grouping the 22 tables into ten domains makes them easier to learn and tells us which module is responsible for which data.

| # | Domain | Tables | Written by | How fast it grows **(A)** |
|---|---|---|---|---|
| 1 | Identity and plans | `plans`, `users` | `chat-api` · `api` and `quota` | one `users` row per person, 10,000 at launch |
| 2 | Conversations | `conversations`, `messages`, `feedback` | `chat-api` · `api` and `telemetry` | about 100,000 `messages` rows a day (2 per request) |
| 3 | Routing and safety | `routing_decisions`, `guardrail_events` | `chat-api` · `router` and `guardrails` | up to 50,000 routing rows a day; about 1,000 guardrail rows a day if 2% of requests trip a check |
| 4 | AI calls and tools | `llm_calls`, `tool_calls`, `pending_actions` | `chat-api` · `telemetry` and `tools`; the workers for their own model calls | about 100,000 `llm_calls` rows a day (about 2 per request on average) |
| 5 | Handover | `handoffs` | `chat-api` · `handoff`; `async-worker` adds the summary | a few thousand a day at most |
| 6 | Knowledge | `documents`, `document_versions`, `chunks` | `chat-api` · `api` (admin routes); `ingestion-worker` writes `chunks` | slow; hundreds of documents, thousands of chunks |
| 7 | Cache | `cache_entries`, `cache_entry_sources` | `chat-api` · `cache`; `async-worker` clears | bounded; entries live 24 hours |
| 8 | Usage and quality | `usage_daily`, `eval_results` | `async-worker` | at most 10,000 `usage_daily` rows a day; about 2,500 scored replies a day (5% of 50,000) |
| 9 | Configuration | `prompt_templates`, `feature_flags` | `chat-api` · `flags` (admin routes); release pipeline for prompts | almost never; 21 flags, a few dozen prompt versions |
| 10 | Events and audit | `outbox_events`, `audit_log` | `chat-api` · `api` and `telemetry`; the two workers stamp delivery | a few thousand audit rows a day |

Two rules follow from this grouping:

- **One writer per table where possible.** A table that many parts of the system write to is hard to keep correct. Where a second writer exists (for example `async-worker` clearing cache entries) the table above names it.
- **Domains meet at ids, not at copies.** A handover points at a conversation by `conversation_id`; it does not copy the messages.

---

## 4. Entity-relationship diagrams

An entity-relationship diagram (ERD) draws each table as a box and each link between tables as a line. This section has one overall map and then one diagram per domain.

How to read the symbols in every diagram below:

| Symbol | Meaning |
|---|---|
| `PK` | primary key: the column, or pair of columns, that identifies one row |
| `FK` | foreign key: a column that points at a row in another table |
| `UK` | unique: no two rows may share this value |
| two short bars on a line end | exactly one |
| circle and bar on a line end | zero or one |
| circle and fork on a line end | zero or many |
| a box with no columns | a table from another domain, shown only so the link has somewhere to land |

Column types are shortened to one word in the diagrams (`numeric` for `numeric(12,4)`). A `message_id` column also carries the `FK` mark, although PostgreSQL does not police that particular link; section 5 explains why. The exact types, defaults and rules for every column are in [05-database-schema-dictionary.md](05-database-schema-dictionary.md). The two documents agree column for column.

### 4.1 Overall relationship map

```mermaid
erDiagram
    plans ||--o{ users : "sets limits for"
    users ||--o{ conversations : "starts"
    users ||--o{ usage_daily : "is counted in"
    users ||--o{ feedback : "gives"
    users |o--o{ messages : "writes"
    users |o--o{ handoffs : "claims as agent"
    users ||--o{ documents : "creates"
    users ||--o{ document_versions : "uploads"
    users ||--o{ prompt_templates : "writes"
    users |o--o{ feature_flags : "last changed"
    users |o--o{ audit_log : "acts in"
    conversations ||--o{ messages : "contains"
    conversations ||--o{ pending_actions : "has"
    conversations ||--o{ handoffs : "is handed over in"
    messages ||--o{ feedback : "is rated by"
    messages ||--o{ routing_decisions : "is explained by"
    messages ||--o{ guardrail_events : "is checked in"
    messages |o--o{ llm_calls : "is produced by"
    messages ||--o{ tool_calls : "triggers"
    messages ||--o{ eval_results : "is scored in"
    messages ||--o{ pending_actions : "proposes"
    messages |o--o{ handoffs : "triggers"
    messages |o--o| cache_entries : "is saved as"
    cache_entries |o--o{ messages : "answers"
    pending_actions |o--o{ tool_calls : "is carried out by"
    prompt_templates |o--o{ llm_calls : "shapes"
    documents ||--o{ document_versions : "has"
    document_versions |o--o| documents : "is current version of"
    documents ||--o{ chunks : "is split into"
    document_versions ||--o{ chunks : "contains"
    cache_entries ||--o{ cache_entry_sources : "was built from"
    documents ||--o{ cache_entry_sources : "is a source in"
    chunks ||--o{ cache_entry_sources : "is a source in"
    documents ||--o{ outbox_events : "announces changes in"
```

**How to read this:** every one of the 22 tables is a box, and no columns are shown, so the shape of the whole schema is visible at once. Two tables are hubs. `users` answers "who?" and is linked to anything a person owns or does. `messages` answers "what was said?" and is linked to every record about how a reply was made. The knowledge tables (`documents`, `document_versions`, `chunks`) form their own cluster, joined to the chat side only through the cache (`cache_entry_sources`). That thin join is on purpose: it is exactly what lets a document change clear the right cached answers and nothing else.

### 4.2 Identity and plans

```mermaid
erDiagram
    plans ||--o{ users : "sets limits for"

    plans {
        uuid id PK
        text code UK
        text name
        integer messages_per_minute
        integer daily_token_limit
        integer monthly_token_limit
        integer max_message_chars
        integer max_reply_tokens
        boolean is_default
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
    }
    users {
        uuid id PK
        text external_subject UK
        text commerce_customer_id UK
        text role
        uuid plan_id FK
        text locale
        text display_name
        text status
        timestamptz last_seen_at
        timestamptz created_at
        timestamptz updated_at
    }
```

**How to read this:** one plan sets the limits for many users; each user has exactly one plan. `external_subject` is the link to the login system (`identity`), and `commerce_customer_id` is the link to the shop's own customer record. Notice what is *not* here: no email, phone number, address or password. Those stay in the systems that already own them.

Priya is one row in `users` with `role = customer`, `locale = en-IN` and the `standard` plan: 10 messages a minute, 20,000 tokens a day, 3,00,000 tokens a month.

### 4.3 Conversations

```mermaid
erDiagram
    users ||--o{ conversations : "starts"
    users |o--o{ messages : "writes"
    users ||--o{ feedback : "gives"
    conversations ||--o{ messages : "contains"
    messages ||--o{ feedback : "is rated by"
    cache_entries |o--o{ messages : "answers"

    conversations {
        uuid id PK
        uuid user_id FK
        text channel
        text status
        text locale
        integer message_count
        timestamptz started_at
        timestamptz last_message_at
        timestamptz closed_at
        timestamptz created_at
        timestamptz updated_at
    }
    messages {
        uuid id PK
        uuid conversation_id FK
        integer seq
        text role
        uuid sender_user_id FK
        text content
        boolean pii_masked
        text intent
        text route_tier
        boolean cache_hit
        uuid cache_entry_id FK
        jsonb sources
        integer prompt_tokens
        integer completion_tokens
        numeric cost_inr
        integer latency_ms
        integer ttft_ms
        text trace_id
        timestamptz created_at PK
    }
    feedback {
        uuid id PK
        uuid message_id FK
        uuid user_id FK
        text rating
        text reason_code
        timestamptz created_at
        timestamptz updated_at
    }
```

**How to read this:** a user starts many conversations, a conversation contains many messages in the order given by `seq`, and a customer may rate a reply. `messages` carries two `PK` marks because it is cut into monthly pieces and PostgreSQL then requires the cutting column, `created_at`, to be part of the key (section 6). `role` says who spoke: `user`, `assistant`, `agent` or `system`. The columns from `intent` down to `ttft_ms` are filled on assistant replies and describe how the reply was produced. `users` and `cache_entries` are empty boxes because they belong to other domains.

### 4.4 Routing and safety

```mermaid
erDiagram
    messages ||--o{ routing_decisions : "is explained by"
    messages ||--o{ guardrail_events : "is checked in"

    routing_decisions {
        uuid id PK
        uuid message_id FK
        smallint step_no
        text intent
        numeric confidence
        text tier
        text decided_by
        text model_alias
        text escalated_from_tier
        text escalation_reason
        timestamptz created_at
    }
    guardrail_events {
        uuid id PK
        uuid message_id FK
        text direction
        text layer
        text rule_code
        text verdict
        numeric score
        uuid matched_pattern_id
        jsonb details
        integer latency_ms
        timestamptz created_at PK
    }
```

**How to read this:** both tables hang off a message and explain something about it. `routing_decisions` answers "why did this reply come from tier T3 and not T4?". Most replies have one row; an escalation adds a second row with a higher `step_no`. `guardrail_events` answers "what did the safety checks do?". It only has rows for verdicts of `mask`, `block` or `escalate`; a plain allow writes nothing, which keeps the table small. `matched_pattern_id` has no `FK` mark because it points at Qdrant (`guardrail_patterns`), not at a table.

### 4.5 AI calls and tools

```mermaid
erDiagram
    messages |o--o{ llm_calls : "is produced by"
    messages ||--o{ tool_calls : "triggers"
    messages ||--o{ pending_actions : "proposes"
    conversations ||--o{ pending_actions : "has"
    pending_actions |o--o{ tool_calls : "is carried out by"
    prompt_templates |o--o{ llm_calls : "shapes"

    llm_calls {
        uuid id PK
        uuid message_id FK
        text purpose
        text model_alias
        text provider
        text provider_model
        uuid prompt_template_id FK
        integer prompt_tokens
        integer completion_tokens
        numeric cost_inr
        integer latency_ms
        integer ttft_ms
        text status
        text error_code
        text trace_id
        timestamptz created_at PK
    }
    tool_calls {
        uuid id PK
        uuid message_id FK
        uuid pending_action_id FK
        text tool_name
        jsonb arguments
        jsonb result_summary
        text status
        text error_code
        integer latency_ms
        timestamptz created_at
    }
    pending_actions {
        uuid id PK
        uuid conversation_id FK
        uuid message_id FK
        text action_type
        jsonb payload
        numeric amount_inr
        text summary
        text status
        timestamptz expires_at
        text idempotency_key UK
        timestamptz confirmed_at
        timestamptz executed_at
        text external_reference
        text failure_reason
        timestamptz created_at
        timestamptz updated_at
    }
```

**How to read this:** these three tables record what the bot *did* on behalf of a reply. `llm_calls` is the cost ledger: one row per model call with tokens, rupees and speed, but no prompt or reply text. `tool_calls` records each call to a commerce system. `pending_actions` is the safety catch for anything that moves money: the bot may *propose* a refund, but the refund runs only after the customer confirms, and the line from `pending_actions` to `tool_calls` shows which tool call carried it out. The link from `messages` to `llm_calls` is "zero or one" on the message side because some model calls have no message at all, for example embedding a policy document.

### 4.6 Handover

```mermaid
erDiagram
    conversations ||--o{ handoffs : "is handed over in"
    users |o--o{ handoffs : "claims as agent"
    messages |o--o{ handoffs : "triggers"

    handoffs {
        uuid id PK
        uuid conversation_id FK
        uuid trigger_message_id FK
        text reason_code
        text priority
        text status
        uuid assigned_agent_id FK
        text summary
        timestamptz queued_at
        timestamptz claimed_at
        timestamptz resolved_at
        text resolution_note
        timestamptz created_at
        timestamptz updated_at
    }
```

**How to read this:** a handover belongs to one conversation, may have been caused by one message, and is claimed by at most one agent (a row in `users` with `role = agent`). The three timestamps tell the story of the wait: `queued_at`, then `claimed_at`, then `resolved_at`. The gap between the first two is what SLO-7 measures (90% picked up within 2 minutes in business hours). The agent's replies are not stored here; they are ordinary rows in `messages` with `role = agent`.

### 4.7 Knowledge

```mermaid
erDiagram
    users ||--o{ documents : "creates"
    users ||--o{ document_versions : "uploads"
    documents ||--o{ document_versions : "has"
    document_versions |o--o| documents : "is current version of"
    documents ||--o{ chunks : "is split into"
    document_versions ||--o{ chunks : "contains"

    documents {
        uuid id PK
        text title
        text doc_type
        text locale
        text status
        uuid current_version_id FK
        uuid created_by FK
        timestamptz archived_at
        timestamptz created_at
        timestamptz updated_at
    }
    document_versions {
        uuid id PK
        uuid document_id FK
        integer version_no
        text storage_uri
        text mime_type
        bigint size_bytes
        text checksum_sha256
        text ingest_status
        text ingest_error
        integer chunk_count
        integer chunks_embedded
        timestamptz effective_from
        uuid uploaded_by FK
        timestamptz indexed_at
        timestamptz created_at
        timestamptz updated_at
    }
    chunks {
        uuid id PK
        uuid document_id FK
        uuid document_version_id FK
        integer chunk_index
        text section_path
        text content
        text content_hash
        integer token_count
        uuid vector_point_id UK
        boolean is_active
        timestamptz deactivated_at
        timestamptz created_at
        timestamptz updated_at
    }
```

**How to read this:** a document is the lasting idea ("Returns policy — electronics"); a document version is one uploaded file of it; a chunk is one searchable piece of about 500 tokens. Two lines join `documents` and `document_versions`: a document *has* many versions, and exactly one of them is its *current* version. `storage_uri` points out of PostgreSQL to the file in the `kb-documents` bucket. `vector_point_id` points out of PostgreSQL to the chunk's vector in Qdrant (section 10). `content_hash` is the fingerprint that lets us skip chunks that did not change when a new version arrives.

### 4.8 Cache

```mermaid
erDiagram
    cache_entries ||--o{ cache_entry_sources : "was built from"
    documents ||--o{ cache_entry_sources : "is a source in"
    chunks ||--o{ cache_entry_sources : "is a source in"
    messages |o--o| cache_entries : "is saved as"

    cache_entries {
        uuid id PK
        text question_normalised
        text question_hash
        text answer
        text intent
        text locale
        uuid vector_point_id UK
        uuid source_message_id FK
        integer hit_count
        timestamptz last_hit_at
        timestamptz expires_at
        timestamptz invalidated_at
        text invalidation_reason
        timestamptz created_at
    }
    cache_entry_sources {
        uuid cache_entry_id PK
        uuid document_id FK
        uuid chunk_id PK
        timestamptz created_at
    }
```

**How to read this:** `cache_entries` holds each saved answer. `cache_entry_sources` is a link table: one row for every chunk an answer was built from. Its key is the pair (`cache_entry_id`, `chunk_id`), and both of those columns are also foreign keys. `document_id` is repeated on the link so that "find every answer built from this document" is one quick lookup. An entry may be used only while `invalidated_at` is empty and `expires_at` is in the future. The matching vector lives in the Qdrant collection `semantic_cache`, found through `vector_point_id`.

### 4.9 Usage and quality

```mermaid
erDiagram
    users ||--o{ usage_daily : "is counted in"
    messages ||--o{ eval_results : "is scored in"

    usage_daily {
        uuid user_id PK
        date usage_date PK
        integer messages
        bigint prompt_tokens
        bigint completion_tokens
        numeric cost_inr
        integer cache_hits
        timestamptz created_at
        timestamptz updated_at
    }
    eval_results {
        uuid id PK
        uuid message_id FK
        text evaluator
        numeric score
        text label
        text explanation
        timestamptz created_at
    }
```

**How to read this:** `usage_daily` has one row per user per day; the pair (`user_id`, `usage_date`) is its key, and `user_id` is also a foreign key to `users`. It is a summary table: everything in it can be recomputed from `messages`. `eval_results` holds quality scores for the 5% of replies that are sampled; one reply can have several rows, one per `evaluator`.

### 4.10 Configuration

```mermaid
erDiagram
    users ||--o{ prompt_templates : "writes"
    users |o--o{ feature_flags : "last changed"
    prompt_templates |o--o{ llm_calls : "shapes"

    prompt_templates {
        uuid id PK
        text name
        integer version
        text purpose
        text body
        text model_alias
        integer max_output_tokens
        numeric temperature
        boolean is_active
        text notes
        uuid created_by FK
        timestamptz created_at
    }
    feature_flags {
        text key PK
        jsonb value
        text value_type
        text description
        uuid updated_by FK
        timestamptz updated_at
        timestamptz created_at
    }
```

**How to read this:** these two tables hold behaviour as data. `prompt_templates` keeps every version of every prompt; a change is a new row, never an edit, and each `llm_calls` row remembers which version it used. `feature_flags` is the only table keyed by a word and not by a UUID: the `key` is the flag's name, such as `cache.semantic.threshold`. Both tables are tiny and are read through a cache, not on every request.

### 4.11 Events and audit

```mermaid
erDiagram
    documents ||--o{ outbox_events : "announces changes in"
    users |o--o{ audit_log : "acts in"

    outbox_events {
        uuid id PK
        text aggregate_type
        uuid aggregate_id
        text event_type
        jsonb payload
        text trace_id
        timestamptz published_at
        timestamptz created_at
    }
    audit_log {
        uuid id PK
        uuid actor_id FK
        text actor_role
        text action
        text target_type
        text target_id
        jsonb details
        text ip_hash
        text trace_id
        timestamptz created_at PK
    }
```

**How to read this:** `outbox_events` is a waiting room for events. A document change always writes a row here, in the same transaction as the change, and `cdc-connector` copies it to Kafka (section 9). The same table also catches any other event that `chat-api` could not hand to Kafka at the time. `aggregate_id` usually holds a document's id but has no `FK` mark, because it can also hold a conversation's or a job's id. `audit_log` is the diary of staff actions: who (`actor_id`, `actor_role`), did what (`action`), to what (`target_type`, `target_id`). It can be added to and read, but never changed.

---

## 5. Keys and indexing strategy

### Keys

- **Identifiers are UUID version 7.** A UUID is a long random-looking identifier. Version 7 starts with the time it was created, so new rows land next to each other at the end of an index, which keeps inserts fast. The application creates the id itself, without asking the database. That lets `chat-api` put the reply's `message_id` in the first streaming event and in the Redis key `stream:{message_id}` before the row is saved.
- **Three tables use natural keys:** `cache_entry_sources` (`cache_entry_id`, `chunk_id`), `usage_daily` (`user_id`, `usage_date`) and `feature_flags` (`key`). In each case the facts themselves identify the row, so a separate id would add nothing.
- **Four partitioned tables add `created_at` to the key** (section 6).
- **Links into `messages` are logical.** Columns named `message_id` hold a message's id, but PostgreSQL does not police the link, because the key of `messages` is a pair. The writer saves a message and its child rows in one transaction, and a nightly check counts any orphan (a child whose message is missing). All other links shown with `FK` are enforced by the database. The dictionary lists the on-delete behaviour of each.

### Indexing principles

An **index** is a sorted lookup list that makes one kind of search fast, at the price of a little extra work on every write. We follow five rules.

1. **Every index serves a named query.** If we cannot name the screen, endpoint or job that needs it, we do not create it.
2. **Work lists get partial indexes.** A partial index covers only some rows, for example only handovers that are still `queued`. The index stays tiny however large the table grows.
3. **Equality first, order last.** In a multi-column index, columns we match exactly come first and the column we sort by comes last, as in (`conversation_id`, `seq`).
4. **Big tables get few indexes.** `messages` and `llm_calls` each take about 3 million new rows a month **(A)**; every extra index slows every insert. Dashboards read from `observability`, not from extra indexes here.
5. **Uniqueness is an index too.** Rules such as "one open handover per conversation" are written as unique partial indexes, so the database enforces them even when two requests race.

### Important indexes and the query each serves

| Table | Index | Columns | Serves |
|---|---|---|---|
| `users` | `ux_users_external_subject` | (`external_subject`) unique | S3: find the user for the login token on every request |
| `users` | `ux_users_commerce_customer_id` | (`commerce_customer_id`) unique, where filled | no two users share one shop customer record |
| `conversations` | `ix_conversations_user_last` | (`user_id`, `last_message_at` descending) | `GET /conversations`: my threads, newest first |
| `conversations` | `ix_conversations_open_idle` | (`last_message_at`) where `status = open` | the job that closes idle threads |
| `messages` | `ix_messages_conversation_seq` | (`conversation_id`, `seq`) | `GET /conversations/{conversation_id}/messages`; the last few turns for a prompt |
| `messages` | `ix_messages_cache_entry` | (`cache_entry_id`) where filled | "which replies did this cached answer serve?" when a bad entry is found |
| `feedback` | `ux_feedback_message_user` | (`message_id`, `user_id`) unique | one rating per reply per customer |
| `feedback` | `ix_feedback_down_created` | (`created_at`) where `rating = down` | review list of thumbs-down replies |
| `routing_decisions` | `ux_routing_decisions_message_step` | (`message_id`, `step_no`) unique | the routing story of one reply, in order |
| `routing_decisions` | `ix_routing_decisions_tier_created` | (`tier`, `created_at`) | tier-mix reports |
| `guardrail_events` | `ix_guardrail_events_message` | (`message_id`) | what the checks did to one message |
| `guardrail_events` | `ix_guardrail_events_rule_created` | (`rule_code`, `created_at`) | which rules fire most |
| `llm_calls` | `ix_llm_calls_message` | (`message_id`) where filled | the model calls behind one reply |
| `llm_calls` | `ix_llm_calls_alias_created` | (`model_alias`, `created_at`) | cost per model per day |
| `llm_calls` | `ix_llm_calls_problem` | (`created_at`) where `status` is not `ok` | list of failures and failovers |
| `tool_calls` | `ix_tool_calls_message` | (`message_id`) | the tool calls behind one reply |
| `tool_calls` | `ix_tool_calls_tool_created` | (`tool_name`, `created_at`) | tool correctness per tool |
| `pending_actions` | `ux_pending_actions_idempotency_key` | (`idempotency_key`) unique | a refund can never be created twice |
| `pending_actions` | `ix_pending_actions_expiry` | (`expires_at`) where `status = awaiting_confirmation` | the job that marks old actions `expired` |
| `handoffs` | `ix_handoffs_queue` | (`queued_at`) where `status = queued` | `GET /agent/handoffs`: the short list of waiting handovers, then sorted most urgent first |
| `handoffs` | `ux_handoffs_open_per_conversation` | (`conversation_id`) unique, where `status` is `queued` or `claimed` | one open handover per conversation |
| `handoffs` | `ix_handoffs_agent_claimed` | (`assigned_agent_id`) where `status = claimed` | "my open cases" for one agent |
| `documents` | `ix_documents_status_type` | (`status`, `doc_type`, `locale`) | `GET /admin/documents` |
| `document_versions` | `ux_document_versions_doc_version` | (`document_id`, `version_no`) unique | the version history of one document |
| `document_versions` | `ix_document_versions_ingest_open` | (`ingest_status`, `created_at`) where not `indexed` | spot versions that are waiting or stuck |
| `chunks` | `ux_chunks_vector_point_id` | (`vector_point_id`) unique | from a Qdrant point back to its row |
| `chunks` | `ux_chunks_doc_hash_active` | (`document_id`, `content_hash`) unique, where active | change detection: "does this text already exist?" |
| `chunks` | `ix_chunks_document_active` | (`document_id`, `chunk_index`) where active | all live chunks of a document, in order |
| `cache_entries` | `ux_cache_entries_scope_hash` | (`locale`, `intent`, `question_hash`) unique, where not invalidated | storing an answer: the same question is never saved twice in one scope |
| `cache_entries` | `ix_cache_entries_expiry` | (`expires_at`) where not invalidated | `GET /admin/cache/stats`; clean-up job |
| `cache_entry_sources` | `ix_cache_entry_sources_document` | (`document_id`) | `invalidate_by_document`: every answer built from a changed document |
| `usage_daily` | `pk_usage_daily` | (`user_id`, `usage_date`) | `GET /me/usage` |
| `usage_daily` | `ix_usage_daily_date` | (`usage_date`) | `GET /admin/usage` |
| `eval_results` | `ix_eval_results_evaluator_created` | (`evaluator`, `created_at`) | quality trend per check |
| `prompt_templates` | `ux_prompt_templates_active` | (`name`) unique, where active | "the prompt in use" for a given name |
| `outbox_events` | `ix_outbox_events_unpublished` | (`created_at`) where `published_at` is empty | events not yet seen on Kafka; raises the "stuck" warning |
| `audit_log` | `ix_audit_log_actor` | (`actor_id`, `created_at` descending) | "what did this person do?" |
| `audit_log` | `ix_audit_log_target` | (`target_type`, `target_id`, `created_at` descending) | "who touched this thing?" |

The complete list, including the smaller indexes, is in the dictionary.

---

## 6. Partitioning

**Partitioning** cuts one large table into smaller pieces that PostgreSQL still treats as one table. We cut four tables by month, using `created_at` **(A)**.

| Table | New rows per month **(A)** | Kept for **(A)** | Monthly pieces online |
|---|---|---|---|
| `messages` | about 3 million | 12 months | 12 plus the current month |
| `llm_calls` | about 3 million | 13 months | 13 plus the current month |
| `guardrail_events` | about 30,000 | 12 months | 12 plus the current month |
| `audit_log` | about 100,000 | 24 months | 24 plus the current month |

Why partition at all, when 3 million rows a month is not huge?

- **Cheap forgetting.** Removing a month of old messages is one quick "drop this piece" command. Without partitions it would be a delete of 3 million rows, which is slow and leaves the table full of holes.
- **Small, warm indexes.** Almost all reads touch the current month. Its index is small enough to stay in memory.
- **Skipping.** A query that says "the last 7 days" only opens the one or two pieces that can contain those days.
- **Room to grow.** If traffic grows tenfold, the design does not change; the pieces just get bigger.

`guardrail_events` and `audit_log` are small today. They are partitioned for the first reason only: each has a firm retention period, and dropping a piece is the cleanest way to honour it.

Rules that come with partitioning:

1. **The key includes `created_at`.** PostgreSQL requires the cutting column in any primary key or unique rule on a partitioned table. The key of these four tables is (`id`, `created_at`). The `id` is still unique in practice because a UUID version 7 is generated once.
2. **Uniqueness of (`conversation_id`, `seq`) is kept by the writer.** It cannot be a database rule across pieces. The writer locks the conversation row, adds one to `conversations.message_count` and uses that as `seq`.
3. **Pieces are created ahead of time.** A scheduled job in `async-worker` keeps three future months ready **(A)**. Each table also has a catch-all default piece, and an alert fires if any row ever lands in it.
4. **Pieces are named by month**, for example `messages_2026_03`.
5. **Old pieces are detached, then dropped.** The clean-up job first removes child rows in non-partitioned tables that point at the month's messages (`routing_decisions`, `tool_calls`, `feedback`, `eval_results`), then drops the piece.

Expected size **(A)**: `messages` about 3 GB a month including indexes, `llm_calls` about 1 GB a month. With retention applied, the whole database stays under 100 GB in the first year.

---

## 7. Data lifecycle and retention

We keep data only as long as it has a use. All periods below are starting assumptions **(A)** for the business and its legal advisers to confirm.

| Data | Where | Kept for **(A)** | How it is removed |
|---|---|---|---|
| Messages | `messages` | 12 months | monthly partition dropped |
| Routing decisions, tool calls, feedback, quality scores | `routing_decisions`, `tool_calls`, `feedback`, `eval_results` | 12 months, the same as the messages they describe | nightly batch delete by `created_at`, before the message partition is dropped |
| Guardrail events | `guardrail_events` | 12 months | monthly partition dropped |
| AI call records | `llm_calls` | 13 months, so any month can be compared with the same month a year earlier. In its last month a row outlives the message it points at; the cost record is still valid on its own. | monthly partition dropped |
| Audit log | `audit_log` | 24 months | monthly partition dropped |
| Conversations | `conversations` | until 12 months after `last_message_at` | nightly delete; handovers and pending actions of the conversation go with it |
| Handovers, pending actions | `handoffs`, `pending_actions` | as long as their conversation | deleted together with the conversation |
| Daily usage | `usage_daily` | 24 months | nightly batch delete |
| Cache entries | `cache_entries`, `cache_entry_sources`, Qdrant `semantic_cache` | until expiry (24 hours) or invalidation, whichever comes first | the Qdrant point is deleted at once on invalidation and hourly after expiry; the PostgreSQL row is deleted 7 days later, which leaves time to investigate a bad answer |
| Chunks in use | `chunks`, Qdrant `kb_chunks` | as long as the document's current version contains them | — |
| Chunks no longer in use | `chunks`, Qdrant `kb_chunks` | 30 days after `deactivated_at`, as a safety net for rolling back | row and point deleted together |
| Documents and versions | `documents`, `document_versions`, bucket `kb-documents` | active documents: kept. Archived documents: 24 months after `archived_at`, so we can show what a policy said when an old answer was given | row and file deleted together |
| Outbox events | `outbox_events` | 7 days after `published_at` | nightly batch delete |
| Settings | `plans`, `prompt_templates`, `feature_flags` | kept; they are tiny and are our change history | — |
| Users | `users` | while the account exists | on an erasure request the personal columns are emptied and `status` becomes `deleted`, within 30 days |
| Short-lived keys | Redis | 30 seconds to 35 days, as listed in the canonical reference | Redis deletes each key when its time is up |
| Events | Kafka topics | 7 days; dead-letter topics 14 days | Kafka deletes old events itself |
| Transcript exports | bucket `exports` | 7 days | bucket lifecycle rule |
| Logs and traces | `observability`, outside our five stores | 30 days | removed by the observability tools |
| Database backups | daily snapshots | 35 days | removed by the managed database service |

Life of one record, using Priya's question:

1. **Created** at S11 as two rows in the current month's piece of `messages`.
2. **Used** for a few minutes as conversation context, then occasionally when Priya reopens the thread.
3. **Summarised** into `usage_daily` within about a minute.
4. **Cached**: her answer serves other customers for up to 24 hours, or until the returns policy changes.
5. **Aged out**: 12 months later the monthly piece holding her messages is dropped.

Erasure on request: when a customer asks us to delete their chat data, a platform admin places a job on the `jobs.async` topic. `async-worker` then deletes the customer's conversations (messages, handovers and pending actions go with them), deletes the child rows that point at those messages, removes any transcripts in the `exports` bucket, empties the personal columns of the `users` row and sets `users.status` to `deleted`. The action is written to `audit_log` with the user's id and no chat content. The job finishes within 30 days of the request **(A)**. Copies inside database backups disappear when those backups age out after 35 days.

---

## 8. Personal-data map

**Personal data** is anything that can identify a person or is about an identifiable person. SLO-5 allows zero leaks of personal data in replies or logs, so we need to know exactly where it can sit.

Three design choices keep this map short:

- **We store as little as possible.** No email, phone number, address, card number or password is stored anywhere in our five stores.
- **We mask before we store or send.** The input guardrail (S4) replaces personal data in message text with placeholders such as `[CARD_NUMBER]` or `[PHONE]` **(A)** before any model sees the text and before any row or log line is written (ADR-021).
- **Events and vectors carry no words.** Kafka events hold ids and numbers. Qdrant payloads hold ids and labels.

| Where | Column or key | What it may hold | How it is protected | Who can read it |
|---|---|---|---|---|
| `users` | `external_subject` | login identifier | meaningless outside `identity` | `chat-api` only |
| `users` | `commerce_customer_id` | shop customer number | sent only to commerce systems, only for the signed-in customer | `chat-api`; agents see it on a claimed handover |
| `users` | `display_name` | first name | emptied on erasure | the customer; an agent on a claimed handover |
| `messages` | `content` | whatever the customer typed, after masking; may still contain personal details written in free words | masked at S4; encrypted at rest; never copied to logs or events | the customer (own threads only); an agent (handed-over threads only); `async-worker` for sampled quality checks |
| `tool_calls` | `arguments`, `result_summary` | order numbers; a short result such as an order status | only a summary of the result is kept, never the full response | platform admins when investigating a fault |
| `pending_actions` | `payload`, `summary`, `amount_inr`, `external_reference` | order number, refund amount, refund reference | deleted with the conversation | the customer; an agent on a claimed handover |
| `handoffs` | `summary`, `resolution_note` | a summary of the conversation; the agent's note | written from masked text | agents; platform admins |
| `cache_entries` | `question_normalised`, `answer` | must hold **no** personal data | an answer is stored only if the intent is cacheable, no tool was used, it passed S9 and it contains no personal data | any customer may receive it; that is why the rule is strict |
| `guardrail_events` | `details` | the *kind* of data that was masked, never the value | by construction | platform admins |
| `eval_results` | `explanation` | a sentence about a reply | written from masked text | platform admins |
| `audit_log` | `actor_id`, `ip_hash`, `details` | which staff member acted; a scrambled network address | append-only; the address itself is never stored | platform admins |
| `llm_calls`, `routing_decisions`, `usage_daily` | — | numbers and codes only | — | platform admins |
| Redis | `rl:user`, `quota:day`, `quota:month` keys | our own user id in the key name | ids mean nothing outside our system; keys expire | `api-gateway`, `chat-api` |
| Redis | `rl:ip:{ip_hash}` | a scrambled network address | one-way scramble; expires in 60 seconds | `api-gateway` |
| Redis | `stream:{message_id}` | state of a reply in progress | expires in 10 minutes | `chat-api` |
| Qdrant | `kb_chunks`, `guardrail_patterns` | company text only | — | `chat-api`, `ingestion-worker` |
| Qdrant | `semantic_cache` | vectors of questions that passed the no-personal-data rule | same rule as `cache_entries` | `chat-api`, `async-worker` |
| Kafka | all topics | ids, codes, numbers | no message text in any event | the consuming workers |
| Object storage | `exports` | conversation transcripts (masked text) | private bucket; link valid for a short time; files deleted after 7 days | the customer who asked; `async-worker` |
| Object storage | `kb-documents` | company policy files | — | knowledge admins; `ingestion-worker` |

Access rules in one place:

- A **customer** reads only rows that belong to their own `user_id`. The `api` module adds that filter to every query; the id comes from the login token, never from the request body.
- An **agent** reads a conversation only while a handover for it exists, and each read is written to `audit_log` (`action = conversation.read`).
- A **knowledge admin** reads and writes the knowledge domain only. They cannot read conversations.
- A **platform admin** reads totals and settings. Reading an individual conversation is not part of the role.
- **Model providers** receive only masked text, and only through `model-gateway`.

Masking is very good but not perfect: a customer can describe themselves in words no pattern catches. That is why `messages.content` is still treated as personal data, with strict read rules and a 12-month life, even though it has been masked. Controls such as encryption and network isolation are described in [11-security-architecture.md](11-security-architecture.md).

---

## 9. Consistency rules

Data spread over five stores cannot all change in the same instant. This section says which changes are **transactional** (all or nothing, immediately) and which are **eventually consistent** (the copies agree after a short delay, usually seconds).

### Transactional: one PostgreSQL transaction

| What | Rows changed together | Why it must be all-or-nothing |
|---|---|---|
| Saving a turn (S11) | the customer's message and the reply in `messages`; their `routing_decisions`, `guardrail_events`, `llm_calls` and `tool_calls`; `message_count` and `last_message_at` on `conversations` | a reply without its cost, or a cost without its reply, would make every report wrong |
| Uploading a document version | a `document_versions` row, the `documents` row and an `outbox_events` row | the change and its announcement must not be separated (see the outbox pattern below) |
| Opening a handover | a `handoffs` row with `status = queued` and `conversations.status = handed_off` | the bot must stop answering at the same moment the queue entry appears |
| Claiming a handover | `handoffs.status` from `queued` to `claimed`, with the agent's id | two agents may click at once; the update only succeeds while the status is still `queued`, so exactly one wins |
| Confirming an action | `pending_actions.status` from `awaiting_confirmation` to `confirmed` | the update only succeeds while the status is still `awaiting_confirmation` and `expires_at` is in the future; a second click gets `409 conflict` |
| Changing a flag | the `feature_flags` row and an `audit_log` row | every setting change must be traceable to a person |

A turn that stops at the input guardrail is saved the same way: the masked customer message and its `guardrail_events` row are written together, with no reply row.

### Exactly-once effects across systems

A refund touches a system we do not own, so a database transaction cannot cover it. We use an **idempotency key**: a one-time code that makes "do it twice" behave like "do it once".

1. When the bot proposes a refund it writes a `pending_actions` row with a fresh `idempotency_key`.
2. When the customer confirms, the status changes to `confirmed` in a transaction (see above).
3. `chat-api` calls the Payments and Refunds Service with that key.
4. On success the row becomes `executed` and stores the `external_reference`. On failure it becomes `failed`.
5. If the call times out and is retried, the refund system sees the same key and returns the first result. The customer is never paid twice.

### The outbox pattern in plain words

The problem: when an admin uploads a new returns policy we must do two things, save the new version in PostgreSQL and tell `ingestion-worker` through Kafka. They are two different systems. If we save first and the program crashes before it tells Kafka, the policy is saved but never indexed, and the bot keeps giving the old answer. If we tell Kafka first and the save fails, the worker goes looking for a version that does not exist.

The fix: do not talk to Kafka at all during the upload. Write a note instead.

1. In **one transaction** we write the `document_versions` row and a row in `outbox_events` that says "document D has a new version". Either both rows exist or neither does.
2. `cdc-connector` reads the database's own diary of changes (the write-ahead log). When it sees the new outbox row it publishes it to the topic `kb.document.changed`. If the connector is down it carries on from where it stopped when it comes back. Nothing is skipped.
3. `ingestion-worker` receives the event. Its first act is to fill `outbox_events.published_at` on the row whose `id` matches the event's `event_id`. That is our proof of delivery. Then it does the indexing.
4. If the same event arrives twice (this can happen after a restart), the worker recognises the `event_id` and the unchanged chunk hashes, and does no harm.

A row in `outbox_events` whose `published_at` stays empty for more than two minutes raises a warning **(A)**, because SLO-6 gives us only 5 minutes to make a changed policy live.

Document changes are the only events that *always* go through the outbox. The other events `chat-api` produces (`chat.message.completed`, `handoff.requested`, `handoff.updated`, `jobs.async`, and `cache.invalidate` from the admin API) are normally published straight to Kafka after the transaction commits, because that is faster and simpler. They have two safety nets:

- **The outbox as a fallback.** If Kafka does not answer within 1 second, `chat-api` writes the event to `outbox_events` instead. `cdc-connector` publishes it when Kafka is back, and `async-worker` stamps `published_at` when it receives it.
- **PostgreSQL as the truth.** Even an event that is lost altogether (for example, the program stops between the commit and the publish) does no lasting harm: usage is recomputed from `messages` every night, and the handover queue is read from the `handoffs` table, not from the event.

### Eventually consistent: copies that catch up

| Copy | Source of truth | Usual delay | What keeps it honest |
|---|---|---|---|
| Qdrant `kb_chunks` | `chunks` | seconds | the write order in section 10; a nightly comparison of ids in both directions |
| Qdrant `semantic_cache` | `cache_entries` | under a second | PostgreSQL is checked before a cached answer is used: the row must be live |
| Cached answers after a policy change | `documents` and `chunks` | within 5 minutes (SLO-6) | `cache.invalidate` events; and every entry dies after 24 hours whatever happens |
| Redis `quota:day`, `quota:month` | token columns on `messages` | milliseconds | counters are increased right after the turn is saved; if a key is lost it is rebuilt from PostgreSQL |
| Redis `spend:day` | `llm_calls.cost_inr` | milliseconds | rebuilt from today's `llm_calls` if lost |
| `usage_daily` | `messages` | seconds to a minute | each event makes `async-worker` *recompute* the user's day, so a repeated event changes nothing; a nightly job recomputes yesterday for everyone |
| Redis `flags:snapshot` | `feature_flags` | up to 30 seconds | the key expires every 30 seconds and is read again |
| `agent-console` queue view | `handoffs` | about a second | the live feed is only a hint to refresh; the list itself is read from PostgreSQL |

Three rules sum this up:

1. **PostgreSQL wins.** When a copy and PostgreSQL disagree, the copy is wrong and is repaired.
2. **Consumers are idempotent.** Every Kafka consumer can receive an event twice without harm. Events carry an `event_id` for this purpose.
3. **Staleness is bounded and stated.** Each copy has a known worst-case delay, written in the table above.

---

## 10. How Qdrant points map to rows

Qdrant stores **points**. A point is one vector plus an id plus a small payload (a JSON note used for filtering). Two of our tables have a twin in Qdrant, and the column `vector_point_id` is the bridge.

| PostgreSQL row | Bridge column | Qdrant collection | Point id | Payload field that points back |
|---|---|---|---|---|
| `chunks` | `chunks.vector_point_id` | `kb_chunks` | equal to `vector_point_id` | `chunk_id` = `chunks.id` |
| `cache_entries` | `cache_entries.vector_point_id` | `semantic_cache` | equal to `vector_point_id` | `cache_entry_id` = `cache_entries.id` |

The third collection, `guardrail_patterns`, has no table. Its phrases are kept as a reviewed file in the source code repository and loaded at deployment **(A)**. A guardrail hit records the matching `pattern_id` in `guardrail_events.matched_pattern_id`.

**Who holds what.** PostgreSQL holds the words: `chunks.content` and `cache_entries.answer`. Qdrant holds the vector and just enough payload to filter (`locale`, `is_active`, `expires_at`). A search is therefore two steps:

1. Ask Qdrant for the nearest points that pass the filter. It returns point ids, payloads and similarity scores.
2. Use `chunk_id` (or `cache_entry_id`) from the payload to read the text from PostgreSQL. In this step PostgreSQL has the last word: a chunk whose row is not active, or a cache entry that is not live, is dropped even if Qdrant returned it.

For Priya's question, step 1 returns 5 points from `kb_chunks`; step 2 reads 5 rows from `chunks` in a single query by id.

**Why `vector_point_id` is a separate column and not simply the row's `id`.** A vector depends on the embedding model that made it. If we ever change the model behind `embed-default`, every chunk needs a new vector in a new collection. With a separate column we can create the new points beside the old ones, check them, and switch over by updating one column.

**Write order for a new document version.** Two stores cannot be changed in one transaction, so the order of the steps is what keeps customers from ever seeing a half-updated document.

1. PostgreSQL: insert the new and changed chunk rows with `is_active = false`. Each row already has its `vector_point_id`.
2. Qdrant: upsert (insert or replace) the new points with payload `is_active = false`.
3. PostgreSQL, one transaction: switch the new chunks to `is_active = true`; switch the chunks that disappeared to `is_active = false` and fill `deactivated_at`; move unchanged chunks forward to the new `document_version_id`; set `document_versions.ingest_status = indexed`; set `documents.current_version_id`.
4. Qdrant: update the payloads to match (`is_active` and `document_version_id`).
5. Kafka: publish `kb.index.completed` and `cache.invalidate`.

If the worker stops between any two steps, Kafka delivers the event again and the worker starts over. Every step is safe to repeat. Between steps 3 and 4 the payloads lag behind for a moment; step 2 of the search (PostgreSQL has the last word) covers that gap.

**Repair.** A nightly job in `async-worker` compares ids in both directions. A point with no row is deleted. An active row with no point is embedded again. Because all text is in PostgreSQL, a whole collection can be rebuilt from scratch: `kb_chunks` by embedding every active chunk again, `semantic_cache` by simply starting empty.

---

## 11. Backup and recovery

The recovery targets are fixed in the canonical reference **(A)**:

- **RPO, recovery point objective: lose at most 15 minutes of data.** After the worst failure, the data we get back is at most 15 minutes old.
- **RTO, recovery time objective: back in service within 1 hour.**

Only PostgreSQL holds data that cannot be rebuilt, so it gets the strongest protection. Everything else is protected against ordinary failures by keeping copies in more than one availability zone, and against total loss by being rebuildable.

| Store | Everyday protection | If one zone fails | If the store is lost completely | Data lost at worst |
|---|---|---|---|---|
| PostgreSQL | a standby copy in a second zone; daily snapshots kept 35 days **(A)**; point-in-time recovery from a continuous archive of the change log, which is never more than 5 minutes behind **(A)** | the managed service switches to the standby in a few minutes; committed data is kept | restore the latest snapshot and replay the change log up to a chosen minute | at most 15 minutes (the RPO) |
| Redis | replicas in the other zones **(A)** | a replica takes over | start empty; speed-limit buckets refill, quota and spend counters are rebuilt from `messages`, `usage_daily` and `llm_calls`, flags are read again | replies that were mid-stream; those customers see "please try again" |
| Qdrant | each collection stored on more than one node **(A)**; a daily snapshot to object storage **(A)** | the remaining nodes keep serving | restore the snapshot, or rebuild: `kb_chunks` from `chunks`, `guardrail_patterns` from the repository, `semantic_cache` from empty | nothing permanent; the cache warms up again over a day |
| Kafka | three brokers in three zones, every event stored three times **(A)** | the other brokers keep serving | recreate the topics; publish again any outbox row with an empty `published_at`; nightly jobs recompute usage | background work in flight; it is recomputed |
| Object storage | stored across zones by the cloud provider; versioning on for `kb-documents`; both buckets copied to a second region in India **(A)** | no effect | not expected; an overwritten or deleted file is recovered from its earlier version | nothing |

Recovery order after a major failure, with the clock starting at zero:

1. **PostgreSQL** is restored first, because everything else is rebuilt from it. This is the long step, and at our size (under 100 GB) it fits well inside the hour **(A)**.
2. **Redis** and **Kafka** start empty and need no restore.
3. **Qdrant** is restored from its snapshot. If the snapshot is unusable, `ingestion-worker` rebuilds `kb_chunks` from the `chunks` table.
4. **Workers** (`ingestion-worker`, `async-worker`, `cdc-connector`) start and catch up.
5. **`chat-api`** starts, `GET /readyz` turns green, and `api-gateway` lets customers in.

While Qdrant is still being rebuilt the system can open in a reduced mode: greetings (T0), order tracking (T1) and handover (T5) work normally, and for policy questions the bot says it does not know and offers a person. Nothing wrong is ever answered from a half-built index.

We prove this works by practising it: a full restore into the `staging` environment every quarter **(A)**, timed against the 1-hour target.

One side effect to remember: data erased on a customer's request can still sit inside snapshots for up to 35 days, until those snapshots age out. If a snapshot is ever restored, the erasure jobs of the last 35 days are run again before the database is opened to traffic.

---

## Related documents

- [00-index.md](00-index.md) — the map of the whole package
- [_canonical-reference.md](_canonical-reference.md) — the fixed names, values and numbers used here
- [01-vision-and-scope.md](01-vision-and-scope.md) — what the chatbot must do and for whom
- [02-hld-high-level-design.md](02-hld-high-level-design.md) — the services that own and use these stores
- [03-lld-low-level-design.md](03-lld-low-level-design.md) — the modules that read and write each table
- [05-database-schema-dictionary.md](05-database-schema-dictionary.md) — every column, type, default, constraint and index; Qdrant, Redis and Kafka shapes
- [06-api-specification.md](06-api-specification.md) — the endpoints named in the index table
- [07-data-flow-diagrams.md](07-data-flow-diagrams.md) — how data moves between the stores
- [08-sequence-diagrams.md](08-sequence-diagrams.md) — the order of reads and writes, step by step
- [09-traffic-management-and-capacity.md](09-traffic-management-and-capacity.md) — the load figures behind the growth estimates
- [10-ai-ml-architecture.md](10-ai-ml-architecture.md) — retrieval, caching and evaluation in depth
- [11-security-architecture.md](11-security-architecture.md) — encryption, access control and masking
- [13-deployment-and-infrastructure.md](13-deployment-and-infrastructure.md) — where the stores run and how they are operated
- [14-non-functional-requirements.md](14-non-functional-requirements.md) — the targets this design must meet
- [16-architecture-decision-records.md](16-architecture-decision-records.md) — ADR-007, ADR-008, ADR-009, ADR-015, ADR-016, ADR-017 and ADR-021
- [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) — the architecture diagrams in one place
