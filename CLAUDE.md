# CLAUDE.md — SolutionPilot 工程规范

本文件是 SolutionPilot 仓库的工程约束与开发入口。

## 1. 项目定位与架构

**SolutionPilot** 是面向售前与解决方案团队的 AI 解决方案工作台，覆盖「客户材料导入 → 需求提取确认 → 方案蓝图与分层架构图 → AI 设计 / 方案评审 / PoC / 交付计划 → 客户级 DOCX / PDF 导出」全闭环。

```text
Browser (:3101 via Nginx)
  ├─ /     → frontend:3000 (Next.js 16 / React 19 / Tailwind / shadcn/ui)
  └─ /api/ → backend:8000  (FastAPI / SQLAlchemy 2 / Alembic)
                ├─ PostgreSQL 16 (:5432)
                └─ OpenAI 兼容大模型客户端（默认 DeepSeek）
```

## 2. 目录分层与依赖方向

| 路径 | 职责 | 约束 |
|---|---|---|
| `backend/app/api/routes/` | HTTP 路由 | 仅做参数校验、`Depends` 鉴权与调用 service；禁止写业务逻辑或直接 `db.commit()` |
| `backend/app/services/` | 核心业务逻辑 | 禁止 `import app.api.*`；文档/图表导出位于 `documents_export.py` 与 `proposal_diagram.py` |
| `backend/app/agents/` | LLM Agent | 继承 `BaseAgent`，Prompt 一律放在 `backend/app/prompts/<agent>/vN.md`，严禁内联大段 Prompt |
| `backend/app/models/` | SQLAlchemy ORM | 一表一文件，统一在 `models/__init__.py` 注册 |
| `backend/app/schemas/` | Pydantic v2 契约 | 所有接口输入输出显式建模 |
| `backend/alembic/versions/` | 数据库迁移 | 任何表结构变更必须配 Alembic 迁移脚本，不得依赖 `create_all` |
| `frontend/src/components/workspace/` | 项目工作台模块 | 统一使用 shadcn/ui 与语义主题变量（兼容明暗模式） |
| `frontend/src/lib/` | API 客户端、类型、导航与异步 Hook | 导航模块注册在 `workspace-navigation.ts`，统一中文化用户文案 |

## 3. 核心工程约定

1. **鉴权最小权限**：写接口统一用 `require_project_editor` / `require_project_owner`，只读与文档导出接口用 `get_accessible_project`。
2. **LLM 与离线测试隔离**：
   - 生产默认使用 OpenAI 兼容接口（优先 `LLM_API_KEY`，自动回退 `DEEPSEEK_API_KEY`）；
   - `backend/tests/conftest.py` 强制清空 `LLM_API_KEY` / `DEEPSEEK_API_KEY`，确保离线 `pytest` 绝不误发真实付费 API 请求。
3. **长耗时操作异步化**：批量文档生成、方案蓝图生成、工作流编排均走 `BackgroundJob`（HTTP 202），前端统一通过 `ProjectJobObserver` 监听进度与刷新。
4. **交付物面向客户纯净度**：内部核验状态与待核对清单仅展示在工作台 UI 与 ZIP `manifest.json`，严禁将数据库 UUID、英文枚举（如 `pending_confirmation`）或内部调试警告印进客户版 DOCX / PDF。
5. **Docker 重建生效**：前后端源码均打包在镜像内（非宿主机挂载）。改动代码后必须运行：
   ```bash
   docker compose up -d --build backend frontend
   ```

## 4. 本地验证命令（提交前必过）

```bash
# 后端
cd backend
python -m ruff check app tests
python -m mypy app
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/solutionpilot_test \
  BCRYPT_ROUNDS=4 python -m pytest -q

# 前端
cd frontend
npx tsc --noEmit
npx eslint src --max-warnings 0
npm test -- --run
npm run build
```

## 5. 变更红线（需用户明确确认）

以下操作须先获得用户明确授权再执行：
- 删除生产/开发数据库数据、创建或回滚 Alembic 迁移；
- 修改 `.env` 密钥或触发大规模真实付费 Provider 调用；
- 强推远端分支（`git push --force`）或删除远端分支/Tag。
