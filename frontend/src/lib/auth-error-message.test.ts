import { describe, expect, it } from "vitest";
import { authErrorMessage } from "@/lib/auth-error-message";

class HttpLikeError extends Error {
  status: number;
  detail?: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

describe("authErrorMessage", () => {
  it("后端英文原文映射为中文（S52-F1 契约）", () => {
    expect(authErrorMessage(new Error("Incorrect email or password"))).toBe(
      "邮箱或密码不正确，请重新输入。",
    );
    expect(authErrorMessage(new Error("Email already registered"))).toBe(
      "该邮箱已注册，请登录或重置密码。",
    );
    expect(authErrorMessage(new Error("Invalid or expired reset token"))).toContain(
      "重新申请重置密码",
    );
  });

  it("429 → 频率提示（S53 实测第 6 次错误密码路径）", () => {
    expect(authErrorMessage(new HttpLikeError("any", 429))).toBe("操作过于频繁，请稍后重试。");
  });

  it("5xx → 服务不可用提示", () => {
    expect(authErrorMessage(new HttpLikeError("any", 502))).toBe("服务暂时不可用，请稍后重试。");
  });

  it("422 detail 数组含 email 定位 → 邮箱格式提示（保留域 422 路径）", () => {
    const err = new HttpLikeError("Request failed", 422, [
      { loc: ["body", "email"], msg: "value is not a valid email address" },
    ]);
    expect(authErrorMessage(err)).toBe("邮箱格式不受支持，请检查邮箱地址。");
  });

  it("422 detail 数组不含 email → 通用校验提示", () => {
    const err = new HttpLikeError("Request failed", 422, [
      { loc: ["body", "password"], msg: "too short" },
    ]);
    expect(authErrorMessage(err)).toBe("填写内容未通过校验，请检查后重试。");
  });

  it("网络错误 → 连接提示", () => {
    expect(authErrorMessage(new TypeError("fetch failed"))).toBe(
      "暂时无法连接服务，请检查网络后重试。",
    );
  });

  it("已是中文的消息原样透传", () => {
    expect(authErrorMessage(new Error("该组织名已被使用"))).toBe("该组织名已被使用");
  });

  it("未知内容 → 通用兜底（不暴露原始英文）", () => {
    const msg = authErrorMessage(new Error("weird internal detail"));
    expect(msg).toBe("操作未成功，请检查填写内容后重试。");
  });

  it("非 Error 值 → 通用兜底（不抛）", () => {
    expect(authErrorMessage(undefined)).toBe("操作未成功，请检查填写内容后重试。");
  });
});
