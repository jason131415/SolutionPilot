import { describe, expect, it } from "vitest";
import { ApiError, apiErrorCategory, parseApiError } from "@/lib/api-error";

function jsonResponse(status: number, body: unknown, headers?: HeadersInit): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...(headers ?? {}) },
  });
}

describe("parseApiError", () => {
  it("string detail 保留为 message（旧契约）", async () => {
    const err = await parseApiError(jsonResponse(409, { detail: "需求编号已存在" }));
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.message).toBe("需求编号已存在");
    expect(err.detail).toBe("需求编号已存在");
  });

  it("对象 detail 序列化为 message（§5.6 结构化契约）", async () => {
    const detail = { error: "GATED_STEP_INVALID", message: "步骤已确认" };
    const err = await parseApiError(jsonResponse(409, { detail }));
    expect(err.message).toBe(JSON.stringify(detail));
    expect(err.detail).toEqual(detail);
  });

  it("detail 缺失时回退 HTTP <status>", async () => {
    const err = await parseApiError(jsonResponse(500, {}));
    expect(err.message).toBe("HTTP 500");
  });

  it("非 JSON 响应不抛异常，保留状态", async () => {
    const err = await parseApiError(new Response("gateway timeout", { status: 502 }));
    expect(err.status).toBe(502);
    expect(err.message).toBe("HTTP 502");
  });

  it("429 时捕获 Retry-After 头", async () => {
    const err = await parseApiError(
      jsonResponse(429, { detail: "尝试次数过多" }, { "Retry-After": "42" }),
    );
    expect(err.status).toBe(429);
    expect(err.retryAfter).toBe("42");
  });

  it("422 校验 detail 数组透传（S53 F2 契约）", async () => {
    const detail = [{ loc: ["body", "email"], msg: "value is not a valid email address" }];
    const err = await parseApiError(jsonResponse(422, { detail }));
    expect(err.status).toBe(422);
    expect(Array.isArray(err.detail)).toBe(true);
  });
});

describe("apiErrorCategory", () => {
  it.each([
    [403, "forbidden"],
    [404, "not-found"],
    [429, "rate-limit"],
    [500, "server"],
    [502, "server"],
    [0, "network"],
  ] as const)("%d → %s", (status, expected) => {
    expect(apiErrorCategory(new ApiError("x", status))).toBe(expected);
  });

  it("非 ApiError 200 → other", () => {
    expect(apiErrorCategory(new ApiError("x", 200))).toBe("other");
  });

  it("fetch TypeError → network", () => {
    expect(apiErrorCategory(new TypeError("fetch failed"))).toBe("network");
  });

  it("普通 Error → other", () => {
    expect(apiErrorCategory(new Error("boom"))).toBe("other");
  });

  it("非 Error 值 → other（不抛）", () => {
    expect(apiErrorCategory("string error")).toBe("other");
    expect(apiErrorCategory(null)).toBe("other");
  });
});
