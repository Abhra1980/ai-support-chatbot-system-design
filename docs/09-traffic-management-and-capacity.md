# 09 · Traffic management and capacity

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** This document answers two questions. How much traffic must the chatbot carry? And what do we do when more arrives than we planned for? We work the numbers out by hand first. Then we describe the layers that keep traffic under control, so that a very busy day slows a few replies instead of breaking the service.

## Contents

1. [The capacity maths, step by step](#1-the-capacity-maths-step-by-step)
2. [The trap: users are not requests](#2-the-trap-users-are-not-requests)
3. [Layers of traffic control](#3-layers-of-traffic-control)
4. [Two kinds of limit](#4-two-kinds-of-limit)
5. [Plans](#5-plans)
6. [Provider limits and the overflow queue](#6-provider-limits-and-the-overflow-queue)
7. [Load shedding: the degradation ladder](#7-load-shedding-the-degradation-ladder)
8. [Surge scenario: a sale](#8-surge-scenario-a-sale)
9. [Autoscaling rules](#9-autoscaling-rules)
10. [Kafka capacity](#10-kafka-capacity)
11. [Connection pools and timeouts](#11-connection-pools-and-timeouts)
12. [Load-test plan](#12-load-test-plan)
13. [Related documents](#related-documents)

## 1. The capacity maths, step by step

Capacity planning means working out how big the system must be before we build it. It needs only multiplication and division. Every starting number comes from the [canonical reference](_canonical-reference.md).

```text
Step 1  requests per day     10,000 users × 5 questions         = 50,000 requests a day
Step 2  average per second   50,000 ÷ 86,400 seconds in a day   ≈ 0.58, rounded to 0.6 a second
Step 3  peak                 0.6 × 10                           ≈ 6 requests a second
Step 4  headroom             6 × 3                              = 18 requests a second
Step 5  tokens per day       50,000 requests × 2,000 tokens     = 100 million tokens a day
        tokens per month     100 million × 30 days              = 3 billion tokens a month
        requests per month   50,000 × 30 days                   = 1.5 million requests a month
Step 6  open streams         requests a second × seconds each reply stays open
        at peak              6 × 2 seconds                      = 12 open streams
        with headroom        18 × 2 seconds                     = 36 open streams
```

- **Step 1.** A request is one customer message that needs a reply.
- **Step 2.** A day has 24 × 60 × 60 = 86,400 seconds. The result, 0.6 a second, is about one request every two seconds. In an average second the system is almost idle.
- **Step 3.** Customers do not arrive evenly. They come at lunch, in the evening, and right after a delivery message goes out. We design for a busy moment that is ten times the average.
- **Step 4.** Headroom is spare capacity kept on purpose: three times the peak **(A)**. One of our three zones can fail and take a third of the servers with it. A release takes some servers out for a few minutes. And a forecast can simply be wrong.
- **Step 5.** A token is a small piece of a word. AI providers charge by the token and limit by the token. One request uses about 2,000 tokens, counting the prompt we send and the reply we get back.
- **Step 6.** A reply is streamed, which means it is sent word by word while it is being written. The connection stays open the whole time. We assume an average reply takes 2 seconds from start to finish **(A)**, safely inside the 3,000 ms of SLO-1. Even if every reply took the full 3 seconds, the peak would be 6 × 3 = 18 open streams and the headroom figure 18 × 3 = 54.

## 2. The trap: users are not requests

The most common sizing mistake sounds like this: "We have 10,000 users, so we must handle 10,000 requests at the same instant." That is wrong by a factor of more than a thousand.

A shop with 10,000 loyalty-card holders does not have 10,000 people at the till in the same second. Most are at home. A few are browsing. A handful are paying.

| Question | Tempting answer | Right answer |
|---|---|---|
| How many requests arrive in the busiest second? | 10,000 | about 6 |
| How many replies are being written at the same moment at peak? | 10,000 | about 12 |
| What do we size servers for? | the number of users | requests a second and open streams, with headroom |

Three numbers, three different jobs:

- **Users** tell us how much data we store and how many budgets we track.
- **Requests a second** tell us how many servers and how much AI provider capacity we need.
- **Open streams** tell us how many connections each server must hold at once.

And if, one day, far more customers than usual do write at once? Then the layers in the next section step in. They exist because the average day is not the only day.

## 3. Layers of traffic control

No single limit is enough. A speed limit of 10 messages a minute sounds strict. Yet 10,000 users × 10 messages is 1,00,000 messages a minute, about 1,667 a second, if everyone used it fully. So we stack seven layers. Each one catches what the one before lets through.

```mermaid
flowchart TB
    CU["Customers<br/>10,000 users"]
    ED["1 · edge (S1)<br/>firewall and attack protection"]
    GW["2 · api-gateway (S2)<br/>speed limit: 10 messages a minute"]
    QU["3 · quota module (S3)<br/>usage budget: 20,000 tokens a day"]
    CA["4 · semantic cache (S5)<br/>repeated questions answered here"]
    RO["5 · router (S6)<br/>cheapest tier that can do the job"]
    SL["6 · slots and overflow queue<br/>wait at most 10 seconds"]
    MG["7 · model-gateway (S8)<br/>caps per service, failover"]
    P1["Primary AI provider<br/>its own caps per minute"]
    P2["Backup AI provider<br/>its own caps per minute"]
    RD["redis<br/>speed, budget and slot counters"]
    X1["429 rate_limited<br/>Retry-After 30"]
    X2["429 quota_exceeded"]
    X3["Busy reply<br/>503 upstream_unavailable"]
    AN["Answered without a model<br/>cache hit, T0 or T1"]
    CU --> ED --> GW --> QU --> CA --> RO --> SL --> MG
    MG --> P1
    MG -->|"on failure"| P2
    GW -.->|"too fast"| X1
    QU -.->|"budget used up"| X2
    CA -.->|"hit"| AN
    RO -.->|"rules or tools"| AN
    SL -.->|"no slot after 10 s"| X3
    GW --- RD
    QU --- RD
    SL --- RD
    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class ED,GW,QU,X1,X2 door
    class CA cache
    class RO,AN route
    class SL,MG,P1,P2,X3 model
    class RD data
    class CU ext
```

**How to read this:** Follow the solid arrows down from the customer to the AI provider. Each numbered box is one layer of control, with its pipeline stage in brackets. A dotted arrow shows where a request leaves the main path early: refused politely (the 429 and busy boxes) or answered cheaply without any model. The orange box is Redis, which holds the counters that three of the layers share.

Layers 1 to 3 protect us from people sending too much. Layers 4 and 5 make sure a request that can be answered cheaply never reaches a model. Layers 6 and 7 protect the AI providers, and our bill, from us.

## 4. Two kinds of limit

| | Speed limit | Usage budget |
|---|---|---|
| Question it answers | How fast? | How much? |
| Limit | 10 messages per minute per user; 30 requests per minute per address before login | 20,000 tokens per day and 3,00,000 tokens per month, per user |
| Protects against | bursts, stuck keys, scripts, floods | slow steady overuse; the monthly AI spend (SLO-4) |
| Enforced in | `api-gateway` (S2) | `quota` module in `chat-api` (S3): `check_budget` before the reply, `record_usage` after it |
| Redis keys | `rl:user:{user_id}` and `rl:ip:{ip_hash}`, expiring after 60 s | `quota:day:{user_id}:{yyyymmdd}` (48 h) and `quota:month:{user_id}:{yyyymm}` (35 days) |
| When exceeded | HTTP 429, code `rate_limited`, header `Retry-After: 30` | HTTP 429, code `quota_exceeded` |
| Clears after | seconds | the next day or the next month |

Why two different places (ADR-005)? The gateway can count messages without understanding them. Only `chat-api` knows how many tokens a reply used.

### 4.1 Speed limit: how fast

A speed limit caps how many messages one person can send in a minute. The address used before login is stored as a hash (a scrambled form), so raw network addresses are not kept in Redis. There are two classic ways to build a speed limit.

**Token bucket.** Picture a bucket that holds 10 passes. (Textbooks call them tokens. We say passes here so nobody confuses them with AI tokens.) Each message takes one pass out. A new pass drops in every 6 seconds, and the bucket never holds more than 10. A customer who has been quiet can send a quick burst of up to 10 messages. After that, they can send only as fast as new passes arrive. An empty bucket means the message is refused.

**Leaky bucket.** Picture a bucket with a small hole in the bottom. Messages are poured in at the top and drip out at a fixed pace, one every 6 seconds. If the bucket is full, new messages spill over and are refused. The flow out is perfectly smooth, but a quick burst has to wait its turn.

We use the token bucket **(A)**. Real customers type in bursts: three quick messages, then a pause to read. The token bucket allows that and still holds the average to 10 a minute.

When the bucket is empty the customer sees exactly this: **"You are sending messages too quickly. Please wait 30 seconds."**

```http
HTTP/1.1 429 Too Many Requests
Content-Type: application/problem+json
Retry-After: 30

{ "status": 429, "code": "rate_limited", "detail": "You are sending messages too quickly. Please wait 30 seconds.", "trace_id": "0af7651916cd43dd8448eb211c80319c" }
```

The `type` and `title` fields are left out here to save space; the full shape is in the [API specification](06-api-specification.md). The `web-chat` window reads the header, shows the message, and greys out the send button for 30 seconds.

Why `Retry-After: 30` when a pass arrives every 6 seconds? In 30 seconds five passes arrive. The customer comes back to a half-full bucket and does not hit the wall again on the very next message.

### 4.2 Usage budget: how much

A usage budget caps how many AI tokens one customer can use in a day and in a month. The flag `quota.enforce` (default `true`) switches it on.

```text
20,000 tokens a day     ÷ 2,000 tokens a request = about 10 requests a day (a typical user sends 5)
3,00,000 tokens a month ÷ 2,000 tokens a request = about 150 requests a month
3,00,000 ÷ 20,000 = 15, so a customer can have 15 very heavy days in a month, not 30
10,000 users × 3,00,000 tokens = 3 billion tokens, exactly our monthly plan
```

The last line is the point of the monthly budget. Even if every customer used every token, the total could not pass the 3 billion tokens we planned for.

Answers from fixed rules (T0), from tools (T1) and from the cache use few or no model tokens, so they barely touch the budget. A customer can track orders all day. `check_budget` runs before we know how long the reply will be, so the last reply of the day may run slightly past the limit. We accept that: the customer gets a complete answer, and the next message is the one that is refused.

**What the customer sees when the budget is used up.** The chat window shows this message:

> "You have reached today's usage limit. You can still ask to talk to a person."

The error reply also says which budget is used up, the daily or the monthly one, and when it resets. There is no `Retry-After` header this time: the wait can be hours or days, so the chat window must not retry by itself. The button to ask for a human stays active, because `POST /conversations/{conversation_id}/handoff` uses no tokens. `GET /me/usage` lets the chat window show how much budget is left, so the limit never comes as a surprise.

## 5. Plans

A plan is a named set of limits. Each user points to a plan through `users.plan_id`. Version 1 has one plan, `standard`, which is the default **(A)**.

| Limit | `standard` plan | Where it is set |
|---|---|---|
| Speed limit | 10 messages per minute per user | `plans.messages_per_minute` |
| Daily token budget | 20,000 tokens per user | `plans.daily_token_limit` |
| Monthly token budget | 3,00,000 tokens per user | `plans.monthly_token_limit` |
| Before login | 30 requests per minute per address | the same for every plan |
| Message size | 2,000 characters | the same for every plan |
| Reply size | 600 tokens | the same for every plan |

Because the first three limits live in the `plans` table and not in code, a new plan (for example one for staff testers) is a new row, not a new release.

## 6. Provider limits and the overflow queue

Our own limits protect us from heavy users. Provider limits are different: the AI provider is protecting itself from us. Providers cap every customer in two ways.

- **Requests per minute:** how many calls we may make.
- **Tokens per minute:** how much text we may send and receive.

Go over either one and the provider refuses the call with a rate-limit error. This is what our traffic needs:

| Load level | Requests a second | Model calls a minute, worst case | Tokens a minute |
|---|---|---|---|
| Average | 0.6 | 72 | 72,000 |
| Peak | 6 | 720 | 0.72 million |
| Headroom | 18 | 2,160 | 2.16 million |
| Sale surge (section 8) | 120 | 14,400 | 14.4 million |

Worst case means every request reaches a model and makes two calls, one to sort the message (T2) and one to answer it **(A)**. Real traffic is lighter, because T0, T1 and cache hits call no answer model at all. The planning shares in [10 · AI and ML architecture](10-ai-ml-architecture.md) expect the sorting call on about half of all requests and a model answer on about a third. We size for the worst case anyway, so a cold cache or an odd day cannot push us over a provider cap.

We ask the primary provider for caps at or above the headroom row, and the backup provider for at least the peak row **(A)**. `model-gateway` then holds its own caps for each calling service just under those numbers. We slow ourselves down before the provider has to refuse us.

**Slots.** Think of a barber shop with three barbers. Three customers are served at once. The fourth waits on the bench. If the bench wait gets too long, the honest thing to say is "we are full, please come back shortly".

A slot is one barber's chair: permission for one model call to be in flight. The Redis key `llm:slots:{model_alias}` holds the number of calls in flight for each model alias. Every `chat-api` replica reads the same key, so the limit holds across all of them. The `llm` module takes a slot before a call and gives it back when the reply ends, even when the call fails **(A)**.

| Model alias | Slots **(A)** | Why this many |
|---|---|---|
| `small-fast` | 40 | 18 requests a second × about 2 s a call = 36 in flight at headroom |
| `small-fast-fallback` | 40 | must be able to carry the same load alone |
| `large-smart` | 8 | T4 should stay under 15% of traffic: 18 × 15% ≈ 2.7 a second × about 3 s ≈ 8 |
| `large-smart-fallback` | 8 | same reason |
| `embed-default` | 20 | embedding calls are very short, so few are in flight at once |

**The overflow queue.**

1. A request needs a model call. If a slot is free on the primary alias, it takes the slot and the call goes out.
2. If not, it tries the fallback alias (when `gateway.fallback.enabled` is `true`).
3. If both are full, the request waits. The customer sees the typing dots.
4. The longest wait is set by the flag `gateway.overflow_queue.max_wait_ms`, default `10000` (10 seconds) **(A)**.
5. If a slot frees in time, the call goes out as normal.
6. If not, the customer gets the busy reply: "We are busy right now. Please try again in a moment." It arrives as a 503 with code `upstream_unavailable`, or as an `error` event when the stream has already started. The chat window shows a retry button and the offer of a person. Nothing is silently dropped.

```mermaid
flowchart TD
    A["A request needs a model call<br/>for example on small-fast"]
    B{"Free slot on<br/>the primary alias?"}
    C["Take the slot<br/>call the primary provider"]
    D{"Free slot on<br/>the fallback alias?"}
    E["Take the slot<br/>call the backup provider"]
    F["Wait in the overflow queue<br/>customer sees typing dots"]
    G{"Slot freed within<br/>10,000 ms?"}
    H["Busy reply<br/>upstream_unavailable<br/>retry button and offer of a person"]
    I["Stream the reply<br/>give the slot back"]
    A --> B
    B -->|"yes"| C
    B -->|"no"| D
    D -->|"yes"| E
    D -->|"no"| F
    F --> G
    G -->|"yes, on primary"| C
    G -->|"yes, on fallback"| E
    G -->|"no"| H
    C --> I
    E --> I
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class A route
    class B,C,D,E,I model
    class F,G data
    class H ext
```

**How to read this:** Start at the top. Diamonds are yes-or-no questions. Pink boxes are model calls, orange boxes are the waiting step (counted in Redis), and the grey box is what the customer gets if the wait runs out. Every path ends in either a streamed reply or a clear busy message.

Waiting counts toward reply time. A request that waited 8 seconds has already missed the 3,000 ms of SLO-1. That is deliberate: a slow answer beats no answer, but only up to a point, and the flag is where we set that point.

## 7. Load shedding: the degradation ladder

Load shedding means switching off the least important work first when the system is overloaded, so the important work survives. We go down a ladder one step at a time.

| Step | What we switch off or reduce | Flag or setting | Take this step when | What the customer notices |
|---|---|---|---|---|
| 0 | nothing | all defaults | normal days | nothing |
| 1 | Online evaluations | `eval.online_sample_rate` → `0` | provider rate-limit share passes 5%, or `async-worker` lag keeps growing | nothing |
| 2 | T4, the large model | `router.large_model.enabled` → `false` | reply P95 above 3,000 ms for 5 minutes with slots full. Also automatic for the rest of the day once spend passes `spend.daily_hard_cap_inr` | would-be T4 cases go to a person: a handover opens with reason `low_confidence` |
| 3 | L3 judge on borderline input | `guardrails.input.l3_judge.enabled` → `false` | `small-fast` slots are still full after step 2 | a few borderline messages get the polite refusal instead of a judged answer |
| 4 | Prompt size | `rag.top_k` → `3` | still overloaded | answers draw on 3 chunks, not 5; saves up to 1,000 tokens a prompt |
| 5 | Waiting time | `gateway.overflow_queue.max_wait_ms` → `3000` | many requests are waiting in the overflow queue | the busy reply comes sooner, and fewer requests pile up |
| 6 | Speed limit | `plans.messages_per_minute` for `standard` → `5` | last resort | fast typists meet the speed-limit message sooner |

Step 2 moves work from the large model to people, so we warn the support lead before taking it. Step 3 needs a word too. The judge only ever runs on borderline input, which is lower risk than the input L1 and L2 block outright. With the judge off, borderline input is refused, never waved through. We give up a little friendliness, never safety.

**Never switched off to save load:** output guardrails (`guardrails.output.enabled`), input rules L1 and L2 (`guardrails.input.enabled`), token budgets (`quota.enforce`), masking of personal data, and human handover (`handoff.enabled`).

How the ladder is used **(A)**:

- The on-call engineer (role `platform_admin`) changes flags with `PUT /admin/flags/{key}`. Flags are cached for 30 seconds, so each change is live within 30 seconds. Every change is written to `audit_log`.
- One step at a time. Wait 5 minutes to see the effect before taking the next.
- Climb back up in reverse order once all signals have been healthy for 15 minutes.

## 8. Surge scenario: a sale

A sale starts at noon. Traffic climbs from our normal peak of 6 requests a second to 120 a second, 20 times higher, within 10 minutes **(A)**. That is far above the 18 a second we sized for. No single layer can absorb it. Each does a part.

| Minute | Load | Layer at work | What it does | What customers notice |
|---|---|---|---|---|
| 0 | 6 a second | none needed | 3 `chat-api` replicas, everything healthy | normal service |
| 1 to 2 | about 30 | speed limits | `api-gateway` holds every user to 10 messages a minute and every address to 30 requests a minute; scripts and bots get 429 | real customers are unaffected |
| 2 to 4 | about 50 | autoscaling | CPU passes 60% and in-flight requests pass 20 per replica; replicas go from 3 to 6; a new pod is ready in about 60 seconds **(A)** | replies a little slower, still inside the budget |
| 4 to 6 | about 75 | cache | the same sale questions repeat; the hit rate climbs; hits skip S6 to S8; replicas reach 9 | common questions get faster |
| 6 to 7 | about 85 | backup provider | the primary provider returns rate-limit errors; above 5% for 2 minutes, `model-gateway` fails over and a warning is sent | nothing |
| 7 to 9 | about 100 | queue and throttle | both providers are at their caps; requests wait up to 10 seconds; the SLO-1 alert pages the on-call engineer, who takes ladder steps 1 and 2 | some slow replies, a few busy replies |
| 10 | 120 | everything | 12 replicas, the maximum; more ladder steps if needed | most customers are served; the rest get a clear busy reply with a retry button |
| after | falling | scale-down | replicas are removed slowly after 5 calm minutes; flags go back in reverse order | normal service |

```mermaid
flowchart TB
    M0["Minute 0 · 6 a second<br/>normal peak, 3 replicas"]
    M2["Minute 2 · about 30 a second<br/>speed limits stop scripts and bots"]
    M3["Minute 3 · about 40 a second<br/>autoscaling adds chat-api replicas"]
    M5["Minute 5 · about 60 a second<br/>cache answers the repeated sale questions"]
    M6["Minute 6 · about 75 a second<br/>primary provider at its cap<br/>backup provider takes the extra"]
    M8["Minute 8 · about 100 a second<br/>both providers full<br/>overflow queue, then busy replies"]
    M9["Minute 9 · on-call engineer paged<br/>ladder steps 1 and 2 taken"]
    M10["Minute 10 · 120 a second<br/>12 replicas, most customers served"]
    MA["After the surge<br/>scale down slowly, restore flags"]
    PL["Before a planned sale<br/>agree extra provider capacity<br/>raise slots, start more replicas, warm the cache"]
    M0 --> M2 --> M3 --> M5 --> M6 --> M8 --> M9 --> M10 --> MA
    PL -.->|"makes minutes 6 to 10 calm"| M6
    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class M0 ext
    class M2 door
    class M3,M10,MA route
    class M5 cache
    class M6,M8,PL model
    class M9 obs
```

**How to read this:** Read from top to bottom as a clock. Each box is a moment in the surge, coloured by the layer doing the work: blue for speed limits, cyan for `chat-api` scaling, amber for the cache, pink for the AI providers, slate for alerts. The dotted arrow shows how preparation before a planned sale takes the strain off the hardest minutes.

**Agreed capacity with the provider.** A surprise surge is handled as above. A planned sale should never be a surprise, so we prepare:

| Before a planned sale | Why |
|---|---|
| Ask both providers for higher caps for the sale window, up to the sale row in section 6 | the provider caps are the first hard wall we hit |
| Raise the slot counts to match the agreed caps | slots must mirror what the providers will accept |
| Start `chat-api` at 9 replicas instead of 3 **(A)** | skips the minutes spent waiting for new pods |
| Warm the cache with the sale questions and answers | the first customer already gets a hit |
| Agree a sale-day spend limit with the business and raise `spend.daily_alert_inr` and `spend.daily_hard_cap_inr` for that day | at full surge, 120 requests a second × ₹0.20 = ₹24 a second = ₹1,440 a minute, so the normal ₹10,000 a day would last about 7 minutes |

Money, not servers, is the first thing to run out in a surge. That is why the spend flags and ladder step 2 exist.

## 9. Autoscaling rules

Autoscaling means the platform adds or removes copies (replicas) of a service by itself as load changes. Lag is the number of events published but not yet processed: the length of the queue.

| Service | What we measure | Add replicas when | Min | Max | Cool-down before removing |
|---|---|---|---|---|---|
| `chat-api` | average CPU, and in-flight requests per replica | CPU above 60%, or more than 20 in flight per replica **(A)** | 3 | 12 | 5 calm minutes, then 1 replica a minute **(A)** |
| `ingestion-worker` | lag on `kb.document.changed` | more than 20 events waiting per replica, or the oldest older than 60 s **(A)** | 2 **(A)** | 6 **(A)** | 10 minutes **(A)** |
| `async-worker` | lag across the topics it reads | more than 500 events waiting per replica, or the oldest older than 60 s **(A)** | 2 **(A)** | 8 **(A)** | 10 minutes **(A)** |

- **Why two measures for `chat-api`?** A streaming reply spends most of its time waiting for the model. CPU can look calm while open connections pile up. The in-flight count catches that. Whichever measure asks for more replicas wins.
- **Why 20 in flight?** One replica comfortably handles about 10 requests a second **(A)**. At 2 seconds a reply, that is 20 open at once.
- **Why a minimum of 3?** One per zone. With one zone lost, 2 replicas × 10 = 20 requests a second, still above the 18 we build for.
- **Why a maximum of 12?** 12 × 10 = 120 requests a second, and every replica holds database connections (section 11). Past 12 the AI providers and the budget are the limit, not our servers.
- **Why scale up fast and down slowly?** Sale traffic comes in waves. `chat-api` may double its replicas every 60 seconds **(A)** but sheds them one at a time, so a short lull does not leave us small when the next wave lands.

## 10. Kafka capacity

Kafka carries events between services. Three terms first:

- A **topic** is a named stream of events.
- A **partition** is one lane of a topic. Events with the same key always go into the same lane and stay in order. The number of lanes is the largest number of workers that can share the work.
- A **consumer group** is a team of workers sharing a topic. Each event goes to one worker in the team. Two different groups each get their own copy.

| Topic | Partitions **(A)** | Key **(A)** | Busiest expected rate | Consumer groups **(A)** |
|---|---|---|---|---|
| `kb.document.changed` | 6 | `document_id` | a few an hour; bursts on bulk upload | `ingestion-worker` |
| `kb.index.completed` | 3 | `document_id` | a few an hour | `async-worker` |
| `cache.invalidate` | 3 | `document_id` or scope | a few an hour | `async-worker` |
| `chat.message.completed` | 12 | `conversation_id` | 6 a second at peak, 18 with headroom | `async-worker` |
| `handoff.requested` | 3 | `conversation_id` | under 1 a second | `async-worker`, `agent-console-feed` |
| `handoff.updated` | 3 | `conversation_id` | under 1 a second | `async-worker` |
| `jobs.async` | 6 | `conversation_id` | under 1 a second | `async-worker` |
| every `.dlq` topic | 1 | same as its source | should be zero | read by engineers when replaying |

Partition counts follow the worker limits. `ingestion-worker` can grow to 6 replicas, so its topic needs 6 lanes. `chat.message.completed` has 12, which covers the 8 `async-worker` replicas and leaves room to grow.

Cluster settings **(A)**: 3 brokers, one per zone. Every event is stored 3 times, and a write counts only when 2 copies have it. Events are kept for 7 days, dead-letter events for 14. Volume is tiny for Kafka: 50,000 events a day at about 1 KB each is roughly 50 MB a day. We chose partition counts for parallel work and ordering, not for raw volume.

| Lag alert **(A)** | Warn | Page | Why it matters |
|---|---|---|---|
| `ingestion-worker` on `kb.document.changed` | oldest event older than 2 minutes | older than 4 minutes | SLO-6 allows only 5 minutes for fresh knowledge |
| `async-worker` on `cache.invalidate` | older than 1 minute | older than 3 minutes | an outdated cached answer could still be served |
| `async-worker` on `chat.message.completed` | older than 5 minutes | none | roll-ups and evaluations run late; live budgets are safe because `quota` writes to Redis directly |
| `async-worker` on `handoff.requested` | older than 30 seconds | older than 2 minutes | SLO-7 asks for pickup within 2 minutes |
| any `.dlq` topic | one event arrives | more than 50 in 10 minutes | events are failing and need a person to look |

## 11. Connection pools and timeouts

A connection pool is a small set of open connections that a service keeps ready and reuses. A timeout is the longest we are willing to wait before giving up. Every call has one. Nothing waits forever. Request timeouts and retries follow the error-handling rules in [03 · Low-level design](03-lld-low-level-design.md); pool sizes and connect timeouts are set here. All values are starting points **(A)**, except the gateway's 8 seconds, its single retry and its breaker rule, which come from the canonical reference.

| Caller → dependency | Pool per replica | Connect timeout | Request timeout | Retries | When it still fails |
|---|---|---|---|---|---|
| `api-gateway` → `redis` | 32 | 50 ms | 50 ms | none | count in local memory, with a stricter limit per replica |
| `api-gateway` → `chat-api` | 100 | 1 s | 60 s without any data, because streams are long | none; a message must not be sent twice | 503 |
| `chat-api` → `postgres` | 10 | 1 s | 2 s per statement | 1, reads only | 503 `upstream_unavailable` |
| `chat-api` → `redis` | 20 | 50 ms | 50 ms | none | budgets: allow and log; flags: read the `feature_flags` table; see runbook RB-2 in [13](13-deployment-and-infrastructure.md) |
| `chat-api` → `vector-db` | 20 | 200 ms | 250 ms | 1, retrieval only | cache counts as a miss; no retrieval means "I cannot look that up right now" plus a handover offer |
| `chat-api` → `model-gateway` | 50 | 500 ms | 8 s per provider call; 30 s for the whole reply | done by the gateway | busy reply |
| `model-gateway` → AI providers | 100 | 2 s | 8 s | 1, then the fallback alias; primary skipped for 60 s after 5 failures in 30 s | overflow queue, then busy reply |
| `chat-api` → OMS, Pricing | 20 each | 500 ms | 2 s | 2, after 100 ms and 300 ms | "I cannot check that right now" plus a handover offer |
| `chat-api` → Payments and Refunds | 10 | 500 ms | 5 s | 2, always with the same `idempotency_key` | action marked `failed`; handover offer |
| `chat-api` → `kafka` | 1 producer | 1 s | 1 s, then retried in the background | automatic | the reply is never delayed; the event waits in `outbox_events` until Kafka returns |
| `ingestion-worker` → `model-gateway` | 10 | 500 ms | 8 s | 3, then the `.dlq` topic | version marked `failed` |
| `async-worker` → Notification Service | 10 | 500 ms | 3 s | 3, then the `.dlq` topic | alert on the `.dlq` topic |
| workers → `postgres` | 5 | 1 s | 5 s | 1 | the event is read again |

Two checks on these numbers. First, database connections at full scale: 12 × 10 (`chat-api`) + 8 × 5 (`async-worker`) + 6 × 5 (`ingestion-worker`) = 120 + 40 + 30 = 190, under a database limit of 300 **(A)**. Second, timeouts get shorter as calls go deeper. The gateway waits longest, then `chat-api`, then the data stores. The inner call gives up first, which leaves the outer one time to send a polite answer.

## 12. Load-test plan

A load test sends made-up traffic at the system to prove the numbers above before real customers do. We run it in `staging`, scaled to production size for the test. The tool plays scripted customers and holds each stream open until the reply ends.

Test set-up **(A)**: the message mix follows the planning shares in [10 · AI and ML architecture](10-ai-ml-architecture.md): 10% greetings and thanks (T0), 30% order and price questions (T1), 30% policy and how-to questions (T3, of which 12 points become cache hits once the cache is warm), 13% returns and simple refunds (T3 plus tool), 5% hard cases (T4) and 12% handover requests (T5). Commerce systems are replaced by stand-ins with realistic delays. LT-1, LT-2 and LT-5 call real models under a fixed test budget. LT-3 and LT-4 use a stand-in provider that copies real delays and rate-limit errors, so a 120-a-second test costs nothing.

| ID | Scenario | Shape | Pass criteria |
|---|---|---|---|
| LT-1 | Steady peak | 6 a second for 60 minutes | SLO-1: P95 reply at most 3,000 ms · SLO-2: P95 first word at most 1,000 ms · SLO-3: failed requests under 0.1% · SLO-4: cost at most ₹0.20 a request · SLO-5: log scan finds no personal data · replicas stay at 3 |
| LT-2 | 3 × peak | ramp to 18 a second in 5 minutes, hold 30 minutes | SLO-1 and SLO-2 still met · SLO-3: failed requests under 0.1% · no busy replies · replicas added by the autoscaler · SLO-6: a document changed during the test is live in answers within 5 minutes |
| LT-3 | 20 × spike | 6 to 120 a second in 10 minutes, hold 10, drop | SLO-3: no crash and no restart loops; every refused request gets a clean 429 or busy reply · 12 replicas within 5 minutes **(A)** · every accepted message has a row in `messages` · SLO-4: spend alert and hard cap fire at their thresholds · SLO-1 and SLO-2 met again within 5 minutes of the drop **(A)** |
| LT-4 | Provider outage | 6 a second; primary provider blocked for 10 minutes; then both blocked for 2 | failover starts within 30 seconds · under 1% of requests fail during the switch **(A)** · SLO-1 met again within 2 minutes on the backup **(A)** · `llm_calls.status` shows `fallback` · with both blocked, every customer gets "please try again" plus a handover offer, and T0 and T1 still answer (SLO-3) |
| LT-5 | Cache cold start | empty `semantic_cache`, 6 a second for 60 minutes | SLO-1 and SLO-2 met with zero hits, because the cache is a bonus and never a crutch · hit rate above 20% within the hour · SLO-4: cost back to ₹0.20 a request or less by the end |

We run the full set before launch, before every planned sale, after any change to the model alias mapping or the autoscaling rules, and once a quarter **(A)**.

Everything marked **(A)** in this document is a starting value. The load tests above are how we confirm or correct each one.

## Related documents

- [00 · Index](00-index.md) · [Canonical reference](_canonical-reference.md)
- [02 · High-level design](02-hld-high-level-design.md)
- [03 · Low-level design](03-lld-low-level-design.md)
- [06 · API specification](06-api-specification.md)
- [08 · Sequence diagrams](08-sequence-diagrams.md)
- [10 · AI and ML architecture](10-ai-ml-architecture.md)
- [13 · Deployment and infrastructure](13-deployment-and-infrastructure.md)
- [14 · Non-functional requirements](14-non-functional-requirements.md)
- [16 · Architecture decision records](16-architecture-decision-records.md)
- [Architecture diagrams](diagrams/ARCHITECTURE.md)
