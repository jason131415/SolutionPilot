import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const listReviews = vi.fn();
const getReviewGate = vi.fn();
const createReview = vi.fn();
const acknowledgeReview = vi.fn();
const clarifyFinding = vi.fn();
const getReviewTrend = vi.fn();

vi.mock("@/lib/api", () => ({
  api: {
    listReviews: (...args: unknown[]) => listReviews(...args),
    getReviewGate: (...args: unknown[]) => getReviewGate(...args),
    createReview: (...args: unknown[]) => createReview(...args),
    acknowledgeReview: (...args: unknown[]) => acknowledgeReview(...args),
    clarifyFinding: (...args: unknown[]) => clarifyFinding(...args),
    getReviewTrend: (...args: unknown[]) => getReviewTrend(...args),
  },
}));

import { ReviewPanel } from "./review-panel";
import type {
  Review,
  ReviewGateDecision,
  ReviewGateStatus,
} from "@/lib/types";

function reviewFixture(overrides: Partial<Review> = {}): Review {
  return {
    id: "r1",
    project_id: "p1",
    overall_score: 72,
    scores: { requirement_coverage: 70, security: 75, delivery_feasibility: 70 },
    findings: [
      { severity: "high", title: "F1 标题", description: "F1 说明", recommendation: "F1 建议" },
    ],
    status: "open",
    created_at: "2026-09-20T10:00:00Z",
    ...overrides,
  };
}

function decisionFixture(overrides: Partial<ReviewGateDecision> = {}): ReviewGateDecision {
  return {
    finding_index: 0,
    severity: "high",
    title: "F1 标题",
    description: "F1 说明",
    recommendation: "F1 建议",
    category: "scope_conflict",
    review_blocking: true,
    effective_blocking: true,
    reason: "有效阻断原因",
    grounding: {
      checked: true,
      supported: false,
      entities: [],
      unverified_entities: ["中国招标投标服务平台"],
      evidence: [],
    },
    scope_grounding: { checked: true, decision: "uphold", entities: [], matched: [], reason: "" },
    ...overrides,
  };
}

function gateFixture(overrides: Partial<ReviewGateStatus> = {}): ReviewGateStatus {
  return {
    state: "clear",
    blocked: false,
    needs_review: false,
    review_id: "r1",
    review_score: 72,
    blockers: [],
    grounding_overrides: [],
    decisions: [],
    next_actions: [],
    ...overrides,
  };
}

