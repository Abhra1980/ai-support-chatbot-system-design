# 02 · High-level design

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** this document shows the whole chatbot from far above, the way a city map shows districts and main roads but not every house. It names every building block, says what each one is responsible for, and follows one customer message from the chat window to the answer and back. It also says what happens when a part breaks, and why we chose this shape over the alternatives.

## Contents

1. [Purpose and how to read](#1-purpose-and-how-to-read)
2. [Design goals and constraints](#2-design-goals-and-constraints)
3. [The big picture in one paragraph](#3-the-big-picture-in-one-paragraph)
4. [System context](#4-system-context)
5. [Container view](#5-container-view)
6. [The request pipeline](#6-the-request-pipeline)
7. [Three supporting flows](#7-three-supporting-flows)
8. [Deployment overview](#8-deployment-overview)
9. [Cross-cutting concerns](#9-cross-cutting-concerns)
10. [Key trade-offs](#10-key-trade-offs)
11. [What we leave to the low-level design](#11-what-we-leave-to-the-low-level-design)
12. [Related documents](#related-documents)

---

## 1. Purpose and how to read

A demo of the chatbot already works on one laptop. This document describes the system we build around the AI model so that 10,000 customers can rely on it every day.

It is written for anyone who needs the whole picture: engineers joining the team, reviewers, and colleagues from support and policy. You do not need to read code to follow it.

Three words appear on almost every page:

| Word | Plain meaning | Labels |
|---|---|---|
| Container | a program or data store that runs on its own, such as `chat-api` or `postgres` | names in `code style` |
| Stage | one step a message passes on its way to an answer | S1 to S11 |
| Tier | how much "intelligence" a message needs, from a fixed reply up to a human | T0 to T5 |

We follow one customer through the document. **Priya** is signed in to the shop and types: *"What is the return policy for electronics?"*

Every diagram uses the same colours:

| Colour | Part of the system |
|---|---|
| Blue | front door: `edge`, `api-gateway`, `identity`, quota |
| Red | guardrails (safety checks) |
| Amber | semantic cache |
| Green | knowledge: documents, ingestion, vector database, RAG |
| Violet | human handover and agents |
| Cyan | `chat-api` and its router |
| Pink | `model-gateway` and AI models |
| Slate | observability |
| Orange | PostgreSQL, Redis, Kafka, background workers |
| Light grey | customers and external systems |

---

## 2. Design goals and constraints

### Goals

Each goal is a target from the canonical reference. The last column says which part of the design is there to meet it.

| ID | Target | How the design meets it |
|---|---|---|
| SLO-1 | 95% of replies complete within 3,000 ms | every stage has a time budget; cheap paths (rules, cache, small model) handle most messages |
| SLO-2 | 95% of replies show their first word within 1,000 ms **(A)** | replies are streamed to the screen sentence by sentence |
| SLO-3 | 99.9% availability per month (at most 43.2 minutes down) | three zones, several copies of every stateless service, a standby database, a second AI provider |
| SLO-4 | AI spend at most ₹3,00,000 per month (about ₹10,000 per day, ₹0.20 per request) | a router that picks the cheapest capable handler, a semantic cache, token budgets per user, a daily spend cap |
| SLO-5 | zero leaks of personal data in replies or logs | personal data is masked before any model call and any log line; every reply is checked before it is shown |
| SLO-6 | a changed policy document is live within 5 minutes **(A)** | change data capture, re-indexing of changed chunks only, targeted cache clearing |
| SLO-7 | 90% of handovers picked up within 2 minutes in business hours **(A)** | a handover queue, an agent console and an alert on the oldest waiting handover |

### Product measures

The design must also make these four measures reachable and easy to measure.

| ID | Measure | Target | What in the design supports it |
|---|---|---|---|
| KPI-1 | conversations resolved without a person (no handover, no repeat contact within 24 hours) | 70% or more **(A)** | tiers T0 to T4 answer most requests; escalation rules catch the rest early |
| KPI-2 | rated replies that get a thumbs up | 80% or more **(A)** | answers grounded in documents; `POST /messages/{message_id}/feedback` feeds the review loop |
| KPI-3 | replies that quote a policy that is no longer current | zero after the first 5 minutes of a change | the knowledge update flow and targeted cache clearing |
| KPI-4 | handovers where the customer did not have to repeat the problem | 90% or more **(A)** | the agent sees the full conversation and a short summary |

Rollout: staff first, then 5%, 25% and 100% of customers, holding the targets for one week at each step **(A)**.

### What the chatbot must do

| ID | The chatbot must | Served by |
|---|---|---|
| FR-1 | answer frequent questions from company documents | T3 (RAG with a small model), semantic cache |
| FR-2 | track orders for the signed-in customer only | T1 (rules plus tools) |
| FR-3 | process simple, in-policy refunds after the customer confirms | T3 plus tool, the confirmation flow; anything else goes to T5 |
| FR-4 | hand over to a human | T5 and the `handoff` module |

### Constraints

- **The load is small.** 50,000 requests per day is about 0.6 requests per second on average. We design for a peak of about 6 per second and keep headroom for 18 per second **(A)**. The hard parts are safety, cost and correctness, not raw speed. That is why we do not split the system into many small services.
- **AI calls are the slow and expensive part.** One request uses about 2,000 tokens (a token is a small piece of a word; providers charge per token). Everything before the model exists to avoid a model call, or to make it smaller.
- **A customer may only ever see their own data.** Tools always pass the signed-in customer's ID. The model cannot choose a different customer.
- **Only one container holds AI provider keys:** `model-gateway`.
- **One region, three availability zones** (separate data centres close to each other) for version 1.
- **Out of scope for version 1:** product recommendations, voice, proactive messages, languages other than English and Hindi **(A)**.

---

## 3. The big picture in one paragraph

A message from the chat window first passes a **front door** (`edge`, then `api-gateway`) that drops attacks, checks the login token and applies a speed limit. It then reaches `chat-api`, a single service that runs the rest of the pipeline as a fixed sequence of stages. `chat-api` checks the user's token budget, runs **input guardrails**, looks in a **semantic cache** for an answer already given to the same question, and if there is none asks a **router** to pick the cheapest handler that can do the job: a fixed reply, a lookup in a commerce system, an answer written by a small model from company documents, a large model for hard cases, or a human agent. Every AI call goes through one switchboard, `model-gateway`, which can fail over to a second provider. Every reply passes **output guardrails** before it is streamed to the screen. Afterwards the message, its cost and its traces are saved. Beside this main road run three side roads: one keeps knowledge fresh when a document changes, one hands conversations to people, and one watches the whole system and raises alerts.

It works much like a hospital reception. Most visitors are helped at the desk. Some are sent to a nurse. Only a few need a specialist. Nobody waits for a specialist to answer "where is the pharmacy?".

---

## 4. System context

The context view treats the chatbot as one box and shows who and what it talks to.

```mermaid
flowchart LR
    CUST["Customer<br/>for example Priya"]
    AGENT["Support agent"]
    KADM["Knowledge admin<br/>policy and content owner"]
    PADM["Platform admin<br/>engineering team"]
    SYS["AI Support Chatbot<br/>the system in this package"]
    OMS["Order Management System<br/>order status, history, return eligibility"]
    PRICE["Pricing and Catalogue Service<br/>live prices and stock"]
    PAY["Payments and Refunds Service<br/>creating refunds"]
    NOTIF["Notification Service<br/>email and SMS"]
    PROV["AI model providers<br/>language models and embeddings"]

    CUST -->|"asks questions, confirms refunds"| SYS
    AGENT -->|"picks up handovers, replies"| SYS
    KADM -->|"uploads policy documents"| SYS
    PADM -->|"changes flags, reads usage"| SYS
    SYS -->|"reads orders"| OMS
    SYS -->|"reads prices and stock"| PRICE
    SYS -->|"creates refunds"| PAY
    SYS -->|"sends email and SMS"| NOTIF
    SYS -->|"sends masked text, receives replies"| PROV

    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class CUST,PADM,OMS,PRICE,PAY,NOTIF ext
    class AGENT human
    class KADM know
    class SYS route
    class PROV model
```

**How to read this:** people are on the left, our system is in the middle, and systems owned by other teams or companies are on the right. Each arrow says what is asked for. We own only the middle box. Everything on the right can be slow or unavailable, so the design never assumes it is there.

| Who or what | Role in our system | What they need from us |
|---|---|---|
| Customer | role `customer` | fast, correct answers; their own data only |
| Support agent | role `agent` | a queue of handovers with the full conversation |
| Knowledge admin | role `knowledge_admin` | upload a policy and see it live within 5 minutes |
| Platform admin | role `platform_admin` | flags, cache controls, usage and spend reports |
| Order Management System (OMS) | external | called by `chat-api` tools for order status, history and return eligibility |
| Pricing and Catalogue Service | external | called by `chat-api` tools for live prices and stock |
| Payments and Refunds Service | external | called by `chat-api` tools to create refunds |
| Notification Service | external | called by `async-worker` for email and SMS |
| AI model providers | external | called by `model-gateway` only |

---

## 5. Container view

Now we open the middle box. A container here means a separately running program or data store.

```mermaid
flowchart TB
    WC["web-chat<br/>chat window"]
    AC["agent-console<br/>agent screen"]
    subgraph FD["Front door"]
        ED["edge<br/>firewall and CDN"]
        GW["api-gateway<br/>token check, speed limit"]
        IDP["identity<br/>login, OpenID Connect"]
    end
    subgraph APP["Application"]
        API["chat-api<br/>orchestrator, stages S3 to S11"]
        MG["model-gateway<br/>switchboard for AI calls"]
        IW["ingestion-worker<br/>documents into chunks"]
        AW["async-worker<br/>background jobs"]
        CDC["cdc-connector<br/>watches document changes"]
    end
    subgraph ST["Data stores"]
        PG["postgres<br/>system of record"]
        RD["redis<br/>counters, limits"]
        VDB["vector-db<br/>search by meaning"]
        KF["kafka<br/>events and jobs"]
        OS["object-store<br/>original files"]
    end
    OBS["observability<br/>metrics, logs, traces, alerts"]
    COM["Commerce systems<br/>OMS, Pricing and Catalogue,<br/>Payments and Refunds"]
    NS["Notification Service"]
    PROV["AI model providers"]

    WC -->|"HTTPS, replies by SSE"| ED
    AC -->|"HTTPS, events by SSE"| ED
    WC -.->|"sign in"| IDP
    AC -.->|"sign in"| IDP
    ED -->|"HTTPS"| GW
    GW -.->|"fetch signing keys"| IDP
    GW -->|"speed-limit counters"| RD
    GW -->|"HTTP"| API
    API -->|"SQL"| PG
    API -->|"Redis protocol"| RD
    API -->|"gRPC search"| VDB
    API -->|"HTTP, proxy key"| MG
    API -->|"publish events"| KF
    API -->|"upload files"| OS
    API -->|"HTTPS tool calls"| COM
    PG -->|"change log"| CDC
    CDC -->|"publish"| KF
    KF -->|"consume"| IW
    KF -->|"consume"| AW
    IW -->|"read file"| OS
    IW -->|"embed chunks"| MG
    IW -->|"write vectors"| VDB
    IW -->|"chunks, status"| PG
    IW -->|"publish results"| KF
    AW -->|"cache rows, roll-ups"| PG
    AW -->|"delete cache vectors"| VDB
    AW -->|"email, SMS"| NS
    AW -->|"evaluation calls"| MG
    MG -->|"HTTPS, provider keys"| PROV
    API -.->|"OpenTelemetry"| OBS
    MG -.->|"OpenTelemetry"| OBS
    AW -.->|"OpenTelemetry"| OBS

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class ED,GW,IDP door
    class API route
    class MG,PROV model
    class IW,CDC,VDB,OS know
    class AW,PG,RD,KF data
    class AC human
    class OBS obs
    class WC,COM,NS ext
```

**How to read this:** solid arrows are calls that carry customer traffic or data. Dotted arrows are supporting calls (sign-in, signing keys, telemetry). Follow the solid arrows from `web-chat` down to see the main road. The green boxes on the right of the application group form the knowledge loop. Every container sends telemetry to `observability`; we drew only three of those arrows to keep the picture readable.

### What each container is responsible for

| Container | Technology | Responsible for | Not responsible for |
|---|---|---|---|
| `web-chat` | React, TypeScript, Server-Sent Events client | showing the chat, sending messages, drawing the streamed reply | any business rule |
| `agent-console` | React, TypeScript | showing the handover queue, letting agents reply | answering with AI |
| `edge` | Cloudflare | TLS (encryption of the connection), web application firewall, denial-of-service protection (S1) | knowing who the user is |
| `api-gateway` | NGINX (OpenResty), Redis-backed speed limits | the single front door: token check, speed limit, load balancing (S2) | token budgets, which live in `chat-api` |
| `identity` | Keycloak (OpenID Connect) | login, sign-in with other accounts, single sign-on, issuing tokens | storing chat data |
| `chat-api` | Python 3.12, FastAPI, LangGraph | the orchestrator: runs stages S3 to S11 and owns the business rules | holding AI provider keys |
| `model-gateway` | LiteLLM proxy | one switchboard for all AI model calls: aliases, failover, budgets (S8) | deciding which tier a message needs |
| `ingestion-worker` | Python, Kafka consumer | turning documents into searchable chunks | serving customer requests |
| `async-worker` | Python, Kafka consumer | background jobs: cache clearing, notifications, usage roll-ups, evaluations | anything the customer waits for |
| `cdc-connector` | Debezium (outbox pattern) | watching the database for document changes and publishing events | deciding what to re-index |
| `postgres` | PostgreSQL 16 | the system of record: users, conversations, messages, documents, costs | search by meaning |
| `redis` | Redis 7 | counters, limits, short-lived state | anything that must survive for long |
| `vector-db` | Qdrant | search by meaning over `kb_chunks`, `semantic_cache`, `guardrail_patterns` | being the source of truth for text |
| `kafka` | Apache Kafka | the event stream and job queue | request and reply traffic |
| `object-store` | S3-compatible storage | original document files and exported transcripts | searchable content |
| `observability` | OpenTelemetry, Datadog, LangSmith | metrics, logs, traces, alerts, AI call tracing | fixing problems by itself |

### How they connect

| From | To | Protocol | What travels |
|---|---|---|---|
| `web-chat`, `agent-console` | `edge` | HTTPS; replies return as Server-Sent Events (the server pushes text as it is written) | API calls and streamed replies |
| `web-chat`, `agent-console` | `identity` | OpenID Connect over HTTPS | sign-in; access tokens come back |
| `edge` | `api-gateway` | HTTPS | traffic that passed the firewall |
| `api-gateway` | `identity` | HTTPS | public signing keys, cached, so tokens are checked without a call per request |
| `api-gateway` | `redis` | Redis protocol | speed-limit buckets `rl:user:{user_id}` and `rl:ip:{ip_hash}` |
| `api-gateway` | `chat-api` | HTTP inside the cluster | verified requests with a `trace_id` |
| `chat-api` | `postgres` | SQL | conversations, messages, decisions, costs |
| `chat-api` | `redis` | Redis protocol | token budgets, idempotency keys, stream state, flag snapshot |
| `chat-api` | `vector-db` | gRPC **(A)** | meaning searches for guardrails, cache and retrieval |
| `chat-api` | `model-gateway` | HTTP with an internal proxy key | model calls by alias, such as `small-fast` |
| `chat-api` | commerce systems | HTTPS | tool calls for orders, prices and refunds |
| `chat-api` | `kafka` | Kafka protocol | `chat.message.completed`, `handoff.requested`, `handoff.updated`, `jobs.async` |
| `chat-api` | `object-store` | S3 API over HTTPS | uploaded document files (bucket `kb-documents`) |
| `postgres` | `cdc-connector` | database change log | new rows in `outbox_events` |
| `cdc-connector` | `kafka` | Kafka protocol | `kb.document.changed` |
| `kafka` | `ingestion-worker` | Kafka protocol | `kb.document.changed` |
| `ingestion-worker` | `object-store`, `model-gateway`, `vector-db`, `postgres`, `kafka` | S3 API, HTTP, gRPC, SQL, Kafka | read file, embed chunks, write vectors and rows, publish `kb.index.completed` and `cache.invalidate` |
| `kafka` | `async-worker` | Kafka protocol | all topics that need background work |
| `async-worker` | `postgres`, `vector-db`, `model-gateway`, `object-store`, Notification Service | SQL, gRPC, HTTP, S3 API, HTTPS | clear cache entries, roll up usage, run evaluations, save transcripts (bucket `exports`), send email and SMS |
| `model-gateway` | AI model providers | HTTPS with the real provider keys | prompts out, replies back |
| every container | `observability` | OpenTelemetry | metrics, logs and traces |

`chat-api` is a **modular monolith**: one deployable service split into modules with clear interfaces (`api`, `quota`, `guardrails`, `cache`, `router`, `handlers`, `rag`, `tools`, `llm`, `handoff`, `streaming`, `telemetry`, `flags`). Any module can become its own service later. The modules are described in the low-level design.

---

## 6. The request pipeline

Every customer message passes the same eleven stages in the same order. The order is the design: cheap checks come first, expensive work comes last, and nothing reaches the screen unchecked.

```mermaid
flowchart TD
    U["Priya sends a question<br/>from web-chat"]
    S1["S1 Edge<br/>TLS, firewall, DoS protection"]
    S2["S2 API gateway<br/>token check, speed limit"]
    S3["S3 Identity and quota<br/>load user, check token budget"]
    S4["S4 Input guardrails<br/>block attacks, mask personal data"]
    Q1{"Personal or live data<br/>in the question?"}
    S5["S5 Semantic cache<br/>look for a saved answer"]
    Q2{"Similarity<br/>0.90 or higher?"}
    S6["S6 Router<br/>detect intent, choose tier"]
    subgraph S7["S7 Handler - one of six tiers"]
        T2["T2 small classifier<br/>sorts what rules did not catch"]
        T0["T0 fixed rules<br/>canned reply"]
        T1["T1 rules plus tools<br/>order and price lookups"]
        T3["T3 RAG with small model<br/>policy and FAQ answers"]
        T4["T4 large model<br/>multi-step and unsure cases"]
        T5["T5 human agent<br/>handover queue"]
    end
    S8["S8 Model gateway<br/>one switchboard, with failover"]
    S9["S9 Output guardrails<br/>runs on every reply"]
    S10["S10 Streaming<br/>sentence by sentence to the screen"]
    S11["S11 Persist and observe<br/>save message, usage, traces, events"]
    X1["Stop with 429<br/>rate_limited or quota_exceeded"]
    X2["Stop with 422<br/>input_blocked"]

    U --> S1 --> S2 --> S3 --> S4 --> Q1
    S2 -.->|"too fast"| X1
    S3 -.->|"budget used up"| X1
    S4 -.->|"block"| X2
    Q1 -->|"yes, skip the cache"| S6
    Q1 -->|"no"| S5
    S5 --> Q2
    Q2 -->|"hit, skip S6 to S8"| S9
    Q2 -->|"miss"| S6
    S6 -.->|"no rule matched"| T2
    T2 -.->|"intent and confidence"| S6
    S6 -->|"greeting, thanks, goodbye"| T0
    S6 -->|"order status, history, price"| T1
    S6 -->|"policy, how-to, simple refund"| T3
    S6 -->|"complex or low confidence"| T4
    S6 -->|"cancel, dispute, complaint"| T5
    T3 -.->|"grounding fails, retry once"| T4
    T3 -.->|"refund outside policy"| T5
    T3 --> S8
    T4 --> S8
    S8 --> S9
    T0 --> S9
    T1 --> S9
    T5 -->|"handover notice"| S9
    S9 --> S10 --> S11

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class S1,S2,S3,X1 door
    class S4,S9,X2 guard
    class Q1,Q2,S5 cache
    class S6,T0,T1,S10 route
    class T3 know
    class T2,T4,S8 model
    class T5 human
    class S11 obs
    class U ext
```

**How to read this:** start at the top and follow the solid arrows down. Dotted arrows are exits and side steps. There are two shortcuts worth noticing. A cache hit jumps from S5 straight to S9 and never touches a model. A personal or live question ("my order", an order number, "price", "stock") jumps over S5, because such an answer must never come from the cache. T2 is drawn inside the handler group but it is a sorting step only: it names the intent and hands back to the router. Its call, and the safety-judge calls of S4 and S9, also go through S8.

### Stage by stage

Time figures are the latency budget for one T3 reply **(A)**: 3,000 ms in total, of which 620 ms is spare.

| Stage | What happens | What it costs | Why it sits here |
|---|---|---|---|
| S1 Edge | the encrypted connection ends here; the firewall drops known attack patterns; floods of junk traffic are absorbed | no AI cost; its time is not a separate budget line and is covered by the spare | first, because junk should be dropped as far from our servers as possible, before it costs us anything |
| S2 API gateway | checks that the login token is genuine and not expired; applies the speed limit (10 messages per minute per user); spreads requests over `chat-api` copies | 30 ms; one Redis counter | a request must prove who it is before we spend database or AI effort on it; one front door is the cheapest place to count requests |
| S3 Identity and quota | loads the user and their plan; checks today's and this month's token budget | 20 ms; a few Redis reads | before any AI call, because a user with no budget left must not cost another rupee |
| S4 Input guardrails | L1 pattern rules, then L2 meaning match against known attacks, then an L3 small-model judge for borderline cases only; personal data such as card numbers is masked | 60 ms typical; about 300 ms more on the few messages that need the judge | before cache and models, so that neither an attack nor a card number can reach a model, a cache entry or a log line |
| S5 Semantic cache | skipped for personal or live questions; otherwise searches saved answers by meaning and accepts a match of 0.90 or higher **(A)** | 120 ms; no text is generated | after S4 so that only clean text is looked up; before the router because a hit saves the three expensive stages S6 to S8 |
| S6 Router | rules first; if no rule matches, the T2 classifier names the intent; escalation rules then choose the tier | 150 ms; zero model cost on a rule match, one short `small-fast` call otherwise | after the cache, so we never pay to classify a question we can already answer; before the handlers, because it decides which one runs |
| S7 Handler | T0 sends a canned reply; T1 looks up a commerce system; T3 retrieves documents and asks the small model; T4 asks the large model; T5 opens a handover | T0 and T1: no model cost. T3: 150 ms retrieval plus one small-model call. T4: large-model calls. T5: agent time | this is the actual work; every earlier stage decides whether and how to do it |
| S8 Model gateway | receives every model call by alias, adds the real provider key, fails over to the backup when needed | 1,800 ms for a T3 answer: the largest share of both time and money | a separate container, so that keys, budgets and failover live in exactly one place |
| S9 Output guardrails | checks each sentence for personal data, banned content, promises not backed by a tool result, and claims not supported by documents | 50 ms; a judge call only on borderline sentences | after every source of replies (model, cache, canned text) and before the screen, so nothing unchecked is ever shown |
| S10 Streaming | releases each checked sentence to the screen over Server-Sent Events | no extra cost; it shortens the felt wait (SLO-2) | after S9, because only checked text may leave |
| S11 Persist and observe | saves the masked message, the routing decision, model and tool calls with cost; updates budgets; emits `chat.message.completed` | runs after the reply is on screen, so it adds nothing to the wait | last, because it records what actually happened |

### Priya's question, step by step

1. **S1, S2.** Her request passes the firewall. The gateway finds a valid token and she is well under 10 messages per minute.
2. **S3.** She has used 3,400 of her 20,000 daily tokens. The request continues.
3. **S4.** No attack pattern, no personal data. Verdict `allow`.
4. **S5.** The question contains no "my order", order number, "price" or "stock", so the cache is consulted. Nobody has asked this since the electronics policy last changed, so it is a miss.
5. **S6.** No simple rule matches. The classifier answers `policy_question` with confidence 0.94, above 0.70. The tier is T3.
6. **S7, S8.** The `RagHandler` finds the five most relevant chunks of the returns policy and asks `small-fast` to answer from them only.
7. **S9, S10.** Each sentence is checked and then appears on her screen. The first words arrive within a second.
8. **S11.** The message, 2,050 tokens of usage and the trace are saved. The answer is stored in the cache with a note of which chunks it came from.

Ten minutes later another customer asks *"How do returns work for electronic items?"*. The meaning matches at 0.93. S5 returns the saved answer, S6 to S8 are skipped, S9 checks it again and the reply is complete in well under a second at almost no cost.

---

## 7. Three supporting flows

These flows run beside the main pipeline. Step-by-step versions are in the sequence diagrams document.

### 7.1 Knowledge update

Goal: a changed policy is live in answers within 5 minutes (SLO-6), and no old answer survives in the cache.

1. A knowledge admin uploads a new version with `PUT /admin/documents/{document_id}`.
2. `chat-api` saves the file in `object-store`, then writes one row to `document_versions` and one to `outbox_events` in a single database transaction. Either both rows exist or neither does.
3. `cdc-connector` (change data capture: a watcher that announces every change in a database) sees the new outbox row and publishes `kb.document.changed`.
4. `ingestion-worker` splits the document into chunks of 500 tokens with 50 tokens of overlap **(A)**, compares the hash of each chunk with the previous version and embeds only the chunks that changed.
5. It publishes `kb.index.completed` and `cache.invalidate`.
6. `async-worker` clears only the cache entries that were built from that document, using `cache_entry_sources`.

### 7.2 Human handover

Goal: a person takes over quickly, with the full conversation in front of them (SLO-7).

1. A handover opens when the intent is `cancel_order`, `dispute`, `human_request` or `complaint`; when the customer calls `POST /conversations/{conversation_id}/handoff`; when two turns in a row end without a resolved answer; when a refund is above ₹5,000 **(A)** or outside the return window; or when a guardrail returns `escalate`.
2. The `handoff` module writes a `handoffs` row with status `queued`, sets the conversation to `handed_off`, attaches a short summary of the chat for the agent and emits `handoff.requested`. The customer sees a `handoff` event with their place in the queue.
3. An agent sees the queue in `agent-console`, claims the handover (status `claimed`) and reads the whole thread.
4. The agent replies with `POST /agent/handoffs/{handoff_id}/messages`. The AI stays silent while a human owns the conversation.
5. The agent resolves it (status `resolved`). `handoff.updated` events feed the pickup-time metric. A handover the customer leaves before pickup becomes `abandoned`.

### 7.3 Provider failover

Goal: an outage at one AI provider does not become our outage (SLO-3).

1. `chat-api` asks `model-gateway` for an alias, for example `large-smart`. It never names a provider.
2. On a timeout (8 s **(A)**), a 5xx error or a rate-limit error, the gateway retries once and then switches to the fallback alias (`large-smart-fallback` or `small-fast-fallback`).
3. After 5 failures in 30 seconds **(A)** a circuit breaker (an automatic switch that stops calling a failing service) skips the primary for 60 seconds.
4. When both providers are rate-limited, requests wait in a short queue for at most 10 seconds **(A)**; after that the customer gets a "busy, please retry" reply.
5. If no provider can be reached at all, the customer sees a polite "please try again" message and is offered a human handover. Nothing is silently dropped. T0, T1 and cache hits keep working because they need no model.

---

## 8. Deployment overview

Everything runs in one cloud region across three availability zones (reference build: AWS Mumbai, `ap-south-1`), on managed Kubernetes. If one zone fails, the other two carry the load.

```mermaid
flowchart TB
    USERS["Customers and agents"]
    ED["edge<br/>runs outside our region"]
    LB["Regional load balancer<br/>spreads requests over three zones"]
    subgraph REGION["One cloud region, three availability zones"]
        subgraph ZA["Zone A"]
            GWA["api-gateway, identity"]
            APIA["chat-api<br/>1 to 4 copies"]
            MGA["model-gateway"]
            WKA["ingestion-worker, async-worker"]
            CDCA["cdc-connector<br/>single active copy"]
            PGA["postgres primary"]
            DSA["redis primary, kafka broker"]
            VDA["vector-db node"]
        end
        subgraph ZB["Zone B"]
            GWB["api-gateway, identity"]
            APIB["chat-api<br/>1 to 4 copies"]
            MGB["model-gateway"]
            WKB["ingestion-worker, async-worker"]
            PGB["postgres standby"]
            DSB["redis replica, kafka broker"]
            VDB["vector-db node"]
        end
        subgraph ZC["Zone C"]
            GWC["api-gateway, identity"]
            APIC["chat-api<br/>1 to 4 copies"]
            MGC["model-gateway"]
            WKC["ingestion-worker, async-worker"]
            DSC["redis replica, kafka broker"]
            VDC["vector-db node"]
        end
    end

    USERS --> ED --> LB
    LB --> GWA
    LB --> GWB
    LB --> GWC
    GWA --> APIA
    GWB --> APIB
    GWC --> APIC
    PGA -->|"continuous copy"| PGB

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class ED,LB,GWA,GWB,GWC door
    class APIA,APIB,APIC route
    class MGA,MGB,MGC model
    class WKA,WKB,WKC,PGA,PGB,DSA,DSB,DSC data
    class CDCA,VDA,VDB,VDC know
    class USERS ext
```

**How to read this:** each large box is one zone. A container that appears in all three zones keeps working when a zone is lost. The database has a primary in one zone and a standby in a second zone that receives a continuous copy. Only `cdc-connector` runs as a single active copy; Kubernetes restarts it in another zone if its zone fails, and it continues from where it stopped.

| Container | Copies | Notes |
|---|---|---|
| `chat-api` | 3 to 12, spread evenly over the zones | scales on CPU at 60% and on in-flight requests |
| `api-gateway`, `identity`, `model-gateway` | at least one per zone **(A)** | stateless, so any copy can serve any request |
| `ingestion-worker`, `async-worker` | scale on queue lag (how many events are waiting) | a lost copy only delays background work |
| `cdc-connector` | one active copy | resumes from its saved position after a restart |
| `postgres` | primary plus a standby in a second zone | daily snapshots and point-in-time recovery; lose at most 15 minutes of data and be back within 1 hour **(A)** |
| `redis`, `kafka`, `vector-db` | one node per zone **(A)**: Redis as a primary and two replicas, Kafka as three brokers, Qdrant as three nodes | each keeps copies of its data on the other nodes |
| `object-store`, `edge`, observability back ends | managed services | they span zones on their own |

Delivery uses GitHub Actions: test, build, scan, deploy to `staging`, smoke test, manual approval, then `prod`. Details are in the deployment document.

---

## 9. Cross-cutting concerns

### 9.1 Security

- **Identity.** Every endpoint except `GET /healthz` and `GET /readyz` needs a bearer token issued by `identity`. The gateway checks it; `chat-api` checks the role again.
- **Least access.** Four human roles (`customer`, `agent`, `knowledge_admin`, `platform_admin`) and one machine role (`service`). A customer can only see their own data.
- **Tools cannot be tricked.** The server adds the signed-in customer's ID to every tool call. The model never supplies it.
- **Money needs a click.** A refund is created only after the customer confirms a pending action.
- **Keys.** Real provider keys exist only inside `model-gateway`. Other services hold internal proxy keys. All secrets live in the cloud secret manager, never in code or images.
- **Personal data.** It is masked before any model call and before any log line. Message text is stored only after masking.
- **Audit.** Every admin and agent action writes a row to `audit_log`.

### 9.2 Observability

- Every request carries one `trace_id` from S1 to S11, so one slow reply can be followed through every container.
- Metrics, logs and traces flow through OpenTelemetry to Datadog. AI calls are also traced in LangSmith, with prompt, reply, tokens and cost.
- Every model call writes an `llm_calls` row with `cost_inr`, so spend can be explained per tier, per day and per user.
- The alerts that page a person: P95 reply time above 3,000 ms for 5 minutes, availability below 99.9% over 1 hour, AI spend above ₹10,000 in a day. Softer warnings cover first-word time, cache hit rate below 20%, T4 share above 15%, guardrail blocks, tool correctness below 98% and a handover waiting more than 5 minutes.

### 9.3 Configuration

- **Feature flags** live in the `feature_flags` table and are cached in Redis for 30 seconds (`flags:snapshot`). They switch parts of the pipeline on or off and hold tunable values such as `cache.semantic.threshold`. A platform admin changes them with `PUT /admin/flags/{key}` without a deploy.
- **Prompts** are versioned rows in `prompt_templates`, so a prompt change can be rolled back like code.
- **Environment settings** (addresses, pool sizes) are set per environment: `dev`, `staging`, `prod`.
- **Safety net.** `spend.daily_hard_cap_inr` (₹12,000) switches T4 off for the day when it is passed.

### 9.4 What happens when a dependency fails

The rule: degrade to a simpler, safe answer rather than fail completely, and never fail silently.

| If this is down | What still works | What the customer sees | How we recover |
|---|---|---|---|
| `redis` | the whole pipeline; the gateway falls back to counting requests in the memory of each gateway copy, with a stricter limit; `chat-api` allows the request without a budget check and reads flags from the `feature_flags` table | nothing unusual | Redis nodes in other zones take over; budgets are rebuilt from `usage_daily` and `llm_calls`; spend stays bounded by the per-service budgets in `model-gateway` |
| `vector-db` (Qdrant) | T0, T1 and T5; the cache is treated as a miss; guardrail layer L2 is skipped while L1 and the output checks still run | policy questions get "I cannot look that up right now" with an offer of a human | another Qdrant node serves the collections; `/readyz` reports the service as degraded |
| `kafka` | all chat replies | nothing during the chat; usage roll-ups, evaluations and notifications are late | events that cannot be published are written to `outbox_events` and sent when Kafka returns; document changes wait in the outbox, so none is lost, but SLO-6 is at risk and an alert fires |
| `postgres` | nothing that needs to read or save a conversation | "Service is temporarily unavailable" (503 `upstream_unavailable`) | the standby in the second zone takes over; recovery targets are 15 minutes of data and 1 hour of time **(A)** |
| one AI provider | everything; the gateway retries once, then uses the fallback alias | at most a slower reply | the circuit breaker skips the failing provider for 60 seconds, then tries again |
| all AI providers | T0, T1, cache hits and T5 | "Please try again" with an offer of a human handover | automatic, as soon as a provider answers |
| a commerce system (OMS, Pricing, Payments) | all tiers that do not need that system | "I cannot check that right now" with an offer of a human; a refund in progress is marked `failed` and is never sent twice | reads are retried briefly; refund calls are retried only with the same idempotency key |
| `identity` | signed-in customers, because the gateway checks tokens with cached signing keys | new sign-ins fail until it returns | Keycloak copies in other zones take over |

---

## 10. Key trade-offs

Each row is a choice where a reasonable team could have gone the other way. The full reasoning is in the architecture decision records.

| We chose | Instead of | We gain | We give up | Record |
|---|---|---|---|---|
| a modular monolith for `chat-api` | many microservices | one thing to deploy and debug; no network hops between stages; fits a load of 6 requests per second | independent scaling per module, until we split one out | ADR-001 |
| a graph of fixed stages (LangGraph) | a free-running AI agent that decides its own steps | predictable cost, order and safety checks | some flexibility on unusual requests | ADR-003 |
| speed limits at the gateway, token budgets in `chat-api` | one place for both | cheap rejection at the door; budgets that understand tokens and plans | two places to look when a request is refused | ADR-005 |
| guardrails ordered cheapest first | a model judging every message | most messages are cleared in about 60 ms at almost no cost | a small chance that a novel attack passes L1 and L2; the output checks are the second net | ADR-006 |
| a semantic cache with strict rules | caching every answer, or none | large savings on repeated policy questions with no risk of showing personal or live data | no cache benefit on order, price and refund questions | ADR-007 |
| change data capture with an outbox | re-indexing all documents on a nightly schedule | fresh knowledge within 5 minutes and no lost change | more moving parts: Debezium and Kafka | ADR-009 |
| a router with six tiers; small model first | sending everything to the large model | spend under ₹3,00,000 per month and faster replies | routing mistakes are possible; escalation rules catch them | ADR-010, ADR-011 |
| one model gateway with a backup provider | calling a provider directly from `chat-api` | failover, one place for keys and budgets | one more hop and one more service to run | ADR-012 |
| a human for cancellations and disputes | letting the AI try | no costly mistakes on money and trust | agent time on cases the AI could sometimes solve | ADR-013 |
| Server-Sent Events | WebSockets | simple one-way streaming that passes through firewalls and the gateway easily | no push from client to server on the same connection | ADR-014 |
| checking streamed replies one sentence at a time | checking only when the reply is complete | fast first words and no unsafe sentence on screen | a short hold on each sentence | ADR-022 |
| one region with three zones | several regions | simple data handling and lower cost | the service is down if the whole region fails | ADR-020 |

---

## 11. What we leave to the low-level design

This document stops at the level of containers and stages. The following are deliberately left out and are specified elsewhere:

| Left out here | Where it is specified |
|---|---|
| module interfaces, function signatures and data classes of `chat-api` | [03 · Low-level design](03-lld-low-level-design.md) |
| the LangGraph graph: nodes, edges and conditional edges | [03 · Low-level design](03-lld-low-level-design.md) |
| exact algorithms for routing, guardrails, cache, quota and the flag resolver | [03 · Low-level design](03-lld-low-level-design.md) |
| timeouts, retries and fallbacks per dependency | [03 · Low-level design](03-lld-low-level-design.md) |
| internals of `ingestion-worker` and `async-worker` | [03 · Low-level design](03-lld-low-level-design.md) |
| tables, columns, indexes and relationships | [04 · Data architecture](04-data-architecture-and-erd.md), [05 · Schema dictionary](05-database-schema-dictionary.md) |
| request and response formats | [06 · API specification](06-api-specification.md), [openapi.yaml](openapi.yaml) |
| capacity sums and scaling rules | [09 · Traffic management and capacity](09-traffic-management-and-capacity.md) |
| prompts, models, evaluation and the cost estimate | [10 · AI and ML architecture](10-ai-ml-architecture.md) |
| threat model and controls | [11 · Security architecture](11-security-architecture.md) |
| cluster layout, pipelines and runbooks | [13 · Deployment and infrastructure](13-deployment-and-infrastructure.md) |

---

## Related documents

- [00 · Index](00-index.md)
- [Canonical reference](_canonical-reference.md)
- [01 · Vision and scope](01-vision-and-scope.md)
- [03 · Low-level design](03-lld-low-level-design.md)
- [04 · Data architecture and ERD](04-data-architecture-and-erd.md)
- [06 · API specification](06-api-specification.md)
- [07 · Data flow diagrams](07-data-flow-diagrams.md)
- [08 · Sequence diagrams](08-sequence-diagrams.md)
- [09 · Traffic management and capacity](09-traffic-management-and-capacity.md)
- [10 · AI and ML architecture](10-ai-ml-architecture.md)
- [11 · Security architecture](11-security-architecture.md)
- [13 · Deployment and infrastructure](13-deployment-and-infrastructure.md)
- [14 · Non-functional requirements](14-non-functional-requirements.md)
- [16 · Architecture decision records](16-architecture-decision-records.md)
- [Architecture diagrams](diagrams/ARCHITECTURE.md)
