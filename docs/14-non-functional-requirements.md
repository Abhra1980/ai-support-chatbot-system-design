# 14 · Non-functional requirements

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** Functional requirements say what the chatbot does: answer questions, track orders, process refunds, hand over to a person. This document says how well it must do those things: how fast, how reliably, how safely, at what cost, and how we can prove it. Every requirement here has a number and a test, so "good enough" is never a matter of opinion.

## Contents

1. [What non-functional means](#1-what-non-functional-means)
2. [Master table of requirements](#2-master-table-of-requirements)
3. [Performance](#3-performance)
4. [Availability](#4-availability)
5. [Scalability](#5-scalability)
6. [Cost](#6-cost)
7. [Observability](#7-observability)
8. [Reliability patterns](#8-reliability-patterns)
9. [Maintainability and testability](#9-maintainability-and-testability)
10. [Accessibility of the chat window](#10-accessibility-of-the-chat-window)
11. [Verification matrix](#11-verification-matrix)
12. [Related documents](#related-documents)

## 1. What non-functional means

Think of a taxi. Its function is to take you from A to B. But you also care that it arrives on time, does not break down, is safe, has a fair price and a working meter. Those are its non-functional qualities. A taxi that reaches B three hours late has done its function and still failed you.

| Kind | Question it answers | Chatbot example |
|---|---|---|
| Functional (FR-1 to FR-4) | What does it do? | "It tells me where my order is." |
| Non-functional (this document) | How well does it do it? | "It tells me within 3 seconds, every day, without showing my data to anyone else." |

Each requirement below has five parts: a plain statement, a measure, a target, a way to verify it, and the service level objective (SLO) it supports where one exists. An SLO is a target we promise to meet and measure all the time.

## 2. Master table of requirements

ID prefixes: PERF performance · AVAIL availability · SCALE scalability · SEC security · PRIV privacy · COST cost · OBS observability · MAINT maintainability · ACC accessibility · COMP compliance.

| ID | Requirement | Measure | Target | How we verify it | SLO |
|---|---|---|---|---|---|
| NFR-PERF-1 | Full replies are fast | P95 of full reply time (`messages.latency_ms`) | at most 3,000 ms | load tests; live dashboard | SLO-1 |
| NFR-PERF-2 | The first word appears quickly | P95 time to first token (`messages.ttft_ms`) | at most 1,000 ms **(A)** | load tests; live dashboard | SLO-2 |
| NFR-PERF-3 | Each stage stays inside its share of the time | P95 per stage, from trace spans | the budget in section 3 **(A)** | trace review after each load test | SLO-1 |
| NFR-PERF-4 | Changed knowledge reaches answers quickly | time from document upload to the first answer using it | at most 5 minutes **(A)** | scripted document change | SLO-6 |
| NFR-PERF-5 | A person picks up handovers quickly | `handoffs.claimed_at` minus `queued_at`, in business hours | 90% within 2 minutes **(A)** | daily report | SLO-7 |
| NFR-AVAIL-1 | The chat service is available | share of successful requests per month | at least 99.9% | request success rate; a scripted chat every minute **(A)** | SLO-3 |
| NFR-AVAIL-2 | Losing one zone does not stop the service | service keeps answering with one of three zones off | no outage; 18 requests a second still carried | zone-loss drill | SLO-3 |
| NFR-AVAIL-3 | Losing the primary AI provider does not stop replies | switch to the fallback alias | after 5 failures in 30 seconds **(A)** | provider outage test | SLO-3 |
| NFR-AVAIL-4 | Data survives a failure | data lost and time to restore | at most 15 minutes lost; back within 1 hour **(A)** | restore drill | none |
| NFR-AVAIL-5 | Nothing is silently dropped | failed requests that end in a clear message and a handover offer | all | fault tests | SLO-3 |
| NFR-SCALE-1 | The design load is carried with headroom | requests a second with SLO-1 and SLO-2 met | 6 at peak; 18 with headroom **(A)** | load test at 3 × peak | SLO-1 |
| NFR-SCALE-2 | Capacity follows load without a person | replicas of `chat-api` and the workers | 3 to 12 on CPU 60% and in-flight requests; workers on queue lag | autoscaler watched in load tests | SLO-1 |
| NFR-SCALE-3 | A surge bends the service and does not break it | behaviour at 20 × peak | no crash; clear busy replies; normal again 5 minutes after **(A)** | spike test | SLO-3 |
| NFR-SCALE-4 | Ten times the users needs no redesign | what has to change to carry it | only more replicas, partitions and provider capacity **(A)** | yearly capacity review | none |
| NFR-SEC-1 | Every call is authenticated | endpoints that demand a valid token from `identity` | all except `/healthz` and `/readyz` | automated API tests | none |
| NFR-SEC-2 | A customer sees only their own data | cross-customer reads that succeed | zero | authorisation tests; security testing | SLO-5 |
| NFR-SEC-3 | Tricks and attacks are stopped before a model sees them | attack test cases blocked or escalated | every case in the attack set **(A)** | AI evaluation gate | none |
| NFR-SEC-4 | Provider keys live only in `model-gateway` | secrets found in code, images or other services | zero | secret scan on every change | none |
| NFR-SEC-5 | Data is encrypted on the move and at rest | connections and stores with encryption on | all **(A)** | infrastructure policy checks | none |
| NFR-SEC-6 | Admin and agent actions leave a record | actions with a row in `audit_log` | all | integration tests | none |
| NFR-PRIV-1 | No personal data leaks | leaks found in replies or logs | zero | output guardrail tests; daily log scan **(A)** | SLO-5 |
| NFR-PRIV-2 | Personal data is masked before any model call and any log line | model calls or log lines holding unmasked data | zero | tests with planted card and phone numbers | SLO-5 |
| NFR-PRIV-3 | Stored messages are masked | unmasked values in `messages.content` | zero | weekly database scan **(A)** | SLO-5 |
| NFR-COST-1 | Monthly AI spend stays in budget | sum of `llm_calls.cost_inr` for the month | at most ₹3,00,000 | cost dashboard; monthly review | SLO-4 |
| NFR-COST-2 | The average request is cheap | spend ÷ requests | at most ₹0.20 | cost dashboard | SLO-4 |
| NFR-COST-3 | A runaway day is caught the same day | `spend:day:{yyyymmdd}` | warn at ₹8,000; page at ₹10,000; T4 off at ₹12,000 | alert drill with lowered flags | SLO-4 |
| NFR-COST-4 | The large model is the exception | share of requests at T4 | 15% or less | tier mix dashboard | SLO-4 |
| NFR-COST-5 | The cache earns its keep | hits ÷ lookups on cacheable intents | 20% or more | cost dashboard | SLO-4 |
| NFR-OBS-1 | Any request can be followed end to end | requests with one `trace_id` from S1 to S11 | all | trace check in the smoke test | none |
| NFR-OBS-2 | Every model call is recorded with its cost | model calls with a row in `llm_calls` | all | daily count against `model-gateway` **(A)** | SLO-4 |
| NFR-OBS-3 | Every signal in section 7 has a working alert | alerts set up and proven in a drill | all 11 | alert drill each quarter **(A)** | all |
| NFR-OBS-4 | Reply quality is sampled all the time | share of replies scored (`eval.online_sample_rate`) | 5% | rows in `eval_results` | none |
| NFR-MAINT-1 | Behaviour can change without a release | time for a flag change to take effect | 30 seconds | flag test in `staging` | none |
| NFR-MAINT-2 | Modules talk only through their public functions | imports that cross a module boundary the wrong way | zero | import check in the pipeline **(A)** | none |
| NFR-MAINT-3 | Code is covered by automated tests | line coverage of `chat-api` | at least 80% **(A)** | test stage of the pipeline | none |
| NFR-MAINT-4 | Prompt and model changes are tested like code | offline test set run on each such change | every bar of the regression gate met | AI evaluation gate | none |
| NFR-MAINT-5 | A bad release is undone fast | time from decision to the old version serving | at most 10 minutes **(A)** | rollback drill | SLO-3 |
| NFR-ACC-1 | The chat window works with a keyboard alone | actions reachable without a mouse | all | automated scan; manual check | none |
| NFR-ACC-2 | The chat window works with a screen reader | new replies read aloud, one sentence at a time | every reply | manual check with two screen readers **(A)** | none |
| NFR-ACC-3 | Text is easy to read | contrast of text against its background; zoom | 4.5 to 1 or better; usable at 200% zoom **(A)** | automated scan | none |
| NFR-ACC-4 | Colour and motion are never the only signal | states shown by colour or animation alone | none | design review | none |
| NFR-COMP-1 | Consent: customers know they are talking to an AI and how the chat is used | conversations that showed the notice before the first message | all **(A)** | interface test | none |
| NFR-COMP-2 | Data minimisation: we collect and send only what the task needs | fields sent to AI providers | reviewed each quarter **(A)** | data review | SLO-5 |
| NFR-COMP-3 | Right to deletion: a customer can have their chat data removed | time to complete a deletion request | within 30 days **(A)** | deletion drill | none |
| NFR-COMP-4 | Data residency: our stores of customer data sit in India | location of data stores and backups | Indian regions only **(A)** | infrastructure policy checks | none |

A note on NFR-COMP-4. Text sent to AI providers is masked first (ADR-021). Where a provider processes that text, and that it is neither kept nor used for training, is fixed in the provider contract **(A)**. The compliance rows are written in general terms; the company's legal team maps them to the rules that apply. Security and privacy are designed in detail in [11 · Security architecture](11-security-architecture.md).

## 3. Performance

**P95 in plain words.** Take 100 replies and line them up from fastest to slowest. The time of the 95th reply is the P95. If P95 is 3,000 ms, then 95 of the 100 replies finished in 3 seconds or less, and 5 took longer.

Why not use the average? Because an average hides pain. Imagine 90 replies that take 1 second and 10 that take 11 seconds.

```text
average = (90 × 1 s + 10 × 11 s) ÷ 100 = 2 seconds    looks fine against a 3-second target
P95     = the time of the 95th reply  = 11 seconds   tells the truth: one customer in ten waited far too long
```

**Latency budget.** Latency is the waiting time. A budget splits the 3,000 ms of SLO-1 between the stages, the way a household splits a monthly income between rent, food and savings. This is the budget for one T3 reply **(A)**.

| Stage | Step | Budget | Running total | What is inside |
|---|---|---|---|---|
| S2 | API gateway | 30 ms | 30 ms | token check, speed limit |
| S3 | Identity and quota | 20 ms | 50 ms | load the user, read the budget counters |
| S4 | Input guardrails | 60 ms | 110 ms | L1 under 5 ms plus L2 about 50 ms. L3, about 300 ms, runs only on borderline input and is paid from the spare |
| S5 | Cache lookup | 120 ms | 230 ms | turn the question into an embedding, search `semantic_cache` |
| S6 | Router | 150 ms | 380 ms | rules first, then the `small-fast` classifier |
| S7 | Retrieval | 150 ms | 530 ms | top 5 chunks from `kb_chunks` |
| S8 | Model | 1,800 ms | 2,330 ms | `small-fast` writes the answer |
| S9 | Output guardrails | 50 ms | 2,380 ms | checks spread over the sentences as they stream |
| none | Spare | 620 ms | 3,000 ms | S1, network hops, S10, S11, the occasional L3 judge or retry |

```mermaid
flowchart TB
    S2["S2 · API gateway<br/>30 ms"] --> S3["S3 · Identity and quota<br/>20 ms"]
    S3 --> S4["S4 · Input guardrails<br/>60 ms"]
    S4 --> S5["S5 · Cache lookup<br/>120 ms"]
    S5 --> S6["S6 · Router<br/>150 ms"]
    S6 --> S7["S7 · Retrieval<br/>150 ms"]
    S7 --> S8["S8 · Model<br/>1,800 ms"]
    S8 --> S9["S9 · Output guardrails<br/>50 ms"]
    S9 --> SP["Spare<br/>620 ms"]
    SP --> TT["Total 3,000 ms<br/>the SLO-1 limit"]
    S5 -.->|"cache hit skips S6 to S8"| S9
    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    class S2,S3 door
    class S4,S9 guard
    class S5 cache
    class S6 route
    class S7 know
    class S8 model
    class SP,TT obs
```

**How to read this:** Each box is a stage with the time it may spend. Add the numbers going down and you reach 3,000 ms. The pink model box is by far the largest, so it is the first place to look when replies are slow. The dotted arrow is the shortcut a cache hit takes: 30 + 20 + 60 + 120 + 50 = 280 ms.

**Time to first token.** People judge speed by when something first appears, not by when the last word lands. SLO-2 asks for the first word within 1,000 ms for 95% of replies. One detail matters: `StreamGuard` holds each sentence until L1 has checked it (ADR-022), so the "first word" really arrives with the first complete sentence. Our split **(A)**:

```text
before the model starts (S2 to S7) 530 ms + first sentence written 400 ms + L1 check and send 20 ms + spare 50 ms = 1,000 ms
```

Three things help: the `meta` event is sent at once so the typing dots appear immediately, prompts ask for a short first sentence **(A)**, and cache hits and T0 replies have no model wait at all.

## 4. Availability

Availability is the share of time, or of requests, in which the service works.

```text
minutes in a 30-day month = 30 × 24 × 60       = 43,200 minutes
allowed downtime          = 43,200 × 0.1%      = 43.2 minutes a month
allowed failed requests   = 1.5 million × 0.1% = 1,500 a month
```

**Error budget.** Those 43.2 minutes are an allowance, like a monthly mobile data pack. Spend it early and you must be careful for the rest of the month. The policy below says what we stop doing as it runs down **(A)**.

| Allowance used this month | State | What changes |
|---|---|---|
| under 50% (under 21.6 minutes) | Green | release normally |
| 50% to 75% | Amber | risky changes (model swaps, database changes) need a second reviewer; canary steps are held twice as long |
| 75% to 100% | Red | only fixes and low-risk changes; no experiments on live traffic; no failure drills in `prod` |
| over 100% (more than 43.2 minutes) | Spent | feature releases stop; the team works on reliability only; every incident gets a written review |

```mermaid
flowchart TD
    A["Count downtime so far this month<br/>allowance is 43.2 minutes"] --> B{"How much of the<br/>allowance is used?"}
    B -->|"under 50 percent"| C["Green<br/>release normally"]
    B -->|"50 to 75 percent"| D["Amber<br/>second reviewer for risky changes<br/>longer canary steps"]
    B -->|"75 to 100 percent"| E["Red<br/>fixes and low-risk changes only<br/>no experiments on live traffic"]
    B -->|"over 100 percent"| F["Spent<br/>feature releases stop<br/>reliability work only"]
    C --> G["New month<br/>the allowance starts again"]
    D --> G
    E --> G
    F --> G
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    class A,B,G obs
    class C know
    class D cache
    class E,F guard
```

**How to read this:** Start at the top with the downtime measured so far. The diamond sorts the month into one of four states, shown here as a traffic light: green, amber, red. The further right, the less freedom we have to release new features. Every state returns to a fresh allowance when the month ends.

**Dependencies.** A chain is weaker than its links. If a reply needed five things that are each up 99.9% of the time, the chain would be up only 0.999 × 0.999 × 0.999 × 0.999 × 0.999 ≈ 99.5% of the time. That is 43,200 × 0.5% = 216 minutes down a month, five times our allowance. So we keep the list of truly required parts short and give every other part a fallback.

| Dependency | Required for every reply? | What happens when it is down | Protection |
|---|---|---|---|
| `edge`, `api-gateway` | yes | no request reaches us | the edge provider's own network; 3 gateway replicas in three zones |
| `chat-api` | yes | no replies | 3 to 12 replicas across three zones |
| `postgres` | yes | no replies | standby in a second zone takes over |
| `identity` | no | signed-in customers carry on until their token expires; new logins fail | a replica in every zone; tokens are checked without calling `identity` each time |
| `redis` | no | speed limits counted locally and more strictly; budgets allowed, logged and rebuilt afterwards | replicas in the other zones |
| `vector-db` | no | T0, T1 and T5 work; cache is skipped; policy questions get an honest "I cannot look that up right now" and a handover offer | 3 nodes; every collection on more than one node |
| Primary AI provider | no | the fallback alias answers | `model-gateway` failover |
| Both AI providers | no | T0, T1 and T5 work; others see "please try again" with a handover offer | overflow queue; human handover |
| `kafka` | no | replies continue; background work waits; knowledge freshness slips (SLO-6) | 3 brokers; events are processed when it returns |
| OMS, Pricing, Payments | no | that one kind of answer is unavailable; apology and handover offer | timeouts, one retry, `upstream_unavailable` |
| `observability` | no | customers notice nothing, but we are blind | treated as urgent |

## 5. Scalability

Scalability means carrying more load by adding more of the same parts, without redesigning.

| What grows | How we carry it | The limit we watch |
|---|---|---|
| Requests a second | more `chat-api` replicas (3 to 12) | database connections; provider caps |
| Open streams | each replica holds many; a waiting stream costs little | in-flight requests per replica |
| Model calls | slots, provider caps, the backup provider | tokens per minute; daily spend |
| Background events | more worker replicas, up to the number of partitions | queue lag |
| Knowledge size | more chunks in `kb_chunks`; larger, then more, `vector-db` nodes | memory per node |
| Stored history | `messages` grows by about 3 million rows a month (one question and one reply per request); it is cut into monthly pieces and kept 12 months, as set in [04](04-data-architecture-and-erd.md) | table and index size |

Three design choices make this possible. `chat-api` keeps nothing in its own memory between requests, so any replica can serve any customer. Modules have clear borders (ADR-001), so a heavy one can become its own service later. And one switchboard, `model-gateway`, means we can add provider capacity without touching `chat-api`. In practice the first limit we meet is money and provider caps, not servers; see [09 · Traffic management and capacity](09-traffic-management-and-capacity.md).

## 6. Cost

```text
₹3,00,000 a month ÷ 30 days               = ₹10,000 a day
₹3,00,000 a month ÷ 1.5 million requests  = ₹0.20 a request
₹3,00,000 a month ÷ 3 billion tokens      = ₹100 per million tokens, on average
```

The last line is what our own budget allows as a blended average. It is not any provider's price list.

**Cost levers, ranked.** A lever is something we can adjust. The order is by how much each one saves.

| Rank | Lever | Why it ranks here | How we adjust it | Signal to watch |
|---|---|---|---|---|
| 1 | Cache | a hit skips the router, retrieval and the model (S6 to S8); it costs almost nothing | `cache.semantic.enabled`, `cache.semantic.threshold`, `cache.semantic.ttl_seconds` | cache hit rate; warn below 20% |
| 2 | Tier mix | T0 and T1 cost nothing, T3 is low, T4 is high; moving a few percent of traffic away from T4 saves more than any trimming | `router.classifier.min_confidence`, `router.large_model.enabled` | T4 share; warn above 15% |
| 3 | Prompt size | the prompt is the larger part of a T3 call: up to 5 chunks × 500 tokens = 2,500 tokens of context | `rag.top_k`, chunk size, wording in `prompt_templates` | tokens per request per tier |
| 4 | Reply size | replies are capped at 600 tokens; shorter replies also finish sooner | the reply size limit; prompt wording | reply tokens per answer |

The figure of 2,000 tokens per request is an average over all requests. Cache hits, T0 and T1 use no answer-model tokens; a T3 answer uses more than the average. That is exactly why levers 1 and 2 come first.

**Spend alert and hard cap.** Every model call adds its cost to the Redis counter `spend:day:{yyyymmdd}`. Three lines are drawn on it:

- Flag `spend.daily_alert_inr` = `8000`: above ₹8,000 a warning goes to the team channel.
- Above ₹10,000, the day's share of the budget, the on-call engineer is paged.
- Flag `spend.daily_hard_cap_inr` = `12000`: above ₹12,000, T4 is switched off for the rest of the day.

```mermaid
flowchart TD
    Q["One customer question"] --> L1{"Lever 1 · Cache<br/>asked before?"}
    L1 -->|"yes"| Z1["Saved answer<br/>almost no cost"]
    L1 -->|"no"| L2{"Lever 2 · Tier mix<br/>cheapest tier that can do it"}
    L2 -->|"T0 or T1"| Z2["Rules and tools<br/>zero model cost"]
    L2 -->|"T3"| M3["Small model<br/>low cost"]
    L2 -->|"T4, keep under 15 percent"| M4["Large model<br/>high cost"]
    M3 --> L3["Lever 3 · Prompt size<br/>top 5 chunks of 500 tokens"]
    M4 --> L3
    L3 --> L4["Lever 4 · Reply size<br/>at most 600 tokens"]
    L4 --> CO["Cost saved in llm_calls<br/>and added to the daily spend counter"]
    CO --> SG{"Daily spend so far"}
    SG -->|"above ₹8,000"| W["Warn the team"]
    SG -->|"above ₹10,000"| P["Page the on-call engineer"]
    SG -->|"above ₹12,000"| H["Hard cap<br/>T4 off for the day"]
    H -.->|"closes the costly path"| L2
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class Q ext
    class L1,Z1 cache
    class L2,Z2 route
    class M3,M4,L3,L4 model
    class CO data
    class SG,W,P obs
    class H guard
```

**How to read this:** Follow one question from the top. The earlier it leaves the path, the less it costs: amber is the cache, cyan is rules and tools. Only questions that reach the pink boxes cost real money, and levers 3 and 4 shrink that cost. At the bottom, every rupee is counted and three thresholds decide who is told. The dotted arrow shows the hard cap reaching back up to close the most expensive path.

## 7. Observability

Observability means being able to see what the system is doing from the outside. It is the dashboard of a car: speed, fuel and warning lights, so you do not have to open the bonnet while driving.

### 7.1 Signals and alerts

| Signal | Measured as | Alert when | Urgency |
|---|---|---|---|
| Reply latency | P95 of full reply time | above 3,000 ms for 5 minutes | page |
| First word latency | P95 time to first token | above 1,000 ms for 10 minutes | warn |
| Availability | share of successful requests | below 99.9% over 1 hour | page |
| Token use | tokens per request, per tier | 30% above the 7-day average | warn |
| AI spend | rupees per day (`spend:day`) | above ₹8,000 warn; above ₹10,000 page | warn, then page |
| Provider health | error and rate-limit share per provider | above 5% for 2 minutes | automatic failover, and warn |
| Cache hit rate | hits ÷ lookups on cacheable intents | below 20% for 1 hour | warn |
| Tier mix | share of requests per tier | T4 above 15% for 1 hour | warn |
| Guardrail blocks | blocks per minute | 5 × the usual rate | warn |
| Tool correctness | share of tool calls with a valid result | below 98% | warn |
| Handover queue | oldest waiting handover | above 5 minutes in business hours | warn |

### 7.2 Alert routing

Alerts reach people by chat message, email and phone call, in that order of urgency. A **warn** is for something to look at today. A **page** is for something that is hurting customers now.

```mermaid
flowchart LR
    SG["Signals<br/>metrics, logs, traces"] --> RU["Alert rules<br/>table 7.1"]
    RU --> SV{"How urgent?"}
    SV -->|"warn"| CH["Chat message<br/>to the team channel"]
    CH -->|"nobody reacts in 30 minutes"| EM["Email<br/>to the on-call engineer and team lead"]
    SV -->|"page"| PH["Phone call<br/>to the on-call engineer"]
    PH -->|"no answer in 10 minutes"| P2["Phone call<br/>to the backup engineer"]
    PH -.->|"copy for the record"| CH
    RU -->|"some rules also act by themselves"| AU["Automatic action<br/>provider failover, T4 off at the hard cap"]
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    class SG,RU,SV obs
    class CH,EM,PH,P2 human
    class AU model
```

**How to read this:** Signals flow in from the left and meet the alert rules. The diamond sorts each alert: a warn becomes a chat message, a page becomes a phone call. Violet boxes are people being told; if they do not react, the alert climbs to the next box. The pink box shows that a few rules do not wait for a person at all. The waiting times of 30 and 10 minutes are starting values **(A)**.

### 7.3 Dashboards

| Dashboard | Who uses it | What it shows |
|---|---|---|
| Customer experience | support lead, product owner | P95 reply time (SLO-1), first word time (SLO-2), availability and error budget left (SLO-3), share resolved without a person (KPI-1), thumbs up share from `feedback` (KPI-2), handover rate, pickup time (SLO-7) and handovers where the customer did not have to repeat the problem (KPI-4) |
| AI cost and tier mix | engineering lead, finance | rupees today against the ₹8,000, ₹10,000 and ₹12,000 lines, month so far against ₹3,00,000 (SLO-4), cost per request, tokens per request per tier, share of T0 to T5, cache hit rate, share of calls on the backup provider |
| Safety | safety reviewer | guardrail blocks per minute by layer (L1, L2, L3) and rule, masking counts, personal data leaks (SLO-5, must be zero), answers that failed the grounding check, replies quoting an outdated policy (KPI-3), tool correctness, online evaluation scores |
| Platform health | on-call engineer | replicas and CPU per service, in-flight requests, provider error share, slots in use and overflow waits, Kafka lag and dead-letter counts, health of `postgres`, `redis` and `vector-db`, knowledge freshness (SLO-6), deploy markers |

```mermaid
flowchart LR
    subgraph SRC["Where the numbers come from"]
        A1["edge and api-gateway<br/>request and 429 counts"]
        A2["chat-api<br/>traces, metrics, events"]
        A3["model-gateway<br/>provider errors, tokens, cost"]
        A4["workers, kafka and postgres<br/>lag, feedback, handoffs, eval_results"]
    end
    OB["observability<br/>OpenTelemetry, Datadog, LangSmith"]
    subgraph DSH["Four dashboards"]
        D1["Customer experience<br/>SLO-1, SLO-2, SLO-3, SLO-7"]
        D2["AI cost and tier mix<br/>SLO-4"]
        D3["Safety<br/>SLO-5"]
        D4["Platform health<br/>SLO-6"]
    end
    W1["Support lead<br/>product owner"]
    W2["Engineering lead<br/>finance"]
    W3["Safety reviewer"]
    W4["On-call engineer"]
    A1 --> OB
    A2 --> OB
    A3 --> OB
    A4 --> OB
    OB --> D1 --> W1
    OB --> D2 --> W2
    OB --> D3 --> W3
    OB --> D4 --> W4
    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    class A1 door
    class A2 route
    class A3 model
    class A4 data
    class OB,D1,D2,D3,D4 obs
    class W1,W2,W3,W4 human
```

**How to read this:** Read left to right. The boxes on the left are the parts of the system that produce numbers, in their usual colours. Everything flows into the slate `observability` box, which feeds four dashboards. Each dashboard names the SLOs it tracks, and the violet boxes on the right are the people who look at it.

### 7.4 The trace of one request

A trace is the full story of one request: every step it took and how long each step lasted. Each step is called a span. Every request carries one `trace_id` from S1 to S11, and that same id is written in logs, in events and in error replies. Give us a `trace_id` and we can replay what happened.

```mermaid
sequenceDiagram
    participant W as web-chat
    participant E as edge
    participant G as api-gateway
    participant C as chat-api
    participant V as vector-db
    participant M as model-gateway
    participant P as postgres and kafka
    participant O as observability
    rect rgb(191, 219, 254)
    W->>E: S1 message sent over TLS
    E->>G: S1 firewall passed, trace_id attached
    G->>C: S2 token checked, speed limit passed
    C->>C: S3 quota.check_budget
    end
    rect rgb(254, 202, 202)
    C->>C: S4 guardrails.check_input with L1 and L2
    end
    rect rgb(253, 230, 138)
    C->>V: S5 cache.lookup in semantic_cache, result is a miss
    end
    rect rgb(165, 243, 252)
    C->>M: S6 router.detect_intent on small-fast, result is policy_question at T3
    end
    rect rgb(187, 247, 208)
    C->>V: S7 rag.retrieve, top 5 chunks from kb_chunks
    end
    rect rgb(251, 207, 232)
    C->>M: S8 llm.stream on small-fast
    M-->>C: answer text and token counts
    end
    rect rgb(254, 202, 202)
    C->>C: S9 guardrails.check_output, sentence by sentence
    end
    C-->>W: S10 meta, token and done events
    rect rgb(203, 213, 225)
    C->>P: S11 save message and llm_calls, publish chat.message.completed
    C->>O: S11 spans, metrics and cost under the same trace_id
    end
```

**How to read this:** Time runs from top to bottom. Each arrow is one span of the trace, labelled with its stage and, where it helps, the function that runs. The coloured bands use the package colours: blue for the front door, red for guardrails, amber for the cache, cyan for the router, green for knowledge, pink for the model and slate for saving and observing. This example is a policy question that misses the cache and is answered at T3. Span names follow the pattern `module.function` **(A)**.

### 7.5 Log rules

1. **No personal data.** No names, phone numbers, email addresses, postal addresses or card numbers. Text is masked before it is logged (ADR-021). Internal ids such as `user_id` and `conversation_id` are allowed.
2. **`trace_id` on every line.** A line without it cannot be tied to a request, so the logging library adds it automatically.
3. **One event per line, in a fixed shape** (JSON) with time in UTC, service, module, level and message, so a machine can search it.
4. **No secrets.** No login tokens and no keys, ever.
5. **Checked, not trusted.** A scanner searches the logs every day for patterns that look like card or phone numbers **(A)**. A single hit is treated as an SLO-5 incident.

### 7.6 Online evaluations

An online evaluation scores real replies after they are sent. The flag `eval.online_sample_rate` is `0.05`, so 5% of replies are scored: 50,000 × 5% = 2,500 a day. `async-worker` picks them up from `chat.message.completed` and runs the three evaluators defined in [10 · AI and ML architecture](10-ai-ml-architecture.md), writing one row per score to `eval_results`:

- `groundedness`: is every claim supported by the retrieved chunks or tool results? Scored by the `small-fast` judge.
- `helpfulness`: does the reply answer the question, clearly and briefly? Scored by the `small-fast` judge.
- `tool_correctness`: was the right tool called with the right arguments? Scored by code, with no model.

Scores appear on the safety dashboard next to the thumbs from `feedback`. A falling score is often the first sign that a document, a prompt or a model has changed for the worse. Evaluations are the first thing switched off under heavy load, because customers never see them.

## 8. Reliability patterns

These are standard building habits that keep one failure from becoming many.

| Pattern | In plain words | Where we use it |
|---|---|---|
| Timeout | never wait forever; give up after a fixed time | every call; 8 s for a model call **(A)** |
| Retry with back-off | try again after a short pause, with a longer pause each time, so we do not hammer a struggling service | `model-gateway` retries once; workers retry 3 times **(A)** |
| Circuit breaker | like the safety switch in a fuse box: after 5 failures in 30 seconds, stop calling the primary for 60 seconds **(A)** | `model-gateway`, per provider |
| Bulkhead | walls inside a ship keep one leak from sinking it; each dependency gets its own limited share of resources | `llm:slots:{model_alias}` per model; a separate connection pool per dependency |
| Idempotency | pressing the lift button twice does not call two lifts; a repeated request has the same effect as one | `idem:{idempotency_key}` for 24 h; `pending_actions.idempotency_key` for refunds |
| Dead-letter topic | a tray for letters that could not be delivered; a failing event is set aside so the queue keeps moving | every Kafka topic has a `.dlq` twin |

```mermaid
flowchart TD
    A["chat-api needs a model call"] --> B["Bulkhead<br/>take one slot for this model"]
    B --> C{"Circuit breaker<br/>primary marked healthy?"}
    C -->|"yes"| D["Call the primary<br/>timeout 8 s"]
    C -->|"no, skipped for 60 s"| F["Fallback alias<br/>backup provider"]
    D --> E{"Answer in time,<br/>no error?"}
    E -->|"yes"| OK["Stream the reply<br/>give the slot back"]
    E -->|"no"| R["Retry once<br/>after a short back-off"]
    R --> E2{"Worked?"}
    E2 -->|"yes"| OK
    E2 -->|"no"| CT["Count the failure<br/>5 in 30 s opens the breaker"]
    CT --> F
    F --> E3{"Worked?"}
    E3 -->|"yes"| OK
    E3 -->|"no"| BZ["Busy reply<br/>and the offer of a person"]
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    class A,OK route
    class B data
    class C,D,E,R,E2,CT,F,E3 model
    class BZ human
```

**How to read this:** Follow one model call from the top. The orange box is the bulkhead, the pink boxes are `model-gateway` using the breaker, the timeout, the single retry and the fallback in turn. Every path ends in one of two places: a streamed reply (cyan) or an honest busy message with the offer of a person (violet). There is no path where the customer is left waiting with no answer.

## 9. Maintainability and testability

Maintainability is how easily the system can be changed. Testability is how easily we can prove a change is safe.

- **One service, clear modules.** `chat-api` is a modular monolith (ADR-001). Each module shows only its key functions, for example `check_budget` or `retrieve`, and a pipeline check blocks imports that reach inside another module.
- **Change behaviour without a release.** Thresholds and switches are rows in `feature_flags`, live within 30 seconds. Prompts are versioned rows in `prompt_templates`, so the previous one can be switched back on.
- **Every external system sits behind an adapter.** Commerce systems are reached only through `tools`, models only through `llm`. In tests we swap the adapter for a stand-in, so most tests need no network and no AI provider.
- **Layers of tests.** Unit tests prove one function works alone. Contract tests prove the API matches [openapi.yaml](openapi.yaml). Integration tests run the modules against real `postgres`, `redis` and `vector-db` in containers. The AI evaluation gate (the regression gate in [10](10-ai-ml-architecture.md)) runs the offline test set on every prompt, router or guardrail change. A smoke test plays one scripted chat after every deploy to `staging`.
- **One way to production.** Every change takes the same pipeline; see [13 · Deployment and infrastructure](13-deployment-and-infrastructure.md).

## 10. Accessibility of the chat window

Accessibility means everyone can use the chat, including people who cannot see the screen well, cannot use a mouse or are sensitive to motion. These rules apply to `web-chat`; details are in [12 · Frontend architecture](12-frontend-architecture.md).

- **Keyboard only.** Every action works without a mouse: open the chat, type, send, confirm or cancel a refund, give a thumbs up or down, ask for a person. The focused element is always clearly outlined.
- **Screen readers.** New replies are announced politely, one sentence at a time and never word by word. This fits the way `StreamGuard` releases text. Buttons have spoken names, such as "Confirm refund of ₹1,200".
- **Readable text.** Contrast of at least 4.5 to 1, and a layout that still works when text is enlarged to 200% **(A)**.
- **Not colour alone.** Errors and states carry an icon and words as well as colour.
- **Calm motion.** The typing dots and scrolling respect the device setting for reduced motion.
- **Language.** Each message is marked as English or Hindi so a screen reader pronounces it correctly.
- **Time.** A pending action shows a clear expiry time, and an expired one can be asked for again.

## 11. Verification matrix

| Requirement | Test type | Environment | Frequency |
|---|---|---|---|
| NFR-PERF-1, 2, 3 | load tests LT-1 and LT-2 with trace review; live measurement | `staging`; `prod` | before launch, each quarter, before a sale; continuous in `prod` |
| NFR-PERF-4 | scripted document change | `staging`, `prod` | hourly **(A)** |
| NFR-PERF-5 | report from `handoffs` | `prod` | daily |
| NFR-AVAIL-1 | request success rate; scripted chat | `prod` | continuous; every minute |
| NFR-AVAIL-2 | zone-loss drill | `staging` | each quarter |
| NFR-AVAIL-3, 5 | provider outage test LT-4; fault tests | `staging` | each quarter; after any change to the alias mapping |
| NFR-AVAIL-4 | full restore drill, timed against the 1-hour target | `staging` | each quarter |
| NFR-SCALE-1 to 4 | load tests LT-2 and LT-3; capacity review | `staging`; paper exercise | each quarter and before a sale; yearly |
| NFR-SEC-1, 2, 6 | automated API and authorisation tests | pipeline | every change |
| NFR-SEC-3 | attack test set in the AI evaluation gate | pipeline | every change to prompts, guardrails or models |
| NFR-SEC-4, 5 | secret, image and infrastructure policy scans | pipeline | every change |
| NFR-SEC, all | independent security test | `staging` | before launch; yearly **(A)** |
| NFR-PRIV-1, 2, 3 | planted personal data tests; log and database scans | pipeline; `prod` | every change; daily and weekly |
| NFR-COST-1 to 5 | dashboards; alert drill | `prod`; `staging` for the drill | continuous; monthly review |
| NFR-OBS-1 to 4 | trace check in the smoke test; alert drill | `staging`, `prod` | every deploy; each quarter |
| NFR-MAINT-1 to 5 | unit, contract and integration tests; evaluation gate; rollback drill | pipeline; `staging` | every change; drill each quarter |
| NFR-ACC-1 to 4 | automated accessibility scan; manual keyboard and screen reader check | pipeline; `staging` | every change to `web-chat`; manual check each release |
| NFR-COMP-1 to 4 | interface test; data review; deletion drill; policy checks | pipeline; `prod` records | every change; each quarter |

The load tests LT-1 to LT-5 are defined in [09 · Traffic management and capacity](09-traffic-management-and-capacity.md). Everything marked **(A)** in this document is a starting value for the business to confirm, including the first-word split, the error budget states, the alert waiting times, the accessibility targets and the compliance values.

## Related documents

- [00 · Index](00-index.md) · [Canonical reference](_canonical-reference.md)
- [01 · Vision and scope](01-vision-and-scope.md)
- [02 · High-level design](02-hld-high-level-design.md)
- [09 · Traffic management and capacity](09-traffic-management-and-capacity.md)
- [10 · AI and ML architecture](10-ai-ml-architecture.md)
- [11 · Security architecture](11-security-architecture.md)
- [12 · Frontend architecture](12-frontend-architecture.md)
- [13 · Deployment and infrastructure](13-deployment-and-infrastructure.md)
- [16 · Architecture decision records](16-architecture-decision-records.md)
- [Architecture diagrams](diagrams/ARCHITECTURE.md)
