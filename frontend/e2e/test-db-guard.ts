/**
 * Fail-closed guard for destructive test-database cleanup (RC2 safety fix).
 *
 * `cleanupGpFixture` issues DELETEs against a whole database, so it must
 * NEVER run against a non-test database just because an environment variable
 * is missing or mis-typed. The database name is validated here first:
 *
 * - unset / empty / whitespace-only  -> refuse (fail closed)
 * - not a test/e2e database name     -> refuse
 *
 * Only names containing "_test" or "_e2e" (e.g. `solutionpilot_test`, which
 * is what CI passes) are accepted. The live/dev database `solutionpilot`,
 * `production`, `postgres` and any other non-test name are rejected.
 */
const SAFE_TEST_DB_NAME_RE = /(_test|_e2e)/i;

export function assertSafeTestDbName(dbName: string | undefined): string {
  const name = (dbName ?? "").trim();
  if (!name) {
    throw new Error(
      "[gp-fixture] FAIL-CLOSED: E2E_DB_NAME is not set. Refusing destructive " +
        "cleanup against an unspecified database. Set E2E_DB_NAME to a test/e2e " +
        "database (e.g. solutionpilot_test).",
    );
  }
  if (!SAFE_TEST_DB_NAME_RE.test(name)) {
    throw new Error(
      `[gp-fixture] FAIL-CLOSED: refusing destructive cleanup against database ` +
        `'${name}'. The name must be a test/e2e database (contain '_test' or ` +
        `'_e2e', e.g. solutionpilot_test).`,
    );
  }
  return name;
}
