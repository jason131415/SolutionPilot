"use client";

import { ArrowRight, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { DataReadiness } from "@/lib/types";
import { useAsyncData } from "@/lib/use-async-data";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import {
  WORKFLOW_STEP_LABELS,
  WORKFLOW_STEP_ORDER,
} from "@/components/workspace/workflow-panel";

// 各流水线环节对应的 data-readiness 计数字段（排除 string 型的 project_id）。
// solution 特判：blueprint 或 components 任一在场即算就绪。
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

interface WorkflowSummaryCardProps {
  projectId: string;
  /** 跳到「开始工作」第 2 步（运行与审核）——完整操作台在那里。 */
  onOpenRunner: () => void;
}

/**
 * 概览页摘要卡：Sprint 64c 起改为「数据视角」——回答的不是"某次流水线跑到哪了"，
 * 而是"这个项目每个环节有没有产出数据"（绿 = 已有数据 / 灰 = 暂无）。
 * 数据可以逐面板生产、不必经过流水线，所以运行状态降级为第二行小字提示。
 * 数据源 GET /projects/{id}/data-readiness；流水线任务结束会派发
 * sp:project-updated（见 project-runtime），useAsyncData 依此自动刷新。
 */
export function WorkflowSummaryCard({ projectId, onOpenRunner }: WorkflowSummaryCardProps) {
  const { running, jobStatus } = useProjectRuntime().workflow;
  const readiness = useAsyncData(() => api.getDataReadiness(projectId), [projectId]);
  const data = readiness.data;

  const stepReady = (step: string): boolean => {
    if (!data) return false;
    if (step === "solution") return data.blueprint > 0 || data.components > 0;
    const field = READINESS_FIELD[step];
    return field !== undefined && (data[field] ?? 0) > 0;
  };

  // title 里的计数明细（solution 报蓝图/组件两个数）。
  const stepCountText = (step: string): string => {
    if (!data) return "";
    if (step === "solution") return `蓝图 ${data.blueprint} · 组件 ${data.components}`;
    const field = READINESS_FIELD[step];
    return field ? `${data[field] ?? 0} 条` : "";
  };

  const readyCount = data ? WORKFLOW_STEP_ORDER.filter(stepReady).length : 0;
  const missingLabels = data
    ? WORKFLOW_STEP_ORDER.filter((s) => !stepReady(s)).map((s) => WORKFLOW_STEP_LABELS[s] ?? s)
    : [];

  let statusText: string;
  if (!data) {
    statusText = readiness.error ? "数据就绪状态获取失败" : "正在统计数据…";
  } else if (readyCount === WORKFLOW_STEP_ORDER.length) {
    statusText = "8 类数据已就绪";
  } else if (readyCount === 0) {
    statusText = "暂无数据——从需求分析开始";
  } else {
    const shown = missingLabels.slice(0, 2).join("、");
    const rest = missingLabels.length > 2 ? ` 等 ${missingLabels.length} 项` : "";
    statusText = `数据就绪 ${readyCount}/8 · 缺：${shown}${rest}`;
  }

  // 运行状态降级为第二行提示（与数据是否就绪解耦）。
  const runHint: string | null = running
    ? jobStatus
      ? `流水线运行中 ${jobStatus.progress}% · ${jobStatus.message}`
      : "流水线运行中…"
    : null;

  return (
    <Card className="rounded-xl" data-workflow-summary={projectId}>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0 px-4 py-2.5">
        <CardTitle className="text-[13px] font-semibold">全链路流水线</CardTitle>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-muted-foreground hover:text-foreground"
          onClick={onOpenRunner}
        >
          去运行
          <ArrowRight className="ml-1 h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </CardHeader>
      <CardContent className="px-4 pb-4">
        <div className="flex items-center gap-3">
          <div
            className="flex shrink-0 items-center gap-1"
            role="img"
            aria-label={`数据就绪：8 类中 ${readyCount} 类已有数据`}
          >
            {WORKFLOW_STEP_ORDER.map((step) => {
              const ready = stepReady(step);
              const label = WORKFLOW_STEP_LABELS[step] ?? step;
              return (
                <span
                  key={step}
                  title={`${label}：${ready ? `数据已就绪 · ${stepCountText(step)}` : "暂无数据"}`}
                  className={`h-1.5 w-6 rounded-full ${ready ? "bg-emerald-500" : "bg-muted-foreground/25"}`}
                />
              );
            })}
          </div>
          <span className="min-w-0 flex-1 truncate text-[12.5px] text-muted-foreground" title={statusText}>
            {statusText}
          </span>
        </div>
        {runHint && (
          <p className="mt-1.5 flex items-center gap-1.5 truncate text-[11.5px] text-muted-foreground/80" title={runHint}>
            {running && (
              <Loader2 className="h-3 w-3 shrink-0 animate-spin text-sky-500" aria-hidden="true" />
            )}
            <span className="truncate">{runHint}</span>
          </p>
        )}
      </CardContent>
    </Card>
  );
}
