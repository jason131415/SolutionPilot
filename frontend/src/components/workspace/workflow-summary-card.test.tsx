import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const workflowState: Record<string, unknown> = {};
vi.mock("@/components/workspace/project-runtime", () => ({
  useProjectRuntime: () => ({ workflow: workflowState }),
}));

// 不 mock 整个 @/lib/api（workflow-panel 还依赖它的其他方法），只 spy 数据就绪端点。
import { api } from "@/lib/api";
import { WorkflowSummaryCard } from "./workflow-summary-card";

const readinessSpy = vi.spyOn(api, "getDataReadiness");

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

function reset(overrides: Record<string, unknown> = {}) {
  for (const k of Object.keys(workflowState)) delete workflowState[k];
  Object.assign(workflowState, {
    running: false,
    runningStep: null,
    overall: null,
    jobStatus: null,
    stepResults: {},
    ...overrides,
  });
}

describe("WorkflowSummaryCard（概览页摘要 · 数据就绪视角）", () => {
  beforeEach(() => {
    reset();
    readinessSpy.mockReset();
    readinessSpy.mockResolvedValue(EMPTY_READINESS);
  });

  it("数据源是 data-readiness 端点（而非某次运行的结果）", async () => {
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    await waitFor(() => expect(api.getDataReadiness).toHaveBeenCalledWith("p1"));
  });

  it("全空项目显示「暂无数据——从需求分析开始」，8 块全灰", async () => {
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    expect(await screen.findByText("暂无数据——从需求分析开始")).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName("数据就绪：8 类中 0 类已有数据");
    expect(screen.getByTitle("需求分析：暂无数据")).toHaveClass("bg-muted-foreground/25");
    expect(screen.getByTitle("交付计划：暂无数据")).toHaveClass("bg-muted-foreground/25");
  });

  it("部分就绪时报告 N/8 并点名缺失环节，有数据的步骤标绿", async () => {
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({ requirements: 12, clarifications: 5, risks: 3 }),
    );
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    expect(await screen.findByText("数据就绪 3/8 · 缺：方案蓝图、AI Design 等 5 项")).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName("数据就绪：8 类中 3 类已有数据");
    expect(screen.getByTitle("需求分析：数据已就绪 · 12 条")).toHaveClass("bg-emerald-500");
    expect(screen.getByTitle("澄清问题：数据已就绪 · 5 条")).toHaveClass("bg-emerald-500");
  });

  it("全部就绪时显示「8 类数据已就绪」", async () => {
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({
        requirements: 10, clarifications: 4, risks: 2, blueprint: 1, components: 6,
        ai_design: 1, reviews: 1, poc: 1, delivery: 1, documents: 8,
      }),
    );
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    expect(await screen.findByText("8 类数据已就绪")).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName("数据就绪：8 类中 8 类已有数据");
  });

  it("solution 环节：没有蓝图但有组件也算就绪，title 报蓝图/组件两个数", async () => {
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({ requirements: 1, clarifications: 1, risks: 1, components: 4 }),
    );
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    expect(await screen.findByText("数据就绪 4/8 · 缺：AI Design、方案评审 等 4 项")).toBeInTheDocument();
    expect(screen.getByTitle("方案蓝图：数据已就绪 · 蓝图 0 · 组件 4")).toHaveClass("bg-emerald-500");
  });

  it("流水线运行中：主文案仍是数据视角，运行进度降级为第二行提示", async () => {
    vi.mocked(api.getDataReadiness).mockResolvedValue(
      readiness({ requirements: 3 }),
    );
    reset({ running: true, jobStatus: { progress: 45, message: "正在执行方案蓝图" } });
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    expect(await screen.findByText("数据就绪 1/8 · 缺：澄清问题、风险识别 等 7 项")).toBeInTheDocument();
    expect(screen.getByText(/流水线运行中 45% · 正在执行方案蓝图/)).toBeInTheDocument();
  });

  it("不含操作台元素（模式切换 / 运行按钮 / 单步重跑）——操作归「开始工作」第 2 步", async () => {
    vi.mocked(api.getDataReadiness).mockResolvedValue(readiness({ requirements: 1 }));
    const { container } = render(<WorkflowSummaryCard projectId="p1" onOpenRunner={() => {}} />);
    await screen.findByText(/数据就绪/);
    const text = container.textContent ?? "";
    expect(text).not.toContain("运行全链路");
    expect(text).not.toContain("全自动");
    expect(text).not.toContain("逐步确认");
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.queryByTitle(/单独重跑/)).toBeNull();
  });

  it("点击「去运行」触发跳转回调", async () => {
    const onOpenRunner = vi.fn();
    render(<WorkflowSummaryCard projectId="p1" onOpenRunner={onOpenRunner} />);
    await screen.findByText("暂无数据——从需求分析开始");
    await userEvent.click(screen.getByRole("button", { name: /去运行/ }));
    expect(onOpenRunner).toHaveBeenCalledTimes(1);
  });
});
