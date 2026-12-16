import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DocumentPreview } from "./document-preview";
import type { ProjectDocument } from "@/lib/types";

function doc(over: Partial<ProjectDocument> = {}): ProjectDocument {
  return {
    id: "d1",
    project_id: "p1",
    doc_type: "solution_proposal",
    title: "解决方案",
    content: "# 方案\n\n> 生成日期：2026-09-16\n\n正文内容足够长以通过渲染。\n",
    source_type: "llm",
    verification_status: "needs_review",
    missing_facts: ["RQ-001 指标「知识库需覆盖约」缺失"],
    missing_targets: ["requirements"],
    version: "1.1",
    stale: false,
    created_at: "2026-09-16T00:00:00Z",
    ...over,
  } as ProjectDocument;
}

describe("DocumentPreview 缺失提示的引导动作（用户反馈：去需求页无事可做）", () => {
  it("给出两种成因说明，并提供「重新生成本文档」主操作", () => {
    render(
      <DocumentPreview
        active={doc()}
        canEdit
        exporting={null}
        onExport={() => {}}
        onRegenerate={() => {}}
      />,
    );
    expect(screen.getByText(/来源数据本身不完整/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重新生成本文档" })).toBeInTheDocument();
  });

  it("点击「重新生成本文档」回调当前文档（而非跳转到源数据页）", async () => {
    const onRegenerate = vi.fn();
    const target = doc();
    render(
      <DocumentPreview
        active={target}
        canEdit
        exporting={null}
        onExport={() => {}}
        onRegenerate={onRegenerate}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "重新生成本文档" }));
    expect(onRegenerate).toHaveBeenCalledWith(target);
  });

  it("来源跳转按钮措辞为「核对」——缺失不必然意味着源数据要改", () => {
    render(
      <DocumentPreview
        active={doc()}
        canEdit
        exporting={null}
        onExport={() => {}}
        onNavigateGo={() => {}}
        onRegenerate={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: /去需求页核对/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /补齐/ })).not.toBeInTheDocument();
  });

  it("只读用户看不到「重新生成本文档」（生成需要编辑权限）", () => {
    render(
      <DocumentPreview
        active={doc()}
        canEdit={false}
        exporting={null}
        onExport={() => {}}
        onRegenerate={() => {}}
      />,
    );
    expect(
      screen.queryByRole("button", { name: "重新生成本文档" }),
    ).not.toBeInTheDocument();
  });

  it("文档核验通过时不显示缺失提示", () => {
    render(
      <DocumentPreview
        active={doc({ verification_status: "verified", missing_facts: [] })}
        canEdit
        exporting={null}
        onExport={() => {}}
        onRegenerate={() => {}}
      />,
    );
    expect(screen.queryByText(/关键事实缺失/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "重新生成本文档" }),
    ).not.toBeInTheDocument();
  });
});
