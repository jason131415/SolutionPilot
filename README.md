<div align="center">

# SolutionPilot

### 把零散客户需求，变成有据可查、可直接交付的技术解决方案

**简体中文** | [English](README.en.md)

[![CI](https://github.com/jason131415/SolutionPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/jason131415/SolutionPilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/requirements.txt)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)](frontend/package.json)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![LLM: OpenAI Compatible](https://img.shields.io/badge/LLM-DeepSeek%20%2F%20OpenAI%20Compatible-6366F1)](.env.example)

[核心亮点](#-核心亮点) · [功能实景](#-产品实景展示) · [5 分钟上手](#-5-分钟快速上手) · [多模型配置](#-多模型配置指南) · [系统架构](#-系统架构) · [参与贡献](#-参与贡献)

<br />

<img src="docs/images/workbench-documents.png" alt="SolutionPilot 文档中心与技术方案预览" width="96%" />

</div>

---

## 为什么做 SolutionPilot？

在企业级售前与方案交付场景中，客户发来的往往是一份 1～2 页的业务需求、会议纪要或招标文件。售前架构师通常需要反复通读材料、拆解需求、画系统架构图、写技术方案书、设计 PoC 验证指标并排交付计划——耗时动辄数天，还容易出现需求遗漏、边界不清或文档口径打架。

**SolutionPilot** 是一个开源的 **AI 解决方案售前工作台**。它不是简单的“通用问答套壳”，而是按真实解决方案工程方法论构建的结构化工作流：

| 售前常见痛点 | SolutionPilot 的解决方式 |
|---|---|
| 通用大模型直接写方案，容易编造指标、遗漏约束 | **先建立可溯源的需求基线**：逐条关联客户原文摘录，人工批量审阅确认后再进入设计 |
| 客户只提业务需求不限定技术栈，AI 要么瞎拍板要么全篇“待确认” | **区分「推荐基线」与「待客户确认」**：给出可落地的推荐技术栈选型，同时把未决前提显式归入待确认清单 |
| 客户明确“本期不做”的边界被误写进建设范围 | **集成范围四态隔离**：明确区分 `本期交付` / `既有背景` / `待确认` / `本期不含`，排除项绝不混入架构与交付范围 |
| 方案文字写完还要手工画架构图、调 Word/PDF 排版 | **一键生成 5 层彩色分层技术架构图**：网页端实时所见即所得，导出 **Word（`.docx`）** 与 **PDF（`.pdf`）** 时高清同源内嵌 |
| 方案、PoC、交付计划各自为战，前后自相矛盾 | **统一事实基线 + 独立方案评审**：内置多维度架构评审自动挑错，上游变更自动提醒下游刷新 |

---

## 端到端售前工程闭环

```mermaid
flowchart LR
    A["1. 导入客户材料<br/>Word / PDF / MD / TXT"] --> B["2. 需求提取与确认<br/>原文溯源 · 风险分层 · 批量确认"]
    B --> C["3. 方案蓝图与架构图<br/>推荐技术栈 · 组件清单 · 5层架构图"]
    C --> D["4. 评审与专项设计<br/>架构评审 · AI/RAG · 量化PoC · WBS计划"]
    D --> E["5. 文档中心与交付<br/>8类文档 · 在线修订 · DOCX / PDF / ZIP"]
```

---

## 核心亮点

- **多格式材料导入与原文溯源**：支持拖拽上传 `.docx`、`.pdf`、`.md`、`.txt` 及需求矩阵（单文件最大 50 MB）；AI 自动拆解需求编号（`RQ-001`…）、分类、优先级与原文摘录，支持批量确认与需求变更管理。
- **结构化方案蓝图与交互式架构**：覆盖建设目标、设计原则、总体方案、组件清单、集成范围边界、安全与部署方案、关键假设与待决事项；支持增量补齐、人工修订保护与历史版本回滚。
- **独立方案评审（Architecture Review）**：从「需求覆盖度」「安全合规」「交付可行性」三个维度给出量化评分与整改建议，帮助售前在发给客户前提前堵住逻辑漏洞。
- **量化 PoC 与 WBS 交付规划**：自动提取客户指标，未给定量化值时自动提供行业推荐验证基线（如越权泄露率 = 0%、问答准确率 / 溯源率 / 拒答率、增量同步时效等），并拆解阶段、里程碑、WBS 任务与角色人力配置。
- **客户级 DOCX / PDF 交付中心**：支持一键生成 **技术解决方案、整体解决方案、PoC 验证方案、项目实施计划、需求分析报告、澄清问题清单、风险登记册、执行摘要** 共 8 类文档；导出封面专业、目录可点击、正文无内部字段泄漏，自动内嵌高清中文架构图。
- **OpenAI 兼容 + 零 Key 离线可用**：默认对接 **DeepSeek**，兼容任意 OpenAI 格式模型接口；不配置 API Key 时也可使用内置离线规则引擎完整体验全流程。

---

## 产品实景展示

### 1. 需求提取与原文溯源审阅
每条需求均保留客户原文摘录与风险等级，支持筛选、搜索、行内修订与一键批量确认，确认后无缝衔接下一步方案设计。

<img src="docs/images/workbench-requirements.png" alt="需求提取与原文溯源审阅" width="96%" />

### 2. 结构化方案蓝图与集成边界管理
按 9 大模块组织方案基线，内置章节快速定位、在线编辑与推荐技术栈说明，明确隔离「本期交付」与「本期不含」范围。

<img src="docs/images/workbench-blueprint.png" alt="结构化方案蓝图" width="96%" />

### 3. 自动生成的 5 层彩色技术架构图（在线预览 & DOCX/PDF 高清内嵌）
无需手工拖拽画图——系统根据方案蓝图与需求映射自动渲染 5 层技术架构图与外部对接边界，网页端实时可见，导出 Word / PDF 时自动高清嵌入。

<img src="docs/images/layered-architecture-export.png" alt="自动生成的 5 层彩色分层技术架构图" width="96%" />

---

## 5 分钟快速上手

### 环境要求
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)（Windows / macOS）或 Docker Engine + Docker Compose（Linux）

### 第一步：拉取代码并配置环境变量

```bash
git clone https://github.com/jason131415/SolutionPilot.git
cd SolutionPilot
cp .env.example .env
```

编辑 `.env`，至少设置以下两项（如果不配置大模型 Key，系统仍可启动并以离线规则模式体验）：

```env
# 必须：替换为你自己的随机密钥（至少 32 位）
SECRET_KEY=replace-with-your-random-secret-key-at-least-32-chars

# 推荐：配置 DeepSeek API Key（或任意 OpenAI 兼容模型 Key）
DEEPSEEK_API_KEY=sk-your-deepseek-api-key
```

### 第二步：一键构建并启动

```bash
docker compose up -d --build
```

等待容器健康启动后，检查服务状态：

```bash
curl http://localhost:3101/api/v1/health
# 预期返回：{"status":"ok"}
```

### 第三步：用自带示例文档跑通第一份技术方案

仓库已内置一份真实风格的示例需求文档 [`examples/sample-requirement.md`](examples/sample-requirement.md)（企业知识库助手甲方简版需求），你可以按以下 5 步快速体验完整效果：

1. 打开浏览器访问 **http://localhost:3101**，点击「创建工作空间」注册首个账号；
2. 点击「新建项目」，填写项目名（如 `企业知识库助手技术方案`），提交后自动进入项目工作区；
3. 在「客户材料」页拖入 [`examples/sample-requirement.md`](examples/sample-requirement.md)，点击底部引导前往「需求」页，点击「从材料提取需求」并一键确认；
4. 进入「方案蓝图」点击「生成方案蓝图」，随后可依次浏览「架构图」「AI 设计」「方案评审」「概念验证」「交付计划」；
5. 进入「文档中心」，点击「生成文档 → 技术解决方案（架构与选型）」，在线预览排版与 5 层架构图，点击 **导出 DOCX** 或 **导出 PDF** 获取客户级成品文档。

---

## 多模型配置指南

后端统一采用 **OpenAI 兼容接口**（`POST /chat/completions`），只需在 `.env` 中调整 `LLM_API_KEY`、`LLM_API_BASE`、`LLM_MODEL` 即可切换任意兼容服务商：

| 模型服务商 | `LLM_API_BASE` | `LLM_MODEL` 示例 | API Key 环境变量 |
|---|---|---|---|
| **DeepSeek（默认推荐）** | `https://api.deepseek.com` | `deepseek-chat` | `DEEPSEEK_API_KEY` 或 `LLM_API_KEY` |
| **OpenAI** | `https://api.openai.com/v1` | `gpt-4o` | `LLM_API_KEY` |
| **阿里云百炼（通义千问）** | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` / `qwen-max` | `LLM_API_KEY` |
| **硅基流动（SiliconFlow）** | `https://api.siliconflow.cn/v1` | `deepseek-ai/DeepSeek-V3` | `LLM_API_KEY` |
| **Ollama（本地私有部署）** | `http://host.docker.internal:11434/v1` | `qwen2.5:32b` | `LLM_API_KEY=ollama` |
| **零 Key 离线体验模式** | 留空 | 留空 | 留空（自动显式回退至本地规则引擎） |

> 修改 `.env` 中的模型参数后，运行 `docker compose up -d --force-recreate backend` 即可生效。

---

## 系统架构

系统由 4 个容器组成，**Nginx 是唯一对外暴露端口（默认 `:3101`）的入口**：

```text
Browser (http://localhost:3101)
   │
   ▼
nginx ──┬── /       → frontend:3000  (Next.js 16 / React 19 / Tailwind CSS / shadcn/ui)
        └── /api/   → backend:8000   (FastAPI / SQLAlchemy 2 / Alembic / python-docx / ReportLab / Pillow)
                         │
                         ├── PostgreSQL 16 (db:5432, 仅内网与本机回环可见)
                         └── OpenAI 兼容大模型 API (全量 AgentRun 审计记录)
```

### 目录结构

```text
SolutionPilot/
├── backend/                  # FastAPI 后端、AI Agent、DOCX/PDF 与分层架构图渲染引擎
│   ├── alembic/              # PostgreSQL 数据库迁移脚本
│   ├── app/
│   │   ├── agents/           # Requirement / Clarification / Solution / Review / Document Agents
│   │   ├── ai/               # OpenAI 兼容 LLM 客户端与离线回退引擎
│   │   ├── api/              # REST API 路由与项目级 RBAC 鉴权
│   │   ├── models/           # SQLAlchemy ORM 数据模型
│   │   ├── prompts/          # 版本化中文 Prompt 模板
│   │   ├── schemas/          # Pydantic v2 请求与响应契约
│   │   └── services/         # 核心业务编排、文档导出与 5 层架构图生成器
│   └── tests/                # Pytest 自动化测试套件
├── frontend/                 # Next.js 16 前端工作台
│   ├── e2e/                  # Playwright Golden Path 端到端测试
│   └── src/                  # 页面路由、工作区组件、Markdown 与实时架构图渲染器
├── examples/                 # 开箱即用的示例客户需求材料
├── deploy/                   # Nginx 配置与 Systemd 定时备份模板
├── docs/                     # 生产部署、运维指南与产品截图
├── scripts/                  # 数据库备份/恢复、部署冒烟与环境预检脚本
└── docker-compose.yml        # 一键启动编排文件
```

---

## 本地开发与验证

修改代码后如需在本地 Docker 中生效，请重建对应镜像：

```bash
docker compose up -d --build backend frontend
```

本地代码质量与测试命令（详见 [`CLAUDE.md`](CLAUDE.md)）：

```bash
# 后端检查与测试
cd backend
python -m ruff check app tests
python -m mypy app
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/solutionpilot_test \
  BCRYPT_ROUNDS=4 python -m pytest -q

# 前端检查、单元测试与构建
cd frontend
npx tsc --noEmit
npx eslint src --max-warnings 0
npm test -- --run
npm run build
```

### 生产部署与运维文档
- 生产部署指南：[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- 日常运维与故障排查：[docs/OPERATIONS.md](docs/OPERATIONS.md)
- 上线前安全与配置核对：[docs/GO-LIVE-CHECKLIST.md](docs/GO-LIVE-CHECKLIST.md)

---

## Roadmap

- [x] 端到端售前工作台：材料导入 → 需求溯源 → 方案蓝图 → 评审/PoC/交付计划 → 文档中心
- [x] DeepSeek 默认接入与 OpenAI 兼容多模型支持
- [x] 5 层彩色分层技术架构图（在线实时渲染 + DOCX/PDF 同源高清内嵌）
- [x] 项目级多租户权限（Owner / Editor / Viewer）与全链路审计日志
- [ ] 支持自定义企业封面模板与品牌 Logo 上传
- [ ] 商务报价 / 成本人天估算明细导出（Excel / 方案附表）
- [ ] 多模型按任务路由（如分析用快速模型、方案撰写用推理模型）
- [ ] 方案知识库与历史成功案例 RAG 复用

---

## 参与贡献

欢迎提交 Issue 反馈问题、提出功能建议或直接发起 Pull Request！提交前请先阅读：
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)
- 安全披露策略：[SECURITY.md](SECURITY.md)
- 工程规范：[CLAUDE.md](CLAUDE.md)

如果这个项目对你的售前或解决方案工作有帮助，欢迎点一个 **Star** 支持！

## 开源许可

本项目基于 [MIT License](LICENSE) 开源；第三方依赖组件许可声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
