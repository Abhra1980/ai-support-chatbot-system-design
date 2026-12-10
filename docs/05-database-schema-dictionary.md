# 05 · Database Schema Dictionary

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** this is the dictionary of our data. It lists every table we keep in PostgreSQL, every column in each table, what the column means and which values it may hold. It also shows the shape of the data we keep outside PostgreSQL: the search vectors in Qdrant, the short-lived keys in Redis and the events on Kafka. When someone asks "where is this stored and what does it look like?", the answer is on this page.

## Contents

1. [How to read this dictionary](#1-how-to-read-this-dictionary)
2. [Conventions](#2-conventions)
3. [Overview of all tables](#3-overview-of-all-tables)
4. [Identity and plans](#4-identity-and-plans) — `plans`, `users`
5. [Conversations](#5-conversations) — `conversations`, `messages`, `feedback`
6. [Routing and safety](#6-routing-and-safety) — `routing_decisions`, `guardrail_events`
7. [AI calls and tools](#7-ai-calls-and-tools) — `llm_calls`, `tool_calls`, `pending_actions`
8. [Handover](#8-handover) — `handoffs`
9. [Knowledge](#9-knowledge) — `documents`, `document_versions`, `chunks`
10. [Cache](#10-cache) — `cache_entries`, `cache_entry_sources`
11. [Usage and quality](#11-usage-and-quality) — `usage_daily`, `eval_results`
12. [Configuration](#12-configuration) — `prompt_templates`, `feature_flags`
13. [Events and audit](#13-events-and-audit) — `outbox_events`, `audit_log`
14. [CREATE TABLE examples](#14-create-table-examples)
15. [Qdrant payload schemas](#15-qdrant-payload-schemas)
16. [Redis key dictionary](#16-redis-key-dictionary)
17. [Kafka event schemas](#17-kafka-event-schemas)
18. [How tables connect to the other stores](#18-how-tables-connect-to-the-other-stores)
19. [Related documents](#related-documents)

---

## 1. How to read this dictionary

Every table has the same five-column layout.

| Heading | Meaning |
|---|---|
| Column | the name of the field |
| Type | the kind of value PostgreSQL stores (see the type list in section 2) |
| Null | `yes` means the column may be empty; `no` means a value is always required |
| Default | the value PostgreSQL fills in when the writer gives none; `—` means there is no default |
| Description | what the value means in plain words |

Below each table we list five kinds of rule. Here is what each word means.

| Word | Plain meaning |
|---|---|
| Primary key | the column (or columns) that identifies exactly one row |
| Foreign key | a column that points at a row in another table; the database refuses a pointer to a row that does not exist |
| On-delete behaviour | what happens to the pointing row when the row it points at is deleted: `RESTRICT` refuses the delete, `CASCADE` deletes the pointing row too, `SET NULL` empties the pointer |
| Unique constraint | a rule that no two rows may share the same value |
| Check constraint | a rule every row must pass, for example "the status is one of these four words" |
| Index | a sorted lookup list that makes one kind of search fast, like the index at the back of a book |

All 22 tables live in the PostgreSQL schema `app`. A schema is simply a named folder inside the database. The tables appear in the same domain order as in [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md), and the two documents agree column for column.

The [canonical reference](_canonical-reference.md) fixes the key columns and the allowed values. This dictionary completes the column list. Values that we chose here and that the business must confirm are marked **(A)**.

---

## 2. Conventions

### Names

| Thing | Rule | Example |
|---|---|---|
| Table | plural, lower_snake_case | `document_versions` |
| Column | lower_snake_case | `last_message_at` |
| Own identifier | `id` | `messages.id` |
| Pointer to another table | singular table name plus `_id` | `conversation_id` |
| Moment in time | ends in `_at` | `claimed_at` |
| Duration | ends in `_ms` (milliseconds) | `latency_ms` |
| Money | ends in `_inr` (rupees) | `cost_inr` |
| Yes-or-no about the row's state | starts with `is_` | `is_active` |
| Yes-or-no about something that happened | plain past fact | `cache_hit`, `pii_masked` |
| Primary key constraint | `pk_<table>` | `pk_messages` |
| Foreign key constraint | `fk_<table>_<column>` | `fk_messages_conversation_id` |
| Unique index or constraint | `ux_<table>_<what>` | `ux_users_external_subject` |
| Check constraint | `ck_<table>_<what>` | `ck_handoffs_status` |
| Ordinary index | `ix_<table>_<what>` | `ix_messages_conversation_seq` |

### Types

| Type | Used for | Note |
|---|---|---|
| `uuid` | identifiers | UUID version 7. The first part of the value is the time it was made, so new rows sort after old rows. The application creates the value, not the database, so there is no default. |
| `timestamptz` | every moment in time | "timestamp with time zone", always stored in UTC |
| `date` | a calendar day | used only in `usage_daily.usage_date`; the day is counted in UTC **(A)** |
| `text` | words and short codes | a list of allowed values is enforced with a check constraint, not with a database enum type, so adding a value is a small change |
| `integer`, `smallint`, `bigint` | whole numbers | tokens, counts, milliseconds |
| `numeric(12,4)` | money in rupees | exact decimal with 4 places, so ₹0.0450 is stored exactly |
| `numeric(4,3)` | a score from 0.000 to 1.000 | confidence, similarity, quality scores |
| `numeric(3,2)` | a small setting such as 0.20 | used once, in `prompt_templates.temperature` |
| `boolean` | yes or no | |
| `jsonb` | small structured data whose shape varies | stored as JSON; PostgreSQL can search inside it |

### Rules that apply to every table

- Every table has `created_at timestamptz NOT NULL DEFAULT now()`.
- Tables whose rows change after they are written also have `updated_at`, kept current by a small database trigger. Tables that are append-only (rows are written once and never changed) do not have it.
- Nineteen tables are identified by an `id` of type UUID version 7. Three small tables use a natural key because the facts themselves identify the row: `cache_entry_sources`, `usage_daily` and `feature_flags`.
- Message text is stored only after personal data is masked. Masking replaces a value such as a card number with a placeholder such as `[CARD_NUMBER]` **(A)**.
- Locale values are `en-IN` (English) and `hi-IN` (Hindi) **(A)**.

### The intent list

Several columns hold an intent. Wherever this dictionary says "one of the 16 intents", the allowed values are: `greeting`, `thanks`, `goodbye`, `order_status`, `order_history`, `product_price`, `policy_question`, `how_to`, `return_eligibility`, `refund_request`, `refund_complex`, `cancel_order`, `dispute`, `human_request`, `complaint`, `out_of_scope`.

### The model alias list

Wherever this dictionary says "one of the 5 model aliases", the allowed values are: `small-fast`, `large-smart`, `large-smart-fallback`, `small-fast-fallback`, `embed-default`.

### Partitioned tables and their keys

Four tables grow fast and are cut into one piece per month. Each piece is called a partition. The four are `messages`, `llm_calls`, `guardrail_events` and `audit_log` **(A)**.

PostgreSQL has a rule for such tables: a primary key must contain the column the table is cut by. We cut by `created_at`, so the declared primary key of these four tables is the pair (`id`, `created_at`). The `id` alone is still unique in practice, because a UUID version 7 is generated once and never reused.

### Enforced links and logical links

Most foreign keys in this dictionary are **enforced**: PostgreSQL itself refuses a pointer to a missing row.

Pointers *into* `messages` are different. Because the key of `messages` is the pair (`id`, `created_at`), another table cannot declare a normal foreign key on `message_id` alone. A declared key would also block the monthly clean-up, where we drop a whole old partition at once. So every `message_id` column is a **logical link**: it holds the id, the writer saves parent and child in the same transaction, and a nightly check counts any pointer whose message is missing. Logical links are marked "logical" in the foreign key lists below.

### Which message does `message_id` point to?

One turn is one customer message plus the reply. The id of the reply is created at the start of the turn, so every record made while building the reply can carry it.

| Table | `message_id` points to |
|---|---|
| `routing_decisions`, `tool_calls`, `pending_actions`, `feedback`, `eval_results` | the assistant reply |
| `guardrail_events` | the message that was checked: the customer's message when `direction = input`, the assistant reply when `direction = output` |
| `llm_calls` | the assistant reply; the customer's message if the turn stopped at the input guardrail and no reply exists; empty for calls outside a conversation, such as embedding a document |

---

## 3. Overview of all tables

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

**How to read this:** each box is one of the 22 tables. A line joins two tables that are linked. The end with two short bars (`||`) is the "one" side; the end with a circle and a fork (`o{`) is the "zero or many" side; a circle and a bar (`|o`) means "zero or one". So `users ||--o{ conversations` reads "one user starts zero or many conversations". Two tables sit in the middle of almost everything: `users` (who) and `messages` (what was said). Follow the lines out from `messages` and you find every fact we keep about a reply.

---

## 4. Identity and plans

### 4.1 `plans`

Holds each usage plan and its limits, so that a limit is a row we can change and not a number buried in code.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the plan. |
| `code` | `text` | no | — | Short stable name used in code and reports, for example `standard`. |
| `name` | `text` | no | — | Name shown in admin screens, for example "Standard". |
| `messages_per_minute` | `integer` | no | `10` | Speed limit: how many messages one user may send per minute. Applied at `api-gateway` (S2). |
| `daily_token_limit` | `integer` | no | `20000` | Tokens one user may spend per day. Checked by the `quota` module (S3). |
| `monthly_token_limit` | `integer` | no | `300000` | Tokens one user may spend per month (3,00,000 on the `standard` plan). |
| `max_message_chars` | `integer` | no | `2000` | Longest message a customer may send, in characters. |
| `max_reply_tokens` | `integer` | no | `600` | Longest reply the bot may write, in tokens. |
| `is_default` | `boolean` | no | `false` | True for the plan given to every new user. |
| `is_active` | `boolean` | no | `true` | False retires a plan without deleting it. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_plans` on (`id`).
- **Foreign keys:** none.
- **Unique constraints:** `ux_plans_code` on (`code`). `ux_plans_default` on (`is_default`) for rows where `is_default = true`, which allows at most one default plan.
- **Check constraints:** `ck_plans_limits`: `messages_per_minute > 0`, `daily_token_limit > 0`, `monthly_token_limit >= daily_token_limit`, `max_message_chars > 0`, `max_reply_tokens > 0`.
- **Indexes:** only the key and the two unique indexes. The table holds a handful of rows.

The seed row is the `standard` plan with the defaults shown above **(A)**.

### 4.2 `users`

One row per signed-in person, customer or staff, tying the login from `identity` to a role, a plan and (for customers) a commerce customer number.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Our own identifier of the person. Used in every other table. |
| `external_subject` | `text` | no | — | The subject value (`sub`) inside the access token issued by `identity`. This is how we recognise the person on each request. Personal data (identifier). |
| `commerce_customer_id` | `text` | yes | — | The customer's ID in the commerce systems. Tools always send this ID to the order, price and refund systems; the model cannot choose another one. Empty for staff. Personal data (identifier). |
| `role` | `text` | no | `'customer'` | What the person may do. |
| `plan_id` | `uuid` | no | — | The plan whose limits apply. |
| `locale` | `text` | no | `'en-IN'` | Preferred language. |
| `display_name` | `text` | yes | — | First name used in greetings and in the agent console. Personal data. |
| `status` | `text` | no | `'active'` | `active`, `blocked` (may not chat; checked at S3) or `deleted` (erased on request) **(A)**. |
| `last_seen_at` | `timestamptz` | yes | — | Last time the person made a request. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written (first sign-in). |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_users` on (`id`).
- **Foreign keys:** `fk_users_plan_id`: `plan_id` → `plans.id`, on delete `RESTRICT`.
- **Unique constraints:** `ux_users_external_subject` on (`external_subject`). `ux_users_commerce_customer_id` on (`commerce_customer_id`) for rows where it is not empty.
- **Check constraints:** `ck_users_role`: `role` is one of `customer`, `agent`, `knowledge_admin`, `platform_admin`. `ck_users_status`: `status` is one of `active`, `blocked`, `deleted`. `ck_users_locale`: `locale` is one of `en-IN`, `hi-IN`. `ck_users_customer_id`: a row with `role = customer` and `status` other than `deleted` must have a `commerce_customer_id`.
- **Indexes:** `ix_users_plan_id` on (`plan_id`). `ix_users_staff` on (`role`) for rows where `role` is not `customer`, to list agents and admins quickly.

We deliberately store no email address, phone number, postal address or password here. Passwords stay in `identity`. Contact details stay in the commerce systems. User rows are never hard-deleted: an erasure request empties the personal columns and sets `status = deleted`.

---

## 5. Conversations

### 5.1 `conversations`

One row per chat thread between a customer and the bot (and, after a handover, a human agent).

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the thread. Appears in the API path as `conversation_id`. |
| `user_id` | `uuid` | no | — | The customer who owns the thread. Only this person may read it. |
| `channel` | `text` | no | `'web'` | Where the chat window was opened: `web` (the shop website) or `mobile_app` (the shop's mobile app) **(A)**. |
| `status` | `text` | no | `'open'` | `open`, `handed_off` (a human agent has it) or `closed`. |
| `locale` | `text` | no | — | Language of the thread, copied from the user when the thread starts. |
| `message_count` | `integer` | no | `0` | How many messages the thread holds. The writer locks this row, adds one and uses the result as the next `messages.seq`. |
| `started_at` | `timestamptz` | no | `now()` | When the customer opened the thread. |
| `last_message_at` | `timestamptz` | yes | — | When the newest message was saved. Sorts the conversation list. |
| `closed_at` | `timestamptz` | yes | — | When the thread was closed. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_conversations` on (`id`).
- **Foreign keys:** `fk_conversations_user_id`: `user_id` → `users.id`, on delete `RESTRICT`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_conversations_status`: `status` is one of `open`, `handed_off`, `closed`. `ck_conversations_channel`: `channel` is one of `web`, `mobile_app`. `ck_conversations_locale`: `locale` is one of `en-IN`, `hi-IN`. `ck_conversations_closed`: `closed_at` is filled exactly when `status = closed`. `ck_conversations_count`: `message_count >= 0`.
- **Indexes:** `ix_conversations_user_last` on (`user_id`, `last_message_at` descending) for "list my conversations". `ix_conversations_open_idle` on (`last_message_at`) for rows where `status = open`, used by the job that closes idle threads.

### 5.2 `messages`

Every message of every thread, in order, with the facts about how each reply was produced. Partitioned by month on `created_at`.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the message. For a reply it is created at the start of the turn and sent to the screen in the `meta` event. |
| `conversation_id` | `uuid` | no | — | The thread this message belongs to. |
| `seq` | `integer` | no | — | Position inside the thread, starting at 1. |
| `role` | `text` | no | — | Who is speaking: `user` (the customer), `assistant` (the bot), `agent` (a human agent) or `system` (a notice such as "an agent has joined"). |
| `sender_user_id` | `uuid` | yes | — | The person who wrote it: the customer for `user`, the staff member for `agent`. Empty for `assistant` and `system`. |
| `content` | `text` | no | — | The message text after masking. May still hold personal data the customer typed in free words, so it is treated as personal data. |
| `pii_masked` | `boolean` | no | `false` | True when the guardrail replaced at least one piece of personal data with a placeholder. |
| `intent` | `text` | yes | — | On an assistant reply: the intent of the customer message it answers. Empty on other roles. |
| `route_tier` | `text` | yes | — | On an assistant reply: the tier that produced it. For a reply served from the cache it is the tier the intent belongs to, which is `T3` for both cacheable intents. Empty on other roles. |
| `cache_hit` | `boolean` | no | `false` | True when the reply came from the semantic cache. |
| `cache_entry_id` | `uuid` | yes | — | The cache entry that supplied the reply. A plain id with no constraint, because cache rows are removed sooner than messages. |
| `sources` | `jsonb` | no | `'[]'` | On an assistant reply: the knowledge the answer was built from, as a list of `{"document_id": "...", "chunk_id": "..."}` pairs. An empty list when there are none. For a reply served from the cache the list is copied from the cache entry's sources. The API adds each document's title when it returns the message. |
| `prompt_tokens` | `integer` | no | `0` | Tokens sent to models for this turn, summed over its model calls. |
| `completion_tokens` | `integer` | no | `0` | Tokens written by models for this turn. |
| `cost_inr` | `numeric(12,4)` | no | `0` | Model cost of the turn in rupees, summed from `llm_calls`. Copied here so usage totals do not need a join. |
| `latency_ms` | `integer` | yes | — | On an assistant reply: time from request to last word, in milliseconds. Feeds SLO-1. |
| `ttft_ms` | `integer` | yes | — | On an assistant reply: time to the first word (time to first token). Feeds SLO-2. |
| `trace_id` | `text` | no | — | The trace identifier the request carried from S1 to S11. Joins this row to logs and traces. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. Also the column the table is partitioned by. |

- **Primary key:** `pk_messages` on (`id`, `created_at`).
- **Foreign keys:** `fk_messages_conversation_id`: `conversation_id` → `conversations.id`, on delete `CASCADE`. `fk_messages_sender_user_id`: `sender_user_id` → `users.id`, on delete `RESTRICT`. `cache_entry_id` → `cache_entries.id` is logical.
- **Unique constraints:** none can be declared across partitions without `created_at`. The pair (`conversation_id`, `seq`) is kept unique by the writer, which takes a row lock on the conversation before it assigns `seq`.
- **Check constraints:** `ck_messages_role`: `role` is one of `user`, `assistant`, `agent`, `system`. `ck_messages_route_tier`: `route_tier` is empty or one of `T0`, `T1`, `T2`, `T3`, `T4`, `T5`. In practice `T2` never appears here, because T2 only sorts a message and then passes it on. `ck_messages_intent`: `intent` is empty or one of the 16 intents. `ck_messages_seq`: `seq >= 1`. `ck_messages_counts`: tokens and cost are not negative. `ck_messages_cache_hit`: `cache_hit` may be true only when `role = assistant`. `ck_messages_sources`: `sources` is a JSON list.
- **Indexes:** `ix_messages_conversation_seq` on (`conversation_id`, `seq`) to read a thread in order and to fetch the last few turns for a prompt. `ix_messages_cache_entry` on (`cache_entry_id`) for rows where it is filled, to find every reply a given cache entry served.

Example: Priya's question "What is the return policy for electronics?" is saved as `seq = 1`, `role = user`. The reply is saved as `seq = 2`, `role = assistant`, `intent = policy_question`, `route_tier = T3`, `cache_hit = false`, with the two chunks it quoted listed in `sources`.

### 5.3 `feedback`

A thumbs up or thumbs down that a customer gave to one reply.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the feedback. |
| `message_id` | `uuid` | no | — | The assistant reply being rated. |
| `user_id` | `uuid` | no | — | The customer who rated it. |
| `rating` | `text` | no | — | `up` or `down`. |
| `reason_code` | `text` | yes | — | Optional reason for a thumbs down, picked from a short list in the chat window: `incorrect`, `not_helpful`, `too_slow` or `other`. |
| `created_at` | `timestamptz` | no | `now()` | When the rating was first given. |
| `updated_at` | `timestamptz` | no | `now()` | When the rating was last changed. |

- **Primary key:** `pk_feedback` on (`id`).
- **Foreign keys:** `fk_feedback_user_id`: `user_id` → `users.id`, on delete `RESTRICT`. `message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_feedback_message_user` on (`message_id`, `user_id`). A second click on the same reply changes the existing row.
- **Check constraints:** `ck_feedback_rating`: `rating` is one of `up`, `down`. The reason list is checked by the API, not by the database, so it can grow without a schema change.
- **Indexes:** `ix_feedback_down_created` on (`created_at`) for rows where `rating = down`, the review list for bad answers.

---

## 6. Routing and safety

### 6.1 `routing_decisions`

The router's reasoning for a reply: which intent it saw, how sure it was and which tier it sent the message to.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the decision. |
| `message_id` | `uuid` | no | — | The assistant reply this decision led to. |
| `step_no` | `smallint` | no | `1` | Order of decisions for one reply. Most replies have one row. An escalation adds a second row. |
| `intent` | `text` | no | — | The intent the router detected. |
| `confidence` | `numeric(4,3)` | no | — | How sure the router was, from 0.000 to 1.000. A rule match is written as 1.000. |
| `tier` | `text` | no | — | The tier the message was sent to by this decision. |
| `decided_by` | `text` | no | — | `rule` (a fixed rule matched), `classifier` (the small model sorted it at T2) or `escalation` (it was moved up). |
| `model_alias` | `text` | yes | — | The model alias that classified the message. Empty when a rule decided. |
| `escalated_from_tier` | `text` | yes | — | On an escalation row: the tier the message was at before it moved up. |
| `escalation_reason` | `text` | yes | — | On an escalation row: `low_confidence` (below 0.70), `grounding_failed` (a T3 answer was not supported by documents), `unresolved_turns` (two turns in a row without an answer) or `policy_limit` (for example a refund above ₹5,000) **(A)**. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |

- **Primary key:** `pk_routing_decisions` on (`id`).
- **Foreign keys:** `message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_routing_decisions_message_step` on (`message_id`, `step_no`).
- **Check constraints:** `ck_routing_decisions_tier`: `tier` is one of `T0`, `T1`, `T2`, `T3`, `T4`, `T5`. `ck_routing_decisions_decided_by`: `decided_by` is one of `rule`, `classifier`, `escalation`. `ck_routing_decisions_intent`: `intent` is one of the 16 intents. `ck_routing_decisions_confidence`: between 0 and 1. `ck_routing_decisions_model_alias`: empty or one of the 5 model aliases. `ck_routing_decisions_escalation`: `escalated_from_tier` and `escalation_reason` are filled exactly when `decided_by = escalation`, and `escalation_reason` is one of the four values above.
- **Indexes:** `ix_routing_decisions_tier_created` on (`tier`, `created_at`) for tier-mix reports.

`T2` is in the allowed list because it is one of the six tier names. It is a sorting step and never a final stop, so a row records the tier the message went to *after* sorting. A cache hit skips the router (S6), so a cached reply has no row here.

Example: for Priya's question no rule matches, the classifier answers `policy_question` with confidence 0.930, and one row is written with `decided_by = classifier`, `model_alias = small-fast`, `tier = T3`.

### 6.2 `guardrail_events`

One row for every guardrail verdict that was not a plain allow. Partitioned by month on `created_at`.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the event. |
| `message_id` | `uuid` | no | — | The message that was checked. |
| `direction` | `text` | no | — | `input` (the customer's message, S4) or `output` (the bot's reply, S9). |
| `layer` | `text` | no | — | Which layer gave the verdict: `L1` rules, `L2` meaning match or `L3` model as judge. |
| `rule_code` | `text` | no | — | Short code of the rule that fired, written as family dot rule, for example `pii.card_number`, `injection.ignore_instructions`, `promise.unsupported_discount` **(A)**. |
| `verdict` | `text` | no | — | `mask` (personal data hidden, continue), `block` (polite refusal) or `escalate` (open a handover). |
| `score` | `numeric(4,3)` | yes | — | For L2: similarity to the nearest attack phrase. For L3: the judge's confidence. Empty for L1, which is a yes-or-no pattern. |
| `matched_pattern_id` | `uuid` | yes | — | For L2: the `pattern_id` of the matching point in the Qdrant collection `guardrail_patterns`. |
| `details` | `jsonb` | no | `'{}'` | Small extra facts that never include the hidden value itself, for example `{"entity_types": ["CARD_NUMBER"], "count": 1}`. |
| `latency_ms` | `integer` | yes | — | How long the check took. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. Also the partition column. |

- **Primary key:** `pk_guardrail_events` on (`id`, `created_at`).
- **Foreign keys:** `message_id` → `messages.id` is logical. `matched_pattern_id` points at Qdrant, not at a table.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_guardrail_events_direction`: one of `input`, `output`. `ck_guardrail_events_layer`: one of `L1`, `L2`, `L3`. `ck_guardrail_events_verdict`: one of `mask`, `block`, `escalate`. `ck_guardrail_events_score`: empty or between 0 and 1. `ck_guardrail_events_l2_input`: `layer = L2` only with `direction = input`.
- **Indexes:** `ix_guardrail_events_message` on (`message_id`). `ix_guardrail_events_rule_created` on (`rule_code`, `created_at`) to see which rules fire most.

A plain `allow` writes no row. Priya's question passes all checks, so it leaves nothing in this table.

---

## 7. AI calls and tools

### 7.1 `llm_calls`

One row per AI model call (each attempt counts), with tokens, cost and speed. Partitioned by month on `created_at`.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the call. |
| `message_id` | `uuid` | yes | — | The message the call worked on (see section 2). Empty for calls outside a conversation. |
| `purpose` | `text` | no | — | Why the model was called: `classify` (find the intent), `answer` (write a reply), `judge` (guardrail or quality check), `embed` (turn text into a vector) or `summarise` (shorten a conversation for an agent). |
| `model_alias` | `text` | no | — | The alias that handled the call. When `status = fallback` this is the backup alias, for example `large-smart-fallback`. |
| `provider` | `text` | no | — | Short name of the AI provider, as reported by `model-gateway`. |
| `provider_model` | `text` | yes | — | The provider's own name for the exact model that ran. |
| `prompt_template_id` | `uuid` | yes | — | The prompt version used. Empty for `embed`, which has no prompt. |
| `prompt_tokens` | `integer` | no | `0` | Tokens sent to the model. |
| `completion_tokens` | `integer` | no | `0` | Tokens the model wrote. Zero for `embed`. |
| `cost_inr` | `numeric(12,4)` | no | `0` | Cost of this call in rupees. |
| `latency_ms` | `integer` | no | — | Time the call took. |
| `ttft_ms` | `integer` | yes | — | Time to the first token, for streamed calls. |
| `status` | `text` | no | — | `ok` (the first-choice alias answered), `fallback` (a backup alias answered) or `error` (this attempt failed). |
| `error_code` | `text` | yes | — | On an error: a short reason such as `timeout`, `rate_limited`, `provider_5xx` **(A)**. |
| `trace_id` | `text` | no | — | The trace identifier of the request or job. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. Also the partition column. |

- **Primary key:** `pk_llm_calls` on (`id`, `created_at`).
- **Foreign keys:** `fk_llm_calls_prompt_template_id`: `prompt_template_id` → `prompt_templates.id`, on delete `RESTRICT`. `message_id` → `messages.id` is logical.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_llm_calls_purpose`: one of `classify`, `answer`, `judge`, `embed`, `summarise`. `ck_llm_calls_status`: one of `ok`, `error`, `fallback`. `ck_llm_calls_model_alias`: one of the 5 model aliases. `ck_llm_calls_counts`: tokens, cost and latency are not negative. `ck_llm_calls_error`: `error_code` is filled exactly when `status = error`.
- **Indexes:** `ix_llm_calls_message` on (`message_id`) for rows where it is filled. `ix_llm_calls_alias_created` on (`model_alias`, `created_at`) for cost per model per day. `ix_llm_calls_problem` on (`created_at`) for rows where `status` is not `ok`, to list failures and failovers.

We do not store the prompt or the reply text in this table. Only counts, cost and timing are kept here. Priya's turn writes three rows: one `embed` (her question), one `classify` and one `answer`.

### 7.2 `tool_calls`

One row per tool call, which is a call from the bot to a commerce system or to the handover function.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the call. |
| `message_id` | `uuid` | no | — | The assistant reply the call was made for. |
| `pending_action_id` | `uuid` | yes | — | Filled when the tool ran because the customer confirmed a pending action, such as a refund. |
| `tool_name` | `text` | no | — | Which tool ran. |
| `arguments` | `jsonb` | no | — | The inputs, for example `{"order_id": "OD-48213"}`. The customer ID is not here: it is taken from the login, never from the model. May hold order references (personal data by association). |
| `result_summary` | `jsonb` | yes | — | A small summary of the answer, for example `{"order_status": "shipped"}`. Never the full response. |
| `status` | `text` | no | — | `ok`, `error`, `timeout` or `rejected` (the inputs failed a check, for example the order belongs to someone else) **(A)**. |
| `error_code` | `text` | yes | — | Short reason when the status is not `ok`. |
| `latency_ms` | `integer` | yes | — | Time the call took. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |

- **Primary key:** `pk_tool_calls` on (`id`).
- **Foreign keys:** `fk_tool_calls_pending_action_id`: `pending_action_id` → `pending_actions.id`, on delete `SET NULL`. `message_id` → `messages.id` is logical.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_tool_calls_tool_name`: one of `get_order_status`, `list_recent_orders`, `get_product_price`, `check_return_eligibility`, `create_refund_request`, `request_human_handoff`. `ck_tool_calls_status`: one of `ok`, `error`, `timeout`, `rejected`. `ck_tool_calls_arguments`: `arguments` is a JSON object.
- **Indexes:** `ix_tool_calls_message` on (`message_id`). `ix_tool_calls_tool_created` on (`tool_name`, `created_at`) for the tool-correctness measure. `ix_tool_calls_pending_action` on (`pending_action_id`) for rows where it is filled.

### 7.3 `pending_actions`

Actions that change something in the real world, such as a refund, parked until the customer confirms.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the action. Appears in the API path as `action_id`. |
| `conversation_id` | `uuid` | no | — | The thread in which the action was proposed. |
| `message_id` | `uuid` | no | — | The assistant reply that proposed it. |
| `action_type` | `text` | no | — | What will be done. Version 1 has one value: `refund` **(A)**. |
| `payload` | `jsonb` | no | — | What exactly will be done, for example `{"order_id": "OD-48213", "item_ids": ["1"], "reason": "damaged"}`. Personal data by association. |
| `amount_inr` | `numeric(12,4)` | yes | — | Money involved, in rupees. Required for a refund. |
| `summary` | `text` | no | — | The sentence shown to the customer, for example "Refund ₹1,499 for order OD-48213 to your original payment method". |
| `status` | `text` | no | `'awaiting_confirmation'` | Where the action stands (see the check below). |
| `expires_at` | `timestamptz` | no | — | After this moment the action can no longer be confirmed. Set to 15 minutes after creation **(A)**. |
| `idempotency_key` | `text` | no | — | A one-time code sent with the refund call. If the call is retried, the refund system sees the same code and does not pay twice. |
| `confirmed_at` | `timestamptz` | yes | — | When the customer confirmed. |
| `executed_at` | `timestamptz` | yes | — | When the commerce system accepted the action. |
| `external_reference` | `text` | yes | — | The reference returned by the Payments and Refunds Service once the action is `executed`. The API shows it to the customer as `reference`. |
| `failure_reason` | `text` | yes | — | Short reason when `status = failed`. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_pending_actions` on (`id`).
- **Foreign keys:** `fk_pending_actions_conversation_id`: `conversation_id` → `conversations.id`, on delete `CASCADE`. `message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_pending_actions_idempotency_key` on (`idempotency_key`).
- **Check constraints:** `ck_pending_actions_status`: one of `awaiting_confirmation`, `confirmed`, `cancelled`, `expired`, `executed`, `failed`. `ck_pending_actions_action_type`: `refund`. `ck_pending_actions_amount`: `amount_inr` is empty or not negative, and is filled when `action_type = refund`. `ck_pending_actions_expiry`: `expires_at > created_at`.
- **Indexes:** `ix_pending_actions_conversation` on (`conversation_id`, `created_at` descending). `ix_pending_actions_expiry` on (`expires_at`) for rows where `status = awaiting_confirmation`, used by the job that marks old actions `expired`.

---

## 8. Handover

### 8.1 `handoffs`

One row per handover of a conversation to a human agent, from the moment it is queued to the moment it is resolved.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the handover. Appears in the API path as `handoff_id`. |
| `conversation_id` | `uuid` | no | — | The thread being handed over. |
| `trigger_message_id` | `uuid` | yes | — | The message that caused the handover. Empty when the customer pressed the "talk to a person" button. |
| `reason_code` | `text` | no | — | Why the handover was opened (see the check below). |
| `priority` | `text` | no | `'normal'` | How urgent the handover is: `normal`, `high` or `urgent` **(A)**. Set when the handover is opened. Agents see the most urgent first and, within one priority, the longest-waiting first. |
| `status` | `text` | no | `'queued'` | `queued`, `claimed`, `resolved` or `abandoned` (the customer left before it was resolved). |
| `assigned_agent_id` | `uuid` | yes | — | The agent who claimed it. |
| `summary` | `text` | yes | — | A short summary of the conversation written for the agent by the small model (`purpose = summarise`), from masked text. `async-worker` fills it in a moment after the handover is opened. May hold personal data. |
| `queued_at` | `timestamptz` | no | `now()` | When it entered the queue. |
| `claimed_at` | `timestamptz` | yes | — | When an agent took it. `claimed_at` minus `queued_at` feeds SLO-7. |
| `resolved_at` | `timestamptz` | yes | — | When the agent closed it. |
| `resolution_note` | `text` | yes | — | The agent's closing note. May hold personal data. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_handoffs` on (`id`).
- **Foreign keys:** `fk_handoffs_conversation_id`: `conversation_id` → `conversations.id`, on delete `CASCADE`. `fk_handoffs_assigned_agent_id`: `assigned_agent_id` → `users.id`, on delete `RESTRICT`. `trigger_message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_handoffs_open_per_conversation` on (`conversation_id`) for rows where `status` is `queued` or `claimed`. A conversation can have only one open handover at a time.
- **Check constraints:** `ck_handoffs_status`: one of `queued`, `claimed`, `resolved`, `abandoned`. `ck_handoffs_reason_code`: one of `cancel_order`, `dispute`, `user_request`, `negative_sentiment`, `low_confidence`, `policy_limit`, `guardrail`. `ck_handoffs_priority`: one of `normal`, `high`, `urgent`. `ck_handoffs_agent`: a row with `status` of `claimed` or `resolved` must have `assigned_agent_id` and `claimed_at`. `ck_handoffs_times`: `claimed_at` and `resolved_at` are not earlier than `queued_at`.
- **Indexes:** `ix_handoffs_queue` on (`queued_at`) for rows where `status = queued`; this small index is the agent queue. The waiting list is short, so the final ordering by priority is done after the rows are read. `ix_handoffs_agent_claimed` on (`assigned_agent_id`) for rows where `status = claimed`. `ix_handoffs_conversation` on (`conversation_id`, `queued_at` descending).

---

## 9. Knowledge

### 9.1 `documents`

One row per knowledge document, whatever number of versions it has had.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the document. Appears in the API path as `document_id`. |
| `title` | `text` | no | — | Human title, for example "Returns policy — electronics". |
| `doc_type` | `text` | no | — | `policy`, `faq` or `guide`. |
| `locale` | `text` | no | — | Language of the document. Search only returns chunks in the customer's locale. |
| `status` | `text` | no | `'draft'` | `draft` (uploaded, but the first version is not indexed yet), `active` (used in answers) or `archived` (kept, but no longer used) **(A)**. A document becomes `active` when its first version has been indexed. |
| `current_version_id` | `uuid` | yes | — | The version answers come from right now. Empty until the first version is indexed. |
| `created_by` | `uuid` | no | — | The knowledge admin who created the document. |
| `archived_at` | `timestamptz` | yes | — | When the document was archived. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_documents` on (`id`).
- **Foreign keys:** `fk_documents_current_version_id`: `current_version_id` → `document_versions.id`, on delete `RESTRICT`. This key is checked at the end of the transaction (deferred), because a document and its first version point at each other. `fk_documents_created_by`: `created_by` → `users.id`, on delete `RESTRICT`.
- **Unique constraints:** `ux_documents_locale_title` on (`locale`, `title`) for rows where `status` is not `archived`, which stops two live documents with the same name.
- **Check constraints:** `ck_documents_doc_type`: one of `policy`, `faq`, `guide`. `ck_documents_status`: one of `draft`, `active`, `archived`. `ck_documents_locale`: one of `en-IN`, `hi-IN`. `ck_documents_archived`: `archived_at` is filled exactly when `status = archived`.
- **Indexes:** `ix_documents_status_type` on (`status`, `doc_type`, `locale`) for the admin document list.

### 9.2 `document_versions`

One row per uploaded file version of a document, with where the file is stored and how far indexing has got.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the version. |
| `document_id` | `uuid` | no | — | The document this version belongs to. |
| `version_no` | `integer` | no | — | 1 for the first upload, 2 for the next, and so on. |
| `storage_uri` | `text` | no | — | Address of the original file in the `kb-documents` bucket, for example `s3://kb-documents/{document_id}/v4/source.pdf`. |
| `mime_type` | `text` | no | — | File format: `application/pdf`, `text/html` or `text/markdown`. |
| `size_bytes` | `bigint` | no | — | Size of the file. |
| `checksum_sha256` | `text` | no | — | Fingerprint of the file (64 hexadecimal characters). `ingestion-worker` recomputes it to prove it read the right file. |
| `ingest_status` | `text` | no | `'pending'` | `pending`, `processing`, `indexed` or `failed`. |
| `ingest_error` | `text` | yes | — | Short reason when `ingest_status = failed`. |
| `chunk_count` | `integer` | yes | — | How many chunks this version has. Filled when indexing ends. |
| `chunks_embedded` | `integer` | yes | — | How many of those chunks were new or changed and so had to be embedded. The rest were reused. |
| `effective_from` | `timestamptz` | no | `now()` | When the content of this version starts to apply. |
| `uploaded_by` | `uuid` | no | — | The knowledge admin who uploaded it. |
| `indexed_at` | `timestamptz` | yes | — | When indexing finished. `indexed_at` minus `created_at` feeds SLO-6. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written (the upload moment). |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_document_versions` on (`id`).
- **Foreign keys:** `fk_document_versions_document_id`: `document_id` → `documents.id`, on delete `RESTRICT`. `fk_document_versions_uploaded_by`: `uploaded_by` → `users.id`, on delete `RESTRICT`.
- **Unique constraints:** `ux_document_versions_doc_version` on (`document_id`, `version_no`).
- **Check constraints:** `ck_document_versions_ingest_status`: one of `pending`, `processing`, `indexed`, `failed`. `ck_document_versions_version_no`: `version_no >= 1`. `ck_document_versions_checksum`: exactly 64 lower-case hexadecimal characters. `ck_document_versions_mime_type`: one of the three formats. `ck_document_versions_size`: `size_bytes > 0`.
- **Indexes:** `ix_document_versions_ingest_open` on (`ingest_status`, `created_at`) for rows where `ingest_status` is not `indexed`, to spot versions that are waiting or stuck.

### 9.3 `chunks`

The searchable pieces of each document, with the text, its hash and the address of its vector in Qdrant.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the chunk. Stored in Qdrant as the payload field `chunk_id`. |
| `document_id` | `uuid` | no | — | The document the chunk comes from. |
| `document_version_id` | `uuid` | no | — | The newest version that contains this exact text. An unchanged chunk is moved forward to the new version, not copied. |
| `chunk_index` | `integer` | no | — | Position of the chunk in the document, starting at 0. |
| `section_path` | `text` | yes | — | The headings above the chunk, for example "Returns > Electronics". Shown as the source of an answer. |
| `content` | `text` | no | — | The chunk text, up to 500 tokens. |
| `content_hash` | `text` | no | — | Fingerprint (SHA-256) of the tidied text. Two chunks with the same hash have the same words. This is how we find chunks that did not change. |
| `token_count` | `integer` | no | — | Length of the chunk in tokens. |
| `vector_point_id` | `uuid` | no | — | The id of the chunk's vector (a "point") in the Qdrant collection `kb_chunks`. |
| `is_active` | `boolean` | no | `false` | True when the chunk may be used in answers. Starts false and is switched on only after its vector is safely in Qdrant. |
| `deactivated_at` | `timestamptz` | yes | — | When the chunk was switched off because a newer version no longer contains it. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |
| `updated_at` | `timestamptz` | no | `now()` | When the row last changed. |

- **Primary key:** `pk_chunks` on (`id`).
- **Foreign keys:** `fk_chunks_document_id`: `document_id` → `documents.id`, on delete `RESTRICT`. `fk_chunks_document_version_id`: `document_version_id` → `document_versions.id`, on delete `RESTRICT`.
- **Unique constraints:** `ux_chunks_vector_point_id` on (`vector_point_id`). `ux_chunks_doc_hash_active` on (`document_id`, `content_hash`) for rows where `is_active = true`; identical text inside one document is stored once.
- **Check constraints:** `ck_chunks_index`: `chunk_index >= 0`. `ck_chunks_tokens`: `token_count` between 1 and 500. `ck_chunks_hash`: exactly 64 lower-case hexadecimal characters. `ck_chunks_deactivated`: an active chunk has no `deactivated_at`.
- **Indexes:** `ix_chunks_document_active` on (`document_id`, `chunk_index`) for rows where `is_active = true`. `ix_chunks_version` on (`document_version_id`). `ix_chunks_inactive` on (`deactivated_at`) for rows where `is_active = false`, used by the clean-up job.

---

## 10. Cache

### 10.1 `cache_entries`

Saved answers to general questions, the PostgreSQL half of the semantic cache.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the entry. Stored in Qdrant as the payload field `cache_entry_id`. |
| `question_normalised` | `text` | no | — | The question in tidy form: masked, lower case, extra spaces removed. Example: `what is the return policy for electronics?` |
| `question_hash` | `text` | no | — | Fingerprint (SHA-256) of locale, intent and the normalised question. Used when storing, to spot an exact repeat so the same question is never saved twice. |
| `answer` | `text` | no | — | The saved answer. It passed the output guardrails and holds no personal data. |
| `intent` | `text` | no | — | Intent of the question. Only cacheable intents are allowed. |
| `locale` | `text` | no | — | Language of the question and answer. Locale and intent together are the scope key. |
| `vector_point_id` | `uuid` | no | — | The id of the question's vector in the Qdrant collection `semantic_cache`. |
| `source_message_id` | `uuid` | yes | — | The assistant reply whose text was saved. |
| `hit_count` | `integer` | no | `0` | How many times this entry has answered a customer. |
| `last_hit_at` | `timestamptz` | yes | — | Last time it was used. |
| `expires_at` | `timestamptz` | no | — | End of life: creation time plus `cache.semantic.ttl_seconds` (24 hours by default). |
| `invalidated_at` | `timestamptz` | yes | — | Filled when the entry was cleared early. |
| `invalidation_reason` | `text` | yes | — | `document_changed` (a source document changed) or `admin` (an admin cleared it) **(A)**. |
| `created_at` | `timestamptz` | no | `now()` | When the entry was saved. |

- **Primary key:** `pk_cache_entries` on (`id`).
- **Foreign keys:** `source_message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_cache_entries_vector_point_id` on (`vector_point_id`). `ux_cache_entries_scope_hash` on (`locale`, `intent`, `question_hash`) for rows where `invalidated_at` is empty. If the same question is stored again, the existing row is refreshed and no second row is added.
- **Check constraints:** `ck_cache_entries_intent`: one of `policy_question`, `how_to` (the only cacheable intents). `ck_cache_entries_locale`: one of `en-IN`, `hi-IN`. `ck_cache_entries_hash`: exactly 64 lower-case hexadecimal characters. `ck_cache_entries_hit_count`: not negative. `ck_cache_entries_expiry`: `expires_at > created_at`. `ck_cache_entries_invalidation`: `invalidation_reason` is filled exactly when `invalidated_at` is filled, and is one of the two values above.
- **Indexes:** `ix_cache_entries_expiry` on (`expires_at`) for rows where `invalidated_at` is empty, used by cache statistics and the clean-up job.

An entry is **live** when `invalidated_at` is empty and `expires_at` is in the future. Only live entries may answer a customer.

### 10.2 `cache_entry_sources`

A link table that records which documents and chunks each saved answer was built from.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `cache_entry_id` | `uuid` | no | — | The saved answer. |
| `document_id` | `uuid` | no | — | A document the answer used. Stored here as well as on the chunk so that "clear everything built from document D" is one fast lookup. |
| `chunk_id` | `uuid` | no | — | The exact chunk the answer used. |
| `created_at` | `timestamptz` | no | `now()` | When the link was written. |

- **Primary key:** `pk_cache_entry_sources` on (`cache_entry_id`, `chunk_id`).
- **Foreign keys:** `fk_cache_entry_sources_cache_entry_id`: `cache_entry_id` → `cache_entries.id`, on delete `CASCADE`. `fk_cache_entry_sources_document_id`: `document_id` → `documents.id`, on delete `RESTRICT`. `fk_cache_entry_sources_chunk_id`: `chunk_id` → `chunks.id`, on delete `CASCADE`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** none.
- **Indexes:** `ix_cache_entry_sources_document` on (`document_id`), the lookup behind `invalidate_by_document`. `ix_cache_entry_sources_chunk` on (`chunk_id`).

Example: the saved answer to Priya's question has two rows here, one for each chunk of "Returns policy — electronics" that the answer quoted. When that document changes, exactly this entry is cleared and the rest of the cache is left alone.

---

## 11. Usage and quality

### 11.1 `usage_daily`

One row per user per day with message, token and cost totals.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `user_id` | `uuid` | no | — | The user. |
| `usage_date` | `date` | no | — | The calendar day, counted in UTC **(A)**. |
| `messages` | `integer` | no | `0` | Replies produced for the user that day. |
| `prompt_tokens` | `bigint` | no | `0` | Tokens sent to models. |
| `completion_tokens` | `bigint` | no | `0` | Tokens written by models. |
| `cost_inr` | `numeric(12,4)` | no | `0` | Model cost in rupees. |
| `cache_hits` | `integer` | no | `0` | How many of the replies came from the cache. |
| `created_at` | `timestamptz` | no | `now()` | When the row was first written. |
| `updated_at` | `timestamptz` | no | `now()` | When the totals were last recomputed. |

- **Primary key:** `pk_usage_daily` on (`user_id`, `usage_date`). It also serves "my usage" (`GET /me/usage`).
- **Foreign keys:** `fk_usage_daily_user_id`: `user_id` → `users.id`, on delete `RESTRICT`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_usage_daily_counts`: all five totals are not negative.
- **Indexes:** `ix_usage_daily_date` on (`usage_date`) for the platform summary (`GET /admin/usage`).

`async-worker` fills this table. On each `chat.message.completed` event it recomputes the user's totals for that day from `messages`. Recomputing, not adding, means that receiving the same event twice gives the same numbers.

### 11.2 `eval_results`

Quality scores given to a sample of replies by automatic evaluators.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the result. |
| `message_id` | `uuid` | no | — | The assistant reply that was scored. |
| `evaluator` | `text` | no | — | Which check gave the score: `groundedness` (is every claim supported by its sources?), `helpfulness` (does the reply answer the question?) or `tool_correctness` (was the right tool called with the right arguments?) **(A)**. |
| `score` | `numeric(4,3)` | no | — | From 0.000 (worst) to 1.000 (best). |
| `label` | `text` | no | — | The score as a word: `pass` or `fail` **(A)**. |
| `explanation` | `text` | yes | — | One or two sentences from the evaluator saying why. Written from masked text. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |

- **Primary key:** `pk_eval_results` on (`id`).
- **Foreign keys:** `message_id` → `messages.id` is logical.
- **Unique constraints:** `ux_eval_results_message_evaluator` on (`message_id`, `evaluator`). One score per check per reply.
- **Check constraints:** `ck_eval_results_score`: between 0 and 1. `ck_eval_results_label`: one of `pass`, `fail`.
- **Indexes:** `ix_eval_results_evaluator_created` on (`evaluator`, `created_at`) for quality trends.

The share of replies that get scored is set by the flag `eval.online_sample_rate` (0.05, which is 5 in every 100).

---

## 12. Configuration

### 12.1 `prompt_templates`

Every version of every prompt we send to a model.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of this version of the prompt. |
| `name` | `text` | no | — | Stable name of the prompt, for example `intent_classifier`, `t3_answerer`, `t4_reasoner`, `guard_judge_input`, `guard_judge_output`, `handoff_summary`, `eval_groundedness`, `eval_helpfulness` **(A)**. |
| `version` | `integer` | no | — | 1, 2, 3 and so on. A change to a prompt is always a new row. |
| `purpose` | `text` | no | — | What the prompt is for: `classify`, `answer`, `judge` or `summarise`. |
| `body` | `text` | no | — | The prompt text with named gaps such as `{{question}}` and `{{context}}` that are filled in at run time. |
| `model_alias` | `text` | no | — | The alias the prompt is written for: `small-fast` or `large-smart`. |
| `max_output_tokens` | `integer` | no | `600` | Upper limit on the length of the model's answer. |
| `temperature` | `numeric(3,2)` | no | `0.20` | How much the model may vary its wording. Low values give steady answers. |
| `is_active` | `boolean` | no | `false` | True for the version in use. |
| `notes` | `text` | yes | — | What changed in this version and why. |
| `created_by` | `uuid` | no | — | The person who wrote this version. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |

- **Primary key:** `pk_prompt_templates` on (`id`).
- **Foreign keys:** `fk_prompt_templates_created_by`: `created_by` → `users.id`, on delete `RESTRICT`.
- **Unique constraints:** `ux_prompt_templates_name_version` on (`name`, `version`). `ux_prompt_templates_active` on (`name`) for rows where `is_active = true`; each prompt has at most one version in use.
- **Check constraints:** `ck_prompt_templates_purpose`: one of `classify`, `answer`, `judge`, `summarise`. `ck_prompt_templates_model_alias`: one of `small-fast`, `large-smart`. `ck_prompt_templates_version`: `version >= 1`. `ck_prompt_templates_limits`: `max_output_tokens > 0` and `temperature` between 0 and 2.
- **Indexes:** only the key and the two unique indexes.

Rows are never edited or deleted. The only change is flipping `is_active`, and that change is written to `audit_log`. Because `llm_calls.prompt_template_id` points here, we can always say which wording produced a given answer.

### 12.2 `feature_flags`

Switches and tunable numbers that change behaviour without a deployment.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `key` | `text` | no | — | Name of the flag, for example `cache.semantic.threshold`. The full list is in the canonical reference, section 12. |
| `value` | `jsonb` | no | — | The current value: `true`, `false` or a number such as `0.90`. |
| `value_type` | `text` | no | — | `boolean` or `number`. The database refuses a value of the wrong kind. |
| `description` | `text` | no | — | What the flag does, in one sentence. |
| `updated_by` | `uuid` | yes | — | The platform admin who last changed it. Empty for a value that was seeded at installation. |
| `updated_at` | `timestamptz` | no | `now()` | When the value last changed. |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. |

- **Primary key:** `pk_feature_flags` on (`key`).
- **Foreign keys:** `fk_feature_flags_updated_by`: `updated_by` → `users.id`, on delete `SET NULL`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_feature_flags_value_type`: one of `boolean`, `number`. `ck_feature_flags_value`: the JSON kind of `value` equals `value_type`. `ck_feature_flags_key`: lower-case words (letters, digits and underscores) joined by dots.
- **Indexes:** only the key. The table has 21 rows.

`chat-api` does not read this table on every request. It reads the Redis key `flags:snapshot`, which is refreshed from this table every 30 seconds.

---

## 13. Events and audit

### 13.1 `outbox_events`

Events waiting for `cdc-connector` to publish them to Kafka. A document change is always written here, in the same transaction as the change. Any other event from `chat-api` lands here only when Kafka could not be reached.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the event. It becomes `event_id` on Kafka, so consumers can recognise a repeat. |
| `aggregate_type` | `text` | no | — | The kind of thing the event is about: `document`, `conversation`, `job` or `cache` **(A)**. |
| `aggregate_id` | `uuid` | no | — | The id of that thing: `documents.id`, `conversations.id`, the job id or, for a clear of a whole cache scope, the event's own id. Used as the Kafka message key, so events about one thing stay in order. |
| `event_type` | `text` | no | — | The Kafka topic and event name, for example `kb.document.changed`. |
| `payload` | `jsonb` | no | — | The `data` part of the event (see section 17). |
| `trace_id` | `text` | no | — | The trace identifier of the request that caused the event. |
| `published_at` | `timestamptz` | yes | — | Proof of delivery. The worker that receives the event from Kafka fills it: `ingestion-worker` for `kb.document.changed`, `async-worker` for the other topics. Empty means "not yet seen on Kafka". |
| `created_at` | `timestamptz` | no | `now()` | When the row was written. It becomes `occurred_at` on Kafka. |

- **Primary key:** `pk_outbox_events` on (`id`).
- **Foreign keys:** none declared. `aggregate_id` is a logical pointer whose table depends on `aggregate_type`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_outbox_events_aggregate_type`: one of `document`, `conversation`, `job`, `cache`. `ck_outbox_events_event_type`: one of `kb.document.changed`, `cache.invalidate`, `chat.message.completed`, `handoff.requested`, `handoff.updated`, `jobs.async`. `ck_outbox_events_payload`: `payload` is a JSON object.
- **Indexes:** `ix_outbox_events_unpublished` on (`created_at`) for rows where `published_at` is empty; a row that stays here for more than two minutes raises a warning **(A)**. `ix_outbox_events_aggregate` on (`aggregate_type`, `aggregate_id`, `created_at`).

The table has two jobs.

- **Always, for document changes.** The outbox row is written together with the `document_versions` row, so a change and its announcement can never be separated. These are the events we cannot afford to lose, because they keep answers fresh (SLO-6).
- **Only when Kafka cannot be reached, for everything else `chat-api` publishes.** Normally `chat-api` sends `chat.message.completed`, `handoff.requested`, `handoff.updated`, `jobs.async` and an admin's `cache.invalidate` straight to Kafka. If Kafka does not answer within 1 second, the event is written here instead, and `cdc-connector` publishes it when Kafka is back.

`kb.index.completed` never passes through this table: `ingestion-worker` publishes it itself and simply tries again if Kafka is away.

How does a worker know which row to stamp? The row's `id` is the event's `event_id`, so each worker runs one small update by that id. For an event that never passed through the outbox, the update finds no row and changes nothing.

### 13.2 `audit_log`

An append-only record of who did what in the admin and agent screens. Partitioned by month on `created_at`.

| Column | Type | Null | Default | Description |
|---|---|---|---|---|
| `id` | `uuid` | no | — | Identifier of the entry. |
| `actor_id` | `uuid` | yes | — | The staff member who acted. Empty when the actor was a program (`actor_role = service`). |
| `actor_role` | `text` | no | — | The role the actor used: `agent`, `knowledge_admin`, `platform_admin` or `service`. |
| `action` | `text` | no | — | What was done, written as thing dot verb, for example `document.new_version`, `document.archive`, `cache.invalidate`, `flag.update`, `handoff.claim`, `handoff.resolve`, `conversation.read` **(A)**. |
| `target_type` | `text` | no | — | The kind of thing acted on, for example `document`, `feature_flag`, `handoff`, `conversation`, `cache`. |
| `target_id` | `text` | no | — | The id of the thing acted on. Text, because a flag is identified by its key and not by a UUID. |
| `details` | `jsonb` | no | `'{}'` | Before and after values or other context, for example `{"old": 0.90, "new": 0.92}`. Masked like any other text. |
| `ip_hash` | `text` | yes | — | A one-way scramble of the actor's network address, not the address itself. |
| `trace_id` | `text` | yes | — | The trace identifier of the request. |
| `created_at` | `timestamptz` | no | `now()` | When the action happened. Also the partition column. |

- **Primary key:** `pk_audit_log` on (`id`, `created_at`).
- **Foreign keys:** `fk_audit_log_actor_id`: `actor_id` → `users.id`, on delete `RESTRICT`. `target_id` is a logical pointer whose table depends on `target_type`.
- **Unique constraints:** none beyond the key.
- **Check constraints:** `ck_audit_log_actor_role`: one of `agent`, `knowledge_admin`, `platform_admin`, `service`. `ck_audit_log_actor`: `actor_id` is filled unless `actor_role = service`.
- **Indexes:** `ix_audit_log_actor` on (`actor_id`, `created_at` descending) for "what did this person do?". `ix_audit_log_target` on (`target_type`, `target_id`, `created_at` descending) for "who touched this thing?".

The application's database account may insert into this table and read it, but may not update or delete rows. Old months leave only when their whole partition is dropped.

---

## 14. CREATE TABLE examples

Three tables are shown in full: one partitioned table, one table tied to Qdrant and one event table. The other 19 follow the same style.

### `messages`

```sql
CREATE TABLE app.messages (
    id                 uuid          NOT NULL,
    conversation_id    uuid          NOT NULL,
    seq                integer       NOT NULL,
    role               text          NOT NULL,
    sender_user_id     uuid,
    content            text          NOT NULL,
    pii_masked         boolean       NOT NULL DEFAULT false,
    intent             text,
    route_tier         text,
    cache_hit          boolean       NOT NULL DEFAULT false,
    cache_entry_id     uuid,
    sources            jsonb         NOT NULL DEFAULT '[]'::jsonb,
    prompt_tokens      integer       NOT NULL DEFAULT 0,
    completion_tokens  integer       NOT NULL DEFAULT 0,
    cost_inr           numeric(12,4) NOT NULL DEFAULT 0,
    latency_ms         integer,
    ttft_ms            integer,
    trace_id           text          NOT NULL,
    created_at         timestamptz   NOT NULL DEFAULT now(),

    CONSTRAINT pk_messages PRIMARY KEY (id, created_at),
    CONSTRAINT fk_messages_conversation_id FOREIGN KEY (conversation_id)
        REFERENCES app.conversations (id) ON DELETE CASCADE,
    CONSTRAINT fk_messages_sender_user_id FOREIGN KEY (sender_user_id)
        REFERENCES app.users (id) ON DELETE RESTRICT,
    CONSTRAINT ck_messages_role
        CHECK (role IN ('user', 'assistant', 'agent', 'system')),
    CONSTRAINT ck_messages_route_tier
        CHECK (route_tier IS NULL OR route_tier IN ('T0', 'T1', 'T2', 'T3', 'T4', 'T5')),
    CONSTRAINT ck_messages_intent
        CHECK (intent IS NULL OR intent IN (
            'greeting', 'thanks', 'goodbye',
            'order_status', 'order_history', 'product_price',
            'policy_question', 'how_to', 'return_eligibility',
            'refund_request', 'refund_complex',
            'cancel_order', 'dispute', 'human_request', 'complaint',
            'out_of_scope')),
    CONSTRAINT ck_messages_seq CHECK (seq >= 1),
    CONSTRAINT ck_messages_counts
        CHECK (prompt_tokens >= 0 AND completion_tokens >= 0 AND cost_inr >= 0),
    CONSTRAINT ck_messages_cache_hit
        CHECK (cache_hit = false OR role = 'assistant'),
    CONSTRAINT ck_messages_sources
        CHECK (jsonb_typeof(sources) = 'array')
) PARTITION BY RANGE (created_at);

-- One partition per month. A scheduled job creates them ahead of time.
CREATE TABLE app.messages_2026_03 PARTITION OF app.messages
    FOR VALUES FROM ('2026-03-01 00:00:00+00') TO ('2026-04-01 00:00:00+00');

CREATE INDEX ix_messages_conversation_seq
    ON app.messages (conversation_id, seq);

CREATE INDEX ix_messages_cache_entry
    ON app.messages (cache_entry_id)
    WHERE cache_entry_id IS NOT NULL;
```

### `cache_entries`

```sql
CREATE TABLE app.cache_entries (
    id                   uuid        NOT NULL,
    question_normalised  text        NOT NULL,
    question_hash        text        NOT NULL,
    answer               text        NOT NULL,
    intent               text        NOT NULL,
    locale               text        NOT NULL,
    vector_point_id      uuid        NOT NULL,
    source_message_id    uuid,
    hit_count            integer     NOT NULL DEFAULT 0,
    last_hit_at          timestamptz,
    expires_at           timestamptz NOT NULL,
    invalidated_at       timestamptz,
    invalidation_reason  text,
    created_at           timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT pk_cache_entries PRIMARY KEY (id),
    CONSTRAINT ux_cache_entries_vector_point_id UNIQUE (vector_point_id),
    CONSTRAINT ck_cache_entries_intent
        CHECK (intent IN ('policy_question', 'how_to')),
    CONSTRAINT ck_cache_entries_locale
        CHECK (locale IN ('en-IN', 'hi-IN')),
    CONSTRAINT ck_cache_entries_hash
        CHECK (question_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_cache_entries_hit_count CHECK (hit_count >= 0),
    CONSTRAINT ck_cache_entries_expiry CHECK (expires_at > created_at),
    CONSTRAINT ck_cache_entries_invalidation
        CHECK (
            (invalidated_at IS NULL AND invalidation_reason IS NULL)
            OR
            (invalidated_at IS NOT NULL
             AND invalidation_reason IN ('document_changed', 'admin'))
        )
);

CREATE UNIQUE INDEX ux_cache_entries_scope_hash
    ON app.cache_entries (locale, intent, question_hash)
    WHERE invalidated_at IS NULL;

CREATE INDEX ix_cache_entries_expiry
    ON app.cache_entries (expires_at)
    WHERE invalidated_at IS NULL;
```

### `outbox_events`

```sql
CREATE TABLE app.outbox_events (
    id              uuid        NOT NULL,
    aggregate_type  text        NOT NULL,
    aggregate_id    uuid        NOT NULL,
    event_type      text        NOT NULL,
    payload         jsonb       NOT NULL,
    trace_id        text        NOT NULL,
    published_at    timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT pk_outbox_events PRIMARY KEY (id),
    CONSTRAINT ck_outbox_events_aggregate_type
        CHECK (aggregate_type IN ('document', 'conversation', 'job', 'cache')),
    CONSTRAINT ck_outbox_events_event_type
        CHECK (event_type IN (
            'kb.document.changed', 'cache.invalidate',
            'chat.message.completed',
            'handoff.requested', 'handoff.updated',
            'jobs.async')),
    CONSTRAINT ck_outbox_events_payload
        CHECK (jsonb_typeof(payload) = 'object')
);

CREATE INDEX ix_outbox_events_unpublished
    ON app.outbox_events (created_at)
    WHERE published_at IS NULL;

CREATE INDEX ix_outbox_events_aggregate
    ON app.outbox_events (aggregate_type, aggregate_id, created_at);
```

---

## 15. Qdrant payload schemas

Qdrant stores **points**. A point has three parts: an id, a vector (the list of 1,024 numbers that captures meaning) and a **payload** (a small JSON note attached to the vector, used to filter searches). All three collections use 1,024 dimensions and cosine distance. Point ids are UUIDs.

Qdrant never holds the only copy of anything. Text lives in PostgreSQL; Qdrant holds the vector and just enough payload to filter and to find the row.

### 15.1 `kb_chunks`

One point per document chunk. The point id equals `chunks.vector_point_id`.

| Payload field | Type | Indexed for filtering | Meaning |
|---|---|---|---|
| `chunk_id` | keyword (UUID as text) | yes | `chunks.id`; used to fetch the chunk text from PostgreSQL |
| `document_id` | keyword | yes | `documents.id`; used to switch all points of a document on or off |
| `document_version_id` | keyword | no | `document_versions.id` of the newest version containing the chunk |
| `doc_type` | keyword | yes | `policy`, `faq` or `guide` |
| `locale` | keyword | yes | `en-IN` or `hi-IN` |
| `section_path` | keyword | no | headings above the chunk, shown as the source |
| `is_active` | boolean | yes | only `true` points may be returned |

```json
{
  "id": "019cebae-dec0-790c-bca3-04171fb17c23",
  "vector": ["1,024 numbers"],
  "payload": {
    "chunk_id": "019cebae-d308-76ca-b4eb-252b0f21ddb6",
    "document_id": "019cebae-bb98-76f0-8478-82e36b0d549b",
    "document_version_id": "019cebae-c750-73d9-a344-5bb31738f7d9",
    "doc_type": "policy",
    "locale": "en-IN",
    "section_path": "Returns > Electronics",
    "is_active": true
  }
}
```

Every search at S7 carries this filter and asks for the top 5 points (`rag.top_k`):

```json
{
  "must": [
    { "key": "is_active", "match": { "value": true } },
    { "key": "locale", "match": { "value": "en-IN" } }
  ]
}
```

### 15.2 `semantic_cache`

One point per cached question. The point id equals `cache_entries.vector_point_id`.

| Payload field | Type | Indexed for filtering | Meaning |
|---|---|---|---|
| `cache_entry_id` | keyword (UUID as text) | yes | `cache_entries.id`; used to fetch the saved answer |
| `intent` | keyword | yes | `policy_question` or `how_to` |
| `locale` | keyword | yes | `en-IN` or `hi-IN` |
| `expires_at` | datetime | yes | end of life; a search only accepts points whose `expires_at` is in the future |

```json
{
  "id": "019cebae-afe0-736f-8580-28d6099950d8",
  "vector": ["1,024 numbers"],
  "payload": {
    "cache_entry_id": "019cebae-a428-70ed-a079-d3bde8e25d94",
    "intent": "policy_question",
    "locale": "en-IN",
    "expires_at": "2026-03-15T09:30:17Z"
  }
}
```

The lookup at S5 asks for the single nearest point with the customer's locale and a future `expires_at`. The intent is not known yet at S5, because the router runs later at S6, so the lookup does not filter on it; the intent is read from the payload of the match. A match counts as a hit only when its similarity is 0.90 or higher (`cache.semantic.threshold`).

### 15.3 `guardrail_patterns`

One point per known attack phrase. The point id equals `pattern_id`.

| Payload field | Type | Indexed for filtering | Meaning |
|---|---|---|---|
| `pattern_id` | keyword (UUID as text) | yes | identifier of the phrase; written to `guardrail_events.matched_pattern_id` when it matches |
| `category` | keyword | yes | kind of attack: `prompt_injection`, `abuse` or `off_limits_topic` **(A)** |

```json
{
  "id": "019cebaf-5fa8-7a38-97d5-5c80301850c5",
  "vector": ["1,024 numbers"],
  "payload": {
    "pattern_id": "019cebaf-5fa8-7a38-97d5-5c80301850c5",
    "category": "prompt_injection"
  }
}
```

The phrases themselves are kept as a reviewed file in the source code repository and loaded into this collection at deployment **(A)**. The collection is therefore a copy that can be rebuilt at any time.

---

## 16. Redis key dictionary

Redis holds small, fast, short-lived values. Nothing in Redis is the only copy of a business fact. The last column says what happens if a key disappears.

| Key pattern | Redis type | Value | Written by | Read by | Expires | If the key is lost |
|---|---|---|---|---|---|---|
| `rl:user:{user_id}` | hash | `tokens` (messages left in the bucket) and `ts` (last refill time) | `api-gateway` | `api-gateway` | 60 s | the bucket starts full again; the user briefly gets a fresh allowance |
| `rl:ip:{ip_hash}` | hash | same as above, per hashed network address, for requests before login | `api-gateway` | `api-gateway` | 60 s | same as above |
| `quota:day:{user_id}:{yyyymmdd}` | string (whole number) | tokens the user has spent today | `chat-api` · `quota` (`record_usage`) | `chat-api` · `quota` (`check_budget`) | 48 h | rebuilt from today's rows in `messages` on the next request |
| `quota:month:{user_id}:{yyyymm}` | string (whole number) | tokens the user has spent this month | `chat-api` · `quota` | `chat-api` · `quota` | 35 days | rebuilt from `usage_daily` plus today's `messages` |
| `spend:day:{yyyymmdd}` | string (decimal number) | running AI spend today in rupees, for example `7421.3350` | `chat-api` · `quota` (`record_usage`) | `chat-api` · `quota` (`check_budget`), alerts | 48 h | rebuilt from today's rows in `llm_calls` |
| `idem:{idempotency_key}` | string (JSON) | `{"state": "in_progress"}` and later `{"state": "done", "message_id": "..."}` | `chat-api` · `api` | `chat-api` · `api` | 24 h | a retried request could run again; money is still safe because refunds carry their own key in `pending_actions.idempotency_key` |
| `stream:{message_id}` | hash | `state`, `sentences_released`, `started_at` for a reply that is still being written | `chat-api` · `streaming` | `chat-api` · `streaming` | 10 min | the open reply cannot be resumed; the chat window shows "please try again" |
| `llm:slots:{model_alias}` | string (whole number) | how many calls to this alias are in flight right now | `chat-api` · `llm` | `chat-api` · `llm` | none | the counter restarts at zero and is corrected as calls finish **(A)** |
| `flags:snapshot` | string (JSON) | all rows of `feature_flags` as one JSON object | `chat-api` · `flags` | `chat-api` · `flags` | 30 s | read again from `feature_flags` on the next request |

Notes:

- `{yyyymmdd}` and `{yyyymm}` are counted in UTC, the same day boundary as `usage_daily.usage_date` **(A)**. A new day therefore starts at 05:30 in India.
- `{ip_hash}` is a one-way scramble of the network address. The address itself is never stored.
- User ids in key names are our own UUIDs. They mean nothing outside our system.

---

## 17. Kafka event schemas

Every event is one JSON object with the same five outer fields. This outer shape is called the envelope.

| Field | Type | Meaning |
|---|---|---|
| `event_id` | UUID version 7 | unique id of the event; a consumer that sees the same id twice ignores the second copy |
| `event_type` | text | the same as the topic name |
| `occurred_at` | timestamp, UTC | when the thing happened |
| `trace_id` | text | the trace identifier of the request that caused the event, so a trace can follow work into the background |
| `data` | object | the facts of the event; its fields depend on the topic |

Two rules apply to all events. Events carry ids and numbers, **never message text**; a consumer that needs the text reads it from PostgreSQL by id. Money is written as a string such as `"0.0450"` so no rounding happens on the way.

Each topic has a matching dead-letter topic with the suffix `.dlq` (for example `kb.document.changed.dlq`). An event that still fails after 3 attempts **(A)** is moved there, unchanged, for a person to inspect.

Most events are published straight to Kafka by the service that owns them. A document change always travels through `outbox_events`, and so does any `chat-api` event that Kafka could not accept at the time (section 13.1). The event looks exactly the same either way.

| Topic | Message key (keeps related events in order) |
|---|---|
| `kb.document.changed`, `kb.index.completed` | `document_id` |
| `cache.invalidate` | `document_id`, or the event's own id for a scope-wide clear |
| `chat.message.completed` | `conversation_id` |
| `handoff.requested`, `handoff.updated` | `conversation_id` |
| `jobs.async` | `job_id` |

### 17.1 `kb.document.changed`

Published by `cdc-connector` from an `outbox_events` row. Consumed by `ingestion-worker`.

```json
{
  "event_id": "019cebaf-01e8-793b-9963-368595e60af5",
  "event_type": "kb.document.changed",
  "occurred_at": "2026-03-14T09:30:41Z",
  "trace_id": "228f219e9cb0eb53f16947ccf25ec84d",
  "data": {
    "document_id": "019cebae-bb98-76f0-8478-82e36b0d549b",
    "document_version_id": "019cebae-c750-73d9-a344-5bb31738f7d9",
    "version_no": 4,
    "change_type": "replaced",
    "doc_type": "policy",
    "locale": "en-IN",
    "storage_uri": "s3://kb-documents/019cebae-bb98-76f0-8478-82e36b0d549b/v4/source.pdf",
    "checksum_sha256": "8dbc74254770f58904dba41ecccc3fc1626e53a13043b026c48bbf33feff9243",
    "force_reindex": false
  }
}
```

`change_type` is `added`, `replaced` or `archived`. `force_reindex` is true when an admin pressed "re-index"; the worker then embeds every chunk again and does not skip unchanged ones.

### 17.2 `kb.index.completed`

Published by `ingestion-worker`. Consumed by `async-worker`.

```json
{
  "event_id": "019cebaf-0da0-70cb-8e26-3464f9ebdacc",
  "event_type": "kb.index.completed",
  "occurred_at": "2026-03-14T09:30:44Z",
  "trace_id": "228f219e9cb0eb53f16947ccf25ec84d",
  "data": {
    "document_id": "019cebae-bb98-76f0-8478-82e36b0d549b",
    "document_version_id": "019cebae-c750-73d9-a344-5bb31738f7d9",
    "ingest_status": "indexed",
    "chunks_total": 42,
    "chunks_embedded": 3,
    "chunks_unchanged": 39,
    "chunks_deactivated": 2,
    "duration_ms": 2900
  }
}
```

### 17.3 `cache.invalidate`

Published by `ingestion-worker` (a document changed) or by the admin API (`POST /admin/cache/invalidate`). Consumed by `async-worker`.

```json
{
  "event_id": "019cebaf-1958-70be-b6f1-25b28e81973e",
  "event_type": "cache.invalidate",
  "occurred_at": "2026-03-14T09:30:47Z",
  "trace_id": "228f219e9cb0eb53f16947ccf25ec84d",
  "data": {
    "target": "document",
    "document_id": "019cebae-bb98-76f0-8478-82e36b0d549b",
    "locale": null,
    "intent": null,
    "reason": "document_changed",
    "requested_by": null
  }
}
```

`target` is `document` (clear the entries built from one document) or `scope` (clear every entry with the given `locale` and `intent`; leaving both empty clears the whole cache). `reason` is `document_changed` or `admin` and is copied to `cache_entries.invalidation_reason`.

### 17.4 `chat.message.completed`

Published by `chat-api` when a reply has finished. Consumed by `async-worker` for usage roll-ups and quality sampling.

```json
{
  "event_id": "019cebaf-2510-7221-9ad3-2c904a23d596",
  "event_type": "chat.message.completed",
  "occurred_at": "2026-03-14T09:30:50Z",
  "trace_id": "6fdaeeb975729fae923d5a4fd12aabfe",
  "data": {
    "message_id": "019cebae-9870-7181-a54c-66175d9dc9f8",
    "conversation_id": "019cebae-8100-7651-8317-1ff4a6a3a450",
    "user_id": "019cebae-7548-752e-89a7-834df2a74de4",
    "usage_date": "2026-03-14",
    "locale": "en-IN",
    "intent": "policy_question",
    "route_tier": "T3",
    "cache_hit": false,
    "prompt_tokens": 1650,
    "completion_tokens": 180,
    "cost_inr": "0.0450",
    "latency_ms": 2150,
    "ttft_ms": 640
  }
}
```

This is the event for the reply to Priya's question. Note that it does not contain her question or the answer.

### 17.5 `handoff.requested`

Published by `chat-api` when a handover is opened. Consumed by `async-worker`, which writes the short summary for the agent, and by the `agent-console` feed.

```json
{
  "event_id": "019cebaf-30c8-724e-8789-e8708a6a63ec",
  "event_type": "handoff.requested",
  "occurred_at": "2026-03-14T09:30:53Z",
  "trace_id": "6fdaeeb975729fae923d5a4fd12aabfe",
  "data": {
    "handoff_id": "019cebae-ea78-7392-a827-ddada170b338",
    "conversation_id": "019cebae-8100-7651-8317-1ff4a6a3a450",
    "user_id": "019cebae-7548-752e-89a7-834df2a74de4",
    "reason_code": "cancel_order",
    "priority": "normal",
    "locale": "en-IN",
    "queued_at": "2026-03-14T09:30:53Z"
  }
}
```

### 17.6 `handoff.updated`

Published by `chat-api` when a handover is claimed, resolved or abandoned. Consumed by `async-worker`.

```json
{
  "event_id": "019cebaf-3c80-7922-a3db-41564ef8aa38",
  "event_type": "handoff.updated",
  "occurred_at": "2026-03-14T09:31:40Z",
  "trace_id": "6fdaeeb975729fae923d5a4fd12aabfe",
  "data": {
    "handoff_id": "019cebae-ea78-7392-a827-ddada170b338",
    "conversation_id": "019cebae-8100-7651-8317-1ff4a6a3a450",
    "status": "claimed",
    "assigned_agent_id": "019cebae-f630-7953-83f5-8c3cf29d0da9",
    "claimed_at": "2026-03-14T09:31:40Z",
    "resolved_at": null
  }
}
```

### 17.7 `jobs.async`

Published by `chat-api` to ask for background work. Consumed by `async-worker`.

```json
{
  "event_id": "019cebaf-4838-7d0e-8b91-0562ae97ba94",
  "event_type": "jobs.async",
  "occurred_at": "2026-03-14T09:40:12Z",
  "trace_id": "6fdaeeb975729fae923d5a4fd12aabfe",
  "data": {
    "job_id": "019cebaf-53f0-71a6-a48e-9cda94e3bf91",
    "job_type": "email_transcript",
    "conversation_id": "019cebae-8100-7651-8317-1ff4a6a3a450",
    "requested_by": "019cebae-7548-752e-89a7-834df2a74de4",
    "requested_role": "customer"
  }
}
```

`job_type` names the work. Version 1 has two **(A)**: `email_transcript`, shown here, and `erase_user_data`, which removes a customer's chat data on request. Other job types use the same envelope with their own `data` fields. For a transcript, `async-worker` writes the file to the `exports` bucket and asks the Notification Service to send the customer a link. The event carries no email address: the Notification Service looks it up from the customer's commerce ID.

---

## 18. How tables connect to the other stores

```mermaid
flowchart LR
    subgraph PGS["PostgreSQL · schema app"]
        T1["chunks<br/>vector_point_id"]
        T2["cache_entries<br/>vector_point_id"]
        T3["guardrail_events<br/>matched_pattern_id"]
        T4["document_versions<br/>storage_uri"]
        T5["outbox_events<br/>id and payload"]
        T6["messages<br/>id, tokens, cost"]
        T7["usage_daily<br/>totals per user per day"]
        T8["feature_flags<br/>key and value"]
        T9["plans<br/>messages_per_minute"]
    end
    subgraph QDS["Qdrant · search by meaning"]
        Q1[("kb_chunks")]
        Q2[("semantic_cache")]
        Q3[("guardrail_patterns")]
    end
    subgraph OBS["Object storage · files"]
        O1[("kb-documents")]
    end
    subgraph KFS["Kafka · events"]
        K1[("kb.document.changed")]
        K2[("chat.message.completed")]
    end
    subgraph RDS["Redis · short-lived keys"]
        R1[("quota:day and quota:month")]
        R2[("flags:snapshot")]
        R3[("stream")]
        R4[("rl:user")]
    end

    T1 -->|"is the point id in"| Q1
    T2 -->|"is the point id in"| Q2
    T3 -->|"names a pattern in"| Q3
    T4 -->|"is the address of a file in"| O1
    T5 -->|"copied by cdc-connector to"| K1
    T6 -->|"announced after saving on"| K2
    K2 -->|"rolled up by async-worker into"| T7
    T7 -.->|"rebuilds counters if lost"| R1
    T8 -->|"copied every 30 s to"| R2
    T6 -.->|"same message_id while streaming"| R3
    T9 -->|"sets the bucket size of"| R4

    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    class T5,T6,T7,T8,T9,K1,K2,R1,R2,R3,R4 data
    class T1,T4,Q1,Q3,O1 know
    class T2,Q2 cache
    class T3 guard
```

**How to read this:** the left box holds PostgreSQL tables, each shown with the column that links it to another store. The other four boxes are the other stores. A solid arrow means "this column or row is what ties the two together". A dotted arrow means "this is how we rebuild the short-lived copy if it is lost". Green is knowledge, amber is cache, red is guardrails and orange is everything else. The picture shows the rule of the whole design: PostgreSQL holds the truth, and every other store holds either a searchable copy, a short-lived counter or an announcement.

---

## Related documents

- [00-index.md](00-index.md) — the map of the whole package
- [_canonical-reference.md](_canonical-reference.md) — the fixed names, values and numbers this dictionary follows
- [02-hld-high-level-design.md](02-hld-high-level-design.md) — the services that read and write these tables
- [03-lld-low-level-design.md](03-lld-low-level-design.md) — the modules and functions that own each table
- [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md) — why each store exists, the diagrams per domain, retention and recovery
- [06-api-specification.md](06-api-specification.md) — the endpoints whose requests and responses map onto these columns
- [07-data-flow-diagrams.md](07-data-flow-diagrams.md) — how data moves between the stores described here
- [08-sequence-diagrams.md](08-sequence-diagrams.md) — the order of reads and writes in each scenario
- [10-ai-ml-architecture.md](10-ai-ml-architecture.md) — prompts, retrieval and evaluation that produce the AI-related rows
- [11-security-architecture.md](11-security-architecture.md) — masking, access control and audit
- [13-deployment-and-infrastructure.md](13-deployment-and-infrastructure.md) — where the stores run
- [16-architecture-decision-records.md](16-architecture-decision-records.md) — ADR-008, ADR-009, ADR-015, ADR-016, ADR-017 and ADR-021 explain the choices behind this schema
- [openapi.yaml](openapi.yaml) — the machine-readable API description
