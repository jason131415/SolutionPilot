"use client";

import { CheckCircle2, GitCompareArrows, TriangleAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";

interface TemplateDiffCardProps {
  projectId: string;
}

const BLUEPRINT_LABELS: Record<string, string> = {
  business_goal: "业务目标",
  scope: "范围",
  ai_approach: "AI 方案",
  architecture: "架构",
  integration: "集成",
  data_flow: "数据流",
  data_security: "数据安全",
  evaluation: "评估",
  deployment: "部署",
  operations: "运维",
};

const AI_LABELS: Record<string, string> = {
  model: "模型选型",
  prompt: "Prompt",
  rag: "RAG",
  agent: "Agent",
  guardrail: "安全护栏",
  evaluation: "评测",
};

export function TemplateDiffCard({ projectId }: TemplateDiffCardProps) {
  const { data: diff, error } = useAsyncData(
    () => api.getTemplateDiff(projectId),
    [projectId],
    { errorMessage: "差异对比失败" },
  );

  if (error) return null;

  if (!diff) {
    return (
      <Card className="rounded-xl">
        <CardContent className="space-y-3 p-5">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-3 w-full" />
        </CardContent>
      </Card>
    );
  }

  const pct = Math.round(diff.completion * 100);
  const sections: { label: string; detail: string; ok: boolean }[] = [
    {
      label: "需求",
      detail: `${diff.requirements.matched}/${diff.requirements.template_count} 条继承${
        diff.requirements.missing.length
          ? ` · 缺 ${diff.requirements.missing.length} 条`
          : ""
      }`,
      ok: diff.requirements.missing.length === 0,
    },
    {
      label: "组件",
      detail: `${diff.components.matched}/${diff.components.template_count} 个继承${
        diff.components.missing.length
          ? ` · 缺 ${diff.components.missing.length} 个`
          : ""
      }`,
      ok: diff.components.missing.length === 0,
    },
    {
      label: "蓝图",
      detail: `${diff.blueprint.inherited}/${diff.blueprint.total} 节`,
      ok: diff.blueprint.missing_sections.length === 0,
    },
    {
      label: "AI Design",
      detail: `${diff.ai_design.inherited}/${diff.ai_design.total} 节`,
      ok: diff.ai_design.missing_sections.length === 0,
    },
  ];

  const missingReqs = diff.requirements.missing;
  const missingComps = diff.components.missing;
  const missingBp = diff.blueprint.missing_sections;
  const missingAi = diff.ai_design.missing_sections;
  const hasGaps =
    missingReqs.length + missingComps.length + missingBp.length + missingAi.length > 0;

  return (
    <Card className="rounded-xl">
      <CardHeader className="pb-3">
        <CardTitle className="flex flex-wrap items-center gap-2 text-[15px]">
          <GitCompareArrows className="h-4 w-4 text-muted-foreground" />
          模板继承
          <Badge variant="outline" className="px-2 py-0 text-[11px]">
            {diff.template_name} · v{diff.template_version}
          </Badge>
          <Badge
            variant={hasGaps ? "outline" : "secondary"}
            className={
              "px-2 py-0 text-[11px] " +
              (hasGaps
                ? "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400"
                : "")
            }
          >
            {hasGaps ? "存在缺口" : "已完整继承"}
          </Badge>
        </CardTitle>
        <CardDescription>
          与来源模板 {diff.template_name}（v{diff.template_version}）逐节对比
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div>
          <div className="flex items-center justify-between text-[12px] text-muted-foreground">
            <span>继承完成度</span>
            <span className="font-medium text-foreground">{pct}%</span>
          </div>
          <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-muted">
            <div
              className={
                "h-full rounded-full transition-all " +
                (hasGaps ? "bg-amber-500/70" : "bg-emerald-500/70")
              }
              style={{ width: `${pct}%` }}
            />
          </div>
        </div>

        <div className="grid gap-1.5 sm:grid-cols-2">
          {sections.map((s) => (
            <div
              key={s.label}
              className="flex items-center justify-between gap-2 rounded-md border bg-muted/30 px-3 py-2 text-[12px]"
            >
              <span className="font-medium">{s.label}</span>
              <span className="flex items-center gap-1.5 text-muted-foreground">
                {s.detail}
                {s.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                ) : (
                  <TriangleAlert className="h-3.5 w-3.5 text-amber-500" />
                )}
              </span>
            </div>
          ))}
        </div>

        {hasGaps && (
          <div className="space-y-1.5 rounded-md border border-amber-500/20 bg-amber-500/5 px-3 py-2 text-[12px]">
            <p className="font-medium text-amber-600 dark:text-amber-400">
              建议补全（模板已有、项目中缺失）：
            </p>
            {missingReqs.length > 0 && (
              <p>
                <span className="text-muted-foreground">需求：</span>
                {missingReqs.join("；")}
              </p>
            )}
            {missingComps.length > 0 && (
              <p>
                <span className="text-muted-foreground">组件：</span>
                {missingComps.join("；")}
              </p>
            )}
            {missingBp.length > 0 && (
              <p>
                <span className="text-muted-foreground">蓝图：</span>
                {missingBp.map((f) => BLUEPRINT_LABELS[f] ?? f).join("；")}
              </p>
            )}
            {missingAi.length > 0 && (
              <p>
                <span className="text-muted-foreground">AI Design：</span>
                {missingAi.map((f) => AI_LABELS[f] ?? f).join("；")}
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
