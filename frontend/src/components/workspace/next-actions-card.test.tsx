import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const runtimeState: {
  summary: { data: Record<string, number> | null; error: string | null; loading: boolean };
  workflow: Record<string, unknown>;
  jobs: Record<string, unknown>;
} = {
  summary: { data: { inputs: 0, documents: 0 }, error: null, loading: false },
  workflow: {},
  jobs: { jobs: [], revision: 0, ready: true, error: null },
};

vi.mock("@/components/workspace/project-runtime", () => ({
  useProjectRuntime: () => runtimeState,
}));

// 不 mock 整个 @/lib/api（workflow-panel 等还依赖它），只 spy 数据就绪端点。
import { api } from "@/lib/api";
import type { ConsistencyStatus } from "@/lib/types";
import { NextActionsCard } from "./next-actions-card";

const readinessSpy = vi.spyOn(api, "getDataReadiness");
// RC4-A：默认一致性 fresh，横幅不干扰待办断言。
const consistencySpy = vi.spyOn(api, "getConsistency");
const FRESH_CONSISTENCY: ConsistencyStatus = {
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

const EMPTY_READINESS = {
  project_id: "p1",
  requirements: 0,
  clarifications: 0,
  risks: 0,
  blueprint: 0,
  components: 0,
  ai_design: 0,
  reviews: 0,
  poc: 0,
  delivery: 0,
  documents: 0,
  requirements_pending: 0,
  clarifications_pending: 0,
  risks_pending: 0,
  components_pending: 0,
  poc_pending: 0,
  delivery_pending: 0,
};

function readiness(overrides: Partial<typeof EMPTY_READINESS>) {
  return { ...EMPTY_READINESS, ...overrides };
}

function reset(overrides?: {
  inputs?: number;
  documents?: number;
  workflow?: Record<string, unknown>;
  summaryError?: string | null;
}) {
  runtimeState.summary = {
    data:
      overrides && "inputs" in overrides
        ? { inputs: overrides.inputs!, documents: overrides.documents ?? 0 }
        : null,
    error: overrides?.summaryError ?? null,
    loading: false,
  };
  runtimeState.workflow = {
    running: false,
    jobStatus: null,
    ...(overrides?.workflow ?? {}),
  };
}

describe("NextActionsCard（开始工作页真实工作量待办）", () => {
  beforeEach(() => {
    reset();
    readinessSpy.mockReset();
    readinessSpy.mockResolvedValue(EMPTY_READINESS);
    consistencySpy.mockReset();
    consistencySpy.mockResolvedValue(FRESH_CONSISTENCY);
  });

  it("全新项目：只显示「添加第一份客户材料」，pending 全 0 无工作量待办", async () => {
    reset({ inputs: 0, documents: 0 });
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("添加第一份客户材料")).toBeInTheDocument();
    expect(screen.queryByText("生成各环节数据")).toBeNull();
    expect(screen.queryByText(/澄清问题/)).toBeNull();
    const link = screen.getByRole("link", { name: /添加材料/ });
    expect(link.getAttribute("href")).toContain("step=inputs");
    expect(screen.getByText("数据 0/8")).toBeInTheDocument();
    expect(screen.getByText("暂无文档")).toBeInTheDocument();
    expect(screen.queryByText(/待处理/)).toBeNull();
  });

  it("全自动跑完（多待办态）：6 条 pending 待办按建议顺序排列，第一条直达澄清页", async () => {
    reset({ inputs: 3, documents: 0 });
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({
        requirements: 7, clarifications: 10, risks: 8, blueprint: 1, components: 15,
        ai_design: 1, reviews: 5, poc: 1, delivery: 1,
        requirements_pending: 7, clarifications_pending: 10, risks_pending: 8,
        components_pending: 15, poc_pending: 1, delivery_pending: 1,
      }),
    );
    const { container } = render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("回答 10 条澄清问题")).toBeInTheDocument();
    const titles = [...container.querySelectorAll("p.font-medium")].map((p) => p.textContent);
    expect(titles).toEqual([
      "回答 10 条澄清问题",
      "确认 7 条需求",
      "核对 8 条风险",
      "确认 15 个方案组件",
      "确认 PoC 设计",
      "确认交付计划",
      "生成 8 类交付文档",
    ]);
    const first = screen.getAllByRole("link", { name: /去处理/ })[0];
    expect(first.getAttribute("href")).toContain("tab=clarification");
    expect(first.getAttribute("href")).not.toContain("step=");
    expect(screen.getByText(/逐条回答后后续方案更贴合实际/)).toBeInTheDocument();
    expect(screen.getByText("数据 8/8")).toBeInTheDocument();
    expect(screen.getByText("待处理 42")).toBeInTheDocument();
  });

  it("部分处理完：只剩在办的待办，数字随状态收敛", async () => {
    reset({ inputs: 1, documents: 0 });
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({
        requirements: 12, clarifications: 5, risks: 2, blueprint: 1, components: 6,
        ai_design: 1, reviews: 1,
        requirements_pending: 3,
      }),
    );
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("确认 3 条需求")).toBeInTheDocument();
    const todoLinks = screen.getAllByRole("link", { name: /去处理/ });
    expect(todoLinks).toHaveLength(1);
    expect(todoLinks[0].getAttribute("href")).toContain("tab=requirements");
    expect(screen.queryByText(/澄清问题/)).toBeNull();
    expect(screen.queryByText(/核对.*风险/)).toBeNull();
    // 数据缺口与工作量待办并存
    expect(screen.getByText(/数据就绪 6\/8 · 缺：PoC 设计、交付计划/)).toBeInTheDocument();
  });

  it("流水线执行中：只报进度，pending 待办等跑完再展示，已有文档的审阅入口保留", async () => {
    reset({
      inputs: 3,
      documents: 8,
      workflow: { running: true, jobStatus: { progress: 45, message: "正在执行方案蓝图" } },
    });
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({
        requirements: 7, clarifications: 10, risks: 8, blueprint: 1, components: 15,
        ai_design: 1, reviews: 5, poc: 1, delivery: 1,
        clarifications_pending: 10, requirements_pending: 7,
      }),
    );
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("流水线执行中 45%")).toBeInTheDocument();
    expect(screen.getByText("正在执行方案蓝图")).toBeInTheDocument();
    expect(screen.queryByText("回答 10 条澄清问题")).toBeNull();
    expect(screen.queryByRole("link", { name: /去处理/ })).toBeNull();
    expect(screen.getByText("审阅并导出已生成的 8 份文档")).toBeInTheDocument();
  });

  it("工作量清零且文档已生成：常驻「审阅并导出」，无待处理 pill", async () => {
    reset({ inputs: 3, documents: 8 });
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({
        requirements: 7, clarifications: 10, risks: 8, blueprint: 1, components: 15,
        ai_design: 1, reviews: 5, poc: 1, delivery: 1,
      }),
    );
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("审阅并导出已生成的 8 份文档")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /打开文档中心/ }).getAttribute("href")).toContain("step=documents");
    expect(screen.getByText("文档 8 份")).toBeInTheDocument();
    expect(screen.queryByText(/待处理/)).toBeNull();
  });

  it("readiness 端点失败：显示降级提示，数据 pill 显示 —，不再渲染数据待办", async () => {
    reset({ inputs: 1, documents: 0 });
    vi.mocked(api.getDataReadiness).mockRejectedValue(new Error("boom"));
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("部分状态暂不可用，待办可能不全。")).toBeInTheDocument();
    expect(screen.getByText("数据 —")).toBeInTheDocument();
    expect(screen.queryByText("生成 8 类交付文档")).toBeNull();
  });

  it("summary 与 readiness 均加载中：显示占位文案", async () => {
    reset();
    vi.mocked(api.getDataReadiness).mockReturnValue(new Promise(() => {}));
    render(<NextActionsCard projectId="p1" />);
    expect(await screen.findByText("正在统计项目状态…")).toBeInTheDocument();
  });

  it("数据源是 data-readiness 端点", async () => {
    render(<NextActionsCard projectId="p1" />);
    await waitFor(() => expect(api.getDataReadiness).toHaveBeenCalledWith("p1"));
  });
});
