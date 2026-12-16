"use client";
import Link from "next/link";
import { ArrowRight, Loader2 } from "lucide-react";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { DataReadiness } from "@/lib/types";
import { useAsyncData } from "@/lib/use-async-data";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { WORKFLOW_STEP_LABELS, WORKFLOW_STEP_ORDER } from "@/components/workspace/workflow-panel";
import { ConsistencyAlert } from "@/components/workspace/consistency-banner";
import { workspaceHref, type WorkspaceModule } from "@/lib/workspace-navigation";

// Sprint 66: 待办 = 真实工作量，不再是编排状态。
// 流水线（运行台）负责批量生成数据；用户按自己的节奏到专业页消化内容——
// 每处理一条（澄清 answered / 需求 confirmed / 风险 mitigated…），
// data-readiness 的 *_pending 计数自动减少，待办清零即消失。
// 原「逐步确认」模式随本 sprint 退役：Confirm & Next 是零信息动作，
// 真正的确认发生在内容页，而不是流水线的闸门上。

type Tone = "amber" | "blue" | "neutral";

const TONE_STYLES: Record<Tone, { row: string; dot: string; title: string; detail: string; button: string }> = {
  amber: {
    row: "border-amber-500/50 bg-amber-50 dark:border-amber-500/40 dark:bg-amber-900/20",
    dot: "bg-amber-500 text-white",
    title: "text-amber-800 dark:text-amber-200",
    detail: "text-amber-700/80 dark:text-amber-300/80",
    button: "border-amber-500/60 text-amber-700 hover:bg-amber-100 dark:text-amber-300 dark:hover:bg-amber-900/40",
  },
  blue: {
    row: "border-sky-300/60 bg-sky-50 dark:border-sky-700/60 dark:bg-sky-900/20",
    dot: "bg-sky-600 text-white",
    title: "text-sky-800 dark:text-sky-200",
    detail: "text-sky-700/80 dark:text-sky-300/80",
    button: "border-sky-400/70 text-sky-700 hover:bg-sky-100 dark:text-sky-300 dark:hover:bg-sky-900/40",
  },
  neutral: {
    row: "border bg-card",
    dot: "bg-muted text-muted-foreground",
    title: "text-foreground",
    detail: "text-muted-foreground",
    button: "border text-foreground hover:bg-muted",
  },
};

const PILL_OK = "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
const PILL_IDLE = "bg-muted text-muted-foreground";
const PILL_WARN = "bg-amber-500/15 text-amber-700 dark:text-amber-300";

interface NextAction {
  tone: Tone;
  title: string;
  detail: string;
  buttonLabel: string | null;
  href: string | null;
}

/** pending 计数 → 真实工作量待办。顺序 = 建议消化顺序：澄清先行（校准下游），其余跟流水线同序。 */
const PENDING_TODOS: {
  field: Exclude<keyof DataReadiness, "project_id">;
  tab: WorkspaceModule;
  title: (n: number) => string;
  detail: string;
}[] = [
  {
    field: "clarifications_pending",
    tab: "clarification",
    title: (n) => `回答 ${n} 条澄清问题`,
    detail: "AI 拆需求时留下的开放问题，逐条回答后后续方案更贴合实际",
  },
  {
    field: "requirements_pending",
    tab: "requirements",
    title: (n) => `确认 ${n} 条需求`,
    detail: "逐条核对 AI 拆解的需求，认可的确认，拆错的驳回",
  },
  {
    field: "risks_pending",
    tab: "risks",
    title: (n) => `核对 ${n} 条风险`,
    detail: "检查识别出的风险与缓解措施，处理完标记缓解或关闭",
  },
  {
    field: "components_pending",
    tab: "solution",
    title: (n) => `确认 ${n} 个方案组件`,
    detail: "方案蓝图拆出的组件逐个确认或调整",
  },
  {
    field: "poc_pending",
    tab: "poc",
    title: () => "确认 PoC 设计",
    detail: "验证范围与测试用例待确认",
  },
  {
    field: "delivery_pending",
    tab: "delivery",
    title: () => "确认交付计划",
    detail: "里程碑与分工待确认",
  },
];

