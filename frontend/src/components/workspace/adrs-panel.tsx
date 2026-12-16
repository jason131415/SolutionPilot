"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  FileText,
  Loader2,
  Network,
  Plus,
  Trash2,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import type { ArchitectureDecision, TraceabilityResponse } from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";

interface ADRsPanelProps {
  projectId: string;
}

const STATUS_STYLES: Record<string, string> = {
  proposed: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  accepted: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
  superseded: "bg-gray-100 text-gray-500 border-gray-200 dark:bg-gray-800 dark:text-gray-400 dark:border-gray-700",
};

const STATUS_LABELS: Record<string, string> = {
  proposed: "建议",
  accepted: "已采纳",
  superseded: "已替代",
};

const LAYERS: { key: keyof TraceabilityResponse; label: string; hint: string }[] = [
  { key: "requirements", label: "Requirements", hint: "RQ-xxx" },
  { key: "components", label: "方案组件", hint: "组件名" },
  { key: "adrs", label: "ADRs", hint: "ADR-xxx" },
  { key: "poc_test_cases", label: "PoC Test Cases", hint: "POC-TC-xxx" },
  { key: "wbs", label: "Delivery WBS", hint: "WBS-xxx" },
];

export function ADRsPanel({ projectId }: ADRsPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: adrs,
    error: loadError,
    loading,
    reload,
  } = useAsyncData(() => api.listAdrs(projectId), [projectId], {
    errorMessage: "ADR 加载失败",
  });
  const [generating, setGenerating] = useState(false);
  const [selected, setSelected] = useState<ArchitectureDecision | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [trace, setTrace] = useState<TraceabilityResponse | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  async function handleGenerate() {
    setGenerating(true);
    try {
      const created = await api.generateAdrs(projectId);
      toast.success(`ADR 生成完成（新增 ${created.length} 条）`);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  async function handleAccept(adr: ArchitectureDecision) {
    try {
      const updated = await api.acceptAdr(projectId, adr.id);
      toast.success(`${updated.code} 已接受`);
      setSelected(updated);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "采纳失败");
    }
  }

  async function handleDelete(adr: ArchitectureDecision) {
    if (deletingId === adr.id) return;
    setDeletingId(adr.id);
    try {
      await api.deleteAdr(projectId, adr.id);
      toast.success(`${adr.code} 已删除`);
      if (selected?.id === adr.id) setSelected(null);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeletingId(null);
    }
  }

  async function toggleTrace() {
    if (trace) {
      setTrace(null);
      return;
    }
    setTraceLoading(true);
    try {
      const data = await api.getTraceability(projectId);
      setTrace(data);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "追溯数据加载失败");
    } finally {
      setTraceLoading(false);
    }
  }

  const chainStats = useMemo(() => {
    if (!trace) return null;
    const linkCount = (nodes: { related: string[] }[]) =>
      nodes.reduce((acc, n) => acc + n.related.length, 0);
    return {
      rq: trace.requirements.length,
      comp: trace.components.length,
      adr: trace.adrs.length,
      tc: trace.poc_test_cases.length,
      wbs: trace.wbs.length,
      links:
        linkCount(trace.requirements) +
        linkCount(trace.components) +
        linkCount(trace.adrs) +
        linkCount(trace.poc_test_cases) +
        linkCount(trace.wbs),
    };
  }, [trace]);

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载 ADR…
      </div>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as "暂无 ADR" + generate CTA
  if (loadError && !adrs) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          架构决策记录（ADR）— 记录关键技术选型与权衡，可关联架构组件并追踪采纳状态。
        </p>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={toggleTrace} disabled={traceLoading}>
            {traceLoading ? (
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : trace ? (
              <XCircle className="mr-1.5 h-3.5 w-3.5" />
            ) : (
              <Network className="mr-1.5 h-3.5 w-3.5" />
            )}
            {trace ? "关闭追溯视图" : "需求追溯全链路"}
          </Button>
          <Button size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? (
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : (
              <Plus className="mr-1.5 h-3.5 w-3.5" />
            )}
            生成 ADR
          </Button>
        </div>
      </div>

      {trace && chainStats && (
        <Card className="rounded-xl">
          <CardContent className="px-4 py-3">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]">
              <span className="font-semibold">全链 Traceability：</span>
              <span>
                RQ×{chainStats.rq} → SC×{chainStats.comp} → ADR×{chainStats.adr} → TC×
                {chainStats.tc} → WBS×{chainStats.wbs}，共 {chainStats.links} 条关联
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1 text-[11.5px]">
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">RQ-001</code>
              <span className="text-muted-foreground">→</span>
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">SC</code>
              <span className="text-muted-foreground">→</span>
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">ADR-001</code>
              <span className="text-muted-foreground">→</span>
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">POC-TC</code>
              <span className="text-muted-foreground">→</span>
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">WBS</code>
              <span className="ml-1 text-muted-foreground">（全链路示例）</span>
            </div>
            <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-5">
              {LAYERS.map((layer) => {
                const nodes = trace[layer.key];
                return (
                  <div key={layer.key} className="rounded-lg border bg-muted/20 p-2.5">
                    <p className="mb-1.5 text-[11.5px] font-semibold">
                      {layer.label} <span className="font-normal text-muted-foreground">({layer.hint})</span>
                    </p>
                    {nodes.length === 0 ? (
                      <p className="text-[11px] text-muted-foreground">—</p>
                    ) : (
                      <ul className="space-y-1">
                        {nodes.slice(0, 8).map((n) => (
                          <li key={`${layer.key}-${n.code}`} className="text-[11.5px] leading-snug">
                            <code className="font-mono text-[10.5px]">{n.code}</code>{" "}
                            <span className="text-muted-foreground">{n.title}</span>
                            {n.related.length > 0 && (
                              <span className="text-[10.5px] text-primary/80">
                                {" "}
                                ← {n.related.slice(0, 3).join(", ")}
                                {n.related.length > 3 ? "…" : ""}
                              </span>
                            )}
                          </li>
                        ))}
                        {nodes.length > 8 && (
                          <li className="text-[10.5px] text-muted-foreground">另有 {nodes.length - 8} 条…</li>
                        )}
                      </ul>
                    )}
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
        <Card className="rounded-xl self-start">
          <CardHeader className="px-4 py-2.5">
            <CardTitle className="text-[13px] font-semibold">ADRs（{(adrs ?? []).length}）</CardTitle>
          </CardHeader>
          <CardContent className="px-2 pb-2">
            {(adrs ?? []).length === 0 ? (
              <p className="px-2 py-4 text-center text-[12.5px] text-muted-foreground">
                暂无 ADR（生成 ADR 从 AI Design 生成）
              </p>
            ) : (
              <ul className="space-y-1">
                {(adrs ?? []).map((a) => (
                  <li key={a.id}>
                    <div
                      className={`group flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-muted/50 ${
                        selected?.id === a.id ? "bg-muted/60" : ""
                      }`}
                      onClick={() => setSelected(a)}
                    >
                      <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <code className="font-mono text-[11px] font-medium">{a.code}</code>
                          <Badge variant="outline" className={`px-1.5 py-0 text-[10px] ${STATUS_STYLES[a.status] ?? ""}`}>
                            {STATUS_LABELS[a.status] ?? a.status}
                          </Badge>
                        </div>
                        <p className="truncate text-[12px]">{a.title}</p>
                      </div>
                      <button
                        className="rounded p-1 text-muted-foreground opacity-0 hover:text-destructive group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDelete(a);
                        }}
                        disabled={!canEdit || deletingId === a.id}
                        aria-label={`删除 ${a.code} ${a.title}`}
                      >
                        {deletingId === a.id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Trash2 className="h-3 w-3" />
                        )}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card className="rounded-xl">
          <CardHeader className="px-4 py-2.5">
            <CardTitle className="flex items-center gap-2 text-[13px] font-semibold">
              {selected ? (
                <>
                  <code className="font-mono">{selected.code}</code> {selected.title}
                  <Badge variant="outline" className={STATUS_STYLES[selected.status] ?? ""}>
                    {STATUS_LABELS[selected.status] ?? selected.status}
                  </Badge>
                </>
              ) : (
                "架构决策详情"
              )}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 px-4 pb-4">
            {selected ? (
              <>
                <Section label="上下文" value={selected.context} />
                <Section label="决策" value={selected.decision} accent />
                {selected.alternatives.length > 0 && (
                  <div>
                    <p className="mb-1 text-[12px] font-medium text-muted-foreground">备选方案</p>
                    <ul className="list-inside list-disc space-y-0.5 text-[12.5px]">
                      {selected.alternatives.map((alt, i) => (
                        <li key={i}>{alt}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <Section label="理由" value={selected.reason} />
                {selected.impact.length > 0 && (
                  <div>
                    <p className="mb-1 text-[12px] font-medium text-muted-foreground">影响</p>
                    <ul className="list-inside list-disc space-y-0.5 text-[12.5px]">
                      {selected.impact.map((imp, i) => (
                        <li key={i}>{imp}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {selected.status === "proposed" && (
                    <Button size="sm" onClick={() => handleAccept(selected)} disabled={!canEdit}>
                      <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" />
                      采纳 ADR
                    </Button>
                  )}
                  <Button size="sm" variant="outline" onClick={() => handleDelete(selected)} disabled={!canEdit}>
                    <Trash2 className="mr-1.5 h-3.5 w-3.5" />删除</Button>
                </div>
              </>
            ) : (
              <p className="py-10 text-center text-[13px] text-muted-foreground">
                选择左侧 ADR 查看 context / decision / alternatives / reason / impact
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Section({ label, value, accent }: { label: string; value: string | null; accent?: boolean }) {
  return (
    <div>
      <p className="mb-1 text-[12px] font-medium text-muted-foreground">{label}</p>
      <p className={`rounded-lg border bg-muted/20 p-2.5 text-[12.5px] leading-relaxed ${accent ? "border-primary/30" : ""}`}>
        {value || "—"}
      </p>
    </div>
  );
}
