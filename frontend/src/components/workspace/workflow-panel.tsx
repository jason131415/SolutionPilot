"use client";

import {
  Play,
  Loader2,
  CheckCircle2,
  XCircle,
  Clock,
  RotateCw,
} from "lucide-react";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { useProjectAccess } from "@/lib/project-access";
import type { WorkflowStepResult } from "@/lib/types";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/** 全链路步骤顺序与中文名。概览页的流水线摘要卡复用同一份定义，避免两处各写一遍。 */
export const WORKFLOW_STEP_ORDER = [
  "requirement",
  "clarification",
  "risks",
  "solution",
  "ai_design",
  "review",
  "poc",
  "delivery",
] as const;

export const WORKFLOW_STEP_LABELS: Record<string, string> = {
  requirement: "需求分析",
  clarification: "澄清问题",
  risks: "风险识别",
  solution: "方案蓝图",
  ai_design: "AI Design",
  review: "方案评审",
  poc: "PoC 设计",
  delivery: "交付计划",
};


/**
 * 运行台 = 纯执行器（Sprint 66 起）：全自动一键到底 + 单步重跑。
 * 原「逐步确认」模式退役——Confirm & Next 是零信息动作，真正的内容确认
 * （回答澄清/核对风险/确认需求）在专业页完成，开始工作页的待办清单按
 * data-readiness 的 *_pending 计数指路。
 */
export function WorkflowPanel({ projectId }: { projectId: string }) {
  const { canEdit } = useProjectAccess();
  const { running, overall, stepResults, runningStep, jobStatus, busy, handleRun, handleRerunStep } = useProjectRuntime().workflow;

  return (
    <Card className="rounded-xl" data-project-id={projectId}>
      <CardHeader className="px-4 py-3">
        <CardTitle className="text-[13px] font-semibold">
          全链路方案生成流水线
        </CardTitle>
        <CardDescription className="text-[11.5px]">
          按顺序生成：需求分析 → 澄清问题 → 风险评估 → 方案蓝图 → AI 设计 → 方案评审 → PoC 验证 → 交付计划，支持按需单步重跑
        </CardDescription>
      </CardHeader>
      <CardContent className="px-4 pb-4">
        <div className="mb-2 flex justify-end">
          <Button
            size="sm"
            className="h-7 gap-1.5 text-[12px]"
            onClick={handleRun}
            disabled={!canEdit || busy}
          >
            {running ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            {running ? "运行中…" : "运行全链路"}
          </Button>
        </div>
        {running && (
          <div className="mb-2 flex items-center gap-2 rounded-lg border border-sky-300/60 bg-sky-50 px-3 py-2 text-[12px] text-sky-700 dark:border-sky-700/60 dark:bg-sky-900/20 dark:text-sky-300">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {jobStatus
              ? `后台执行中（${jobStatus.progress}%）：${jobStatus.message}`
              : "已提交后台任务，正在顺序执行全链路（需求 → 澄清 → 风险 → 方案 → AI Design → 评审 → PoC → 交付）…"}
          </div>
        )}
        <StepGrid
          stepResults={stepResults}
          runningStep={runningStep}
          busy={busy}
          onRerun={handleRerunStep}
          autoRunning={running}
        />
        <p className="mt-2 text-[11px] text-muted-foreground">
          {overall
            ? `上次全流程：${overall === "completed" ? "步骤执行完成（业务门禁与正式交付资格请另行核验）" : "partial（部分步骤失败，已隔离）"} · `
            : ""}
          单步重跑只执行所选步骤；重复运行幂等（需求/方案按标题去重，不产生重复数据）
        </p>
      </CardContent>
    </Card>
  );
}

function StepGrid({
  stepResults,
  runningStep,
  busy,
  onRerun,
  autoRunning,
}: {
  stepResults: Record<string, WorkflowStepResult>;
  runningStep?: string | null;
  busy: boolean;
  onRerun?: (step: string) => void;
  autoRunning?: boolean;
}) {
  const { canEdit } = useProjectAccess();
  return (
    <div className="grid gap-1.5 sm:grid-cols-2">
      {WORKFLOW_STEP_ORDER.map((step) => {
        const info = stepResults[step];
        const isStepRunning = runningStep === step;
        return (
          <div
            key={step}
            className="flex items-center gap-2 rounded-lg border bg-muted/20 px-2.5 py-1.5"
          >
            {isStepRunning ? (
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-indigo-500" />
            ) : info?.status === "ok" ? (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
            ) : info?.status === "error" ? (
              <XCircle className="h-3.5 w-3.5 shrink-0 text-red-500" />
            ) : (
              <Clock className="h-3.5 w-3.5 shrink-0 text-muted-foreground/50" />
            )}
            <span className="w-[64px] shrink-0 text-[11.5px] font-medium">
              {WORKFLOW_STEP_LABELS[step]}
            </span>
            <span className="min-w-0 flex-1 truncate text-[11.5px] text-muted-foreground">
              {isStepRunning
                ? "重跑中…"
                : info
                  ? info.detail
                  : autoRunning
                    ? "等待中…"
                    : "未运行"}
            </span>
            {info && !isStepRunning && (
              <span className="flex shrink-0 items-center gap-1 text-[10.5px] text-muted-foreground">
                <Clock className="h-3 w-3" />
                {(info.elapsed_ms / 1000).toFixed(1)}s
              </span>
            )}
            {onRerun && (
              <button
                type="button"
                title={`单独重跑：${WORKFLOW_STEP_LABELS[step]}`}
                disabled={!canEdit || busy}
                onClick={() => onRerun(step)}
                className="shrink-0 rounded p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
              >
                {isStepRunning ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <RotateCw className="h-3 w-3" />
                )}
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
