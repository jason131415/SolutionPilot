/**
 * Golden Path fixtures (RC2).
 *
 * A single deterministic fixture account shared by every Golden Path test.
 * The credentials are test-only (never a production secret) and are only ever
 * used against the isolated test database that the CI / local E2E stack runs.
 *
 * The account is *ensured* (register if missing, login if present) rather than
 * created blindly, so a crashed earlier run does not poison the next one.
 */
import { execSync } from "node:child_process";
import type { APIRequestContext } from "@playwright/test";

import { assertSafeTestDbName } from "./test-db-guard";

export const GP_USER_EMAIL = "gp-e2e@example.com";
export const GP_USER_PASSWORD = "E2eTest-Password-123!";
export const GP_DISPLAY_NAME = "Golden Path E2E User";
export const GP_ORG_NAME = "Golden Path E2E Org";

export const GP_STATE_PATH = "test-results/.auth/gp-user.json";

/** Stable per-run project name; `Date.now` makes sequential runs unique. */
export function gpProjectName(stamp: string): string {
  return `GP E2E ${stamp} 项目`;
}

export interface ApiResult<T> {
  status: number;
  json: T;
}

async function api<T = Record<string, never>>(
  request: APIRequestContext,
  method: string,
  path: string,
  body?: unknown,
  token?: string,
): Promise<ApiResult<T>> {
  const r = await request.fetch(`${process.env.E2E_BASE_URL ?? "http://localhost:3101"}/api/v1${path}`, {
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
    // non-JSON body
  }
  return { status: r.status(), json };
}

/** Register the fixture user; on conflict (leftover from a prior run) login. */
export async function ensureGpUser(request: APIRequestContext): Promise<string> {
  const reg = await api(request, "POST", "/auth/register", {
    email: GP_USER_EMAIL,
    password: GP_USER_PASSWORD,
    display_name: GP_DISPLAY_NAME,
    organization_name: GP_ORG_NAME,
  });
  if (reg.status === 201) {
    const login = await api<{ access_token: string }>(request, "POST", "/auth/login", {
      email: GP_USER_EMAIL,
      password: GP_USER_PASSWORD,
    });
    if (login.status !== 200) throw new Error(`gp login after register: ${login.status}`);
    return login.json.access_token;
  }
  const login = await api<{ access_token: string }>(request, "POST", "/auth/login", {
    email: GP_USER_EMAIL,
    password: GP_USER_PASSWORD,
  });
  if (login.status !== 200) {
    throw new Error(
      `gp fixture user could not be ensured (register=${reg.status}, login=${login.status})`,
    );
  }
  return login.json.access_token;
}

function psql(sql: string): void {
  const docker = process.env.E2E_PSQL_MODE !== "direct";
  // Fail closed: destructive cleanup only ever runs against an explicit
  // test/e2e database (see test-db-guard.ts). An unset or non-test
  // E2E_DB_NAME refuses to run instead of deleting from the wrong database.
  const dbName = assertSafeTestDbName(process.env.E2E_DB_NAME);
  const dbUser = process.env.E2E_DB_USER ?? "solutionpilot";
  const cmd = docker
    ? `docker exec ${process.env.E2E_DB_CONTAINER ?? "solutionpilot-db"} psql -U ${dbUser} -d ${dbName} -t -c "${sql.replace(/"/g, '\\"')}"`
    : `psql -h ${process.env.E2E_DB_HOST ?? "localhost"} -p ${process.env.E2E_DB_PORT ?? "5432"} -U ${dbUser} -d ${dbName} -t -c "${sql.replace(/"/g, '\\"')}"`;
  const env = docker
    ? undefined
    : { ...process.env, PGPASSWORD: process.env.E2E_DB_PASSWORD ?? "solutionpilot" };
  execSync(cmd, { encoding: "utf-8", env });
}

/** Remove every row the Golden Path run may have created (zero residue). */
export function cleanupGpFixture(stamp: string): void {
  const projectName = gpProjectName(stamp);
  try {
    psql(
      [
        `DELETE FROM refresh_tokens WHERE user_id IN (SELECT id FROM users WHERE email = '${GP_USER_EMAIL}');`,
        `DELETE FROM projects WHERE name = '${projectName}';`,
        `DELETE FROM organization_members WHERE user_id IN (SELECT id FROM users WHERE email = '${GP_USER_EMAIL}') OR org_id IN (SELECT id FROM organizations WHERE name = '${GP_ORG_NAME}');`,
        `DELETE FROM organizations WHERE name = '${GP_ORG_NAME}';`,
        `DELETE FROM users WHERE email = '${GP_USER_EMAIL}';`,
      ].join(" "),
    );
  } catch (e) {
    console.warn(`[gp-fixture] cleanup failed, manual review needed: ${String(e).slice(0, 200)}`);
  }
}
