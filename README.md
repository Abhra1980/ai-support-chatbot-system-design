# AI Support Chatbot · System Design

A complete, plain-language design package for a production customer-support chatbot at an online shopping company, together with a small working version (MVP) that runs on one laptop, two presentations and a study guide.

A chatbot demo that works on one laptop is not a product. Calling an AI model is the easy part. This repository designs everything that has to be built **around** the model so that 10,000 customers can rely on it: a safe front door, safety checks, a memory for repeated questions, always-fresh knowledge, a handover to people, a smart router, a backup AI provider and a dashboard that watches it all.

## The system on one page

```mermaid
flowchart LR
    C["Customer"]
    GW["1 · Front door<br/>sign-in, firewall, limits"]
    IG["2 · Input guardrails"]
    SC["3 · Semantic cache"]
    R["6 · Router"]
    RAG["4 · Fresh knowledge<br/>document lookup"]
    TOOLS["Commerce systems<br/>orders, prices, refunds"]
    AG["5 · Human agent"]
    MG["7 · Model gateway"]
    P1["Main AI provider"]
    P2["Backup AI provider"]
    OG["2 · Output guardrails"]
    OBS["8 · Observability<br/>watches every step"]

    C --> GW --> IG --> SC
    SC -->|"new question"| R
    SC -->|"asked before"| OG
    R --> RAG
    R --> TOOLS
    R --> AG
    R --> MG
    RAG --> MG
    MG --> P1
    MG -.->|"failover"| P2
    MG --> OG
    OG -->|"reply, word by word"| C
    R -.-> OBS

    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef cache fill:#FDE68A,stroke:#D97706,color:#78350F,stroke-width:2px
    classDef know fill:#BBF7D0,stroke:#16A34A,color:#14532D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px

    class GW door
    class IG,OG guard
    class SC cache
    class RAG know
    class AG human
    class R route
    class MG,P1,P2 model
    class OBS obs
    class C,TOOLS ext
```

A question passes the front door, a safety check and the cache before any AI model sees it. The router then picks the cheapest helper that can do the job. The reply is checked again on the way out.

## The eight parts

| Part | Problem it solves | The fix |
|---|---|---|
| 1 · Front door | Anyone can use the bot, as much as they like | Sign-in, speed limits, usage budgets, one API gateway |
| 2 · Guardrails | People trick the bot; the bot leaks data | Checks on every message in and every reply out |
| 3 · Semantic cache | Paying for the same answer a hundred times | Save answers and match new questions by meaning |
| 4 · Fresh knowledge | The bot quotes an old policy | Document lookup plus change events that re-index only what changed |
| 5 · Human in the loop | Upset customers stuck with a machine | Hand cancellations and disputes to a person |
| 6 · Router | Every question goes to the costly model | Use the simplest method that works: rules, small model, large model |
| 7 · Model gateway | A provider outage or a rush of traffic | One switchboard with a backup provider and a queue |
| 8 · Observability | Problems that nobody notices | Dashboards and alerts on speed, tokens, cost and quality |

## Working MVP

The [`mvp`](mvp/README.md) folder holds a small version of the system that really runs. It needs no account, no key and no internet. A rule-based stand-in plays the AI model, so every part around the model can be tried and tested: the speed limit, the guardrails, the cache, the router, the refund confirmation, the handover to a person and the backup provider.

```bash
cd mvp
python3 -m venv .venv                      # Python 3.11 or newer
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m chat_api               # then open http://127.0.0.1:8000
```

| Screen | What it shows |
|---|---|
| Customer chat | The conversation, plus a panel that shows every stage the message passed through |
| Agent console | The queue of customers waiting for a person, most urgent first |
| Admin | Usage and spend, cache numbers, a pretend-outage switch, feature flags and the help documents |

It comes with 126 automated tests (`.venv/bin/python -m pytest`). The [MVP guide](mvp/README.md) lists what is real, what is a stand-in and where each stage lives in the code.

## Presentations and study guide

Three PDFs for reading or for presenting to others.

| File | What it is | Length |
|---|---|---|
| [App walkthrough](presentations/App-Walkthrough-Presentation.pdf) | Follows one customer through nine steps of the running MVP, with screenshots and talking points | 12 slides |
| [AI system design](presentations/AI-System-Design-Presentation.pdf) | Why a demo is not a product, the whole system at a glance, then the eight parts with their problem, fix and picture | 20 slides |
| [Study guide](study-guide/AI-System-Design-Study-Guide.pdf) | The whole topic in plain language, with colour diagrams | 28 pages |

## Documents

Start with the [package index](docs/00-index.md).

