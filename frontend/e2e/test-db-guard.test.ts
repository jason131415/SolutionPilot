import { describe, expect, it } from "vitest";
import { assertSafeTestDbName } from "./test-db-guard";

describe("assertSafeTestDbName (fail-closed destructive cleanup guard)", () => {
  it("rejects when E2E_DB_NAME is unset", () => {
    expect(() => assertSafeTestDbName(undefined)).toThrow(/E2E_DB_NAME is not set/);
  });

  it("rejects empty and whitespace-only names", () => {
    expect(() => assertSafeTestDbName("")).toThrow(/E2E_DB_NAME is not set/);
    expect(() => assertSafeTestDbName("   ")).toThrow(/E2E_DB_NAME is not set/);
  });

  it("rejects the live/dev database name 'solutionpilot'", () => {
    expect(() => assertSafeTestDbName("solutionpilot")).toThrow(/FAIL-CLOSED/);
  });

  it("rejects 'production'", () => {
    expect(() => assertSafeTestDbName("production")).toThrow(/FAIL-CLOSED/);
  });

  it("rejects the postgres system database", () => {
    expect(() => assertSafeTestDbName("postgres")).toThrow(/FAIL-CLOSED/);
  });

  it("rejects arbitrary non-test names", () => {
    expect(() => assertSafeTestDbName("myapp")).toThrow(/FAIL-CLOSED/);
    expect(() => assertSafeTestDbName("solutionpilot_prod")).toThrow(/FAIL-CLOSED/);
    expect(() => assertSafeTestDbName("prod_backup_2026")).toThrow(/FAIL-CLOSED/);
    expect(() => assertSafeTestDbName("analytics_warehouse")).toThrow(/FAIL-CLOSED/);
  });

  it("accepts solutionpilot_test (the CI value)", () => {
    expect(assertSafeTestDbName("solutionpilot_test")).toBe("solutionpilot_test");
  });

  it("accepts names containing _test", () => {
    expect(assertSafeTestDbName("solutionpilot_unit_test")).toBe("solutionpilot_unit_test");
  });

  it("accepts names containing _e2e", () => {
    expect(assertSafeTestDbName("solutionpilot_e2e")).toBe("solutionpilot_e2e");
  });

  it("trims surrounding whitespace before validating", () => {
    expect(assertSafeTestDbName("  solutionpilot_test  ")).toBe("solutionpilot_test");
  });
});
