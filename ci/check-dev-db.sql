-- 开发库体检（纯只读，不修改任何数据）
-- 用途：快速发现「历史测试数据污染」与孤儿记录。2026-09-15 首次清理时用此口径盘点。
--
-- 用法：
--   docker exec -i solutionpilot-db psql -U solutionpilot -d solutionpilot < ci/check-dev-db.sql
--
-- 判读：
--   第 2 节应只列出白名单管理员账号；出现其它账号即为新污染，来源见第 3 节前缀分布。
--   第 4 节各项应全为 0；非 0 说明有 SET NULL 留下的孤儿（需人工裁定）。
-- 清理纪律见 CLAUDE.md §5-20：创建与删除条件同源、删后回读、复查条件宽于删除条件。

\echo '== 1. 主表计数 =='
SELECT 'users' AS 表, count(*) FROM users
UNION ALL SELECT 'organizations', count(*) FROM organizations
UNION ALL SELECT 'organization_members', count(*) FROM organization_members
UNION ALL SELECT 'projects', count(*) FROM projects
UNION ALL SELECT 'project_templates', count(*) FROM project_templates
UNION ALL SELECT 'refresh_tokens', count(*) FROM refresh_tokens
ORDER BY 1;

\echo '== 2. 账号白名单核对（非白名单 = 疑似测试残留）=='
SELECT email, is_superuser AS 超管, created_at::date AS 创建
FROM users
WHERE email NOT IN (
    'admin@solutionpilot.local',
    'admin@example.com'
)
ORDER BY email;

\echo '== 3. 账号来源前缀分布 =='
SELECT substring(lower(split_part(email, '@', 1)) from '^[a-z]+') AS 前缀,
       split_part(email, '@', 2) AS 域名,
       count(*) AS 数量,
       max(created_at)::date AS 最近
FROM users
GROUP BY 1, 2
ORDER BY 3 DESC;

\echo '== 4. 孤儿记录 =='
SELECT '孤儿组织（无成员）' AS 项, count(*) FROM organizations o
 WHERE NOT EXISTS (SELECT 1 FROM organization_members m WHERE m.org_id = o.id)
UNION ALL SELECT '孤儿项目（无组织）', count(*) FROM projects WHERE org_id IS NULL
UNION ALL SELECT '孤儿模板（无组织且无归属）', count(*) FROM project_templates WHERE org_id IS NULL AND owner_id IS NULL
UNION ALL SELECT '过期或已撤销令牌', count(*) FROM refresh_tokens WHERE expires_at < now() OR revoked_at IS NOT NULL
ORDER BY 1;