export function NextActionsCard({ projectId }: { projectId: string }) {
  const { summary, workflow } = useProjectRuntime();
  const readiness = useAsyncData(() => api.getDataReadiness(projectId), [projectId]);
  const data: DataReadiness | null = readiness.data;

  type ReadinessCountField = Exclude<keyof DataReadiness, "project_id">;
  const READINESS_FIELD: Partial<Record<string, ReadinessCountField>> = {
    requirement: "requirements",
    clarification: "clarifications",
    risks: "risks",
    ai_design: "ai_design",
    review: "reviews",
    poc: "poc",
    delivery: "delivery",
  };
  const stepReady = (step: string): boolean => {
    if (!data) return false;
    if (step === "solution") return data.blueprint > 0 || data.components > 0;
    const field = READINESS_FIELD[step];
    return field !== undefined && (data[field] ?? 0) > 0;
  };
  const readyCount = data ? WORKFLOW_STEP_ORDER.filter(stepReady).length : 0;
  const missingLabels = data
    ? WORKFLOW_STEP_ORDER.filter((s) => !stepReady(s)).map((s) => WORKFLOW_STEP_LABELS[s] ?? s)
    : [];

  const inputs = summary.data?.inputs;
  const documents = summary.data?.documents;
  const pendingTotal = data
    ? PENDING_TODOS.reduce((sum, t) => sum + (data[t.field] ?? 0), 0)
    : 0;

  const actions: NextAction[] = [];
  if (workflow.running) {
    // 流水线执行中只报进度：pending 数字正在变化，跑完再展示工作量。
    actions.push({
      tone: "blue",
      title: workflow.jobStatus ? `流水线执行中 ${workflow.jobStatus.progress}%` : "流水线执行中",
      detail: workflow.jobStatus?.message || "后台执行中，完成后自动刷新",
      buttonLabel: null,
      href: null,
    });
  } else {
    // 真实工作量：有待处理内容就逐条列出，直达对应专业页。
    for (const t of PENDING_TODOS) {
      const n = data?.[t.field] ?? 0;
      if (n > 0) {
        actions.push({
          tone: "amber",
          title: t.title(n),
          detail: t.detail,
          buttonLabel: "去处理",
          href: workspaceHref(projectId, t.tab),
        });
      }
    }
    if (inputs === 0) {
      actions.push({
        tone: "blue",
        title: "添加第一份客户材料",
        detail: "粘贴需求描述或上传文件，作为后续分析的依据",
        buttonLabel: "添加材料",
        href: workspaceHref(projectId, "start", "inputs"),
      });
    } else if (data && readyCount < 8) {
      const missingText =
        readyCount === 0
          ? "8 个环节还没有任何数据——从需求分析开始，或运行一次流水线"
          : `数据就绪 ${readyCount}/8 · 缺：${missingLabels.slice(0, 2).join("、")}${missingLabels.length > 2 ? ` 等 ${missingLabels.length} 项` : ""}`;
      actions.push({
        tone: "neutral",
        title: readyCount === 0 ? "生成各环节数据" : "生成缺失的环节",
        detail: missingText,
        buttonLabel: "去运行",
        href: workspaceHref(projectId, "start", "workflow"),
      });
    }
    if (documents === 0 && data && readyCount === 8 && inputs !== 0) {
      actions.push({
        tone: "blue",
        title: "生成 8 类交付文档",
        detail: "数据已全部就绪，可生成需求分析、方案提案等 8 类文档",
        buttonLabel: "去生成",
        href: workspaceHref(projectId, "start", "documents"),
      });
    }
  }
  if (documents !== null && documents !== undefined && documents > 0) {
    actions.push({
      tone: "neutral",
      title: `审阅并导出已生成的 ${documents} 份文档`,
      detail: "在文档中心查看核验状态，通过后打包下载 md/docx/pdf",
      buttonLabel: "打开文档中心",
      href: workspaceHref(projectId, "start", "documents"),
    });
  }

  return (
    <Card className="rounded-xl" data-next-actions={projectId}>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0 px-4 py-2.5">
        <span className="text-[13px] font-semibold">接下来做什么</span>
        <span className="flex flex-wrap items-center gap-1.5" aria-label="项目完成度">
          <span className={`rounded-full px-2 py-0.5 text-[11px] ${data ? PILL_OK : PILL_IDLE}`}>
            数据 {data ? `${readyCount}/8` : "—"}
          </span>
          <span className={`rounded-full px-2 py-0.5 text-[11px] ${documents ? PILL_OK : PILL_IDLE}`}>
            {documents ? `文档 ${documents} 份` : "暂无文档"}
          </span>
          {pendingTotal > 0 && (
            <span className={`rounded-full px-2 py-0.5 text-[11px] ${PILL_WARN}`}>待处理 {pendingTotal}</span>
          )}
        </span>
      </CardHeader>
      <CardContent className="px-4 pb-4">
        {/* RC4-A: stale/impact 动作优先级高于普通 pending 待办 */}
        <div className="mb-3">
          <ConsistencyAlert projectId={projectId} />
        </div>
        {readiness.error && (
          <p className="mb-2 text-[11.5px] text-muted-foreground">部分状态暂不可用，待办可能不全。</p>
        )}
        {actions.length === 0 ? (
          <p className="text-[12.5px] text-muted-foreground" aria-live="polite">
            {readiness.loading || summary.loading ? "正在统计项目状态…" : "暂无待办——所有环节均已就绪"}
          </p>
        ) : (
          <div className="grid gap-2" aria-live="polite">
            {actions.map((action, i) => {
              const tone = TONE_STYLES[action.tone];
              return (
                <div
                  key={`${action.title}-${i}`}
                  className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 ${tone.row}`}
                >
                  <span
                    className={`flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[11px] ${tone.dot}`}
                  >
                    {i + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className={`truncate text-[12.5px] font-medium ${tone.title}`}>{action.title}</p>
                    <p className={`truncate text-[11px] ${tone.detail}`}>{action.detail}</p>
                  </div>
                  {action.buttonLabel && action.href && (
                    <Link
                      href={action.href}
                      className={`flex shrink-0 items-center gap-1 rounded-lg border bg-card px-2.5 py-1.5 text-[11px] transition-colors ${tone.button}`}
                    >
                      {action.buttonLabel}
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  )}
                  {action.buttonLabel === null && action.tone === "blue" && workflow.running && (
                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-sky-500" aria-hidden="true" />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
