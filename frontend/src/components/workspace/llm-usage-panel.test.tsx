import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, waitFor } from "@testing-library/react";

const getProjectUsage = vi.fn();
const getGlobalUsage = vi.fn();
vi.mock("@/lib/api", () => ({
  api: { getProjectUsage: (...args: unknown[]) => getProjectUsage(...args), getGlobalUsage: (...args: unknown[]) => getGlobalUsage(...args) },
}));

import { LLMUsagePanel } from "./llm-usage-panel";

function baseUsage(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    window_days: 30,
    total_runs: 0,
    success: 0,
    fallback: 0,
    failed: 0,
    success_rate: 0,
    tokens_in: 0,
    tokens_out: 0,
    total_tokens: 0,
    avg_latency_ms: 0,
    cost: { available: false, reason: "未配置价格：设置 LLM_PRICE_INPUT_PER_MTOK / LLM_PRICE_OUTPUT_PER_MTOK 后才有成本估算" },
    models: {},
    requested_models: {},
    actual_models: {},
    model_mismatch_runs: 0,
    by_agent: [],
    daily: [],
    ...overrides,
  };
}

describe("LLMUsagePanel (B2-02 模型可观测)", () => {
  beforeEach(() => {
    getProjectUsage.mockReset();
    getGlobalUsage.mockReset();
  });

  it("实际模型与请求模型分离展示，mismatch 措辞中性（不出现“降级/切换”）", async () => {
    getProjectUsage.mockResolvedValue(
      baseUsage({
        requested_models: { "deepseek-chat": 3 },
        actual_models: { "deepseek-flash": 3 },
        model_mismatch_runs: 3,
      }),
    );
    const { container } = render(<LLMUsagePanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("请求模型"));
    const text = container.textContent ?? "";
    expect(text).toContain("请求模型：deepseek-chat × 3");
    expect(text).toContain("实际模型：deepseek-flash × 3");
    expect(text).toContain("模型路由差异：3 次");
    // 中性措辞：不得把差异描述成降级 / 偷偷切换 / 错误模型
    expect(text).not.toContain("降级");
    expect(text).not.toContain("切换");
    expect(text).not.toContain("错误模型");
  });

  it("actual 不可用时显示“不可用”，不回退展示 requested", async () => {
    getProjectUsage.mockResolvedValue(
      baseUsage({
        requested_models: { "deepseek-chat": 2 },
        actual_models: {},
        model_mismatch_runs: 0,
      }),
    );
    const { container } = render(<LLMUsagePanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("实际模型"));
    const text = container.textContent ?? "";
    expect(text).toContain("实际模型：不可用");
    // 不能把请求模型当实际模型展示
    expect(text).not.toContain("实际模型：deepseek-chat");
    // 无 mismatch 时不显示差异行
    expect(text).not.toContain("模型路由差异");
  });

  it("requested/actual 一致时无 mismatch 行", async () => {
    getProjectUsage.mockResolvedValue(
      baseUsage({
        requested_models: { "deepseek-chat": 4 },
        actual_models: { "deepseek-chat": 4 },
        model_mismatch_runs: 0,
      }),
    );
    const { container } = render(<LLMUsagePanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("请求模型"));
    const text = container.textContent ?? "";
    expect(text).toContain("请求模型：deepseek-chat × 4");
    expect(text).toContain("实际模型：deepseek-chat × 4");
    expect(text).not.toContain("模型路由差异");
  });

  it("无新语义数据（全部历史行）时模型区不渲染虚假实际模型", async () => {
    getProjectUsage.mockResolvedValue(
      baseUsage({
        models: { "deepseek-chat": 5 },
        requested_models: {},
        actual_models: {},
        model_mismatch_runs: 0,
      }),
    );
    const { container } = render(<LLMUsagePanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("模型用量"));
    const text = container.textContent ?? "";
    // 历史行没有可审计的 requested/actual——UI 不得把 legacy models 当 actual 展示
    expect(text).not.toContain("实际模型：");
    expect(text).not.toContain("请求模型：");
  });
});
