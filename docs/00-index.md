# 00 · Package index

Part of the AI Support Chatbot design package · [Canonical reference](_canonical-reference.md)

**In plain words:** this package is the full design of a customer-support chatbot for an online shopping company. A demo that works on one laptop is not a product. These documents describe everything that must be built around the AI model so that 10,000 customers can rely on it. Start here to find the right document for your question.

## Contents

- [The system on one page](#the-system-on-one-page)
- [Documents in this package](#documents-in-this-package)
- [Reading order](#reading-order)
- [Conventions used everywhere](#conventions-used-everywhere)
- [Targets at a glance](#targets-at-a-glance)

## The system on one page

A customer types a question. Before any AI model sees it, the question passes a front door, a safety check, a memory of earlier answers and a router. The router picks the cheapest helper that can do the job: a fixed rule, a lookup in the order system, a search in company documents, a large AI model, or a person. The reply is checked again on the way out and then appears on the screen word by word. A dashboard watches every step.

```mermaid
flowchart LR
    C["Customer<br/>web and app chat"]

    subgraph FD["Front door"]
        E["edge<br/>firewall"]
        GW["api-gateway<br/>login check, speed limit"]
        ID["identity<br/>sign-in"]
    end

    subgraph CA["chat-api, the orchestrator"]
        Q["S3 quota<br/>token budget"]
        IG["S4 input guardrails"]
        SC["S5 semantic cache"]
        R["S6 router"]
        H["S7 handlers<br/>tiers T0 to T5"]
        OG["S9 output guardrails"]
        ST["S10 streaming"]
    end

    MG["S8 model-gateway"]
    P1["Main AI provider"]
    P2["Backup AI provider"]
    VDB[("vector-db<br/>search by meaning")]
    TOOLS["Commerce systems<br/>orders, prices, refunds"]
    AG["Human agent<br/>agent-console"]
    DOCS[("object-store<br/>policy documents")]
    CDC["cdc-connector<br/>spots changes"]
    ING["ingestion-worker"]
    OBS["observability<br/>S11 watches every step"]

    C --> E --> GW --> Q --> IG --> SC
    GW -.-> ID
    SC -->|"miss"| R
    R --> H
    SC -->|"hit: saved answer"| OG
    H --> MG
    MG --> P1
    MG -.->|"failover"| P2
    H --> VDB
    H --> TOOLS
    H --> AG
    H --> OG
    OG --> ST
    ST --> C
    DOCS --> CDC --> ING --> VDB
    ING -.->|"clear old answers"| SC
    CA -.-> OBS

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px

    class E,GW,ID,Q door
    class IG,OG guard
    class SC cache
    class VDB,DOCS,CDC,ING know
    class AG human
    class R,H,ST route
    class MG,P1,P2 model
    class OBS obs
    class C,TOOLS ext
```

**How to read this:** follow the solid arrows from the customer on the left. Blue is the front door, red is safety, amber is the cache, cyan is the orchestrator, pink is everything about AI models, green is knowledge, violet is people and slate is monitoring. Dotted arrows are supporting links: the backup provider, the sign-in check, clearing old answers and monitoring. The stage numbers S1 to S11 are explained in the [canonical reference](_canonical-reference.md#2-request-pipeline).

## Documents in this package

| # | Document | What it covers | Diagrams |
|---|---|---|---|
| 00 | [00-index.md](00-index.md) | Package index, reading order, system overview | 1 |
| – | [_canonical-reference.md](_canonical-reference.md) | **Main reference:** numbers, pipeline stages, services, tables, endpoints, flags, decisions | 0 |
| **–** | [**PRD.md**](PRD.md) | **PRD:** goals, success measures, features and priorities, user stories with acceptance checks, release plan | 3 |
| 01 | [01-vision-and-scope.md](01-vision-and-scope.md) | Vision, goals, people who use the system, scope, glossary | 3 |
| **02** | [**02-hld-high-level-design.md**](02-hld-high-level-design.md) | **HLD:** system context, containers, request pipeline, failure behaviour | 4 |
| **03** | [**03-lld-low-level-design.md**](03-lld-low-level-design.md) | **LLD:** modules, classes, function signatures, algorithms, flag resolver | 6 |
| 04 | [04-data-architecture-and-erd.md](04-data-architecture-and-erd.md) | Data stores, entity-relationship diagrams for 10 domains, retention | 12 |
| 05 | [05-database-schema-dictionary.md](05-database-schema-dictionary.md) | Column-by-column dictionary for 22 tables, plus cache, vector and event schemas | 2 |
| 06 | [06-api-specification.md](06-api-specification.md) | REST `/api/v1` contract, sign-in, streaming events, errors | 3 |
| – | [openapi.yaml](openapi.yaml) | The same API in OpenAPI 3.1 form, ready for tools | 0 |
| 07 | [07-data-flow-diagrams.md](07-data-flow-diagrams.md) | Data flow diagrams at levels 0, 1 and 2 | 9 |
| 08 | [08-sequence-diagrams.md](08-sequence-diagrams.md) | Sequence diagrams for the 9 critical flows | 9 |
| 09 | [09-traffic-management-and-capacity.md](09-traffic-management-and-capacity.md) | Capacity maths, speed limits, token budgets, queues, surge plan | 3 |
| 10 | [10-ai-ml-architecture.md](10-ai-ml-architecture.md) | Model gateway, router tiers, RAG, semantic cache, evaluation | 6 |
| 11 | [11-security-architecture.md](11-security-architecture.md) | Sign-in and roles, personal data, threat model, AI-specific risks | 6 |
| 12 | [12-frontend-architecture.md](12-frontend-architecture.md) | Chat window and agent console: components, streaming, design tokens | 2 |
| 13 | [13-deployment-and-infrastructure.md](13-deployment-and-infrastructure.md) | Environments, containers, CI/CD, scaling, backup and recovery | 3 |
| 14 | [14-non-functional-requirements.md](14-non-functional-requirements.md) | Speed, availability, cost, observability, reliability | 7 |
| 15 | [15-implementation-roadmap.md](15-implementation-roadmap.md) | Phased plan, timeline chart, dependencies, risks | 2 |
| 16 | [16-architecture-decision-records.md](16-architecture-decision-records.md) | 22 decision records with options and reasons | 14 |
| – | [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) | **Architecture diagram file:** 7 plain-text diagrams | text |
| – | [../mvp/README.md](../mvp/README.md) | **Working MVP:** a small version of the system that runs on one laptop, with tests | 1 |
| – | [App walkthrough](../presentations/App-Walkthrough-Presentation.pdf) | **Presentation:** one customer followed through nine steps of the running MVP, with screenshots | 12 slides |
| – | [AI system design](../presentations/AI-System-Design-Presentation.pdf) | **Presentation:** the whole system at a glance and its eight parts | 20 slides |
| – | [Study guide](../study-guide/AI-System-Design-Study-Guide.pdf) | **Study guide:** the whole topic in plain language, with colour diagrams | 28 pages |

## Reading order

Pick the path that matches why you are here.

| If you are… | Read in this order |
|---|---|
| New to the project | 00 → [PRD](PRD.md) → 01 → 02 → [diagrams/ARCHITECTURE.md](diagrams/ARCHITECTURE.md) → 08 |
| Building the back end | 02 → 03 → 05 → 06 → 08 → 10 |
| Building the chat window or agent console | 06 → 12 → 08 |
| Working on AI quality and cost | 10 → 03 → 14 → 09 |
| Running the system in production | 13 → 09 → 14 → 11 |
| Reviewing security or privacy | 11 → 07 → 04 → 06 |
| Planning the work | [PRD](PRD.md) → 01 → 15 → 16 |
| Deciding what the product must do | [PRD](PRD.md) → 01 → 14 |
| Wanting to see it run | [../mvp/README.md](../mvp/README.md) → 06 → 08 |
| Explaining it to someone else | [App walkthrough](../presentations/App-Walkthrough-Presentation.pdf) → [AI system design](../presentations/AI-System-Design-Presentation.pdf) |
| Learning the topic from the start | [Study guide](../study-guide/AI-System-Design-Study-Guide.pdf) → 00 → 01 |
| Checking one name or number | [_canonical-reference.md](_canonical-reference.md) |

How the documents build on each other:

1. **Why and what:** the PRD says what the product must do for its users and how we will judge it. 01 sets the goals and the scope.
2. **Shape:** 02 draws the big boxes and how they connect. The architecture diagram file shows the same shape in plain text.
3. **Detail:** 03 opens the main box, `chat-api`, and shows the code-level design. 10 does the same for the AI parts.
4. **Data:** 04 explains where data lives; 05 lists every column.
5. **Contract:** 06 and `openapi.yaml` define what clients may call.
6. **Behaviour:** 07 shows how data moves; 08 shows who talks to whom, step by step.
7. **Qualities:** 09, 11 and 14 cover load, safety and the other "how well" requirements.
8. **Delivery:** 12 and 13 cover the screens and the infrastructure; 15 is the plan; 16 records why we chose what we chose.

## Conventions used everywhere

| Convention | Meaning |
|---|---|
| **(A)** | A starting assumption. It is a sensible default that the business must confirm before launch. |
| S1 … S11 | The eleven stages every message passes through, from the edge to monitoring. |
| T0 … T5 | The six routing tiers, from fixed rules (T0) to a human agent (T5). |
| L1 … L3 | The three guardrail layers, from cheap pattern rules (L1) to a small model acting as judge (L3). |
| `code style` | An exact name: a service, table, column, endpoint, topic or flag. |
| Colours in diagrams | One colour per part of the system, always paired with a text label. See the [diagram conventions](_canonical-reference.md#17-diagram-conventions). |
| Rupee amounts | Written in the Indian format, for example ₹3,00,000 for three lakh. |
| Example customer | Priya, who asks "What is the return policy for electronics?" |

If two documents disagree, the [canonical reference](_canonical-reference.md) is right and the other document needs fixing.

## Targets at a glance

| Target | Value |
|---|---|
| Users at launch | 10,000 |
| Peak load to design for | about 6 requests per second |
| Reply speed | 95% of replies within 3 seconds |
| Availability | 99.9% per month |
| AI spend | at most ₹3,00,000 per month |
| Personal data leaks | zero |

The full list with identifiers SLO-1 to SLO-7 is in the [canonical reference](_canonical-reference.md#1-the-system-in-numbers).

## Related documents

- [PRD · Product requirements document](PRD.md)
- [01 · Vision and scope](01-vision-and-scope.md)
- [02 · High-level design](02-hld-high-level-design.md)
- [03 · Low-level design](03-lld-low-level-design.md)
- [Architecture diagrams](diagrams/ARCHITECTURE.md)
- [Working MVP](../mvp/README.md)
- [Presentations](../presentations)
- [Study guide](../study-guide/AI-System-Design-Study-Guide.pdf)
- [Canonical reference](_canonical-reference.md)
