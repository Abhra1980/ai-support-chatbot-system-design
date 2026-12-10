# 16 · Architecture decision records

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** every design is a pile of choices. This document writes down the 22 most important ones: what we chose, what else we looked at, why we chose as we did, and what would make us think again. When someone later asks "why on earth did they build it this way?", the answer is here.

## Contents

- [1. What a decision record is](#1-what-a-decision-record-is)
- [2. Summary of all decisions](#2-summary-of-all-decisions)
- [3. The records](#3-the-records)
  - Shape of the application: [ADR-001](#adr-001--build-chat-api-as-a-modular-monolith-not-many-microservices) · [ADR-002](#adr-002--python-and-fastapi-for-the-orchestrator) · [ADR-003](#adr-003--langgraph-to-express-the-request-pipeline-as-a-graph)
  - Front door: [ADR-004](#adr-004--keycloak-with-openid-connect-for-identity) · [ADR-005](#adr-005--speed-limits-at-the-gateway-token-budgets-inside-chat-api)
  - Safety: [ADR-006](#adr-006--guardrails-ordered-cheapest-first-rules-meaning-match-model-as-judge) · [ADR-021](#adr-021--mask-personal-data-before-any-model-call-and-before-any-log-line) · [ADR-022](#adr-022--check-streamed-replies-one-sentence-at-a-time)
  - Knowledge and memory: [ADR-007](#adr-007--semantic-cache-with-strict-rules-on-what-may-be-cached) · [ADR-008](#adr-008--qdrant-as-the-vector-database) · [ADR-009](#adr-009--change-data-capture-outbox-plus-debezium-to-keep-knowledge-fresh)
  - Routing and models: [ADR-010](#adr-010--a-router-with-six-tiers-following-minimum-sufficient-intelligence) · [ADR-011](#adr-011--small-model-first-large-model-only-on-escalation) · [ADR-012](#adr-012--litellm-as-the-model-gateway-with-a-second-provider-as-backup)
  - People and the screen: [ADR-013](#adr-013--cancellations-and-disputes-always-go-to-a-human) · [ADR-014](#adr-014--server-sent-events-for-streaming-not-websockets)
  - Data and events: [ADR-015](#adr-015--postgresql-as-the-system-of-record) · [ADR-016](#adr-016--redis-for-counters-limits-and-short-lived-state) · [ADR-017](#adr-017--kafka-for-events-and-background-jobs)
  - Running it: [ADR-018](#adr-018--opentelemetry-with-datadog-and-langsmith-for-observability) · [ADR-019](#adr-019--kubernetes-terraform-and-github-actions-for-delivery) · [ADR-020](#adr-020--one-region-with-three-zones-for-version-1)
- [Related documents](#related-documents)

---

## 1. What a decision record is

An **architecture decision record** (ADR) is a short note about one important design choice. "Architecture" here simply means the big, hard-to-change parts of a system: which pieces exist, how they talk, and where data lives.

We write these records for three reasons:

- **Memory.** In a year, nobody will remember why we picked one tool over another. The record does.
- **Honesty.** Every choice has a cost. Writing the cost down stops us from pretending a choice was free.
- **Change.** A decision is right for a certain situation. When the situation changes, the record tells us which decision to open again.

Every record uses the same seven parts:

| Part | What it holds |
|---|---|
| **Status** | where the decision stands: *Proposed* (under discussion), *Accepted* (in force), or *Superseded* (replaced by a later record) |
| **Context** | the problem, in plain words |
| **Decision** | what we chose |
| **Options considered** | the choices we weighed, each with one point for and one against |
| **Why** | the reasoning that tipped the balance |
| **Consequences** | what follows from the choice, good and bad |
| **Revisit when** | the sign that would make us reconsider |

Two rules keep the records trustworthy:

1. **A record is never rewritten.** If we change our mind, we add a new record and mark the old one *Superseded*. The history stays readable.
2. **Numbers and titles are fixed** in the canonical reference. Other documents point to a record by its number, such as ADR-007.

Fourteen of the records include a small diagram, where a picture explains the choice faster than words. Values marked **(A)** are starting assumptions that the business must confirm.

---

## 2. Summary of all decisions

| ADR | Title | Status | Part of the system it affects |
|---|---|---|---|
| [ADR-001](#adr-001--build-chat-api-as-a-modular-monolith-not-many-microservices) | Build `chat-api` as a modular monolith, not many microservices | Accepted | `chat-api` as a whole |
| [ADR-002](#adr-002--python-and-fastapi-for-the-orchestrator) | Python and FastAPI for the orchestrator | Accepted | `chat-api`, workers |
| [ADR-003](#adr-003--langgraph-to-express-the-request-pipeline-as-a-graph) | LangGraph to express the request pipeline as a graph | Accepted | `chat-api` pipeline, stages S3 to S11 |
| [ADR-004](#adr-004--keycloak-with-openid-connect-for-identity) | Keycloak with OpenID Connect for identity | Accepted | `identity`, `api-gateway`, both front ends |
| [ADR-005](#adr-005--speed-limits-at-the-gateway-token-budgets-inside-chat-api) | Speed limits at the gateway, token budgets inside `chat-api` | Accepted | `api-gateway`, `quota` module, `redis` |
| [ADR-006](#adr-006--guardrails-ordered-cheapest-first-rules-meaning-match-model-as-judge) | Guardrails ordered cheapest first: rules, meaning match, model as judge | Accepted | `guardrails` module, stages S4 and S9 |
| [ADR-007](#adr-007--semantic-cache-with-strict-rules-on-what-may-be-cached) | Semantic cache with strict rules on what may be cached | Accepted | `cache` module, stage S5 |
| [ADR-008](#adr-008--qdrant-as-the-vector-database) | Qdrant as the vector database | Accepted | `vector-db` |
| [ADR-009](#adr-009--change-data-capture-outbox-plus-debezium-to-keep-knowledge-fresh) | Change data capture (outbox plus Debezium) to keep knowledge fresh | Accepted | `cdc-connector`, `ingestion-worker`, knowledge pipeline |
| [ADR-010](#adr-010--a-router-with-six-tiers-following-minimum-sufficient-intelligence) | A router with six tiers, following minimum sufficient intelligence | Accepted | `router` module, `handlers`, stages S6 and S7 |
| [ADR-011](#adr-011--small-model-first-large-model-only-on-escalation) | Small model first, large model only on escalation | Accepted | `router`, `handlers`, model aliases |
| [ADR-012](#adr-012--litellm-as-the-model-gateway-with-a-second-provider-as-backup) | LiteLLM as the model gateway with a second provider as backup | Accepted | `model-gateway`, stage S8 |
| [ADR-013](#adr-013--cancellations-and-disputes-always-go-to-a-human) | Cancellations and disputes always go to a human | Accepted | `handoff` module, `agent-console`, tier T5 |
| [ADR-014](#adr-014--server-sent-events-for-streaming-not-websockets) | Server-Sent Events for streaming, not WebSockets | Accepted | `streaming` module, `web-chat`, stage S10 |
| [ADR-015](#adr-015--postgresql-as-the-system-of-record) | PostgreSQL as the system of record | Accepted | `postgres` |
| [ADR-016](#adr-016--redis-for-counters-limits-and-short-lived-state) | Redis for counters, limits and short-lived state | Accepted | `redis` |
| [ADR-017](#adr-017--kafka-for-events-and-background-jobs) | Kafka for events and background jobs | Accepted | `kafka`, `async-worker`, `ingestion-worker` |
| [ADR-018](#adr-018--opentelemetry-with-datadog-and-langsmith-for-observability) | OpenTelemetry with Datadog and LangSmith for observability | Accepted | `observability`, `telemetry` module |
| [ADR-019](#adr-019--kubernetes-terraform-and-github-actions-for-delivery) | Kubernetes, Terraform and GitHub Actions for delivery | Accepted | runtime, environments, pipeline |
| [ADR-020](#adr-020--one-region-with-three-zones-for-version-1) | One region with three zones for version 1 | Accepted | infrastructure layout |
| [ADR-021](#adr-021--mask-personal-data-before-any-model-call-and-before-any-log-line) | Mask personal data before any model call and before any log line | Accepted | `guardrails` and `telemetry` modules |
| [ADR-022](#adr-022--check-streamed-replies-one-sentence-at-a-time) | Check streamed replies one sentence at a time | Accepted | `guardrails` (`StreamGuard`), `streaming` module |

---

## 3. The records

### ADR-001 · Build `chat-api` as a modular monolith, not many microservices

**Status:** Accepted

**Context:** A customer message passes eleven stages, and nine of them (S3 to S11) are our own logic. We could run each stage as its own small service (a "microservice"), or keep them together in one program. Our load is modest (about 6 requests per second at peak), the team is small, and a whole reply must finish within 3,000 ms.

**Decision:** We build `chat-api` as a **modular monolith**: one deployable service, split inside into thirteen modules (`api`, `quota`, `guardrails`, `cache`, `router`, `handlers`, `rag`, `tools`, `llm`, `handoff`, `streaming`, `telemetry`, `flags`). Each module has a clear interface, and modules talk to each other only through those interfaces.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Modular monolith (chosen) | one thing to deploy, test and trace; a call between stages is an in-memory function call that costs no network time | all modules scale together and fail together |
| One microservice per stage | each stage can be scaled and released on its own | every hop between stages adds network delay and a new way to fail; far more to operate than a small team can carry |
| A plain monolith with no module rules | fastest to start | becomes a tangle that can never be split |

```mermaid
flowchart TB
    subgraph CH["Chosen · modular monolith"]
        G1["api-gateway"]
        CA["chat-api · one deployable service<br/>modules inside: quota, guardrails,<br/>cache, router, handlers, streaming"]
        G1 -->|"one network hop"| CA
    end
    subgraph RJ["Rejected · one service per stage"]
        G2["api-gateway"]
        S1["quota service"]
        S2["guardrails service"]
        S3["cache service"]
        S4["router service"]
        G2 -->|"hop"| S1
        S1 -->|"hop"| S2
        S2 -->|"hop"| S3
        S3 -->|"hop"| S4
    end

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    class G1,G2,S1 door
    class CA,S4 route
    class S2 guard
    class S3 cache
```

**How to read this:** the top box is what we build: the gateway makes one network hop, and everything after that happens inside one service. The bottom box is what we turned down: each stage is a separate service, so one customer message makes hop after hop across the network, and each hop adds delay and a chance of failure.

**Why:** Three facts decided it. First, time: nine in-memory steps cost almost nothing, while nine network hops would eat a real slice of the 3,000 ms budget. Second, people: a handful of engineers can run one service well, but not a dozen. Third, load: 3 to 12 replicas of one service comfortably cover our peak. The clear module interfaces keep the door open: any module can become its own service later without rewriting the others.

**Consequences:**

- Good: one deployment, one trace per request, simple local development, and simple debugging.
- Good: module boundaries are checked automatically in the pipeline, so the structure cannot quietly rot.
- Bad: a crash or a memory problem in one module affects every stage.
- Bad: all modules are released together and scale together, even if only one is busy.

**Revisit when:** one module needs many more replicas than the rest, or a different release rhythm; or more than one team works in `chat-api` and they start to block each other.

---

### ADR-002 · Python and FastAPI for the orchestrator

**Status:** Accepted

**Context:** `chat-api` is the orchestrator: it calls models, databases and commerce systems and stitches the results together. Most of its time is spent waiting for those others to answer, not computing. It needs first-class AI libraries, good support for streaming, and strict checking of incoming requests.

**Decision:** We write `chat-api` in Python 3.12 with the FastAPI framework. All calls to other systems are asynchronous (the program can serve other requests while it waits). Type hints are checked in the pipeline, and every request body is validated in the `api` module before any other code sees it.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Python and FastAPI (chosen) | the richest set of AI and data libraries; built for asynchronous work; produces the API description automatically | slower than compiled languages for heavy computing |
| TypeScript on Node.js | same language as the front ends; strong at streaming | AI libraries tend to arrive later and less complete |
| Java with Spring Boot | mature, fast, excellent tooling | heavier to write and run; fewer AI libraries |
| Go | very fast; simple to deploy | few AI libraries; much more to write by hand |

**Why:** The work is waiting, not computing, so raw speed matters little. The pipeline library we chose (ADR-003) and the evaluation tools are Python-first. `ingestion-worker` and `async-worker` are also Python, so the whole back end shares one language and one set of skills. FastAPI generates the API description from the code, which keeps `openapi.yaml` and the running service in step.

**Consequences:**

- Good: new AI techniques can usually be tried the week they appear.
- Good: one language across `chat-api` and both workers.
- Bad: one blocking call inside asynchronous code can stall many requests at once; this needs discipline and review.
- Bad: heavy computing inside a request (for example a very large set of L1 pattern rules) must be kept small or moved out.

**Revisit when:** measurements show that the language or framework itself, rather than waiting for models, uses a meaningful share of the 3,000 ms budget.

---

### ADR-003 · LangGraph to express the request pipeline as a graph

**Status:** Accepted

**Context:** The request pipeline is not a straight line. A cache hit skips stages S6 to S8. Low classifier confidence moves a message up to T4. A T3 answer that fails the grounding check is retried once at T4. A guardrail can block or open a handover. Written as nested "if this, then that" code, these branches become hard to read, test and trace.

**Decision:** We describe the pipeline as a graph using LangGraph. Each stage is a node, each allowed jump is an edge, and one state object travels along the edges. The graph is fixed by us. The AI model never invents a path of its own.

**Options considered:**

| Option | For | Against |
|---|---|---|
| LangGraph (chosen) | branches and retries are explicit and visible; hooks for streaming and tracing are built in | a young library that changes often |
| Hand-written pipeline code | no outside dependency; full control | branching logic spreads through the code; we rebuild tracing and retries ourselves |
| A free-roaming agent framework, where the model decides each next step | flexible for open-ended tasks | unpredictable cost, time and behaviour; very hard to prove safe |
| A general workflow engine | reliable for long-running work | built for jobs that take minutes or hours, not a 3-second reply |

**Why:** The nodes map one-to-one onto the stage IDs S3 to S11, so the code reads like the design. Each node can be tested alone. The escalation rules live on the edges, in one place. And a trace shows exactly which path a request took, which is what we need when a customer asks "why did the bot say that?".

**Consequences:**

- Good: the design documents and the code share the same picture.
- Good: adding a stage means adding a node and its edges, not rewriting a tangle.
- Bad: library updates may break us. We pin versions and keep our handlers behind our own interfaces, so that only a thin layer knows the library.
- Bad: the team must learn one more tool.

**Revisit when:** upgrades cost more time than the library saves, or the pipeline becomes simple enough that plain code would be clearer.

---

### ADR-004 · Keycloak with OpenID Connect for identity

**Status:** Accepted

**Context:** Three kinds of caller must prove who they are: shoppers, staff and other programs. Shoppers want to sign in with accounts they already have. Staff should use the company's single sign-on. Handling passwords and tokens ourselves is a well-known way to get hurt.

**Decision:** We run Keycloak as the `identity` service and use OpenID Connect, a standard way for an app to learn who a person is. Browser apps use the authorisation-code flow with PKCE. `api-gateway` checks every token against the public key set that `identity` publishes.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Keycloak, run by us (chosen) | open standard; sign-in with other accounts and staff single sign-on included; identity data stays in our region; no fee per user | we must run, patch and upgrade it |
| A hosted identity service | nothing to operate | cost grows with the number of users; customer identities are held by another company |
| Build our own sign-in | full control | storing passwords and issuing tokens is easy to get wrong and costly when wrong |
| Reuse the shop's session cookie directly | no new sign-in step | ties us to the shop's internals; no roles for staff or programs; a poor fit for an API |

**Why:** A standard protocol means every service sees one token format, whatever sign-in method was used. Keycloak covers all three kinds of caller and all five roles without custom code. Running it ourselves keeps identity data inside our own network and region.

**Consequences:**

- Good: `chat-api` never sees a password.
- Good: adding another sign-in method later is configuration, not code.
- Bad: `identity` becomes critical. If it is down, nobody new can sign in (people already signed in continue until their tokens expire). It must run as more than one replica across zones **(A)**.
- Bad: upgrades need care and rehearsal in `staging`.

**Revisit when:** the company settles on a single identity service for all its products, or operating Keycloak takes more effort than it is worth.

---

### ADR-005 · Speed limits at the gateway, token budgets inside `chat-api`

**Status:** Accepted

**Context:** We need two different kinds of limit. A **speed limit** asks "how fast is this user sending?" and can be judged from the request alone. A **token budget** asks "how much AI has this user consumed today and this month?" and is only known after the model has answered. One place cannot do both well.

**Decision:** `api-gateway` enforces speed limits with counters in `redis`: 10 messages per minute per user (`rl:user:{user_id}`) and 30 requests per minute per address before sign-in (`rl:ip:{ip_hash}`). Over the limit, it answers 429 `rate_limited` with a `Retry-After` header. Inside `chat-api`, the `quota` module enforces the daily and monthly token budgets: `check_budget` runs at stage S3 and `record_usage` runs at stage S11. Over budget, it answers 429 `quota_exceeded`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Split: speed at the gateway, tokens in `chat-api` (chosen) | each limit sits where the needed facts are; floods are refused before they reach application code | two places to configure and to explain |
| Everything at the gateway | one place for all limits | the gateway does not know token counts and would have to read every reply |
| Everything in `chat-api` | one code base | floods reach and load the application before they are refused |

```mermaid
flowchart LR
    U["Customer message"]
    GW{"api-gateway<br/>more than 10 messages<br/>this minute?"}
    R1["429 rate_limited<br/>with Retry-After"]
    QT{"chat-api quota module<br/>token budget left?"}
    R2["429 quota_exceeded"]
    PL["Rest of the pipeline<br/>S4 to S10"]
    RU["record_usage<br/>adds the tokens used"]
    RD["redis counters"]

    U --> GW
    GW -->|"yes"| R1
    GW -->|"no"| QT
    QT -->|"no"| R2
    QT -->|"yes"| PL
    PL --> RU
    GW -.->|"counts messages"| RD
    RU -.->|"counts tokens"| RD

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class U ext
    class GW,QT,RU door
    class R1,R2 guard
    class PL route
    class RD data
```

**How to read this:** follow the message from left to right. It meets two checks in a row. The first diamond is the gateway asking "too fast?"; the second is `chat-api` asking "any budget left?". Each "wrong" answer leads to its own refusal, with its own error code. Only a message that passes both reaches the rest of the pipeline, and its token use is counted at the end.

**Why:** A security desk at a building entrance can count how many times you walk in, but it cannot know how much electricity you used inside. In the same way, the gateway can count requests cheaply and early, but only `chat-api` knows what a reply cost.

**Consequences:**

- Good: a flood of requests is stopped at the door and never touches a model.
- Good: budgets can use facts only the application has, such as the user's plan.
- Bad: two different problems share HTTP status 429. Clients must read the `code` field to tell them apart.
- Bad: the budget is checked before the reply is written, so a user can overshoot by at most one reply.

**Revisit when:** we need limits that depend on facts the gateway cannot see, such as a separate speed limit per intent or per tier.

---

### ADR-006 · Guardrails ordered cheapest first: rules, meaning match, model as judge

**Status:** Accepted

**Context:** Every message must be checked for tricks, abuse and personal data. A model acting as judge is the most accurate check, but it takes about 300 ms and costs tokens. Simple rules are almost free, but a reworded attack slips past them. Input guardrails have only about 60 ms of the 3,000 ms time budget.

**Decision:** We use three layers, cheapest first. **L1**: keyword and pattern rules, under 5 ms. **L2**: a meaning match against known attack phrases stored in `guardrail_patterns`, about 50 ms. **L3**: a small model (`small-fast`) acting as judge, about 300 ms. A later layer runs only when an earlier one is unsure. L2 scores **(A)**: below 0.75 allow, 0.75 to 0.88 ask L3, above 0.88 block.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Three layers, cheapest first (chosen) | most messages are cleared in about 55 ms at almost no cost; hard cases still get a careful look | three things to maintain and tune |
| A model as judge on every message | simplest; most thorough | adds about 300 ms and a model call to every single message |
| Rules only | fastest and cheapest | reworded attacks get through |
| An outside moderation service only | nothing to build | not tuned to shopping tricks such as demands for a discount; customer text goes to one more company |

```mermaid
flowchart LR
    M["Every message"]
    L1{"L1 rules<br/>under 5 ms"}
    L2{"L2 meaning match<br/>about 50 ms"}
    L3{"L3 small model as judge<br/>about 300 ms"}
    OK["allow or mask<br/>continue"]
    NO["block or escalate"]

    M --> L1
    L1 -->|"clear attack"| NO
    L1 -->|"not sure"| L2
    L2 -->|"score below 0.75"| OK
    L2 -->|"score above 0.88"| NO
    L2 -->|"in between"| L3
    L3 -->|"safe"| OK
    L3 -->|"not safe"| NO

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class M ext
    class L1,L2,NO guard
    class L3 model
    class OK route
```

**How to read this:** every message enters on the left and meets the cheapest check first. Most messages leave after the second diamond. Only the unclear middle band travels on to the third diamond, the small model, which is the slow and costly one.

**Why:** It is how airport security works: everyone walks through the quick scanner, and only a few bags are opened by hand. Checking everyone by hand would be safest, but the queue would never move.

**Consequences:**

- Good: the usual cost of input safety is about 55 ms and no model call.
- Good: a new attack wording is added to `guardrail_patterns` without a release.
- Bad: the list of attack phrases and the thresholds need regular care.
- Bad: an attack unlike anything on the list can pass L1 and L2 with a low score. That is why output is checked too, and why tools have their own limits.

**Revisit when:** L3 is called for a large share of messages (so L2 is no longer filtering), or real attacks are found to have passed all three layers.

---

### ADR-007 · Semantic cache with strict rules on what may be cached

**Status:** Accepted

**Context:** Many customers ask the same general questions in different words. Answering each one from scratch costs tokens and time. A cache would help. But a cache that hands one customer's order details to another, or yesterday's price to today's shopper, is far worse than no cache at all.

**Decision:** We keep a **semantic cache**: a store of earlier answers, matched by meaning. A hit needs a cosine similarity of 0.90 or higher **(A)** within the same locale and intent, and entries live for 24 hours **(A)**. Strict rules surround it. Questions that look personal or live ("my order", an order number, "price", "stock") skip the cache. An answer is stored only when the intent is cacheable, no tool was used, the answer passed stage S9 and it holds no personal data. Each entry records its source documents, so that a document change clears exactly the entries built from it.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Semantic cache with strict rules (chosen) | saves cost and time on repeated general questions; cannot serve personal or live data | more rules to build; fewer hits than caching everything |
| No cache | nothing can go wrong | full price for every repeated question |
| Exact-text cache | trivial and safe | "What is your return policy?" and "How do returns work?" never match |
| Semantic cache for every question | most hits | will sooner or later serve one person's answer, or an old price, to someone else |

```mermaid
flowchart TB
    Q["Customer question"]
    P{"Personal or live?<br/>my order, order number,<br/>price, stock"}
    SK["Skip the cache<br/>go to the router"]
    LK{"Similar question saved?<br/>similarity 0.90 or higher"}
    HIT["Use the saved answer<br/>still checked at S9"]
    MISS["Answer through<br/>the pipeline"]
    ST{"Cacheable intent, no tool,<br/>passed S9, no personal data?"}
    SV["Store the answer with<br/>its source documents"]

    Q --> P
    P -->|"yes"| SK
    P -->|"no"| LK
    LK -->|"yes"| HIT
    LK -->|"no"| MISS
    MISS --> ST
    ST -->|"yes"| SV

    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class Q ext
    class P,LK,HIT,ST,SV cache
    class SK,MISS route
```

**How to read this:** there are two gates. The first diamond decides whether the question may even look in the cache. The last diamond decides whether a fresh answer may be put into it. A saved answer is reused only when both gates agree: it passed the last gate on the day it was stored, and the new question passes the first gate at the moment it is asked.

**Why:** The saving is real only for general questions, and those are also the only ones that are safe to share. So the rule "cache only what is general" gives up very little and removes the dangerous cases entirely.

**Consequences:**

- Good: repeated policy questions are answered quickly and with no model call.
- Good: when a document changes, only the answers built from it are cleared.
- Bad: every cacheable question pays for a lookup (about 120 ms in the time budget), even on a miss.
- Bad: the threshold needs tuning. Too low, and the wrong answer is reused; too high, and there are few hits.

**Revisit when:** the hit rate on cacheable intents stays below 20%, or a review of hits finds answers reused for questions that were not truly the same.

---

### ADR-008 · Qdrant as the vector database

**Status:** Accepted

**Context:** Three parts of the system search by meaning: retrieval of document chunks, the semantic cache, and the L2 guardrail. Each search must also filter, for example "only active chunks in the user's locale". All three sit on the path of a customer's request, so they must be fast and predictable.

**Decision:** We use Qdrant as `vector-db`, with three collections: `kb_chunks`, `semantic_cache` and `guardrail_patterns`. All use 1,024 dimensions and cosine distance.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Qdrant (chosen) | built for search by meaning combined with filters; open source; runs inside our own region | one more data store to run and back up |
| A vector extension inside PostgreSQL | no new system; vectors live beside our tables | search load competes with the system of record; fewer tuning options as data grows |
| A fully managed vector service | nothing to operate | our data sits with another company; one more outside system on the path of every request |
| A general search engine with vector support | adds keyword search as well | heavier to run; more than version 1 needs |

**Why:** A purpose-built store keeps the three searches fast and keeps their load away from `postgres`. Filtering and similarity happen in one query. Being open source and self-run, it keeps document text and cached answers inside our network.

**Consequences:**

- Good: search speed does not depend on how busy the system of record is.
- Good: one store serves knowledge, cache and guardrails.
- Bad: two stores must be kept in step. A chunk row in `postgres` and its vector in Qdrant are linked by `vector_point_id`, and the re-index job can rebuild the vectors from the rows.
- Bad: if `vector-db` is unavailable, T3 answers, the cache and L2 all stop. The bot then says it cannot answer and offers a handover.

**Revisit when:** we want hybrid search (a version 2 idea), or the data stays so small that keeping vectors inside PostgreSQL would be simpler.

---

### ADR-009 · Change data capture (outbox plus Debezium) to keep knowledge fresh

**Status:** Accepted

**Context:** Policies change. A bot that quotes last month's return policy is wrong, and customers act on what it says. Our target is that a changed document is live in answers within 5 minutes **(A)**. So every change must reach the search index reliably and quickly.

**Decision:** We use the **outbox pattern** with **change data capture**. When an admin uploads a version, one database transaction writes the `document_versions` row and an `outbox_events` row together. `cdc-connector` (Debezium) watches the database's own change log and publishes `kb.document.changed`. `ingestion-worker` re-indexes only the changed chunks, then publishes `kb.index.completed` and `cache.invalidate`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Outbox plus change data capture (chosen) | the event is published if, and only if, the change was saved; changes flow within seconds | more parts: an outbox table, a connector, Kafka |
| Re-index everything every night | very simple | answers can be wrong for up to a day; unchanged text is embedded again for nothing |
| The application saves the change, then publishes the event itself | no connector needed | if the program stops between the two steps, the change is saved but never announced |
| A job that asks the database every minute what changed | no Kafka needed | slower; easy to miss or repeat a change; extra load on the database |

```mermaid
flowchart LR
    AD["Admin uploads<br/>a new version"]
    TX["postgres, one transaction<br/>document_versions<br/>and outbox_events"]
    CDC["cdc-connector<br/>reads the change log"]
    K1["kafka<br/>kb.document.changed"]
    IW["ingestion-worker<br/>re-indexes changed<br/>chunks only"]
    VD["vector-db<br/>kb_chunks"]
    K2["kafka<br/>cache.invalidate"]
    AW["async-worker<br/>clears matching<br/>cache entries"]

    AD --> TX
    TX --> CDC
    CDC --> K1
    K1 --> IW
    IW --> VD
    IW --> K2
    K2 --> AW

    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class AD ext
    class TX,K1,K2,AW data
    class CDC,IW,VD know
```

**How to read this:** follow the change from left to right. The key box is the second one: the document change and its announcement are saved in the same transaction, so one cannot exist without the other. From there the connector carries the announcement to Kafka, the worker updates the search index, and a second event tells the cache to forget answers built from the old text.

**Why:** The danger we are avoiding is the silent miss: a document that changed, while the index never heard about it. Writing the event in the same transaction as the change makes that impossible. Reading the database's own change log means the application does not have to remember to announce anything.

**Consequences:**

- Good: no change can be lost between the database and the index.
- Good: only changed chunks are embedded again, which saves money and time.
- Bad: the connector is one more thing to watch; if it falls behind, freshness suffers, so its delay is monitored.
- Bad: an event may arrive more than once. `ingestion-worker` must be safe to run twice on the same event; the chunk hash makes this so.

**Revisit when:** documents change so rarely that a simpler direct trigger would do, or running the connector costs more effort than the freshness is worth.

---

### ADR-010 · A router with six tiers, following minimum sufficient intelligence

**Status:** Accepted

**Context:** Customer messages differ enormously. "Hi" needs no AI at all. "Where is my order?" needs a lookup, not a language model. A policy question needs the right document and a small model. A few cases need real reasoning. Some need a person. Sending everything to a large model wastes money and time, and our target is about ₹0.20 per request.

**Decision:** A router sends each message to one of six tiers, T0 to T5, following one rule called **minimum sufficient intelligence**: use the simplest and cheapest method that solves the request. Fixed rules catch what they can (T0, T1). A small classifier (T2) names the intent of everything else and passes it to T1, T3, T4 or T5. Classifier confidence below 0.70 **(A)** moves the message up to T4.

**Options considered:**

| Option | For | Against |
|---|---|---|
| A six-tier router (chosen) | each message gets the cheapest handler that can do the job; the cost and speed targets come within reach | more handlers to build and test; a wrong route gives a poor answer |
| A large model for everything | simplest; strong answers | highest cost and slowest replies, even for "Hi" |
| Two tiers: a small model and a large model | simple | still pays a model for greetings and order lookups; no clear place for people |
| Let a large model choose the route | flexible | pays the large model on every message just to decide where it goes |

```mermaid
flowchart TB
    M["Customer message"]
    R{"Do fixed rules<br/>recognise it?"}
    T0["T0 fixed reply<br/>greetings, thanks"]
    T1["T1 rules plus tools<br/>order status, live price"]
    T2{"T2 small classifier<br/>names the intent"}
    T3["T3 RAG with a small model<br/>policy and how-to"]
    T4["T4 large model<br/>multi-step or unsure"]
    T5["T5 human agent<br/>cancellations, disputes"]

    M --> R
    R -->|"a greeting"| T0
    R -->|"order or price wording"| T1
    R -->|"no"| T2
    T2 -->|"order or price intent"| T1
    T2 -->|"policy or how-to intent"| T3
    T2 -->|"complex, or confidence<br/>below 0.70"| T4
    T2 -->|"cancel, dispute,<br/>complaint, wants a person"| T5

    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class M ext
    class R,T0,T1,T2 route
    class T3 know
    class T4 model
    class T5 human
```

**How to read this:** a message enters at the top. The first diamond is free: plain rules. Only what the rules do not recognise goes to the second diamond, the small classifier, which sorts it into one of four destinations. Cost rises from left to right: fixed replies cost nothing, and the large model and the human agent cost the most.

**Why:** A good support desk works the same way. The receptionist answers "where is the lift?" without calling the specialist. The specialist's time is kept for the questions that need it.

**Consequences:**

- Good: greetings and order lookups cost no model call at all.
- Good: the share of traffic per tier becomes a number we can watch and steer.
- Bad: a message sent to the wrong tier gets a weak answer. The confidence threshold and the escalation rules exist to catch this.
- Bad: six handlers to build, test and keep working.

**Revisit when:** T4 takes more than 15% of requests for a sustained period, or model prices change so much that separate tiers no longer pay for their complexity.

---

### ADR-011 · Small model first, large model only on escalation

**Status:** Accepted

**Context:** A large language model costs many times more per token than a small one and is slower to produce its first word. Yet most support questions are simple once the right policy text has been found. Using the large model for all of them would put the spend target out of reach.

**Decision:** The alias `small-fast` does the everyday work: classifying intent (T2), writing T3 answers, and judging at L3. The alias `large-smart` is used only on escalation: classifier confidence below 0.70 **(A)**, the intent `refund_complex`, or a T3 answer that fails the grounding check (retried once at T4). T4 can be switched off with `router.large_model.enabled`, and is switched off automatically for the day when spend passes `spend.daily_hard_cap_inr`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Small first, large on escalation (chosen) | low cost and a fast first word for most messages, with a safety net for hard ones | needs a trustworthy signal for when to escalate |
| Large model always | best quality for a single answer | spend target out of reach; slower first word |
| Small model always | cheapest | hard cases get weak answers and have nowhere to go |
| Run both and keep the better answer | highest quality | pays for both on every message |

```mermaid
flowchart LR
    Q["Policy question"]
    S["T3 answer<br/>with small-fast"]
    G{"Supported by a<br/>retrieved chunk?"}
    OK["Send the answer"]
    L["Retry once at T4<br/>with large-smart"]
    G2{"Supported now?"}
    H["Say it cannot answer<br/>and offer a handover"]

    Q --> S
    S --> G
    G -->|"yes"| OK
    G -->|"no"| L
    L --> G2
    G2 -->|"yes"| OK
    G2 -->|"no"| H

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class Q ext
    class S know
    class G,G2 guard
    class OK route
    class L model
    class H human
```

**How to read this:** the small model always tries first. The diamond asks whether its answer is backed by the documents we found. If yes, the answer goes out and the large model is never called. If no, the large model gets one try. If even that answer is not backed by the documents, the bot admits it and offers a person.

**Why:** With the right policy text already in the prompt, the model's job is to read and rephrase, not to know things. A small model does that well. The grounding check gives us an honest signal for the cases where it did not.

**Consequences:**

- Good: most replies are cheap and quick.
- Good: one flag caps the most expensive tier during a spend emergency.
- Bad: an escalated message pays for both models and takes longer.
- Bad: the escalation thresholds must be tuned with real traffic.

**Revisit when:** T4 stays above 15% of requests, or the price and quality gap between small and large models changes enough to upset the balance.

---

### ADR-012 · LiteLLM as the model gateway with a second provider as backup

**Status:** Accepted

**Context:** We use several models from more than one provider. Providers have outages and rate limits. Each has its own way of being called, and each key is worth money. If every service called providers directly, keys would be spread around and failover logic would be written several times.

**Decision:** We run a LiteLLM proxy as `model-gateway`. Every model call goes through it, by alias (`small-fast`, `large-smart`, `embed-default` and their fallbacks). On a timeout (8 s **(A)**), a 5xx error or a rate-limit error it retries once, then switches to the fallback alias on a second provider. After 5 failures in 30 seconds **(A)** the primary is skipped for 60 seconds (a circuit breaker). Services hold internal proxy keys; real provider keys live only in the gateway's secret store.

**Options considered:**

| Option | For | Against |
|---|---|---|
| LiteLLM proxy with a second provider (chosen) | one way to call every model; failover, budgets and key safety in one place; open source | one more service on the path of every model call |
| Call providers directly from `chat-api` | fewest parts | provider keys inside the application; failover logic repeated; provider names leak into business code |
| Build our own gateway | exactly the features we want | weeks of work to copy what already exists |
| A hosted gateway service | nothing to run | prompts pass through one more company; less control over failover |

```mermaid
flowchart LR
    CA["chat-api<br/>asks for alias large-smart"]
    MG["model-gateway<br/>adds the real provider key"]
    P1["Primary provider"]
    F{"Timeout, 5xx or<br/>rate limit?"}
    RT["Retry once"]
    P2["Second provider<br/>large-smart-fallback"]
    CB["Circuit breaker<br/>5 failures in 30 s,<br/>skip primary for 60 s"]

    CA -->|"proxy key"| MG
    MG --> P1
    P1 --> F
    F -->|"yes"| RT
    RT -->|"fails again"| P2
    F -->|"keeps happening"| CB
    CB -->|"send straight to"| P2

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    class CA route
    class MG,P1,P2,RT model
    class F,CB guard
```

**How to read this:** `chat-api` asks for a model by its alias and never learns which company answers. The gateway tries the primary provider. If that fails, it retries once and then moves to the second provider. If failures keep coming, the circuit breaker stops trying the primary for a minute, so customers do not wait for a provider that is clearly down.

**Why:** It works like a telephone switchboard: callers ask for "the large model" and the operator connects whichever line is working. Keys stay in one locked room. Changing provider becomes a change of configuration, not of code.

**Consequences:**

- Good: a provider outage becomes a brief slowdown instead of a full stop.
- Good: per-service budgets and requests-per-minute caps live in one place.
- Bad: the gateway itself is on the path of every AI call, so it runs as more than one replica across zones **(A)**.
- Bad: the backup model may word answers differently. Prompts are tested against both.

**Revisit when:** only one provider remains in real use, or keeping the proxy patched and configured costs more than it saves.

---

### ADR-013 · Cancellations and disputes always go to a human

**Status:** Accepted

**Context:** Some requests carry money, legal weight or strong feelings: cancelling an order, "I was charged twice", a furious customer. A wrong or tone-deaf answer here costs far more than the agent time it saves. These are also the moments when a customer most wants to feel heard.

**Decision:** The intents `cancel_order`, `dispute`, `human_request` and `complaint` are never handled by AI. They go to tier T5: a handover is opened, and an agent picks it up in `agent-console` with the whole conversation in view. A handover is also opened after two turns in a row without a resolved answer, and for refunds above ₹5,000 **(A)** or outside the return window.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Always a person for these intents (chosen) | judgement and empathy where they matter most; clear responsibility | agent time; the customer may wait in a queue |
| AI handles everything | cheapest; no waiting | one wrong cancellation or badly handled dispute damages trust and may cost money |
| AI drafts and a person approves | faster for agents | still needs the agent; more to build; kept as a later idea |

```mermaid
flowchart LR
    M["Customer message"]
    I{"Which intent?"}
    AI["AI tiers T0 to T4"]
    HQ["Handover queue<br/>handoffs table"]
    AG["Human agent<br/>in agent-console"]

    M --> I
    I -->|"cancel_order, dispute,<br/>human_request, complaint"| HQ
    I -->|"any other intent"| AI
    AI -->|"two turns without<br/>a resolved answer"| HQ
    HQ --> AG

    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class M ext
    class I,AI route
    class HQ,AG human
```

**How to read this:** the diamond sorts messages by intent. Four intents go straight to the violet handover queue and never reach an AI tier. Everything else is tried by the AI first, with a second door into the queue if the AI fails to resolve the question twice in a row.

**Why:** A good shop assistant knows the moment to say "Let me get my manager." Knowing that moment is a strength, not a weakness. The bot should know it too.

**Consequences:**

- Good: the riskiest conversations always have a responsible person.
- Good: the agent sees the full history, so the customer does not repeat themselves.
- Bad: this only works if the classifier recognises these intents. Missed cases are caught by the sentiment trigger and the two-turn rule.
- Bad: the queue must be staffed, and pickup time becomes a target of its own (SLO-7).

**Revisit when:** months of records show a kind of cancellation that is simple and safe (for example an order that has not shipped) and could be handled with a confirmation step.

---

### ADR-014 · Server-Sent Events for streaming, not WebSockets

**Status:** Accepted

**Context:** A reply can take up to 3,000 ms. To make the wait feel short, we show the words as they are written. That needs a way to push text from the server to the browser. In a chat with a bot, the flow is one-way: after the customer sends a message, only the server talks.

**Decision:** We stream with **Server-Sent Events** (SSE). `POST /conversations/{conversation_id}/messages` returns `text/event-stream` carrying the events `meta`, `token`, `tool`, `action_required`, `handoff`, `done` and `error`. The browser reads the stream with `fetch` and a streaming reader.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Server-Sent Events (chosen) | ordinary HTTP: passes `edge`, `api-gateway` and load balancing unchanged; one request, one reply; easy to inspect | one-way only; the browser's built-in reader cannot POST, so we read the stream ourselves |
| WebSockets | two-way; little overhead per message | long-lived connections that need special handling at the gateway, in load balancing and in autoscaling; more than a one-way stream needs |
| No streaming: wait for the whole reply | simplest | the customer looks at a blank space for up to 3 seconds |
| Asking again and again for new text (polling) | works everywhere | many wasted requests; text arrives in jerks |

```mermaid
flowchart TB
    subgraph CH["Chosen · Server-Sent Events"]
        B1["Browser"]
        G1["api-gateway<br/>ordinary HTTP rules"]
        C1["chat-api"]
        B1 -->|"one POST with the message"| G1
        G1 --> C1
        C1 -->|"events flow back on the same call<br/>meta, token, done"| B1
    end
    subgraph RJ["Rejected · WebSockets"]
        B2["Browser"]
        G2["api-gateway<br/>must upgrade the connection<br/>and keep it open"]
        C2["chat-api<br/>must track every open socket"]
        B2 -->|"open a socket and keep it"| G2
        G2 --> C2
        C2 -->|"messages in both directions"| B2
    end

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class B1,B2 ext
    class G1,G2 door
    class C1,C2 route
```

**How to read this:** in the top box, one ordinary request goes in and the reply flows back piece by piece on that same request; when the reply is finished, the connection closes. In the bottom box, a special two-way connection is opened and kept, and both the gateway and `chat-api` must look after it for as long as the chat window is open.

**Why:** We only need a one-way stream, and SSE is the simplest tool that gives one. Because it is plain HTTP, the token check, the speed limit and the load balancing at the gateway all work exactly as for any other call. Each reply is one self-contained request, which also makes autoscaling and rolling updates simple.

**Consequences:**

- Good: every reply has the same sign-in, limits and tracing as any other request.
- Good: no connection state to keep between messages.
- Good: a broken stream is easy to pick up again. Every event carries a number, and the browser sends the same request again with the header `Last-Event-ID`. The server replays what was missed from `stream:{message_id}` without calling the model a second time.
- Bad: anything between browser and server that holds back responses breaks the effect, so buffering must be off on this route.
- Bad: the server cannot push to the browser outside a request. Agent replies after a handover need their own delivery path: in version 1, `web-chat` asks for new messages every few seconds.

**Revisit when:** we need true two-way live features, such as voice or live typing indicators in both directions.

---

### ADR-015 · PostgreSQL as the system of record

**Status:** Accepted

**Context:** We must store users, conversations, messages, costs, documents, handovers and audit rows. These things point to each other: a message belongs to a conversation, a model call belongs to a message. Some writes must happen together or not at all, such as a document version and its outbox event, or the status change of a pending refund.

**Decision:** PostgreSQL 16, as a managed service, is the **system of record**: the one place whose data is treated as the truth. The schema `app` holds 22 tables. A standby runs in a second zone, with daily snapshots and point-in-time recovery.

**Options considered:**

| Option | For | Against |
|---|---|---|
| PostgreSQL (chosen) | relations, all-or-nothing transactions, flexible JSON columns and a change log for change data capture, in one well-known system | one primary takes all the writes |
| A document database | flexible record shapes | weaker at joining records and at multi-record transactions, which the outbox and refund confirmation rely on |
| A key-value cloud database | grows very far with little to operate | every question must be planned in advance; reports and joins are hard |
| Another relational database | similar strengths | no advantage large enough to outweigh team experience and the fit with our change-data-capture connector |

**Why:** Our data is relational by nature, and our safety depends on transactions: the outbox pattern (ADR-009) and exactly-once refunds both need "these two writes succeed together or fail together". PostgreSQL gives that, plus JSON columns for the few flexible fields (`payload`, `arguments`), plus the change log that Debezium reads.

**Consequences:**

- Good: one trusted source for reports, audits and customer history.
- Good: the managed service handles the standby, snapshots and recovery.
- Bad: `messages`, `llm_calls` and `tool_calls` grow fastest, at about 1.5 million requests per month. They will need splitting by month and a retention job.
- Bad: every schema change is a planned migration that must work while the service runs.

**Revisit when:** write load approaches what one primary can carry, or the large tables need splitting or archiving sooner than expected.

---

### ADR-016 · Redis for counters, limits and short-lived state

**Status:** Accepted

**Context:** Some values change on every request and must be read in well under a millisecond: messages this minute, tokens today, rupees spent today, calls in flight. They must be shared by every replica of `api-gateway` and `chat-api`. Most of them should vanish on their own after a minute, a day or a month.

**Decision:** Redis 7 holds counters, limits and short-lived state under the key patterns in the canonical reference (`rl:user:{user_id}`, `rl:ip:{ip_hash}`, `quota:day:{user_id}:{yyyymmdd}`, `quota:month:{user_id}:{yyyymm}`, `spend:day:{yyyymmdd}`, `idem:{idempotency_key}`, `stream:{message_id}`, `llm:slots:{model_alias}`, `flags:snapshot`). Nothing in Redis is the only copy of something we cannot afford to lose: usage is also recorded in `usage_daily` and `llm_calls`, and flags live in `feature_flags`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Redis (chosen) | very fast shared counters with built-in expiry; usable from both the gateway and `chat-api` | one more store; contents can be lost in a failure |
| Memory inside each replica | no extra system | each replica counts alone, so a limit of 10 becomes 10 per replica; lost on restart |
| Counters in PostgreSQL | no extra system; durable | a write to the system of record on every request, on the busiest path |
| A simpler in-memory cache | fast and simple | lacks the safe counting and expiry patterns the limits depend on |

**Why:** A speed limit only works if every replica sees the same count, and it must cost almost nothing to check. Redis does exactly this, and its built-in expiry cleans up after itself.

**Consequences:**

- Good: limits and budgets are consistent across all replicas.
- Good: the system of record is kept off the hot path.
- Bad: we must decide what happens when Redis cannot be reached. Our rules: `api-gateway` counts speed limits in its own memory with a stricter limit per replica, never with no limit at all **(A)**. The `quota` module lets the request through and logs it, because a short gap in budget checking is better than refusing every customer. Flags are read from the `feature_flags` table.
- Bad: while Redis is out, `spend:day` is not counting, so spend must be watched from `llm_calls`.
- Bad: after a Redis failure, counters restart from zero. Quota and spend counters are rebuilt from `messages`, `usage_daily` and `llm_calls`. A reply that was mid-stream cannot be resumed, so that customer is asked to try again.

**Revisit when:** a counter must be exact through failures (for example if usage is ever billed), or we add a second region.

---

### ADR-017 · Kafka for events and background jobs

**Status:** Accepted

**Context:** Several things should not happen inside a customer's request: re-indexing documents, clearing cache entries, adding up usage, scoring quality, sending email. Change data capture (ADR-009) also needs somewhere to publish. And some events have more than one listener: a new handover interests both the background worker and the agents' screen.

**Decision:** Apache Kafka carries all events and background jobs on seven topics: `kb.document.changed`, `kb.index.completed`, `cache.invalidate`, `chat.message.completed`, `handoff.requested`, `handoff.updated` and `jobs.async`. Each has a dead-letter topic with the suffix `.dlq` for messages that keep failing. Events are JSON with the fields `event_id`, `event_type`, `occurred_at`, `trace_id` and `data`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Kafka (chosen) | the natural target for the change-data-capture connector; several consumers can read the same event; events can be replayed after a bug | heavy for our volume; needs know-how, so we use a managed service |
| A classic message queue | simple work queues; easy retry and delay per message | a second system beside Kafka if we keep the connector; no replay |
| A cloud queue service | nothing to run | weaker fit with the connector; ties the design to one cloud |
| A jobs table in PostgreSQL | no new system | constant polling of the system of record; no fan-out to several consumers |

```mermaid
flowchart LR
    CDC["cdc-connector"]
    CA["chat-api"]
    IW["ingestion-worker"]
    K["kafka topics<br/>kb.document.changed, cache.invalidate,<br/>chat.message.completed,<br/>handoff.requested, jobs.async"]
    AW["async-worker"]
    AC["agent-console feed"]
    DL["dead-letter topics<br/>suffix .dlq"]

    CDC -->|"publishes"| K
    CA -->|"publishes"| K
    IW -->|"publishes and consumes"| K
    K -->|"consumed by"| AW
    K -->|"consumed by"| AC
    K -.->|"after repeated failure"| DL

    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    class CDC,IW know
    class CA route
    class K,AW,DL data
    class AC human
```

**How to read this:** publishers are on the left and consumers on the right, with Kafka in the middle like a set of labelled pigeonholes. A publisher drops an event into a topic and moves on; it neither knows nor cares who reads it. An event that a consumer cannot process after several tries is moved to a dead-letter topic, where a person can look at it without blocking the rest.

**Why:** Change data capture already needs Kafka. Using the same system for background jobs means one thing to run instead of two. Being able to replay events is valuable when a consumer had a bug: we fix the bug and run the events again.

**Consequences:**

- Good: the customer's request never waits for background work.
- Good: a new consumer can be added without touching the publishers.
- Bad: delayed jobs and per-message retries are less natural in Kafka than in a classic queue. We keep jobs small and rely on the dead-letter topics.
- Bad: consumers can receive an event twice, so every consumer must be safe to run twice.

**Revisit when:** background jobs need delays or priorities that Kafka handles poorly, or the running cost is not justified at our volume.

---

### ADR-018 · OpenTelemetry with Datadog and LangSmith for observability

**Status:** Accepted

**Context:** We have seven targets to meet, and we cannot meet what we cannot see. When a reply is slow or wrong, we must find which stage caused it. AI calls need extra detail that ordinary monitoring tools do not show: the prompt, the retrieved chunks, the tokens and the cost.

**Decision:** All services are instrumented with OpenTelemetry, an open standard for metrics, logs and traces. One `trace_id` follows each request from S1 to S11. Datadog holds metrics, logs, traces, dashboards and alerts. LangSmith holds the detailed traces of AI calls and the quality evaluations. Only masked data is sent to either (ADR-021).

**Options considered:**

| Option | For | Against |
|---|---|---|
| OpenTelemetry with Datadog and LangSmith (chosen) | an open standard in our own code; a strong general tool plus a tool built for AI calls | two hosted tools to pay for and learn; data leaves our network |
| An open-source stack that we host ourselves | no fee per unit of data; data stays inside | a whole platform to run, for a team with one platform engineer |
| One vendor's own agent with no open standard | quickest start | our code becomes tied to that vendor |
| Logs only | trivial | cannot answer "which stage was slow?" or "what did this reply cost?" |

**Why:** The open standard in our code means the tools behind it can be swapped without touching the services. A general tool is best at "is the system healthy?"; an AI-specific tool is best at "why did the model say that?". We need both questions answered, and one `trace_id` ties the two views together.

**Consequences:**

- Good: any reply can be followed stage by stage, with its cost.
- Good: alerts on latency, spend, provider health and tier mix come from one place.
- Bad: hosted tools cost more as volume grows, so traces are sampled.
- Bad: two screens to look at during an incident, linked by the `trace_id`.

**Revisit when:** the cost of the hosted tools outgrows their value, or a single tool covers both needs well.

---

### ADR-019 · Kubernetes, Terraform and GitHub Actions for delivery

**Status:** Accepted

**Context:** We run several long-lived services and workers. They must scale on our own signals (requests in flight, queue delay), spread across zones, update without downtime and hold streaming connections open for seconds at a time. Environments must be rebuildable from scratch, and a release must not depend on someone's memory of the steps.

**Decision:** Services run as Docker images on managed Kubernetes, described by Helm charts. All infrastructure is created by Terraform. GitHub Actions runs the pipeline: test → build → scan → deploy to `staging` → smoke test → manual approval → `prod`. There are three environments: `dev`, `staging` and `prod`.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Managed Kubernetes, Terraform and GitHub Actions (chosen) | handles streaming connections, autoscaling on our own signals and zone spreading; every environment is rebuilt from code | Kubernetes is complex and needs a platform engineer |
| Serverless functions | no servers to look after; pay per call | a poor fit for streamed replies and always-on consumers; slow starts hurt first-word speed |
| Virtual machines with scripts | easy to picture | scaling, rolling updates and recovery are built by hand |
| A platform-as-a-service | least operations work | less control over network rules and scaling signals |

**Why:** `chat-api` must scale from 3 to 12 replicas on in-flight requests, and workers on queue delay. Kubernetes does this out of the box, along with rolling updates and health checks. Terraform makes `staging` a true copy of `prod`, which is what makes tests there meaningful. A pipeline next to the code means every change takes the same checked route.

**Consequences:**

- Good: a release is a reviewed change, not a manual ritual.
- Good: a lost environment can be rebuilt from code, which supports the recovery targets.
- Bad: Kubernetes has a real learning curve and running cost.
- Bad: the pipeline itself becomes critical and must be kept healthy.

**Revisit when:** the team cannot sustain the operations work, or the system stays small enough for a simpler host to serve it.

---

### ADR-020 · One region with three zones for version 1

**Status:** Accepted

**Context:** Our availability target is 99.9% per month, which allows at most 43.2 minutes of downtime. A single data centre can fail. A second region would protect against the loss of a whole region, but it means a second copy of everything and the hard problem of keeping data in step between the two.

**Decision:** Version 1 runs in one cloud region across three availability zones (separate data centres close to each other). The reference build is AWS Mumbai (`ap-south-1`). `chat-api` replicas are spread over the zones, and `postgres` keeps a standby in a second zone. If the whole region fails, we rebuild from backups and Terraform within the recovery targets: at most 15 minutes of data lost and service back within 1 hour **(A)**.

**Options considered:**

| Option | For | Against |
|---|---|---|
| One region, three zones (chosen) | survives the loss of a zone; meets 99.9%; data stays in India | an outage of the whole region takes the service down |
| One zone only | cheapest and simplest | one data-centre fault stops everything |
| Two regions, one waiting on standby | survives a region outage | a second copy of the infrastructure to pay for; data copying and switch-over to build and rehearse |
| Two regions, both live | best availability | most complex: data conflicts, traffic steering, two of everything |

```mermaid
flowchart TB
    LB["Load balancing<br/>across zones"]
    subgraph RG["Chosen · one region, three zones"]
        ZA["Zone A<br/>chat-api replicas<br/>postgres primary"]
        ZB["Zone B<br/>chat-api replicas<br/>postgres standby"]
        ZC["Zone C<br/>chat-api replicas"]
    end
    subgraph R2["Not in version 1 · a second region"]
        SR["A second copy<br/>of everything"]
    end

    LB --> ZA
    LB --> ZB
    LB --> ZC
    ZA -->|"copies data"| ZB
    ZA -.->|"version 2 idea"| SR

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class LB door
    class ZA,ZB,ZC route
    class SR ext
```

**How to read this:** traffic is shared between three zones. If one zone goes dark, the other two carry on, and the database standby in Zone B takes over from the primary in Zone A. The grey box with the dotted arrow is what we chose not to build yet: a full second region.

**Why:** Losing one zone is the failure most likely to happen, and three zones cover it. Losing a whole region is rare, and guarding against it would add a great deal of cost and complexity for a version 1 with 10,000 users. The AI providers sit outside our region in any case, and ADR-012 already gives us a backup for them.

**Consequences:**

- Good: a zone failure needs no human action.
- Good: all customer data stays in one country.
- Bad: a region-wide outage means downtime while we rebuild.
- Bad: the rebuild must be rehearsed, or the 1-hour target is only a hope.

**Revisit when:** the business asks for more than 99.9%, a regional outage actually hurts us, or customers in other countries need the service close to them.

---

### ADR-021 · Mask personal data before any model call and before any log line

**Status:** Accepted

**Context:** Customers type card numbers, phone numbers and addresses into chat without being asked. Prompts travel to outside AI providers. Logs are kept for weeks and read by many people. Our target is zero leaks of personal data in replies or logs (SLO-5).

**Decision:** Personal data is masked at stage S4, before the cache, the router or any model sees the message. Each value is replaced by a placeholder, and the pipeline continues with the masked text (verdict `mask`). The `telemetry` module passes every log line and trace through the same masking patterns. Message text is stored in `messages.content` only after masking. Masking is one-way: we keep no table that could turn a placeholder back into the value.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Mask before any model call and any log line (chosen) | raw personal data never leaves `chat-api` memory; one rule that is easy to state and to test | the model cannot use details it never sees; patterns can miss unusual formats |
| Rely on contracts with the AI providers | nothing to build | the data still leaves our network, and still lands in our own logs |
| Mask logs only | simple | prompts carry raw personal data to providers |
| Swap each value for a token and keep a secure table to swap it back | replies can include the real value again | the table becomes a store of sensitive data to protect; much more to build |

```mermaid
flowchart LR
    RAW["Raw message<br/>may hold a card number"]
    MK["S4 masking<br/>inside chat-api memory"]
    MT["Masked text"]
    MD["AI model providers"]
    LG["Logs and traces"]
    DB["postgres<br/>messages.content"]
    XX["Raw text is dropped<br/>when the request finishes"]

    RAW --> MK
    MK --> MT
    MT --> MD
    MT --> LG
    MT --> DB
    MK -.-> XX

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class RAW,XX ext
    class MK guard
    class MT route
    class MD model
    class LG obs
    class DB data
```

**How to read this:** the red box is the only place that ever holds the raw message. Everything to its right, whether a model, a log or the database, receives the masked text. The dotted arrow shows that the raw text is simply thrown away at the end of the request; it is never stored anywhere.

**Why:** The safest data is data that was never sent. If a provider, a log store or a database were ever exposed, there would be nothing personal in it to find. And the bot loses little: questions about a payment or a delivery are answered by tools using the signed-in customer's ID, not by reading digits typed into the chat.

**Consequences:**

- Good: one clear rule that can be tested automatically: no pattern match in any prompt, log or stored message.
- Good: agents and engineers can read conversations without seeing personal details.
- Bad: patterns can be wrong in both directions. They may miss an unusual format, or mask an order number that happens to look like a phone number. Both need tuning and regular log scans.
- Bad: the bot cannot repeat back a value the customer typed.

**Revisit when:** a real need appears for the bot to use or repeat masked values, or new kinds of personal data or new languages require a richer detector.

---

### ADR-022 · Check streamed replies one sentence at a time

**Status:** Accepted

**Context:** We stream replies so that customers see words quickly (ADR-014). But a word that has appeared on a screen cannot be taken back; a screenshot takes one second. If we checked a reply only when it was complete, a bad sentence would already have been read. If we waited for the whole reply before showing anything, we would lose the benefit of streaming.

**Decision:** `StreamGuard` sits between the model and the screen. It collects the model's output until a sentence is complete, runs the L1 output check on that sentence, and only then releases it as a `token` event. A sentence that fails is never shown; the reply ends with a safe closing line and the offer of a handover. Borderline sentences go to the L3 judge.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Check each sentence, then release it (chosen) | nothing unchecked reaches the screen, and text still arrives in steps | the first words wait until the first sentence is complete |
| Check the whole reply, then show it | simplest and safe | no streaming; the wait feels as long as it is |
| Stream every word at once and check at the end | fastest first word | a harmful sentence is read before it can be stopped |
| Check after every word | finest control | a single word carries too little meaning to judge; far more checks |

```mermaid
flowchart LR
    MD["Model writes<br/>word by word"]
    BF["StreamGuard buffer<br/>waits for a full sentence"]
    CK{"L1 check on<br/>the sentence"}
    SH["Released as a token event<br/>and shown on screen"]
    BL["Held back<br/>never shown"]
    SF["Safe closing line and<br/>offer of a handover"]

    MD --> BF
    BF --> CK
    CK -->|"pass"| SH
    CK -->|"fail"| BL
    BL --> SF
    SH -->|"next sentence"| BF

    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    class MD model
    class BF,CK,BL guard
    class SH route
    class SF human
```

**How to read this:** the model's words collect in the buffer until they form a sentence. The diamond checks that sentence. A pass sends it to the screen and the loop continues with the next sentence. A fail stops the loop: the sentence is discarded, and the customer gets a safe ending instead.

**Why:** A sentence is the smallest piece of text that carries a complete meaning, such as a promise or a personal detail. It is therefore the smallest piece worth checking, and holding back one sentence costs only a brief delay. Live television uses the same trick: a few seconds of delay so that something can be cut before anyone sees it.

**Consequences:**

- Good: a blocked sentence is never seen, so there is nothing to screenshot.
- Good: the screen reader experience improves too, because text arrives in whole sentences.
- Bad: time to first token now includes the time to finish the first sentence. Prompts ask the model to open with a short sentence, and SLO-2 is measured with this delay included.
- Bad: the end of a sentence must be recognised correctly in both English and Hindi.

**Revisit when:** SLO-2 is missed because of the first-sentence delay, or a checker becomes fast enough to judge smaller pieces safely.

---

## Related documents

- [00-index.md](00-index.md) — map of the whole package
- [_canonical-reference.md](_canonical-reference.md) — the fixed numbers and titles of these records, and every value they quote
- [01-vision-and-scope.md](01-vision-and-scope.md) — the goals these decisions serve
- [02-hld-high-level-design.md](02-hld-high-level-design.md) — the containers shaped by ADR-001, ADR-012, ADR-017 and ADR-020
- [03-lld-low-level-design.md](03-lld-low-level-design.md) — the modules shaped by ADR-001, ADR-003 and ADR-010
- [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md) — the data stores chosen in ADR-008, ADR-015 and ADR-016
- [07-data-flow-diagrams.md](07-data-flow-diagrams.md) — the freshness loop of ADR-009
- [09-traffic-management-and-capacity.md](09-traffic-management-and-capacity.md) — the limits of ADR-005
- [10-ai-ml-architecture.md](10-ai-ml-architecture.md) — ADR-006, ADR-007, ADR-010, ADR-011 and ADR-012 in depth
- [11-security-architecture.md](11-security-architecture.md) — ADR-004, ADR-021 and ADR-022 in depth
- [12-frontend-architecture.md](12-frontend-architecture.md) — ADR-014 from the browser's side
- [13-deployment-and-infrastructure.md](13-deployment-and-infrastructure.md) — ADR-019 and ADR-020 in depth
- [14-non-functional-requirements.md](14-non-functional-requirements.md) — the targets that the "Revisit when" lines refer to
- [15-implementation-roadmap.md](15-implementation-roadmap.md) — the phase in which each decision is put into practice
- [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) — the full set of architecture diagrams
