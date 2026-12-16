"use client";

import { Activity, Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import type { AgentRunStatus } from "@/lib/types";

const AGENT_NAME_LABELS: Record<string, string> = {
  requirement: "Requirement Agent",
  clarification: "Clarification Agent",
  solution: "Solution Architect Agent",
  review: "Solution Reviewer Agent",
};

const STATUS_LABELS: Record<AgentRunStatus, string> = {
  success: "LLM 成功",
  fallback: "规则引擎回退",
  failed: "失败",
  running: "运行中",
  aborted: "已取消",
};

function formatTime(iso: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

/** 项目概览·最近动态：真实展示最近 5 条 AI Agent 运行审计。 */
export function RecentActivityCard({ projectId }: { projectId: string }) {
  const { data: runs, error, loading, reload } = useAsyncData(
    () => api.listAgentRuns(projectId),
    [projectId],
    { errorMessage: "最近动态加载失败" },
  );

  const recent = (runs ?? []).slice(0, 5);

  return (
    <Card className="h-full rounded-xl">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-[15px]">
          <Activity className="h-4 w-4 text-muted-foreground" />
          最近动态
        </CardTitle>
        <CardDescription>最近 5 条 AI Agent 执行审计（完整记录见 AI 执行页签）</CardDescription>
      </CardHeader>
      <CardContent className="text-[13px] text-muted-foreground">
        {error ? (
          <AsyncError error={error} onRetry={reload} compact />
        ) : loading ? (
          <div className="flex items-center gap-2 py-3">
            <Loader2 className="h-4 w-4 animate-spin" />
            正在加载动态…
          </div>
        ) : recent.length === 0 ? (
          <p>暂无执行记录——运行流水线或单 Agent 后在此展示。</p>
        ) : (
          <ul className="space-y-1.5">
            {recent.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-2">
                <span className="text-[12.5px] font-medium text-foreground">
                  {AGENT_NAME_LABELS[run.agent_name] ?? run.agent_name}
                </span>
                <Badge
                  variant="outline"
                  className={
                    run.status === "success"
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-400"
                      : run.status === "failed"
                        ? "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
                        : ""
                  }
                >
                  {STATUS_LABELS[run.status] ?? run.status}
                </Badge>
                <span className="ml-auto text-[11.5px]">{formatTime(run.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