describe("ReviewPanel — Review Gate UX (B2-03 / P1-03)", () => {
  beforeEach(() => {
    listReviews.mockReset();
    getReviewGate.mockReset();
    createReview.mockReset();
    acknowledgeReview.mockReset();
    clarifyFinding.mockReset();
    getReviewTrend.mockReset();
    getReviewTrend.mockResolvedValue({ project_id: "p1", series: [], count: 0 });
  });

  it("blocked: 红色阻断 banner 列出有效阻断项与建议", async () => {
    const review = reviewFixture();
    const decision = decisionFixture();
    const gate = gateFixture({
      state: "blocked",
      blocked: true,
      blockers: [decision],
      decisions: [decision],
      next_actions: ["修订方案后重新运行 Review"],
    });
    listReviews.mockResolvedValue([review]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("Review Gate：已阻断"));
    const text = container.textContent ?? "";
    expect(text).toContain("1 项有效阻断");
    expect(text).toContain("F1 标题");
    expect(text).toContain("有效阻断原因");
    expect(text).toContain("建议：F1 建议");
    expect(text).toContain("修订方案后重新运行 Review");
    expect(text).toContain("会被阻断（409）");
  });

  it("needs_review: 琥珀 banner 不出现 PASS / 正式通过", async () => {
    const decision = decisionFixture({
      review_blocking: false,
      effective_blocking: false,
      category: null,
    });
    const gate = gateFixture({
      state: "needs_review",
      needs_review: true,
      decisions: [decision],
    });
    listReviews.mockResolvedValue([reviewFixture()]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() =>
      expect(container.textContent).toContain("Review Gate：未阻断 · 有评审事项待处理"),
    );
    const text = container.textContent ?? "";
    expect(text).toContain("不会阻止下游生成");
    expect(text).not.toContain("PASS");
    expect(text).not.toContain("正式通过");
    expect(text).not.toContain("已发布");
  });

  it("clear: 绿色 banner 只说无阻断项，不声称项目已可发布", async () => {
    listReviews.mockResolvedValue([reviewFixture({ findings: [] })]);
    getReviewGate.mockResolvedValue(gateFixture({ state: "clear" }));

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("Review Gate：无阻断项"));
    const text = container.textContent ?? "";
    expect(text).toContain("没有阻断 finding");
    expect(text).not.toContain("已可发布");
    expect(text).not.toContain("正式通过");
  });

  it("no_review: 中性 banner 提示先运行 Review", async () => {
    listReviews.mockResolvedValue([]);
    getReviewGate.mockResolvedValue(gateFixture({ state: "no_review", review_id: null, review_score: null }));

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("Review Gate：尚未建立"));
    expect(container.textContent).toContain("运行 Review 后才能判断");
  });

  it("high severity 非阻断 finding：显示「非阻断评审意见」，绝不当 blocker", async () => {
    const decision = decisionFixture({
      review_blocking: false,
      effective_blocking: false,
      category: null,
    });
    const gate = gateFixture({
      state: "needs_review",
      needs_review: true,
      decisions: [decision],
    });
    listReviews.mockResolvedValue([reviewFixture()]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("非阻断评审意见"));
    const text = container.textContent ?? "";
    expect(text).toContain("高"); // severity 徽章仍显示 high
    expect(text).not.toContain("Review Gate：已阻断");
    expect(text).not.toContain("项有效阻断");
    expect(text).not.toContain("Review 标记阻断");
  });

  it("grounding override：显示「Review 标记阻断 · Gate 已清除」并解释原因", async () => {
    const decision = decisionFixture({
      review_blocking: true,
      effective_blocking: false,
      category: "scope_conflict",
      reason: "客户材料中存在该平台，评审所称缺失被项目证据推翻",
    });
    const gate = gateFixture({
      state: "needs_review",
      needs_review: true,
      grounding_overrides: [decision],
      decisions: [decision],
    });
    listReviews.mockResolvedValue([reviewFixture()]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() =>
      expect(container.textContent).toContain("Review 标记阻断 · Gate 已清除"),
    );
    const text = container.textContent ?? "";
    expect(text).toContain("为何不再阻断：");
    expect(text).toContain("客户材料中存在该平台");
    expect(text).not.toContain("Review Gate：已阻断");
  });

  it("effective blocker：finding 徽章显示「阻断」且 banner 保持已阻断", async () => {
    const decision = decisionFixture({ effective_blocking: true, category: "scope_conflict" });
    const gate = gateFixture({
      state: "blocked",
      blocked: true,
      blockers: [decision],
      decisions: [decision],
    });
    listReviews.mockResolvedValue([reviewFixture()]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("Review Gate：已阻断"));
    const text = container.textContent ?? "";
    expect(text).toContain("阻断 · 范围冲突");
    expect(text).not.toContain("Review 标记阻断 · Gate 已清除");
  });

  it("acknowledged 不解除阻断：已确认评审 + Gate 仍 blocked", async () => {
    const decision = decisionFixture({ effective_blocking: true });
    const gate = gateFixture({
      state: "blocked",
      blocked: true,
      blockers: [decision],
      decisions: [decision],
    });
    listReviews.mockResolvedValue([reviewFixture({ status: "acknowledged" })]);
    getReviewGate.mockResolvedValue(gate);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("已确认"));
    const text = container.textContent ?? "";
    expect(text).toContain("Review Gate：已阻断");
    expect(text).toContain("项有效阻断");
    // UI 不得暗示“确认评审后解除阻断”
    expect(text).not.toContain("解除阻断");
  });

  it("TEST-GATE-UX-10 latest-review/gate pairing：旧 Gate 绝不套到新 Review 上", async () => {
    const r1 = reviewFixture({ id: "r1" });
    const r2 = reviewFixture({
      id: "r2",
      findings: [
        { severity: "medium", title: "R2 普通 finding", description: "R2 描述", recommendation: "R2 建议" },
      ],
    });
    const g1 = gateFixture({
      state: "blocked",
      blocked: true,
      review_id: "r1",
      blockers: [
        decisionFixture({ finding_index: 0, effective_blocking: true, category: "scope_conflict", title: "R1 阻断 finding" }),
      ],
      decisions: [
        decisionFixture({ finding_index: 0, effective_blocking: true, category: "scope_conflict", title: "R1 阻断 finding" }),
      ],
      next_actions: ["修订后重新运行 Review"],
    });

    // 第二次 getReviewGate（reload）保持 pending，模拟确定性错配窗口
    let resolveGate2!: (g: ReviewGateStatus) => void;
    const gate2Promise = new Promise<ReviewGateStatus>((res) => {
      resolveGate2 = res;
    });
    listReviews.mockResolvedValueOnce([r1]);
    getReviewGate.mockResolvedValueOnce(g1).mockReturnValueOnce(gate2Promise);
    createReview.mockResolvedValueOnce(r2);

    const { container } = render(<ReviewPanel projectId="p1" />);
    await waitFor(() => expect(container.textContent).toContain("Review Gate：已阻断"));

    // 运行新评审 → reviews[0] = R2，但 G2 尚未返回（reload pending）
    fireEvent.click(screen.getByRole("button", { name: /运行新评审/ }));
    await waitFor(() => expect(container.textContent).toContain("R2 普通 finding"));

    // 错配窗口：G1 的阻断 badge / blocked banner 绝不能被当作 R2 的当前状态
    expect(container.textContent).not.toContain("Review Gate：已阻断");
    expect(container.textContent).not.toContain("R1 阻断 finding");
    expect(container.textContent).not.toContain("阻断 · 范围冲突");
    expect(container.textContent).toContain("正在同步 Review Gate…");

    // G2 返回（review_id=R2，needs_review + 非阻断 finding）→ UI 正确切换
    resolveGate2(
      gateFixture({
        state: "needs_review",
        needs_review: true,
        review_id: "r2",
        decisions: [
          decisionFixture({
            finding_index: 0,
            review_blocking: false,
            effective_blocking: false,
            category: null,
            title: "R2 普通 finding",
          }),
        ],
      }),
    );
    await waitFor(() =>
      expect(container.textContent).toContain("Review Gate：未阻断 · 有评审事项待处理"),
    );
    const text = container.textContent ?? "";
    expect(text).toContain("非阻断评审意见");
    expect(text).not.toContain("Review Gate：已阻断");
    expect(text).not.toContain("R1 阻断 finding");
  });
});
