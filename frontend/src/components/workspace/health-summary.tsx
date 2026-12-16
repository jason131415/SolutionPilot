"use client";

import { ArrowRight, BadgeCheck, CircleSlash2, Loader2, ShieldAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { HEALTH_LEVEL_STYLE } from "@/components/workspace/health-panel";

interface HealthSummaryCardProps {
  projectId: string;
  onOpenDetail: () => void;
}

/**
 * 概览页用的健康度摘要：只给结论（分数 / 等级 / 门禁是否通过）+ 进入详情的入口。
 * 五维分解与门禁条件说明属于「健康度」模块的职责，此处不重复渲染。
 */
export function HealthSummaryCard({ projectId, onOpenDetail }: HealthSummaryCardProps) {
  const { data: health, error, loading, reload } = useAsyncData(
    () => api.getProjectHealth(projectId),
    [projectId],
  );

  return (
    <Card className="rounded-xl">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 space-y-0 px-4 py-2.5">
        <CardTitle className="text-[13px] font-semibold">项目健康度</CardTitle>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-muted-foreground hover:text-foreground"
          onClick={onOpenDetail}
        >
          查看详情
          <ArrowRight className="ml-1 h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </CardHeader>
      <CardContent className="px-4 pb-4">
        {loading ? (
          <div className="flex items-center gap-2 py-3 text-[13px] text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            正在计算项目健康度…
          </div>
        ) : error && !health ? (
          <AsyncError error={error} onRetry={reload} />
        ) : !health ? (
          <div className="flex items-center gap-2 py-3 text-[13px] text-muted-foreground">
            <CircleSlash2 className="h-4 w-4" aria-hidden="true" />
            健康度不可用
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <div className="flex items-center gap-2">
              <span className="text-[28px] font-semibold leading-none tabular-nums">{health.score}</span>
              <span className="text-[11px] text-muted-foreground">/ 100</span>
              <Badge variant="outline" className={HEALTH_LEVEL_STYLE[health.level] ?? ""}>
                {health.level}
              </Badge>
            </div>
            <div aria-hidden="true" className="hidden h-7 w-px bg-border sm:block" />
            {health.gate.passed ? (
              <span className="flex items-center gap-1.5 text-[12.5px] font-medium text-emerald-700 dark:text-emerald-400">
                <BadgeCheck className="h-4 w-4" aria-hidden="true" />
                发布门禁已通过
              </span>
            ) : (
              <span className="flex items-center gap-1.5 text-[12.5px] font-medium text-red-700 dark:text-red-400">
                <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                发布门禁：{health.gate.blocked_by.length} 项待解决
              </span>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
