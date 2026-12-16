"use client";

import { useEffect, useState } from "react";
import { BarChart3, Loader2, Play, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import type { AgentEvaluation } from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";

interface EvaluationPanelProps {
  projectId: string;
}

const METRICS: { key: keyof AgentEvaluation["metrics"]; label: string; hint: string }[] = [
  { key: "schema_validity", label: "Schema Validity", hint: "结构化输出通过率" },
  { key: "requirement_recall", label: "Requirement Recall", hint: "gold 需求覆盖" },
  { key: "duplicate_rate", label: "Duplicate Rate", hint: "重复提取率（越低越好）" },
  { key: "hallucination_rate", label: "Hallucination Rate", hint: "无输入依据（越低越好）" },
  { key: "clarification_relevance", label: "Clarification Relevance", hint: "澄清问题相关性" },
  { key: "reviewer_finding_quality", label: "Reviewer Finding Quality", hint: "评审发现质量" },
];

const FIXTURE_LABELS: Record<string, string> = {
  simple_ai_assistant: "Simple AI Assistant（基线）",
  enterprise_rfp: "Enterprise RFP（招标书）",
  incomplete_requirement: "Incomplete Requirement（信息缺失）",
  conflicting_requirement: "Conflicting Requirement（需求冲突）",
};

export function EvaluationPanel({ projectId }: EvaluationPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: fixturesData,
    error: loadError,
    reload,
  } = useAsyncData(() => api.listEvaluationFixtures(projectId), [projectId], {
    errorMessage: "评测用例加载失败",
  });
  const fixtures = fixturesData ?? [];
  const [fixture, setFixture] = useState("simple_ai_assistant");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<AgentEvaluation | null>(null);

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  // Sprint 49 (P0-5): failed fixture load must not render as an empty
  // fixture list with a working "run evaluation" button
  if (loadError && !fixturesData) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  async function run() {
    setRunning(true);
    try {
      const data = await api.evaluateAgents(projectId, fixture);
      setResult(data);
      toast.success(`评估完成：fixture=${fixture}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "评测失败");
    } finally {
      setRunning(false);
    }
  }

  return (
    <Card className="rounded-xl">
      <CardContent className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-1.5 text-[13px] font-semibold">
            <BarChart3 className="h-3.5 w-3.5" />
            质量基准评测（内置参考集）
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Select value={fixture} onValueChange={(v) => v && setFixture(v)}>
              <SelectTrigger className="h-8 w-[240px] text-[12px]">
                <SelectValue placeholder="选择 fixture" />
              </SelectTrigger>
              <SelectContent>
                {fixtures.map((f) => (
                  <SelectItem key={f} value={f} className="text-[12px]">
                    {FIXTURE_LABELS[f] ?? f}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button size="sm" onClick={run} disabled={!canEdit || running}>
              {running ? (
                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="mr-1.5 h-3.5 w-3.5" />
              )}
              运行评测
            </Button>
          </div>
        </div>

        {!result && (
          <p className="text-[12px] text-muted-foreground">
            运行 Requirement / Clarification / Review 三个 Agent，对照 gold fixtures 计算指标（未配置
            对照内置参考样本评估提取与方案质量（未配置大模型时使用规则引擎）。
          </p>
        )}

        {result && (
          <>
            <div className="grid gap-3 lg:grid-cols-[290px_1fr]">
              <MetricsRadar metrics={result.metrics} />
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                {METRICS.map((m) => {
                const v = result.metrics[m.key];
                const good = m.key.includes("rate") && m.key !== "schema_validity"
                  ? v <= 5
                  : v >= 60;
                return (
                  <div key={m.key} className="rounded-lg border bg-muted/20 px-3 py-2">
                    <p className="text-[11px] text-muted-foreground">{m.label}</p>
                    <p className={`mt-0.5 text-lg font-semibold ${good ? "text-emerald-600" : "text-amber-600"}`}>
                      {Number(v).toFixed(1)}
                      <span className="text-[11px] font-normal text-muted-foreground"> / 100</span>
                    </p>
                    <p className="text-[10.5px] text-muted-foreground">{m.hint}</p>
                  </div>
                );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted-foreground">
              <Badge variant="outline">gold: RQ×{result.gold_counts.requirements}</Badge>
              <Badge variant="outline">CL×{result.gold_counts.clarifications}</Badge>
              <Badge variant="outline">Risk×{result.gold_counts.risks}</Badge>
              <span>
                3 个 AgentRun 已记录（requirement / clarification / review）
              </span>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              <DetailBlock
                title={`Requirements（${result.detail.requirements.length}）`}
                items={result.detail.requirements.map((r) => ({
                  text: r.title,
                  state: r.in_gold ? "gold" : r.has_evidence ? "extra" : "halluc",
                }))}
              />
              <DetailBlock
                title={`Clarifications（${result.detail.clarifications.length}）`}
                items={result.detail.clarifications.map((c) => ({
                  text: c.question,
                  state: c.relevant ? "gold" : "low",
                }))}
              />
              <DetailBlock
                title={`Review Findings（${result.detail.review_findings.length}）`}
                items={result.detail.review_findings.map((f) => ({
                  text: `[${f.severity}] ${f.title}`,
                  state: f.hit_gold_risk ? "gold" : "extra",
                }))}
              />
            </div>
          </>
        )}

        {result && (
          <Button size="sm" variant="outline" onClick={() => setResult(null)}>
            <RotateCcw className="mr-1.5 h-3.5 w-3.5" />
            收起结果
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function MetricsRadar({ metrics }: { metrics: AgentEvaluation["metrics"] }) {
  const items = [
    { label: "结构", value: metrics.schema_validity },
    { label: "召回", value: metrics.requirement_recall },
    { label: "低重复", value: 100 - metrics.duplicate_rate },
    { label: "低幻觉", value: 100 - metrics.hallucination_rate },
    { label: "相关", value: metrics.clarification_relevance },
    { label: "发现", value: metrics.reviewer_finding_quality },
  ];
  const n = items.length;
  const cx = 150;
  const cy = 128;
  const R = 80;
  const pt = (i: number, r: number): [number, number] => {
    const a = (Math.PI * 2 * i) / n - Math.PI / 2;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  };
  const poly = (r: number) => items.map((_, i) => pt(i, r).join(",")).join(" ");
  const dataPts = items.map((it, i) => {
    const v = Math.max(0, Math.min(100, it.value));
    return { i, v, p: pt(i, (R * v) / 100) };
  });
  return (
    <div className="flex flex-col items-center">
      <svg
        viewBox="0 0 300 256"
        className="h-auto w-full max-w-[290px]"
        role="img"
        aria-label="六项评估指标雷达图（重复率与幻觉率换算为 100-指标，越高越好）"
      >
        {[20, 40, 60, 80].map((pct) => (
          <polygon
            key={pct}
            points={poly((R * pct) / 100)}
            fill="none"
            stroke="oklch(1 0 0 / 12%)"
            strokeWidth="1"
          />
        ))}
        {items.map((_, i) => {
          const [x, y] = pt(i, R);
          return (
            <line
              key={`ax-${i}`}
              x1={cx}
              y1={cy}
              x2={x}
              y2={y}
              stroke="oklch(1 0 0 / 12%)"
              strokeWidth="1"
            />
          );
        })}
        <polygon
          points={dataPts.map((d) => d.p.join(",")).join(" ")}
          fill="rgba(94,200,255,0.18)"
          stroke="#38BDF8"
          strokeWidth="1.5"
        />
        {dataPts.map((d) => (
          <circle key={`dot-${d.i}`} cx={d.p[0]} cy={d.p[1]} r="2.5" fill="#38BDF8" />
        ))}
        {items.map((it, i) => {
          const [x, y] = pt(i, R + 18);
          return (
            <text
              key={`lb-${i}`}
              x={x}
              y={y}
              textAnchor="middle"
              dominantBaseline="middle"
              fontSize="11"
              fill="oklch(0.78 0.02 250)"
            >
              {it.label}
            </text>
          );
        })}
        {dataPts.map((d) => (
          <text
            key={`vl-${d.i}`}
            x={d.p[0]}
            y={d.p[1] - 7}
            textAnchor="middle"
            fontSize="9.5"
            fill="oklch(0.97 0.008 250)"
            fontWeight="600"
          >
            {Number(d.v).toFixed(0)}
          </text>
        ))}
      </svg>
      <p className="text-[10.5px] text-muted-foreground">
        重复率 / 幻觉率已换算为 100−指标（越高越好）
      </p>
    </div>
  );
}

function DetailBlock({
  title,
  items,
}: {
  title: string;
  items: { text: string; state: string }[];
}) {
  return (
    <div className="rounded-lg border p-2.5">
      <p className="mb-1.5 text-[11.5px] font-semibold text-muted-foreground">{title}</p>
      {items.length === 0 ? (
        <p className="text-[11.5px] text-muted-foreground">—</p>
      ) : (
        <ul className="space-y-1">
          {items.map((it, i) => (
            <li key={i} className="flex items-start gap-1.5 text-[11.5px] leading-snug">
              <span
                className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                  it.state === "gold"
                    ? "bg-emerald-500"
                    : it.state === "halluc" || it.state === "low"
                      ? "bg-red-400"
                      : "bg-amber-400"
                }`}
              />
              <span className="line-clamp-2">{it.text}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
