import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(),
}));

const execute = vi.fn();
const runtime: { jobs: Array<Record<string, unknown>> } = {
  jobs: [],
};

vi.mock("@/components/workspace/project-runtime", () => ({
  useProjectRuntime: () => ({
    jobs: { jobs: runtime.jobs, revision: 0, ready: true, error: null },
    observer: { execute },
  }),
}));

vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { api } from "@/lib/api";
import { ProjectAccessProvider } from "@/lib/project-access";
import type { ConsistencyStatus } from "@/lib/types";
import { ConsistencyAlert, ModuleStaleNotice } from "./consistency-banner";

const FRESH: ConsistencyStatus = {
  project_id: "p1",
  overall: "fresh",
  generated_at: {},
  changed_upstream: [],
  impacted: [],
  stale_documents: [],
  recompute_from: null,
  recompute_steps: [],
  documents_impacted: false,
};

function stale(overrides: Partial<ConsistencyStatus> = {}): ConsistencyStatus {
  return {
    project_id: "p1",
    overall: "stale",
    generated_at: { solution: "2026-09-18T01:00:00Z" },
    changed_upstream: [{ module: "clarification", label: "澄清", changed_at: "2026-09-18T02:00:00Z" }],
    impacted: [
      {
        module: "solution",
        label: "方案蓝图",
        reason: "上游「澄清」在本结果生成之后发生变化，当前结果可能基于旧数据",
        upstream: "clarification",
        upstreams: ["clarification"],
        generated_at: "2026-09-18T01:00:00Z",
        upstream_updated_at: "2026-09-18T02:00:00Z",
      },
      {
        module: "review",
        label: "方案评审",
        reason: "上游「澄清」在本结果生成之后发生变化，当前结果可能基于旧数据",
        upstream: "clarification",
        upstreams: ["clarification"],
        generated_at: "2026-09-18T01:05:00Z",
        upstream_updated_at: "2026-09-18T02:00:00Z",
      },
    ],
    stale_documents: [],
    recompute_from: "solution",
    recompute_steps: ["solution", "ai_design", "review", "poc", "delivery"],
    documents_impacted: false,
    ...overrides,
  };
}

describe("RC4-A ConsistencyAlert（开始工作页高优先级横幅）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    runtime.jobs = [];
  });

  it("fresh 时不渲染", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(FRESH);
    const { container } = render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("stale 时高优先级展示影响数量与恢复入口", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("上游数据已经变化")).toBeInTheDocument();
    expect(screen.getByText(/2 个下游结果/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /查看影响/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /重新计算受影响内容/ })).toBeInTheDocument();
  });

  it("查看影响展开后列出每个受影响模块及原因", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /查看影响/ }));
    expect(screen.getAllByText(/当前结果可能基于旧数据/).length).toBeGreaterThan(0);
    expect(screen.getByText(/· 方案蓝图/)).toBeInTheDocument();
    expect(screen.getByText(/· 方案评审/)).toBeInTheDocument();
  });

  it("点击重新计算走现有 workflow_run 任务（不新建工作流引擎）", async () => {
    execute.mockResolvedValue({ job_id: "j1" });
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /重新计算受影响内容/ }));
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    expect(execute.mock.calls[0][0]).toBe("workflow_run");
  });

  it("viewer 只读：不显示重算按钮，提示联系负责人", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    render(
      <ProjectAccessProvider role="viewer">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("上游数据已经变化")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /重新计算受影响内容/ })).toBeNull();
    expect(screen.getByText(/查看权限/)).toBeInTheDocument();
  });

  it("仅文档受影响（无流水线步骤）时引导去文档中心", async () => {
    vi.spyOn(
      api,
      "getConsistency",
    ).mockResolvedValue(
      stale({
        impacted: [
          {
            module: "documents",
            label: "文档中心",
            reason: "1 份文档的来源数据已变化，需要重新生成或复核",
            upstream: "delivery",
            upstreams: ["delivery"],
            generated_at: "2026-09-18T01:00:00Z",
            upstream_updated_at: "2026-09-18T02:00:00Z",
          },
        ],
        stale_documents: [
          {
            id: "d1",
            doc_type: "implementation_plan",
            doc_label: "实施计划",
            title: "Implementation Plan",
            reason: "upstream_changed",
            upstream: "delivery",
            generated_at: "2026-09-18T01:00:00Z",
            upstream_updated_at: "2026-09-18T02:00:00Z",
          },
        ],
        recompute_from: null,
        recompute_steps: [],
      }),
    );
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByRole("button", { name: /前往文档中心重新生成/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /重新计算受影响内容/ })).toBeNull();
  });
});

