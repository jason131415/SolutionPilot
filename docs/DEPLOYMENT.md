# SolutionPilot 生产部署指南

本文档面向 **Linux 单机生产部署**，与当前 `v1.0.0` 代码及根目录 `docker-compose.yml` + `docker-compose.prod.yml` 一一对应。本地快速体验请直接使用 `README.md` 中的默认 `docker-compose.yml` + `.env`。

> **生产部署核心原则**
> - 关键安全与基础配置（`SECRET_KEY`、`LLM_API_KEY`、`POSTGRES_PASSWORD`、`INITIAL_ADMIN_*`、`SMTP_*`）在生产叠加配置下 **Fail Fast**（缺失即拒绝启动）。
> - 公网环境禁止明文 HTTP 登录，必须经由负载均衡或 Nginx 启用 **HTTPS**（见第 8 节）。
> - 生产环境密码重置仅通过 **SMTP** 发送，数据库 `5432` 端口完全不向宿主机暴露。

---

## 1. 环境与版本要求

- **操作系统**：Linux 服务器（推荐 Ubuntu 22.04 / 24.04 LTS）
- **Docker**：Docker Engine 24+ 与 Docker Compose **v2**（`docker compose version` 必须为 v2，不支持旧版 `docker-compose` v1）
- **网络与时间**：开放 `80/tcp`、`443/tcp`（若前端挂载云负载均衡，仅对负载均衡放行）；开启 NTP 时间同步（`timedatectl`）以保证 JWT 过期校验准确。

生产栈包含 4 个容器，**Nginx 为唯一对外入口**：

```text
Browser / Client (HTTPS 443)
   │
   ▼
Load Balancer / Reverse Proxy
   │
   ▼
nginx (:80) ──┬── /       → frontend:3000 (Next.js standalone，仅 Compose 内网)
              └── /api/   → backend:8000  (FastAPI，仅 Compose 内网)
                               │
                               └── db:5432 (PostgreSQL 16，生产不对外暴露端口)
```

---

## 2. 拉取代码并准备生产配置

```bash
git clone https://github.com/jason131415/SolutionPilot.git
cd SolutionPilot
cp .env.production.example .env.production
chmod 600 .env.production
```

逐项编辑 `.env.production`（文件已被 `.gitignore` 忽略，**严禁提交至 Git**）：

### 2.1 生成安全密钥与数据库密码

```bash
# 生成 64 位十六进制 SECRET_KEY（更换会使已签发 JWT 全部失效）
python3 -c "import secrets; print(secrets.token_hex(32))"

# 生成随机数据库密码（仅在首次初始化数据卷时生效）
openssl rand -base64 24
```

### 2.2 初始超级管理员

- 配置 `INITIAL_ADMIN_EMAIL` 与 `INITIAL_ADMIN_PASSWORD`：首次启动时幂等创建超级管理员账号（密码需 ≥ 8 位且包含大小写字母、数字、符号四类中至少三类）。
- 首次登录后建议立即在右上角账户菜单修改密码。

### 2.3 LLM 模型配置（OpenAI 兼容接口）

```ini
LLM_API_BASE=https://api.deepseek.com      # 默认 DeepSeek，可替换为任意 OpenAI 兼容端点
LLM_API_KEY=sk-your-api-key                # 生产必填（亦兼容 DEEPSEEK_API_KEY）
LLM_MODEL=deepseek-chat
LLM_TIMEOUT=120
LLM_MAX_PROMPT_TOKENS=64000
LLM_MAX_CALLS_PER_OPERATION=5
```

### 2.4 SMTP 邮件配置（密码重置）

```ini
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=no-reply@example.com
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=SolutionPilot <no-reply@example.com>
SMTP_STARTTLS=true
```

配置完成后可使用只读预检脚本验证 SMTP 连通性与认证（不发信、不打印密码）：

```bash
python3 scripts/smtp-preflight.py
```

### 2.5 出网代理配置（可选）

仅当服务器必须经由企业代理访问外部大模型 API 时配置：

```ini
SOLUTIONPILOT_HTTP_PROXY=http://proxy.example.com:3128
SOLUTIONPILOT_HTTPS_PROXY=http://proxy.example.com:3128
SOLUTIONPILOT_NO_PROXY=localhost,127.0.0.1,db,backend,frontend,nginx
```

> 请始终使用 `SOLUTIONPILOT_*` 命名空间变量，避免宿主机全局 `HTTP_PROXY=http://127.0.0.1:...` 污染容器网络。

---

## 3. 构建、启动与健康检查

上线前先执行生产环境预检脚本：

```bash
./scripts/production-preflight.sh
```

构建并启动服务：

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.production up -d --build

docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.production ps
```

后端容器启动时会自动执行幂等数据库迁移（`alembic upgrade head`），若迁移异常容器将以非零码退出。

### 健康检查接口

- `GET /api/v1/health/live`：进程存活探针（不依赖数据库，返回 `200`），用于容器健康检查。
- `GET /api/v1/health/ready`：就绪探针（校验数据库连接，正常 `200` / 异常 `503`，不对外暴露数据库错误信息），用于外部监控告警。
- `GET /api/v1/health`：综合健康检查接口。

部署完成后可执行只读冒烟验证（不写业务数据、不调用真实大模型）：

```bash
PUBLIC_BASE_URL=https://app.example.com ./scripts/postdeploy-smoke.sh
```

---

## 4. 日志与可观测性

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.production logs -f backend
```

- 生产环境默认开启结构化 JSON 日志（`LOG_JSON=true`），每条请求响应头与后端日志均携带 `X-Request-ID` / `request_id` 便于全链路排查。
- 生产配置已默认启用 Docker 日志轮转（`max-size=10m`，`max-file=5`），防止日志撑满磁盘。
- 如需错误聚合，可在 `.env.production` 中配置 `SENTRY_DSN`（默认留空不启用；开启时已过滤敏感请求头与上传正文）。

---

## 5. 升级与回滚

### 升级步骤

1. **升级前先做数据库备份**（见第 6 节）；
2. 拉取目标版本代码并重建镜像：
   ```bash
   git fetch --tags && git checkout <tag-or-commit>
   docker compose -f docker-compose.yml -f docker-compose.prod.yml \
     --env-file .env.production up -d --build
   ```
3. 查看后端日志确认 Alembic 迁移与服务健康状态，再执行 `postdeploy-smoke.sh`。

### 回滚说明

- 仅代码回滚：切回上一个稳定版本，重建镜像并 `up -d`。
- 若新版本已执行破坏性 Schema 迁移，请先基于升级前的数据库备份按第 7 节恢复至新库验证后再切回，切勿在未备份情况下盲目执行 `alembic downgrade`。

---

## 6. 数据库备份

```bash
export POSTGRES_USER=solutionpilot POSTGRES_DB=solutionpilot
./scripts/backup-db.sh
# 生成 backups/solutionpilot-<时间戳>.dump（pg_dump custom 格式）
```

配套验证与清理（推荐串行执行，新备份未通过校验前不会清理旧备份，默认保留 14 天）：

```bash
./scripts/backup-db.sh && ./scripts/backup-verify.sh && ./scripts/backup-prune.sh
```

定时任务模板位于 `deploy/systemd/solutionpilot-backup.service` 与 `deploy/systemd/solutionpilot-backup.timer`。异地容灾备份规范详见 [docs/OPERATIONS.md](OPERATIONS.md)。

---

## 7. 数据库恢复

```bash
# 1. 先恢复到全新临时库进行无风险校验
export POSTGRES_USER=solutionpilot POSTGRES_DB=solutionpilot
RESTORE_TARGET_DB=solutionpilot_restored ./scripts/restore-db.sh ./backups/solutionpilot-XXXX.dump

# 2. 校验表结构与数据
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file .env.production exec db psql -U "$POSTGRES_USER" -d solutionpilot_restored -c '\dt'

# 3. 确认无误后再覆盖生产库（需交互输入 YES 确认）
ALLOW_REPLACE=1 ./scripts/restore-db.sh ./backups/solutionpilot-XXXX.dump
```

---

## 8. HTTPS 拓扑方案

### 方案 A（推荐）：云负载均衡 / CDN 终止 TLS

```text
Internet ──HTTPS──> Cloudflare / ALB / 云负载均衡 ──HTTP(内网)──> nginx(:80) ──> frontend / backend
```

- 无需修改容器内 `deploy/nginx/nginx.conf`，确保负载均衡透传 `X-Forwarded-Proto: https` 与真实客户端 IP，并配置 HSTS 安全响应头。

### 方案 B：Nginx 直接终止 TLS（Let's Encrypt / Certbot）

- 参考示例配置 [`deploy/nginx/nginx.https.example.conf`](../deploy/nginx/nginx.https.example.conf)：80 端口仅保留 ACME 校验并 301 重定向至 443，443 端口保持 52 MB 上传上限与 SSE 无缓冲转发设置。

---

## 相关文档

- 日常运维、异地备份与故障排查：[docs/OPERATIONS.md](OPERATIONS.md)
- 上线前安全与配置核对清单：[docs/GO-LIVE-CHECKLIST.md](GO-LIVE-CHECKLIST.md)
- 工程开发规范：[CLAUDE.md](../CLAUDE.md)
