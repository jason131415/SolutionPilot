<div align="center">

# SolutionPilot

### Turn Scattered Customer Requirements into Traceable, Client-Ready Technical Proposals

[简体中文](README.md) | **English**

[![CI](https://github.com/jason131415/SolutionPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/jason131415/SolutionPilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/requirements.txt)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)](frontend/package.json)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![LLM: OpenAI Compatible](https://img.shields.io/badge/LLM-DeepSeek%20%2F%20OpenAI%20Compatible-6366F1)](.env.example)

[Why SolutionPilot](#-why-solutionpilot) · [Screenshots](#-product-tour) · [5-Minute Quick Start](#-5-minute-quick-start) · [LLM Providers](#-llm-provider-configuration) · [Architecture](#-architecture) · [Contributing](#-contributing)

<br />

<img src="docs/images/workbench-documents.png" alt="SolutionPilot Document Center & Proposal Preview" width="96%" />

</div>

---

## Why SolutionPilot?

In enterprise pre-sales and solutions engineering, customers rarely hand over a polished technical spec—you get a 1–2 page business brief, meeting notes, or a messy RFP. Turning that into a confirmed requirement baseline, architecture diagram, technical proposal, PoC plan, and delivery WBS usually takes days of manual work and easily suffers from missed constraints or contradictory sections.

**SolutionPilot** is an open-source **AI Solutions Engineering Workbench** built around structured, auditable pre-sales workflows rather than one-shot chat prompting:

| Common Pre-Sales Pain Point | How SolutionPilot Solves It |
|---|---|
| Generic LLMs hallucinate SLAs or silently drop constraints | **Evidence-backed requirement baseline**: Every extracted requirement keeps verbatim customer quotes for human review before design starts |
| When customers omit tech-stack preferences, AI either guesses blindly or leaves everything blank | **Recommended Baseline vs. Open Decisions**: Proposes concrete, practical tech stacks while isolating unconfirmed assumptions for customer sign-off |
| Explicitly out-of-scope items creep into integration tasks | **4-state integration boundaries**: Strictly separates `delivery_scope`, `existing_context`, `pending_confirmation`, and `excluded` |
| Spending hours drawing diagrams and fixing Word/PDF formatting | **Automated 5-layer architecture diagram**: Live WYSIWYG preview in the browser and embedded directly into exported **DOCX** and **PDF** deliverables |
| Proposal, PoC, and WBS drift out of sync | **Single source of truth + independent Review Agent**: Multi-dimension review catches gaps early and flags stale downstream artifacts |

---

## End-to-End Workflow

```mermaid
flowchart LR
    A["1. Customer Materials<br/>DOCX / PDF / MD / TXT"] --> B["2. Requirement Baseline<br/>Source Quotes · Risk Tiers · Batch Review"]
    B --> C["3. Blueprint & Architecture<br/>Recommended Stack · Components · 5-Layer Diagram"]
    C --> D["4. Review, PoC & WBS<br/>Architecture Review · AI/RAG · Quantified PoC · Delivery Plan"]
    D --> E["5. Client Deliverables<br/>8 Doc Types · Inline Edit · DOCX / PDF / ZIP"]
```

---

## Product Tour

### 1. Requirement Extraction & Verbatim Source Traceability
Every extracted requirement preserves the exact customer quote, priority, category, and risk level, supporting filtering, editing, and one-click batch confirmation.

<img src="docs/images/workbench-requirements.png" alt="Requirement Review & Traceability" width="96%" />

### 2. Structured Solution Blueprint & Scope Boundaries
Organizes goals, design principles, component catalogs, security/deployment plans, assumptions, and open decisions into one editable baseline.

<img src="docs/images/workbench-blueprint.png" alt="Solution Blueprint" width="96%" />

### 3. Auto-Generated 5-Layer Architecture Diagram (Web Preview & DOCX/PDF Embed)
Automatically rendered from the confirmed blueprint and requirement links—previewed live in the browser and embedded at high resolution into exported Word and PDF proposals.

<img src="docs/images/layered-architecture-export.png" alt="Auto-Generated 5-Layer Layered Technical Architecture Diagram" width="96%" />

---

## 5-Minute Quick Start

### Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows / macOS) or Docker Engine + Docker Compose (Linux)

### 1. Clone & Configure

```bash
git clone https://github.com/jason131415/SolutionPilot.git
cd SolutionPilot
cp .env.example .env
```

Edit `.env` and set at least `SECRET_KEY` (and optionally your LLM API key; without an API key, SolutionPilot still starts and runs in deterministic offline mode):

```env
SECRET_KEY=replace-with-your-random-secret-key-at-least-32-chars
DEEPSEEK_API_KEY=sk-your-deepseek-api-key
```

### 2. Build & Start

```bash
docker compose up -d --build
curl http://localhost:3101/api/v1/health
# Expected: {"status":"ok"}
```

### 3. Try Your First Technical Proposal with the Built-In Sample

1. Open **http://localhost:3101** and register your first workspace account.
2. Click **New Project** — you will land directly in the project workspace.
3. Upload the bundled sample brief [`examples/sample-requirement.md`](examples/sample-requirement.md), extract and confirm requirements.
4. Generate the **Solution Blueprint**, explore the **Architecture Diagram**, **AI Design**, **Review**, **PoC**, and **Delivery Plan**.
5. Open the **Document Center**, generate a **Technical Proposal**, preview the formatted Markdown + 5-layer diagram live, and export **DOCX** or **PDF**.

---

## LLM Provider Configuration

SolutionPilot supports any **OpenAI-compatible** `POST /chat/completions` endpoint via `.env`:

| Provider | `LLM_API_BASE` | Example `LLM_MODEL` | API Key Variable |
|---|---|---|---|
| **DeepSeek (Default)** | `https://api.deepseek.com` | `deepseek-chat` | `DEEPSEEK_API_KEY` or `LLM_API_KEY` |
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o` | `LLM_API_KEY` |
| **Alibaba DashScope (Qwen)** | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` / `qwen-max` | `LLM_API_KEY` |
| **SiliconFlow** | `https://api.siliconflow.cn/v1` | `deepseek-ai/DeepSeek-V3` | `LLM_API_KEY` |
| **Ollama (Local)** | `http://host.docker.internal:11434/v1` | `qwen2.5:32b` | `LLM_API_KEY=ollama` |
| **Offline Mode (No Key)** | *(empty)* | *(empty)* | *(empty — deterministic fallback)* |

After editing `.env`, apply changes with:

```bash
docker compose up -d --force-recreate backend
```

---

## Architecture

4 Docker containers behind a single **Nginx** entrypoint (`:3101`):

```text
Browser (http://localhost:3101)
   │
   ▼
nginx ──┬── /       → frontend:3000  (Next.js 16 / React 19 / Tailwind CSS / shadcn/ui)
        └── /api/   → backend:8000   (FastAPI / SQLAlchemy 2 / Alembic / python-docx / ReportLab / Pillow)
                         │
                         ├── PostgreSQL 16 (db:5432)
                         └── OpenAI-compatible LLM API (full AgentRun audit trail)
```

### Documentation
- Production Deployment: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- Operations & Troubleshooting: [docs/OPERATIONS.md](docs/OPERATIONS.md)
- Go-Live Checklist: [docs/GO-LIVE-CHECKLIST.md](docs/GO-LIVE-CHECKLIST.md)
- Engineering Guide: [CLAUDE.md](CLAUDE.md)

---

## Roadmap

- [x] End-to-end pre-sales workbench (Intake → Requirements → Blueprint → Review/PoC/Delivery → Deliverables)
- [x] DeepSeek default + OpenAI-compatible provider support
- [x] 5-layer color-coded architecture diagram (live web preview + DOCX/PDF embed)
- [x] Multi-tenant organizations, project RBAC (`owner` / `editor` / `viewer`), and `AgentRun` audit logs
- [ ] Custom corporate DOCX/PDF cover templates & brand logo upload
- [ ] Commercial pricing & effort-breakdown Excel export
- [ ] Per-agent model routing (fast model for extraction, reasoning model for architecture)
- [ ] Reusable historical solution knowledge base (RAG)

---

## Contributing

Issues and Pull Requests are welcome! Please read:
- [CONTRIBUTING.md](CONTRIBUTING.md)
- [SECURITY.md](SECURITY.md)
- [CLAUDE.md](CLAUDE.md)

## License

Released under the [MIT License](LICENSE). Third-party open-source attributions are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
