/**
 * E2E 夹具：通过公开 API 建双账号（owner + viewer）与全链数据，
 * 结束后按依赖序清理（零残留纪律）。凭证只存在于 worker 进程内存。
 */
import { execSync } from "node:child_process";
import type { APIRequestContext } from "@playwright/test";

export interface Ctx {
  stamp: string;
  owner: { email: string; password: string; token: string };
  viewer: { email: string; password: string; token: string; id: string };
  projectId: string;
  docId: string;
  clarificationId: string;
}

// RC2: base URL is overridable (CI/local E2E stack run on :3000; the
// docker-compose live stack stays the default for existing smoke tests).
const BASE = `${process.env.E2E_BASE_URL ?? "http://localhost:3101"}/api/v1`;

async function api<T = Record<string, never>>(
  request: APIRequestContext,
  method: string,
  path: string,
  body?: unknown,
  token?: string,
): Promise<{ status: number; json: T }> {
  const r = await request.fetch(`${BASE}${path}`, {
    method,
    data: body ? JSON.stringify(body) : undefined,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  let json = {} as T;
  try {
    json = (await r.json()) as T;
  } catch {
    /* 非 JSON */
  }
  return { status: r.status(), json };
}

/**
 * 夹具标识集中定义。**创建与删除必须用同一组常量**——曾经删除侧写
 * `email LIKE 'wbtest-<stamp>%'`，匹配不到 `wbtestv-<stamp>`（viewer 前缀不同），
 * 组织条件又误写为字面量 `{stamp}`，两条都静默删 0 行，污染了数据库。
 */
function fixtureIds(stamp: string) {
  return {
    ownerEmail: `wbtest-${stamp}@example.com`,
    viewerEmail: `wbtestv-${stamp}@example.com`,
    ownerOrg: `wbtest ${stamp}`,
    viewerOrg: `wbtestv ${stamp}`,
    projectName: `WBTest ${stamp} 项目`,
  };
}

// RC2: psql connection is parameterized so the same fixtures work against
// the isolated test database in CI (direct `psql` to the Actions postgres
// service) and locally (docker exec into the compose db container).
function psqlEnv(): NodeJS.ProcessEnv {
  if (process.env.E2E_PSQL_MODE === "direct") {
    return {
      ...process.env,
      PGPASSWORD: process.env.E2E_DB_PASSWORD ?? "solutionpilot",
    };
  }
  return { ...process.env };
}

function psqlCommand(): string {
  if (process.env.E2E_PSQL_MODE === "direct") {
    return [
      "psql",
      "-h", process.env.E2E_DB_HOST ?? "localhost",
      "-p", process.env.E2E_DB_PORT ?? "5432",
      "-U", process.env.E2E_DB_USER ?? "solutionpilot",
      "-d", process.env.E2E_DB_NAME ?? "solutionpilot",
      "-t",
    ].join(" ");
  }
  return [
    "docker", "exec", process.env.E2E_DB_CONTAINER ?? "solutionpilot-db",
    "psql",
    "-U", process.env.E2E_DB_USER ?? "solutionpilot",
    "-d", process.env.E2E_DB_NAME ?? "solutionpilot",
    "-t",
  ].join(" ");
}

function psql(sql: string): string {
  const cmd = `${psqlCommand()} -c "${sql.replace(/"/g, '\\"')}"`;
  return execSync(cmd, { encoding: "utf-8", env: psqlEnv() });
}

/** 按依赖序清理夹具，并回读残留计数（全 0 才算干净）。 */
function cleanupDb(stamp: string): Record<string, number> {
  const f = fixtureIds(stamp);
  const emails = `'${f.ownerEmail}', '${f.viewerEmail}'`;
  const orgs = `'${f.ownerOrg}', '${f.viewerOrg}'`;
  psql(
    [
      `DELETE FROM refresh_tokens WHERE user_id IN (SELECT id FROM users WHERE email IN (${emails}));`,
      `DELETE FROM projects WHERE name = '${f.projectName}';`,
      `DELETE FROM organization_members WHERE user_id IN (SELECT id FROM users WHERE email IN (${emails})) OR org_id IN (SELECT id FROM organizations WHERE name IN (${orgs}));`,
      `DELETE FROM organizations WHERE name IN (${orgs});`,
      `DELETE FROM users WHERE email IN (${emails});`,
    ].join(" "),
  );
  const raw = psql(
    `SELECT (SELECT count(*) FROM users WHERE email IN (${emails})) || '/' || (SELECT count(*) FROM organizations WHERE name IN (${orgs})) || '/' || (SELECT count(*) FROM projects WHERE name = '${f.projectName}')`,
  );
  const [users, organizations, projects] = (raw.trim() || "0/0/0").split("/").map(Number);
  return { users, organizations, projects };
}

export async function makeFixture(request: APIRequestContext): Promise<Ctx> {
  const stamp = String(Date.now());
  const PW = `Wb-${stamp}-Tx!q`;
  const f = fixtureIds(stamp);

  const regA = await api(request, "POST", "/auth/register", {
    email: f.ownerEmail,
    password: PW,
    display_name: "WBTest Owner",
    organization_name: f.ownerOrg,
  });
  if (regA.status !== 201) throw new Error(`register owner: ${regA.status}`);
  const loginA = await api<{ access_token: string }>(request, "POST", "/auth/login", {
    email: f.ownerEmail,
    password: PW,
  });
  const ownerToken = loginA.json.access_token;

  const regB = await api(request, "POST", "/auth/register", {
    email: f.viewerEmail,
    password: PW,
    display_name: "WBTest Viewer",
    organization_name: f.viewerOrg,
  });
  if (regB.status !== 201) throw new Error(`register viewer: ${regB.status}`);
  const loginB = await api<{ access_token: string }>(request, "POST", "/auth/login", {
    email: f.viewerEmail,
    password: PW,
  });
  const viewerToken = loginB.json.access_token;
  const meB = await api<{ user: { id: string } }>(request, "GET", "/auth/me", undefined, viewerToken);
  const viewerId = meB.json.user.id;

  const proj = await api<{ id: string }>(request, "POST", "/projects", {
    name: f.projectName,
    customer: "WBTest 客户",
    industry: "零售",
    background: "两套 POS 会员数据分散，缺少统一积分。",
    goals: "半年上线统一中台。",
  }, ownerToken);
  if (proj.status !== 201) throw new Error(`project: ${proj.status}`);
  const projectId = proj.json.id;

  await api(request, "POST", `/projects/${projectId}/inputs`, {
    title: `客户纪要 ${stamp}`,
    content: "两套 POS 会员数据分散，缺少统一积分。营销靠人工导表。",
    source: "customer",
  }, ownerToken);
  await api(request, "POST", `/projects/${projectId}/inputs`, {
    title: `售前记录 ${stamp}`,
    content: "预算有限，倾向分期交付。",
    source: "presales",
  }, ownerToken);
  const cl = await api<{ id: string }>(request, "POST", `/projects/${projectId}/clarifications`, {
    question: `积分是否跨店通兑 ${stamp}`,
    why: "影响积分中台设计",
    priority: "critical",
  }, ownerToken);
  const doc = await api<{ id: string }>(request, "POST", `/projects/${projectId}/documents/generate`, {
    doc_type: "requirement_analysis",
  }, ownerToken);
  if (doc.status !== 201 && doc.status !== 200) throw new Error(`doc gen: ${doc.status}`);

  const mem = await api(request, "POST", `/projects/${projectId}/members`, {
    email: f.viewerEmail,
    role: "viewer",
  }, ownerToken);
  if (mem.status !== 201) throw new Error(`add viewer: ${mem.status}`);

  return {
    stamp,
    owner: { email: f.ownerEmail, password: PW, token: ownerToken },
    viewer: { email: f.viewerEmail, password: PW, token: viewerToken, id: viewerId },
    projectId,
    docId: doc.json.id,
    clarificationId: cl.json.id,
  };
}

export function removeFixture(stamp: string): void {
  try {
    const left = cleanupDb(stamp);
    const dirty = Object.entries(left).filter(([, n]) => n > 0);
    if (dirty.length > 0) {
      console.warn(`[fixture] 清理后仍有残留（stamp=${stamp}）：${JSON.stringify(Object.fromEntries(dirty))}`);
    }
  } catch (e) {
    console.warn(`[fixture] 清理失败，需人工复核（stamp=${stamp}）：${String(e).slice(0, 200)}`);
  }
}
