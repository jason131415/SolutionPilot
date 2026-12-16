import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { DocumentList, pickStaleDocs, type DocSummary } from "./document-list";

function doc(overrides: Partial<DocSummary> = {}): DocSummary {
  return {
    id: "d1",
    doc_type: "requirement_analysis",
    title: "需求分析",
    source_type: "template",
    verification_status: "verified",
    missing_facts: [],
    stale: false,
    created_at: "2026-09-16T00:00:00Z",
    ...overrides,
  };
}

const baseProps = {
  activeId: null,
  canEdit: false,
  generating: null,
  deletingId: null,
  onOpen: () => {},
  onRegenerate: () => {},
  onDelete: () => {},
};

describe("DocumentList — 数据确认度徽章（2026-09-16）", () => {
  it("verified 文档在数据未确认时显示「草案」徽章（已核对 ≠ 已确认）", () => {
    render(
      <DocumentList
        docs={[
          doc({
            verification_status: "verified",
            confirmation: {
              draft: true,
              status: "草案",
              detail: "需求 1/3 已确认",
              reasons: ["2 条需求未确认"],
            },
          }),
        ]}
        {...baseProps}
      />
    );
    const badge = screen.getByText("草案");
    expect(badge).toBeTruthy();
    expect(badge.getAttribute("title")).toContain("2 条需求未确认");
  });

  it("数据全部确认时不显示草案徽章", () => {
    render(
      <DocumentList
        docs={[
          doc({
            confirmation: {
              draft: false,
              status: "已确认",
              detail: "需求 3/3 已确认",
              reasons: [],
            },
          }),
        ]}
        {...baseProps}
      />
    );
    expect(screen.queryByText("草案")).toBeNull();
  });

  it("无 confirmation 数据时不显示草案徽章", () => {
    render(<DocumentList docs={[doc()]} {...baseProps} />);
    expect(screen.queryByText("草案")).toBeNull();
  });

  it("「待核对」与「草案」是独立徽章，可同时存在", () => {
    render(
      <DocumentList
        docs={[
          doc({
            verification_status: "needs_review",
            missing_facts: ["缺少验收指标"],
            confirmation: {
              draft: true,
              status: "草案",
              detail: "需求 0/2 已确认",
              reasons: ["2 条需求未确认"],
            },
          }),
        ]}
        {...baseProps}
      />
    );
    expect(screen.getByText("待核对")).toBeTruthy();
    expect(screen.getByText("草案")).toBeTruthy();
  });
});

describe("pickStaleDocs — 清理旧版本（Sprint 61）", () => {
  const seq = (n: number, overrides: Partial<DocSummary> = {}): DocSummary =>
    doc({ id: `d${n}`, created_at: `2026-09-16T00:0${n}:00Z`, ...overrides });

  it("同一类型多版本时，只把非最新行标为待清理", () => {
    const v1 = seq(1, { doc_type: "requirement_analysis" });
    const v2 = seq(2, { doc_type: "requirement_analysis" });
    const v3 = seq(3, { doc_type: "requirement_analysis" });
    const stale = pickStaleDocs([v3, v2, v1]);
    expect([...stale.map((d) => d.id)].sort()).toEqual(["d1", "d2"]);
  });

  it("不同类型互不影响，每类各保留最新一行", () => {
    const req = seq(1, { doc_type: "requirement_analysis" });
    const reqNewer = seq(2, { doc_type: "requirement_analysis" });
    const risk = seq(3, { doc_type: "risk_register" });
    const stale = pickStaleDocs([reqNewer, req, risk]);
    expect(stale.map((d) => d.id)).toEqual(["d1"]);
  });

  it("每类型只有一行时没有可清理项", () => {
    const docs = [
      seq(1, { doc_type: "requirement_analysis" }),
      seq(2, { doc_type: "risk_register" }),
    ];
    expect(pickStaleDocs(docs)).toEqual([]);
  });

  it("空列表返回空数组", () => {
    expect(pickStaleDocs([])).toEqual([]);
  });
});
