# SolutionPilot 日常运维与故障排查指南

本文档覆盖生产上线后的日常运维规范：异地容灾备份、SMTP 邮件链路核验、监控告警以及常见故障排查。部署安装步骤见 [docs/DEPLOYMENT.md](DEPLOYMENT.md)。

---

## 1. 异地备份（Off-box Backup）

本机 `backups/` 目录与生产数据卷位于同一台服务器，磁盘故障、误删或主机受损时会一并丢失。生产环境建议遵循 **「本机定时备份 + 异机自动同步 + 定期恢复演练」** 原则：

- **推荐目标（任选其一，无厂商锁定）**：
  - S3 兼容对象存储（AWS S3 / Cloudflare R2 / MinIO / 阿里云 OSS 等）
  - 独立机房或独立账号的备份服务器（`rsync` / `scp`）
  - `rclone` 远端同步（统一适配主流对象存储与 SSH）
- **安全与保留策略**：
  - 备份同步凭据仅存于宿主机（`chmod 600`），严禁写入仓库或 Compose 明文；
  - 本机与异机保留周期分开管理（本机默认 14 天，异机建议按需保留 30～90 天）；
  - 首次配置后务必执行一次真实拉取并用 `pg_restore --list` 验证备份文件可读。

---

## 2. SMTP 密码重置链路核验

仅通过代码静态检查或端口连通性测试不足以证明发信可用，首次接入真实 SMTP 服务后建议人工完成一次端到端核验：

1. 先运行只读连通性预检：`python3 scripts/smtp-preflight.py`；
2. 在登录页触发「忘记密码」→ 确认测试邮箱收到重置令牌/链接 → 设置新密码 → 验证新密码可正常登录且旧密码失效；
3. 检查 `docker compose logs backend`，确认重置令牌未出现在日志或错误上报中。

---

## 3. 外部存活监控建议

建议将外部 Uptime 监控（如 UptimeRobot、Better Uptime 或云厂商监控）接入以下两个端点：

- **存活探针**：`GET https://<your-domain>/api/v1/health/live`（预期 `200`）
- **就绪探针**：`GET https://<your-domain>/api/v1/health/ready`（预期 `200`，返回 `503` 立即触发告警）

收到告警或完成发版后，可随时运行只读冒烟脚本复查核心链路：

```bash
PUBLIC_BASE_URL=https://<your-domain> ./scripts/postdeploy-smoke.sh
```

---

## 4. 常见故障排查手册

| 现象 | 排查步骤与处理 |
|---|---|
| `docker compose up` 报错 `... must be set` | `.env.production` 缺少必填变量，对照 `.env.production.example` 补齐后重试 |
| `backend` 容器反复重启或退出 | 查看 `docker compose logs backend`：检查 Alembic 迁移错误，或确认 `SECRET_KEY` / `LLM_API_KEY` 已正确填写 |
| `db` 容器未进入 `healthy` | 查看 `docker compose logs db`；首次初始化需等待几秒；若数据卷损坏请按 `DEPLOYMENT.md` 第 7 节从备份恢复 |
| 登录全部返回 `401` | 核对是否意外修改了 `SECRET_KEY`（变更会使所有旧 JWT 失效），以及服务器系统时钟是否同步（`timedatectl`） |
| AI 生成全部走离线回退或超时 | 检查 `LLM_API_KEY`、`LLM_API_BASE`、`LLM_MODEL`、`LLM_TIMEOUT`（建议 ≥ 120s），确认服务器能正常访问模型 API 或出网代理配置正确 |
| 忘记密码收不到邮件 | 查看后端日志中的 `password reset delivery failed`，并用 `scripts/smtp-preflight.py` 验证端口、TLS 与账号密码 |
| 上传大文件返回 `413` | 检查前置负载均衡（如外层 Nginx / ALB / Cloudflare）的请求体大小限制是否 ≥ 52 MB（内置 Nginx 已设为 `52m`） |
| 磁盘空间不足 | 运行 `docker system df` 清理悬空镜像，核查 `backups/` 自动清理任务（`backup-prune.sh`）是否正常执行 |

### 常用排障命令

```bash
# 查看容器健康状态
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production ps

# 实时跟踪后端 JSON 日志（可配合响应头 X-Request-ID 定位单次请求）
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production logs -f backend

# 检查数据库迁移版本
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production exec backend alembic current
```