| # | Document | What it covers |
|---|---|---|
| 00 | [Package index](docs/00-index.md) | Reading order and system overview |
| – | [Canonical reference](docs/_canonical-reference.md) | Every name, number and decision in one place |
| – | [**Product requirements (PRD)**](docs/PRD.md) | Goals, features, user stories, acceptance checks, release plan |
| 01 | [Vision and scope](docs/01-vision-and-scope.md) | Goals, people, scope, glossary |
| 02 | [**High-level design (HLD)**](docs/02-hld-high-level-design.md) | System context, containers, request pipeline |
| 03 | [**Low-level design (LLD)**](docs/03-lld-low-level-design.md) | Modules, classes, function signatures, algorithms |
| 04 | [Data architecture and ERD](docs/04-data-architecture-and-erd.md) | Data stores and entity-relationship diagrams |
| 05 | [Database schema dictionary](docs/05-database-schema-dictionary.md) | Every table and column |
| 06 | [**API specification**](docs/06-api-specification.md) | REST contract, sign-in, streaming, errors |
| – | [OpenAPI file](docs/openapi.yaml) | The same API for tools |
| 07 | [Data flow diagrams](docs/07-data-flow-diagrams.md) | Levels 0, 1 and 2 |
| 08 | [Sequence diagrams](docs/08-sequence-diagrams.md) | The 9 critical flows, step by step |
| 09 | [Traffic management and capacity](docs/09-traffic-management-and-capacity.md) | Limits, queues, surge plan |
| 10 | [AI and ML architecture](docs/10-ai-ml-architecture.md) | Model gateway, router, RAG, cache, evaluation |
| 11 | [Security architecture](docs/11-security-architecture.md) | Sign-in, roles, personal data, threat model |
| 12 | [Front-end architecture](docs/12-frontend-architecture.md) | Chat window and agent console |
| 13 | [Deployment and infrastructure](docs/13-deployment-and-infrastructure.md) | Environments, CI/CD, scaling, recovery |
| 14 | [Non-functional requirements](docs/14-non-functional-requirements.md) | Speed, availability, cost, observability |
| 15 | [Implementation roadmap](docs/15-implementation-roadmap.md) | Phased plan and risks |
| 16 | [Architecture decision records](docs/16-architecture-decision-records.md) | 22 decisions with options and reasons |
| – | [**Architecture diagrams**](docs/diagrams/ARCHITECTURE.md) | 7 plain-text diagrams |

## Targets

| Target | Value |
|---|---|
| Users at launch | 10,000 |
| Peak load to design for | about 6 requests per second |
| Reply speed | 95% of replies within 3 seconds |
| Availability | 99.9% per month |
| AI spend | at most ₹3,00,000 per month |
| Personal data leaks | zero |

## How to read this repository

- Every document opens with an **In plain words** summary. Read that first.
- Diagrams are written in Mermaid and render directly on GitHub. Each part of the system keeps the same colour in every diagram.
- Values marked **(A)** are starting assumptions to confirm before launch.
- If two documents disagree, the [canonical reference](docs/_canonical-reference.md) is right.
- To see the design in action, run the [MVP](mvp/README.md).
- To explain it to someone else, use the [presentations](presentations).

## Repository layout

```
.
├── README.md
├── docs
│   ├── 00-index.md
│   ├── _canonical-reference.md
│   ├── PRD.md
│   ├── 01-vision-and-scope.md
│   ├── 02-hld-high-level-design.md
│   ├── 03-lld-low-level-design.md
│   ├── 04-data-architecture-and-erd.md
│   ├── 05-database-schema-dictionary.md
│   ├── 06-api-specification.md
│   ├── 07-data-flow-diagrams.md
│   ├── 08-sequence-diagrams.md
│   ├── 09-traffic-management-and-capacity.md
│   ├── 10-ai-ml-architecture.md
│   ├── 11-security-architecture.md
│   ├── 12-frontend-architecture.md
│   ├── 13-deployment-and-infrastructure.md
│   ├── 14-non-functional-requirements.md
│   ├── 15-implementation-roadmap.md
│   ├── 16-architecture-decision-records.md
│   ├── openapi.yaml
│   └── diagrams
│       └── ARCHITECTURE.md
├── mvp
│   ├── README.md
│   ├── requirements.txt
│   ├── chat_api          the service (pipeline, guardrails, cache, router, gateway)
│   ├── data              demo orders, products and help documents
│   ├── web               customer chat, agent console and admin screens
│   └── tests             126 automated tests
├── presentations
│   ├── AI-System-Design-Presentation.pdf
│   └── App-Walkthrough-Presentation.pdf
└── study-guide
    └── AI-System-Design-Study-Guide.pdf
```
