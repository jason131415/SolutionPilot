import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const getProjectHealth = vi.fn();
vi.mock("@/lib/api", () => ({
  api: { getProjectHealth: (...args: unknown[]) => getProjectHealth(...args) },
}));

import { HealthSummaryCard } from "./health-summary";

const blocked = {
  score: 35,
  level: "风险",
  gate: { passed: false, blocked_by: ["尚无需求", "交付计划未确认", "文档完整度不足"] },
  dimensions: [
    { key: "requirements", label: "需求确认率", score: 0, weight: 25, detail: "尚无需求", status: "danger", blocking: true },
  ],
};

const passed = {
  score: 92,
  level: "健康",
  gate: { passed: true, blocked_by: [] },
  dimensions: [
    { key: "requirements", label: "需求确认率", score: 100, weight: 25, detail: "全部确认", status: "ok", blocking: false },
  ],
};

describe("HealthSummaryCard", () => {
  beforeEach(() => getProjectHealth.mockReset());

  it("只给结论（分数 / 等级 / 门禁阻断数），不重复渲染五维分解与门禁条件说明", async () => {
    getProjectHealth.mockResolvedValue(blocked);
    const { container } = render(<HealthSummaryCard projectId="p1" onOpenDetail={() => {}} />);
    await waitFor(() => expect(container.textContent).toContain("35"));
    const text = container.textContent ?? "";
    expect(text).toContain("风险");
    expect(text).toContain("发布门禁：3 项待解决");
    // 全量内容属于「健康度」模块，摘要不得包含
    expect(text).not.toContain("健康度维度");
    expect(text).not.toContain("门禁条件");
    expect(text).not.toContain("需求确认率");
    expect(text).not.toContain("加权维度");
  });

  it("门禁通过时显示通过结论，不显示阻断数", async () => {
    getProjectHealth.mockResolvedValue(passed);
    const { container } = render(<HealthSummaryCard projectId="p1" onOpenDetail={() => {}} />);
    await waitFor(() => expect(container.textContent).toContain("92"));
    expect(container.textContent).toContain("发布门禁已通过");
    expect(container.textContent).not.toContain("待解决");
  });

  it("点击「查看详情」触发跳转回调", async () => {
    getProjectHealth.mockResolvedValue(passed);
    const onOpenDetail = vi.fn();
    render(<HealthSummaryCard projectId="p1" onOpenDetail={onOpenDetail} />);
    await userEvent.click(await screen.findByRole("button", { name: /查看详情/ }));
    expect(onOpenDetail).toHaveBeenCalledTimes(1);
  });
});
