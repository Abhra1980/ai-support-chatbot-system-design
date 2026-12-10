# 13 · Deployment and infrastructure

Part of the AI Support Chatbot design package · [Index](00-index.md) · [Canonical reference](_canonical-reference.md)

**In plain words:** This document describes where the chatbot runs and how a new version reaches customers safely. Think of it as the building plan (rooms, doors and wiring) plus the delivery routine (how a change travels from an engineer's laptop to real customers, and how we undo it if it goes wrong). It also covers backups and what to do in five common emergencies.

## Contents

1. [Environments](#1-environments)
2. [Reference cloud layout](#2-reference-cloud-layout)
3. [Network layout](#3-network-layout)
4. [Kubernetes layout](#4-kubernetes-layout)
5. [Container images](#5-container-images)
6. [Helm chart structure](#6-helm-chart-structure)
7. [Terraform module structure](#7-terraform-module-structure)
8. [CI/CD pipeline](#8-cicd-pipeline)
9. [Release strategy](#9-release-strategy)
10. [Configuration and secrets](#10-configuration-and-secrets)
11. [Database migrations](#11-database-migrations)
12. [Backup, restore and disaster recovery](#12-backup-restore-and-disaster-recovery)
13. [Runbooks](#13-runbooks)
14. [Cost view](#14-cost-view)
15. [Related documents](#related-documents)

## 1. Environments

An environment is a complete, separate copy of the system. We keep three.

| | `dev` | `staging` | `prod` |
|---|---|---|---|
| Purpose | try changes out; safe to break | dress rehearsal; smoke tests and load tests | real customers |
| Size | smallest: 1 replica of each service, one zone **(A)** | same shape as `prod` at 2 replicas across three zones; scaled up for load tests **(A)** | full size (section 4) |
| Data | made-up data only | made-up customers; a copy of the real knowledge documents | real data, masked by the usual rules |
| AI models | `small-fast` on a tiny budget; a stand-in for `large-smart` **(A)** | all aliases on a small test budget | all aliases |
| Commerce systems | stand-ins | the commerce teams' test systems | live systems |
| Who can deploy | any engineer, through the pipeline **(A)** | the pipeline, automatically, after a merge to `main` | the pipeline, after a second engineer approves **(A)** |

Rules that hold everywhere:

- Each environment has its own cloud account, its own cluster and its own secrets **(A)**. A mistake in `dev` cannot reach `prod`.
- All three are built from the same Helm charts and Terraform modules. Only the values differ.
- Real customer data never leaves `prod`.

## 2. Reference cloud layout

A **region** is a group of data centres in one area. An **availability zone** is one of those data centres, with its own power and network. We use one region with three zones (ADR-020), so any single zone can fail and the service carries on.

The reference build runs on AWS in Mumbai (`ap-south-1`). The design does not depend on AWS. The right-hand column says what to look for on any other cloud.

| What we need | Reference build on AWS **(A)** | If you use another cloud, look for |
|---|---|---|
| Region and zones | Mumbai, `ap-south-1`, three availability zones | one region with three zones |
| Private network | Virtual Private Cloud with public, private and data subnets | a virtual network with subnets |
| Load balancer | Application Load Balancer | a managed load balancer for web traffic |
| Kubernetes | Elastic Kubernetes Service | a managed Kubernetes service |
| Image registry | Elastic Container Registry | a private container registry |
| `postgres` | RDS for PostgreSQL 16 with a standby in a second zone | managed PostgreSQL with a standby |
| `redis` | ElastiCache for Redis 7 with replicas | managed Redis with replicas |
| `kafka` | Managed Streaming for Apache Kafka, 3 brokers | managed Kafka |
| `object-store` | S3 buckets `kb-documents` and `exports` | S3-compatible object storage |
| `vector-db` | Qdrant on Kubernetes with network disks | the same: Qdrant on Kubernetes |
| Secrets and keys | Secrets Manager; Key Management Service | a cloud secret manager; a managed key service |
| Outbound gateway | NAT gateway, one per zone | a managed outbound gateway |
| Identity for pods | roles tied to Kubernetes service accounts | workload identity |
| `edge` and `observability` | Cloudflare; Datadog and LangSmith | the same on every cloud |

## 3. Network layout

A **subnet** is a section of the private network with its own rules about who may talk to it. Each zone has three kinds.

| Subnet | What lives there | Who may reach it | Can it reach the internet? |
|---|---|---|---|
| Public (one per zone) | load balancer, outbound gateway | only traffic coming from `edge` | only the outbound gateway |
| Private (one per zone) | Kubernetes nodes, which run every service | only the load balancer, and only to `api-gateway` | only through the outbound gateway, to an allow-list |
| Data (one per zone) | `postgres`, `redis`, `kafka`, `vector-db` nodes | only the pods that need them, on database ports | no |

**Outbound access.** Application traffic can leave our network through only two doors:

1. `model-gateway` → AI model providers. No other pod can reach a provider.
2. Commerce adapters → company systems over a private link: the `tools` module of `chat-api` to OMS, Pricing and Catalogue, and Payments and Refunds; `async-worker` to the Notification Service.

The only other outbound flow is telemetry: the OpenTelemetry collector sends metrics, logs and traces (already masked) to the observability tools. Everything else is blocked twice, by network rules inside Kubernetes and by the allow-list on the outbound gateway. So even if a clever message tricked the bot into trying to "fetch this web address", there is no road out.

```mermaid
flowchart TB
    CU["Customers and agents<br/>web-chat and agent-console"]
    ED["edge<br/>firewall and content delivery"]
    subgraph RG["AWS Mumbai · ap-south-1 · one private network"]
        LB["Load balancer<br/>public subnets in all three zones"]
        subgraph ZA["Zone A"]
            KA["Private subnet A · Kubernetes nodes<br/>api-gateway, chat-api,<br/>model-gateway, workers"]
            DA["Data subnet A<br/>postgres primary, redis primary<br/>kafka broker, vector-db node"]
        end
        subgraph ZB["Zone B"]
            KB["Private subnet B · Kubernetes nodes<br/>the same services"]
            DB["Data subnet B<br/>postgres standby, redis replica<br/>kafka broker, vector-db node"]
        end
        subgraph ZC["Zone C"]
            KC["Private subnet C · Kubernetes nodes<br/>the same services"]
            DC["Data subnet C<br/>redis replica<br/>kafka broker, vector-db node"]
        end
        NG["Controlled exit<br/>outbound gateway and private link<br/>allow-list only"]
    end
    AI["AI model providers"]
    CS["Commerce systems<br/>OMS, Pricing, Payments, Notification"]
    OB["observability<br/>metrics, logs, traces"]
    CU --> ED --> LB
    LB --> KA
    LB --> KB
    LB --> KC
    KA --> DA
    KB --> DB
    KC --> DC
    DA -.->|"kept in step"| DB
    DB -.->|"kept in step"| DC
    KA --> NG
    KB --> NG
    KC --> NG
    NG -->|"model-gateway only"| AI
    NG -->|"commerce adapters only"| CS
    NG -->|"telemetry only"| OB
    classDef door fill:#BFDBFE,stroke:#2563EB,color:#1E3A8A,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef data fill:#FED7AA,stroke:#EA580C,color:#7C2D12,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class ED,LB,NG door
    class KA,KB,KC route
    class DA,DB,DC data
    class AI model
    class OB obs
    class CU,CS ext
```

**How to read this:** Traffic enters at the top, through `edge` and the load balancer, and is shared across three zones. In each zone the cyan box holds the running services and the orange box holds the data stores. Dotted arrows show data being copied between zones. Everything that leaves the network goes through the single blue "controlled exit" box, and the labels say which service may use each route. The object store is a regional service reached from all three zones; it is left out to keep the picture clear.

## 4. Kubernetes layout

Kubernetes is the system that runs our containers. A **container** is a packaged program. A **pod** is one running copy of it. **Replicas** are how many copies run. A **namespace** is a labelled area of the cluster with its own access rules.

Namespaces **(A)**: `gateway` (`api-gateway`) · `identity` (`identity`) · `chat` (`chat-api`, `web-chat`, `agent-console`) · `model-gateway` (`model-gateway`) · `workers` (`ingestion-worker`, `async-worker`, `cdc-connector`) · `data` (`vector-db`) · `observability` (the OpenTelemetry collector and monitoring agent).

Workloads in `prod`. A **request** is the share of a machine a pod is guaranteed. A **limit** is the most it may use. A **disruption budget** is a promise that planned maintenance never takes too many pods down at once. An autoscaler changes the replica count by itself. All figures except the `chat-api` range are starting values **(A)**.

| Container | Runs as | Replicas | Autoscaler | CPU request / limit | Memory request / limit | Disruption budget |
|---|---|---|---|---|---|---|
| `web-chat` | Deployment serving static files | 2 | none | 0.1 / 0.25 | 128 MB / 256 MB | at least 1 up |
| `agent-console` | Deployment serving static files | 2 | none | 0.1 / 0.25 | 128 MB / 256 MB | at least 1 up |
| `api-gateway` | Deployment | 3 to 6 | on CPU 60% | 0.5 / 1 | 512 MB / 1 GB | at least 2 up |
| `identity` | Deployment | 3, one per zone | none | 1 / 2 | 1.5 GB / 2 GB | at least 2 up |
| `chat-api` | Deployment with canary rollout | 3 to 12 | on CPU 60% and in-flight requests | 1 / 2 | 1 GB / 2 GB | at most 1 down at a time |
| `model-gateway` | Deployment | 3 to 6 | on CPU 60% | 0.5 / 1 | 512 MB / 1 GB | at least 2 up |
| `ingestion-worker` | Deployment | 2 to 6 | on queue lag | 1 / 2 | 2 GB / 4 GB | at least 1 up |
| `async-worker` | Deployment | 2 to 8 | on queue lag | 0.5 / 1 | 512 MB / 1 GB | at least 1 up |
| `cdc-connector` | Deployment | 1 | none | 0.5 / 1 | 1 GB / 2 GB | none; it resumes from its saved position |
| `vector-db` | StatefulSet with its own disks | 3, one per zone | none | 1 / 2 | 4 GB / 4 GB | at most 1 down at a time |
| `observability` collector | one pod per node, plus 2 shared | per node + 2 | none | 0.2 / 0.5 | 256 MB / 512 MB | at least 1 up |

Outside the cluster, as managed services: `edge`; `postgres` (primary plus a standby in a second zone); `redis` (one node per zone: a primary and two replicas **(A)**); `kafka` (3 brokers, one per zone **(A)**); `object-store`.

**Horizontal autoscalers.** "Horizontal" means adding more pods, not bigger ones. `chat-api`, `api-gateway` and `model-gateway` use the standard Kubernetes autoscaler. The two workers use a lag-based autoscaler (KEDA **(A)**) that reads how many Kafka events are waiting. The cluster adds nodes by itself when pods cannot be placed. Thresholds and cool-downs are in [09 · Traffic management and capacity](09-traffic-management-and-capacity.md).

**Health checks.** Kubernetes asks every pod two questions, again and again.

| Check | Endpoint | Question | If the answer is no |
|---|---|---|---|
| Liveness | `GET /healthz` | Is the process alive? | the pod is restarted |
| Readiness | `GET /readyz` | Can this pod serve requests right now? | traffic stops going to it; no restart |

`/healthz` checks nothing outside the process. If it checked Redis, a ten-second Redis blip would make Kubernetes restart every pod at once. `/readyz` says yes when the pod has loaded its settings and flags and can reach `postgres`, the one store nothing works without **(A)**. The softer dependencies (`redis`, `vector-db`, `model-gateway`) are listed in the `/readyz` reply for people to read, but they do not fail it, because the service has a fallback for each.

Other rules: pods of one service are spread evenly across the three zones. On shutdown a pod first stops taking new requests, then gets up to 60 seconds to finish the replies it is streaming **(A)**.

## 5. Container images

Each service is built into one Docker image. Our image rules:

- Tagged with the commit id. Never `latest`. The same image moves from `staging` to `prod` without a rebuild.
- Multi-stage build: tools needed only for building stay out of the final image.
- Runs as a normal user, not as root, on a read-only file system.
- No secrets and no environment-specific settings inside the image.
- Scanned for known weaknesses in the pipeline before it can be deployed.

Sample `Dockerfile` for `chat-api` (the file paths are our layout **(A)**):

```dockerfile
# ---------- Stage 1: build. Has the build tools. Never shipped. ----------
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /build
COPY services/chat-api/requirements.lock .
RUN pip install --require-hashes -r requirements.lock

# ---------- Stage 2: runtime. Small. Only what is needed to run. ----------
FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/opt/venv/bin:$PATH"
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY services/chat-api/src/chat_api ./chat_api
USER 10001
EXPOSE 8000
CMD ["uvicorn", "chat_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "30"]
```

## 6. Helm chart structure

Helm is a packaging tool for Kubernetes. A **chart** is a folder of templates plus a file of values to fill them in. We keep one chart per service and one values file per environment.

```text
deploy/helm/
├── common/                      # shared pieces: labels, health checks, security settings
├── chat-api/
│   ├── Chart.yaml
│   ├── values.yaml              # defaults
│   ├── values-dev.yaml
│   ├── values-staging.yaml
│   ├── values-prod.yaml         # 3 to 12 replicas, resources, canary steps
│   └── templates/
│       ├── rollout.yaml         # the canary deployment
│       ├── service.yaml
│       ├── hpa.yaml             # horizontal autoscaler
│       ├── pdb.yaml             # disruption budget
│       ├── configmap.yaml       # settings that are not secret
│       ├── externalsecret.yaml  # fetches secrets from the secret manager
│       ├── networkpolicy.yaml   # who may talk to this service
│       └── migration-job.yaml   # runs before the rollout
├── api-gateway/                 # every other service has a chart with the same layout:
├── model-gateway/               # identity, ingestion-worker, async-worker, cdc-connector,
└── ...                          # vector-db, web-chat, agent-console, observability
```

## 7. Terraform module structure

Terraform lets us describe cloud resources in files, so the whole environment can be reviewed, repeated and rebuilt. A **module** is a reusable block, for example "a PostgreSQL database with backups".

```text
infra/terraform/
├── modules/
│   ├── network/          # private network, public + private + data subnets in 3 zones
│   ├── kubernetes/       # managed cluster, node groups, identities for pods
│   ├── postgres/         # managed PostgreSQL 16, standby, backups
│   ├── redis/            # managed Redis 7 with replicas
│   ├── kafka/            # managed Kafka, 3 brokers, topics
│   ├── object-store/     # buckets kb-documents and exports
│   ├── registry/         # private image registry
│   ├── secrets/          # secret manager entries and who may read them
│   ├── load-balancer/    # public entry point and certificates
│   └── observability/    # dashboards and alert rules as code
└── envs/
    ├── dev/              # main.tf, variables.tf, terraform.tfvars, backend.tf
    ├── staging/
    └── prod/
```

One example module call, from `envs/prod/main.tf`:

```hcl
module "postgres" {
  source = "../../modules/postgres"

  name                   = "chatbot-prod"
  engine_version         = "16"
  instance_size          = "medium"                        # relative size; set per environment
  standby_in_second_zone = true
  backup_retention_days  = 35                              # (A)
  point_in_time_recovery = true
  subnet_ids             = module.network.data_subnet_ids  # data subnets only
  allowed_from           = [module.kubernetes.node_security_group_id]
  deletion_protection    = true
}
```

## 8. CI/CD pipeline

CI/CD (continuous integration and continuous delivery) is the automatic conveyor belt that tests every change and carries it to production. Ours runs on GitHub Actions.

| Stage | What happens | The belt stops when |
|---|---|---|
| Test | unit tests, style and type checks, and the **AI evaluation gate** | a test fails or an evaluation score is below its pass mark |
| Build | one Docker image per changed service, tagged with the commit id | the build fails |
| Scan | image, dependency and secret scans | a high or critical finding **(A)** |
| Deploy to `staging` | the migration job, then a Helm upgrade | pods do not become ready |
| Smoke test | a scripted customer says hello (T0), asks about an order (T1), asks a policy question (T3) and asks for a person (T5); one full trace from S1 to S11 is checked | any step fails |
| Manual approval | a second engineer reviews the change and approves | not approved |
| `prod` | the migration job, rolling updates for workers, a canary for `chat-api` | the canary check fails; rollback is automatic |

**The AI evaluation gate.** A prompt change is a code change in disguise: one edited sentence can alter thousands of answers. So any change to a prompt, the model alias mapping, a router rule, a guardrail rule or a RAG setting must pass the offline test set before it can merge.

- **What the offline test set is:** a fixed list of about 300 test cases **(A)** with known right outcomes: the expected intent and tier, the expected tool call, facts the answer must contain, and attack messages that must be blocked.
- **Pass rule (A):** the bars set in [10 · AI and ML architecture](10-ai-ml-architecture.md), where this check is called the regression gate: `groundedness` 0.90 or higher, `helpfulness` 0.80 or higher, `tool_correctness` 0.98 or higher, intent accuracy 0.90 or higher, every attack case blocked, and no measure more than 0.02 below the last released version.
- **How prompts get there:** prompts are kept as files in the repository and loaded into `prompt_templates` by the release **(A)**, so they pass through the same belt as code.

```mermaid
flowchart TB
    DV["Engineer opens a change"]
    subgraph TS["Stage 1 · Test"]
        UT["Unit tests<br/>style and type checks"]
        EV["AI evaluation gate<br/>offline test set for prompt<br/>or model changes"]
    end
    BL["Stage 2 · Build<br/>Docker image tagged with the commit id"]
    SC["Stage 3 · Scan<br/>image, dependencies, secrets"]
    SG["Stage 4 · Deploy to staging<br/>migration job, then Helm"]
    SM["Stage 5 · Smoke test<br/>one scripted chat, end to end"]
    AP{"Stage 6 · Manual approval<br/>by a second engineer"}
    PR["Stage 7 · Deploy to prod<br/>canary for chat-api"]
    ST["Stop<br/>fix the change and start again"]
    DV --> UT
    DV --> EV
    UT --> BL
    EV --> BL
    BL --> SC --> SG --> SM --> AP
    AP -->|"approved"| PR
    AP -->|"rejected"| ST
    UT -.->|"fail"| ST
    EV -.->|"fail"| ST
    SC -.->|"fail"| ST
    SM -.->|"fail"| ST
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef model fill:#FBCFE8,stroke:#DB2777,color:#831843,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    classDef ext fill:#F1F5F9,stroke:#94A3B8,color:#0F172A,stroke-width:2px
    class DV ext
    class UT,BL,SG,PR route
    class EV model
    class SC,ST guard
    class SM obs
    class AP human
```

**How to read this:** A change moves down the solid arrows, one stage after another. Dotted arrows are the exits: any failed check sends the change to the red "Stop" box. The pink box is the AI evaluation gate, which sits beside the ordinary tests. The violet diamond is the one step where a person must say yes.

Trimmed sample workflow. Cloud login steps are left out, and the tool names are our starting picks **(A)**. The `test` and `ai-eval` jobs run on every pull request and are required checks, so nothing reaches `main` without passing them.

```yaml
name: deliver-chat-api
on:
  pull_request:
  push: { branches: [main] }
permissions: { contents: read, id-token: write }   # short-lived cloud login; no stored cloud keys
env:
  IMAGE: ${{ vars.REGISTRY }}/chat-api:${{ github.sha }}
  CHART: deploy/helm/chat-api

jobs:
  test:                          # stage: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install -r services/chat-api/requirements-dev.lock
      - run: ruff check . && mypy services/chat-api/src
      - run: pytest services/chat-api/tests --cov --cov-fail-under=80

  ai-eval:                       # stage: test, the AI evaluation gate
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - id: diff                 # did a prompt, model mapping, router, guardrail or RAG setting change?
        run: |
          if git diff --name-only origin/main...HEAD | grep -qE '^(prompts/|config/(model-aliases|router|guardrails|rag))'; then
            echo "ai_changed=true" >> "$GITHUB_OUTPUT"
          fi
      - if: steps.diff.outputs.ai_changed == 'true'
        run: python -m evals.run_offline --suite offline-test-set --pass-marks evals/pass-marks.yaml

  build-and-scan:                # stages: build, then scan
    needs: [test, ai-eval]
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -f services/chat-api/Dockerfile -t "$IMAGE" .
      - run: trivy image --exit-code 1 --severity HIGH,CRITICAL "$IMAGE"
      - run: docker push "$IMAGE"

  staging:                       # stages: deploy to staging, then smoke test
    needs: build-and-scan
    runs-on: ubuntu-latest
    environment: staging
    steps:
      - uses: actions/checkout@v4
      - run: helm upgrade --install chat-api "$CHART" -n chat -f "$CHART/values-staging.yaml" --set image.tag=${{ github.sha }} --wait --atomic
      - run: pytest tests/smoke --base-url "${{ vars.STAGING_URL }}"

  prod:                          # stages: manual approval, then prod
    needs: staging
    runs-on: ubuntu-latest
    environment: prod            # protected environment: the job waits here until a reviewer approves
    steps:
      - uses: actions/checkout@v4
      - run: helm upgrade --install chat-api "$CHART" -n chat -f "$CHART/values-prod.yaml" --set image.tag=${{ github.sha }} --wait --atomic
```

## 9. Release strategy

| Workload | Strategy | How it works |
|---|---|---|
| `chat-api` | canary: 10% → 50% → 100% **(A)** | a small share of customers gets the new version first; each step is held for 10 minutes **(A)** and checked |
| `ingestion-worker`, `async-worker` | rolling update | pods are replaced one at a time; safe because an unfinished event is simply read again |
| `api-gateway`, `model-gateway`, `identity` | rolling update | one pod at a time, never below the disruption budget |
| `cdc-connector` | stop, then start | the new pod continues from the saved position |
| `web-chat`, `agent-console` | rolling update | file names carry a version, so pages already open keep working |
| Flags and prompts | no release needed | a flag change is live within 30 seconds |

A canary is named after the birds miners once carried as an early warning. Only `chat-api` gets one because it is the service where a mistake reaches customers directly. Do not confuse it with the first launch of the chatbot itself, which opens to staff first, then to 5%, 25% and 100% of customers, holding the targets for one week at each step **(A)**. The canary here repeats for every new version, and takes minutes.

**Automatic rollback.** During a canary step the rollout controller (Argo Rollouts **(A)**) watches the new pods. It sends all traffic back to the old version if either of these is true:

- P95 reply time of the new version is above 3,000 ms (SLO-1).
- The error rate of the new version is above 1% for 2 minutes **(A)**.

```mermaid
flowchart TD
    A["New chat-api version<br/>passed staging and approval"]
    B["Start new pods beside the old ones"]
    C["Send 10 percent of traffic to the new version<br/>hold for 10 minutes"]
    D{"P95 reply time within 3,000 ms<br/>and error rate within 1 percent?"}
    E["Send 50 percent<br/>hold for 10 minutes"]
    F{"Still healthy?"}
    G["Send 100 percent<br/>old pods finish their streams and stop"]
    H{"Healthy for the next<br/>30 minutes?"}
    K["Release complete<br/>deploy marked on the dashboards"]
    R["Automatic rollback<br/>all traffic back to the old version"]
    M["Manual rollback<br/>helm rollback to the last good release"]
    S["Page the on-call engineer<br/>pause further releases"]
    A --> B --> C --> D
    D -->|"yes"| E --> F
    D -->|"no"| R
    F -->|"yes"| G --> H
    F -->|"no"| R
    H -->|"yes"| K
    H -->|"no"| M
    R --> S
    M --> S
    classDef guard fill:#FECACA,stroke:#DC2626,color:#7F1D1D,stroke-width:2px
    classDef human fill:#DDD6FE,stroke:#7C3AED,color:#4C1D95,stroke-width:2px
    classDef route fill:#A5F3FC,stroke:#0891B2,color:#164E63,stroke-width:2px
    classDef obs fill:#CBD5E1,stroke:#475569,color:#1E293B,stroke-width:2px
    class A,B,C,E,G,K route
    class D,F,H obs
    class R,M guard
    class S human
```

**How to read this:** Go down the left side for a healthy release: 10 percent, 50 percent, then everyone. Each slate diamond is a health check against SLO-1 and the error rate. Any "no" leads to a red rollback box, and every rollback ends by telling a person (violet).

## 10. Configuration and secrets

Settings come in three kinds. Deploy-time settings (pool sizes, service addresses) live in Helm values and change with a release. Runtime flags (for example `cache.semantic.threshold`) live in the `feature_flags` table, are cached in Redis for 30 seconds and change through `PUT /admin/flags/{key}`. Secrets live in the cloud secret manager and are fetched when a pod starts. They are never in code, images, Helm values or pipeline logs.

| Secret | Who may read it |
|---|---|
| Real AI provider keys | `model-gateway` only |
| Internal proxy keys for `model-gateway` (one per calling service) | `chat-api`, `ingestion-worker`, `async-worker` |
| Database passwords (one user per service, least access) | the service that owns the user |
| Commerce system credentials | `chat-api`; `async-worker` for the Notification Service |
| Observability keys | the collector |

No provider key exists outside `model-gateway`. If `chat-api` were ever broken into, the attacker would find only an internal proxy key, which works only inside our network and only within that service's budget. Secrets are rotated every 90 days **(A)**. The pipeline logs in to the cloud with a short-lived identity, so no long-lived cloud key is stored in GitHub.

## 11. Database migrations

A migration is a scripted change to the database structure. During a release the old and new code run side by side, so every migration must work with both. We use **expand-then-contract**: add first, remove much later. Example: replacing one column with another.

| Step | Release | What we do | Old code still works? |
|---|---|---|---|
| 1. Expand | N | add the new column, empty and optional | yes; it ignores the new column |
| 2. Fill | N | new code writes both columns; a background job copies old values in small batches | yes |
| 3. Switch | N + 1 | code reads only the new column | yes |
| 4. Contract | N + 2 | drop the old column | not needed; no old code is left |

- Migrations run as a Kubernetes job before the rollout starts (a Helm pre-upgrade hook, written with Alembic **(A)**). If the job fails, the rollout does not begin.
- No step may lock a busy table for long. A migration gives up if it cannot get its lock within 5 seconds **(A)**. Indexes are built without blocking writes.
- We roll back code, never the database. Expand steps are harmless to old code, so old pods keep working.

## 12. Backup, restore and disaster recovery

Two targets from the canonical reference **(A)**. **RPO** (recovery point objective): we may lose at most 15 minutes of data. **RTO** (recovery time objective): we are back in service within 1 hour.

| Store | Backup method | Frequency | Restore test cadence **(A)** |
|---|---|---|---|
| `postgres` | daily snapshot plus a continuous copy of the change log (point-in-time recovery); live standby in a second zone | snapshot daily, kept 35 days **(A)**; change log copied at most 5 minutes behind **(A)** | each quarter: a full restore into `staging`, timed against the 1-hour target |
| `redis` | replicas in the other zones; no backup needed | continuous copy to the replicas | each quarter: failover drill. It can start empty: quota and spend counters are rebuilt from `messages`, `usage_daily` and `llm_calls` |
| `vector-db` | every collection stored on more than one node; snapshots of the collections to `object-store` **(A)** | snapshot daily **(A)** | each quarter: restore a snapshot. A rebuild is always possible: `kb_chunks` from the `chunks` table, `guardrail_patterns` from the repository, `semantic_cache` from empty |
| `kafka` | no backup; 3 copies of every event across zones | continuous | each quarter: broker-loss drill. Unpublished events are sent again from `outbox_events` |
| `object-store` | stored across zones by the cloud; versioning on `kb-documents`; both buckets copied to a second Indian region **(A)** | continuous | twice a year: bring back a deleted file |
| Infrastructure and settings | Terraform, Helm values and prompts in Git; Terraform state in a versioned bucket | every change | each quarter: rebuild `dev` from nothing |

Why this meets the targets: the `postgres` change log is never more than 5 minutes behind, well inside the 15-minute RPO. The standby takes over in minutes, and the quarterly drill proves a full restore fits inside the 1-hour RTO. Only `postgres` and the object store hold data that cannot be rebuilt; everything else is copied live or rebuilt from those two. The recovery order is in [04 · Data architecture and ERD](04-data-architecture-and-erd.md).

| What fails | What happens | Data lost | Back in service |
|---|---|---|---|
| One pod or one node | Kubernetes restarts the pods elsewhere; the other replicas carry on | none | seconds to a minute or two |
| One zone | two zones carry the load; the standby database takes over; the autoscaler adds pods | none | minutes, with no full outage expected |
| A wrong data change by a person | point-in-time restore to just before the mistake | up to 15 minutes | within 1 hour |
| The whole region | outside version 1 (ADR-020); we rebuild in the second Indian region from the copied backups **(A)** | more than the target | hours, not minutes |

## 13. Runbooks

A runbook is a short, written recipe for an emergency. These are the short forms.

**RB-1 · Primary AI provider down**
- **We notice:** the provider-health alert (error and rate-limit share above 5% for 2 minutes).
- **Already done automatically:** `model-gateway` retried once, switched to the fallback alias and, after 5 failures in 30 seconds, skips the primary for 60 seconds at a time.
- **We do:** confirm replies still flow and `llm_calls.status` shows `fallback`. Check the backup's slots; if they are nearly full, take ladder steps 1 and 2 in [09](09-traffic-management-and-capacity.md) (evaluations off, T4 off). Watch daily spend. If both providers fail, confirm customers see "please try again" with a handover offer, and warn the support lead.
- **Over when:** traffic has been back on the primary for 15 minutes and flags are restored.

**RB-2 · Redis down**
- **We notice:** Redis errors on the platform health dashboard; `/readyz` lists `redis` as degraded.
- **Already done automatically:** the managed service promotes a replica. Meanwhile `api-gateway` counts speed limits in its own memory with a stricter limit per replica, never with no limit at all **(A)**. `quota` lets requests through and logs it, and flags are read from the `feature_flags` table. Refunds stay safe because `pending_actions.idempotency_key` is checked in `postgres`. Replies that were mid-stream cannot be resumed; those customers see "please try again".
- **We do:** confirm the failover. While Redis is out, watch spend from `llm_calls`, because `spend:day` is not counting; consider switching T4 off. When Redis is back it starts empty: check that the quota and spend counters have been rebuilt from `messages`, `usage_daily` and `llm_calls`, and that the slot counters, which restart at zero, match the calls really in flight.
- **Over when:** counters are rebuilt and a test user is stopped on the 11th message in a minute.

**RB-3 · Kafka lag growing**
- **We notice:** a lag alert for `ingestion-worker` or `async-worker`, or events arriving in a `.dlq` topic.
- **Already done automatically:** workers scale out on lag. Chat replies are not affected, because `chat-api` never waits for Kafka.
- **We do:** find the topic. Look for one event failing again and again (check the `.dlq` topic and worker logs by `trace_id`). Look for a slow dependency: embedding calls, `vector-db`, `postgres`. If `cache.invalidate` is late after a policy change, clear the cache by hand with `POST /admin/cache/invalidate`, or set `cache.semantic.enabled` to `false` until the queue is empty. If `kb.document.changed` is late, SLO-6 is at risk: tell the knowledge admins.
- **Over when:** the oldest waiting event has been under 1 minute old for 15 minutes and the `.dlq` events are replayed.

**RB-4 · Vector database unavailable**
- **We notice:** `vector-db` errors; cache hits fall to zero; `/readyz` lists `vector-db` as degraded.
- **Already done automatically:** a failed cache lookup counts as a miss. A failed retrieval means the bot does not guess: it says "I cannot look that up right now" and offers a person. The L2 meaning check is skipped, while L1 rules and all output guardrails still run. Greetings (T0), order tracking (T1) and handovers (T5) work as normal.
- **We do:** check the three `vector-db` pods and their disks; one node down is survivable. If data is lost, restore the latest snapshot, then re-index what changed since with `POST /admin/documents/{document_id}/reindex`. `semantic_cache` may start empty; it refills by itself. Warn the support lead to expect more handovers.
- **Over when:** retrieval works, the cache hit rate is climbing, and a test document change is live within 5 minutes.

**RB-5 · Bad deploy**
- **We notice:** the canary check fails, or the SLO-1 or availability alert fires soon after a deploy marker.
- **Already done automatically:** during a canary, traffic returns to the old version.
- **We do:** if the release is already at 100%, run `helm rollback chat-api` to the last good release; old images are kept by commit id. If a flag or prompt caused it, set the flag back with `PUT /admin/flags/{key}` or re-activate the previous `prompt_templates` version. Do not roll back the database. Pause releases, write down what happened, and add a test that would have caught it.
- **Over when:** error rate and P95 have been normal for 30 minutes.

## 14. Cost view

Relative sizes only. SLO-4 (₹3,00,000 a month) covers AI model spend. Infrastructure is a separate budget line.

| Component | Relative size | What drives it | How we keep it down |
|---|---|---|---|
| AI model usage through `model-gateway` | large | tokens and tier mix | cache, router, spend flags (SLO-4) |
| Compute for `chat-api`, `api-gateway`, `model-gateway` | medium | replica count | autoscaling; small at night |
| Compute for workers, `cdc-connector`, `identity` | small | queue lag; fixed small pods | scale on lag |
| `postgres` with standby | medium | instance size; growth of `messages` and `llm_calls` | right-sizing; archive old rows |
| `redis` | small | memory | every key expires except the slot counters |
| `kafka`, 3 brokers | medium | a fixed floor of three brokers | small brokers; 7-day retention |
| `vector-db`, 3 nodes with disks | medium | number of chunks and cache entries | only active chunks; cache entries expire |
| `object-store` | small | document files and old versions | remove very old versions |
| `edge`, load balancer, outbound gateways, data transfer | small | traffic volume | answers are short text; static files cached at the edge |
| `observability` | medium | volume of logs and traces | sample traces; no debug logs in `prod` |
| `dev`, `staging` and CI/CD | small to medium | being copies of `prod`; pipeline minutes | `dev` shrinks to nothing at night; `staging` is large only during load tests |

Everything marked **(A)** in this document is a starting value to confirm: the AWS products, namespace names, replica counts other than the `chat-api` range, resource sizes, tool picks (KEDA, Argo Rollouts, Alembic and the tools in the sample workflow), canary steps and rollback thresholds, backup schedules, and the fallback behaviours in the runbooks.

## Related documents

- [00 · Index](00-index.md) · [Canonical reference](_canonical-reference.md)
- [02 · High-level design](02-hld-high-level-design.md)
- [04 · Data architecture and ERD](04-data-architecture-and-erd.md)
- [09 · Traffic management and capacity](09-traffic-management-and-capacity.md)
- [10 · AI and ML architecture](10-ai-ml-architecture.md)
- [11 · Security architecture](11-security-architecture.md)
- [14 · Non-functional requirements](14-non-functional-requirements.md)
- [15 · Implementation roadmap](15-implementation-roadmap.md)
- [16 · Architecture decision records](16-architecture-decision-records.md)
- [Architecture diagrams](diagrams/ARCHITECTURE.md)
