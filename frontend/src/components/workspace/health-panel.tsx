"use client";

import { useEffect } from "react";
import { BadgeCheck, CircleSlash2, Loader2, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { HealthDimension } from "@/lib/types";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";

interface HealthPanelProps {
  projectId: string;
}

export const HEALTH_LEVEL_STYLE: Record<string, string> = {
  健康: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
  良好: "bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-900/20 dark:text-sky-400 dark:border-sky-700/60",
  待改进:
    "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  风险: "bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-400 dark:border-red-700/60",
};

const RING_COLOR: Record<string, string> = {
  健康: "#10b981",
  良好: "#0ea5e9",
  待改进: "#f59e0b",
  风险: "#ef4444",
};

const DIM_COLOR: Record<string, string> = {
  ok: "bg-emerald-500",
  warn: "bg-amber-500",
  danger: "bg-red-500",
};

export function HealthPanel({ projectId }: HealthPanelProps) {
  const { data: health, error, loading, reload } = useAsyncData(
    () => api.getProjectHealth(projectId),
    [projectId],
  );

  useEffect(() => {
    if (error) toast.error(error);
  }, [error]);

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在计算项目健康度…
      </div>
    );
  }

  // Sprint 49 (P0-5): a failed health computation used to render as
  // "健康度不可用" — indistinguishable from "no data". Error + retry instead.
  if (error && !health) {
    return <AsyncError error={error} onRetry={reload} />;
  }

  if (!health) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-14 text-center">
        <CircleSlash2 className="mb-2 h-9 w-9 text-muted-foreground/50" />
        <p className="text-sm font-medium">健康度不可用</p>
        <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
          项目健康度由需求确认率 / 澄清闭环率 / 风险管控 / 交付就绪 / 文档完整度加权计算。
        </p>
      </div>
    );
  }

  const ringColor = RING_COLOR[health.level] ?? "#0ea5e9";
  const r = 52;
  const circumference = 2 * Math.PI * r;
  const offset = circumference * (1 - health.score / 100);

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
        {/* Score ring + level */}
        <Card className="rounded-xl">
          <CardContent className="flex flex-col items-center px-4 py-5">
            <div className="relative h-[132px] w-[132px]">
              <svg viewBox="0 0 132 132" className="h-full w-full -rotate-90">
                <circle cx="66" cy="66" r={r} fill="none" strokeWidth="10" className="stroke-muted" />
                <circle
                  cx="66"
                  cy="66"
                  r={r}
                  fill="none"
                  stroke={ringColor}
                  strokeWidth="10"
                  strokeLinecap="round"
                  strokeDasharray={circumference}
                  strokeDashoffset={offset}
                />
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-[30px] font-semibold tabular-nums leading-none">{health.score}</span>
                <span className="mt-0.5 text-[11px] text-muted-foreground">/ 100</span>
              </div>
            </div>
            <Badge variant="outline" className={"mt-3 " + (HEALTH_LEVEL_STYLE[health.level] ?? "")}>
              {health.level}
            </Badge>
            <p className="mt-2 text-center text-[11.5px] text-muted-foreground">
              加权维度：需求 25% · 澄清 15% · 风险 20% · 交付 20% · 文档 20%
            </p>
          </CardContent>
        </Card>

        {/* Gate */}
        <Card className="rounded-xl">
          <CardContent className="px-4 py-5">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-muted-foreground" />
              <h3 className="text-[14px] font-semibold">发布门禁</h3>
            </div>
            {health.gate.passed ? (
              <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-3 text-[13px] font-medium text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-400">
                <BadgeCheck className="h-4 w-4" />
                门禁已通过，项目可进入发布
              </div>
            ) : (
              <div className="mt-3 rounded-xl border border-red-200 bg-red-50/70 px-3.5 py-3 dark:border-red-800 dark:bg-red-950/30">
                <p className="text-[12.5px] font-medium text-red-700 dark:text-red-400">
                  门禁未通过，{health.gate.blocked_by.length} 项待解决
                </p>
                <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[12.5px] text-red-700/90 dark:text-red-400/90">
                  {health.gate.blocked_by.map((b) => (
                    <li key={b}>{b}</li>
                  ))}
                </ul>
              </div>
            )}
            <p className="mt-3 text-[11.5px] leading-relaxed text-muted-foreground">
              门禁条件：需求全部确认 · 澄清全部闭环 · 无未缓解 Critical 风险 · 交付计划已确认 ·
              文档 ≥ 6/8 类已核验。
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Dimensions */}
      <Card className="rounded-xl">
        <CardContent className="space-y-3 px-4 py-4">
          <h3 className="text-[14px] font-semibold">健康度维度</h3>
          {health.dimensions.map((d: HealthDimension) => (
            <div key={d.key} className="flex items-center gap-3">
              <div className="w-28 shrink-0">
                <p className="text-[12.5px] font-medium leading-tight">{d.label}</p>
                <p className="text-[10.5px] text-muted-foreground">权重 {d.weight}%</p>
              </div>
              <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted">
                <div
                  className={"h-full rounded-full " + (DIM_COLOR[d.status] ?? "bg-muted-foreground")}
                  style={{ width: `${Math.max(d.score, 2)}%` }}
                />
              </div>
              <div className="w-14 shrink-0 text-right">
                <p className="text-[13px] font-semibold tabular-nums">{d.score}</p>
              </div>
              <p className="hidden w-44 shrink-0 truncate text-[11.5px] text-muted-foreground md:block" title={d.detail}>
                {d.detail}
              </p>
              <div className="w-16 shrink-0 text-right">
                {d.blocking ? (
                  <Badge variant="outline" className="border-red-300 bg-red-50 px-1.5 py-0 text-[10px] font-medium text-red-600 dark:border-red-800 dark:bg-red-950/40 dark:text-red-400">
                    阻断门禁
                  </Badge>
                ) : (
                  <Badge variant="outline" className="border-transparent px-1.5 py-0 text-[10px] text-muted-foreground/60">
                    达标
                  </Badge>
                )}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
