# SolutionPilot 生产上线核对清单

本清单用于生产环境首次上线或大版本发布前的人工逐项复核。勾选前请先运行 `./scripts/production-preflight.sh` 与 `./scripts/postdeploy-smoke.sh`。

---

## 1. 基础设施与网络

- [ ] 已绑定正式域名并完成 DNS 解析（`dig +short app.example.com` 指向目标服务器或负载均衡）
- [ ] 已启用有效 HTTPS 证书（浏览器无证书告警），HTTP 80 端口自动 301 重定向至 HTTPS 443
- [ ] 已配置关键安全响应头（`Strict-Transport-Security`、`X-Content-Type-Options: nosniff`、`Referrer-Policy`、`X-Frame-Options`）
- [ ] 服务器 NTP 时间同步正常（`timedatectl`）
- [ ] 防火墙仅暴露必要入口端口（`80/443`），PostgreSQL `5432` 未对公网暴露
- [ ] Docker Engine 24+ 与 Docker Compose v2 就绪

## 2. 安全与配置

- [ ] `SECRET_KEY` 为独立的 64 位随机值（与本地开发完全不同）
- [ ] `POSTGRES_PASSWORD` 为独立强随机密码
- [ ] 初始管理员首次登录后已立即修改默认密码
- [ ] `.env.production` 权限已设为 `chmod 600` 且未进入 Git 跟踪
- [ ] `./scripts/production-preflight.sh` 全部通过

## 3. 应用与模型服务

- [ ] `GET /api/v1/health/live` 与 `GET /api/v1/health/ready` 均返回 `200`
- [ ] 注册、登录与受保护 API 鉴权正常（未登录请求返回 `401`）
- [ ] 后端结构化日志（`LOG_JSON=true`）正常输出且包含 `request_id`，不含明文密码/Token
- [ ] 真实 LLM API Key 已配置（生产未使用 `LLM_PROVIDER=fake`），已完成一次端到端文档生成与 DOCX/PDF 导出实测

## 4. 邮件与密码重置

- [ ] `python3 scripts/smtp-preflight.py` 验证通过
- [ ] 已完成一次真实「忘记密码 → 收信 → 重置 → 新密码登录 → 旧密码失效」闭环测试
- [ ] 确认重置令牌未出现在后端日志或错误监控事件中

## 5. 数据库与容灾备份

- [ ] `alembic current` 与最新迁移版本一致
- [ ] `./scripts/backup-db.sh` 与 `./scripts/backup-verify.sh` 实测通过
- [ ] 已完成一次恢复到临时新库的真实恢复演练（`./scripts/restore-db.sh`）
- [ ] 定时备份任务（`deploy/systemd/solutionpilot-backup.timer`）已启用，保留策略生效
- [ ] 已配置异地/异机备份副本并做过一次真实拉取验证（详见 [docs/OPERATIONS.md](OPERATIONS.md)）

## 6. 监控、发版与回滚

- [ ] 外部存活监控已接入 `/api/v1/health/live` 与 `/api/v1/health/ready`
- [ ] Docker 日志轮转生效（`max-size=10m`、`max-file=5`）；如启用 Sentry，已验证测试事件上报
- [ ] `./scripts/postdeploy-smoke.sh` 只读冒烟全部通过
- [ ] 团队已知晓上一个稳定版本 Tag 与回滚流程（先备份取证，确认 Schema 兼容性后再回退）
- [ ] GitHub `master` 分支保护已按需启用（强制 PR 合并、要求 `Backend tests` / `Frontend typecheck + lint + build` / `Golden Path E2E` 通过、禁止强推）