describe("RC4-B1 P0-2 尚未建立需求基线（incomplete）", () => {
  const REASON =
    "项目已有 2 份客户材料，但尚未建立需求基线（0 条需求）：" +
    "方案、AI 设计、PoC 与交付计划都无法生成，项目尚未完成。";

  /** The B1 terminal state: material present, requirement baseline missing. */
  const incomplete = (): ConsistencyStatus =>
    stale({
      changed_upstream: [
        { module: "customer_input", label: "客户材料", changed_at: "2026-09-18T02:00:00Z" },
      ],
      impacted: [
        {
          module: "requirement",
          label: "需求",
          reason: REASON,
          upstream: "customer_input",
          upstreams: ["customer_input"],
          generated_at: null,
          upstream_updated_at: "2026-09-18T02:00:00Z",
        },
      ],
      recompute_from: "requirement",
      recompute_steps: ["requirement"],
      incomplete: { blocked_step: "requirement", label: "需求", reason: REASON },
    });

  beforeEach(() => {
    vi.clearAllMocks();
    runtime.jobs = [];
  });

  it("说「项目尚未完成」而不是「上游数据已经变化」", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(incomplete());
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("项目尚未完成")).toBeInTheDocument();
    // The state is not staleness, and the banner must not claim it is.
    expect(screen.queryByText("上游数据已经变化")).toBeNull();
    expect(screen.queryByText(/个下游结果可能基于旧数据/)).toBeNull();
    expect(screen.getByText(new RegExp(REASON.slice(0, 12)))).toBeInTheDocument();
  });

  it("给出可执行入口：直接运行需求分析", async () => {
    execute.mockResolvedValue({ job_id: "j1" });
    vi.spyOn(api, "getConsistency").mockResolvedValue(incomplete());
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /运行需求分析/ }));
    await waitFor(() => expect(execute).toHaveBeenCalledTimes(1));
    expect(execute.mock.calls[0][0]).toBe("workflow_run");
  });

  it("没有 material 的项目不会进入这个分支（incomplete 为空时走原语义）", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(
      stale({ incomplete: null }),
    );
    render(
      <ProjectAccessProvider role="owner">
        <ConsistencyAlert projectId="p1" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("上游数据已经变化")).toBeInTheDocument();
    expect(screen.queryByText("项目尚未完成")).toBeNull();
    expect(screen.getByRole("button", { name: /重新计算受影响内容/ })).toBeInTheDocument();
  });
});

describe("RC4-A ModuleStaleNotice（专业模块内联提示）", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    runtime.jobs = [];
  });

  it("该模块受影响时显示「当前结果可能基于旧数据」", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    render(
      <ProjectAccessProvider role="owner">
        <ModuleStaleNotice projectId="p1" module="review" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("当前结果可能基于旧数据")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /重新计算/ })).toBeInTheDocument();
  });

  it("该模块未受影响时不渲染", async () => {
    vi.spyOn(api, "getConsistency").mockResolvedValue(stale());
    const { container } = render(
      <ProjectAccessProvider role="owner">
        <ModuleStaleNotice projectId="p1" module="poc" />
      </ProjectAccessProvider>,
    );
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("文档模块显示查看影响入口而非直接重算", async () => {
    vi.spyOn(
      api,
      "getConsistency",
    ).mockResolvedValue(
      stale({
        impacted: [
          {
            module: "documents",
            label: "文档中心",
            reason: "1 份文档的来源数据已变化",
            upstream: "review",
            upstreams: ["review"],
            generated_at: null,
            upstream_updated_at: null,
          },
        ],
      }),
    );
    render(
      <ProjectAccessProvider role="owner">
        <ModuleStaleNotice projectId="p1" module="documents" />
      </ProjectAccessProvider>,
    );
    expect(await screen.findByText("当前结果可能基于旧数据")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /查看影响/ })).toBeInTheDocument();
  });
});
