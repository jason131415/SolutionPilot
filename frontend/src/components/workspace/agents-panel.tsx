"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Bot, Loader2, Play, Square, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { AsyncError } from "@/components/async-error";
import type { AgentRun } from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";
import { EvaluationPanel } from "@/components/workspace/evaluation-panel";

interface AgentsPanelProps {
  projectId: string;
}

const STATUS_STYLES: Record<string, string> = {
  success: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
  fallback: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  failed: "bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-400 dark:border-red-700/60",
  running: "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/20 dark:text-blue-400 dark:border-blue-700/60",
  aborted: "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-700/60",
};

const STATUS_LABELS: Record<string, string> = {
  success: "LLM 成功",
  fallback: "规则引擎回退",
  failed: "失败",
  running: "运行中",
  aborted: "已取消",
};

const STAGE_LABELS: Record<string, string> = {
  context: "加载上下文",
  llm: "LLM 生成",
  repair: "校验修复",
  persist: "写入需求",
  fallback: "规则引擎",
  done: "完成",
};

const AGENT_NAME_LABELS: Record<string, string> = {
  requirement: "Requirement Agent",
  clarification: "Clarification Agent",
  solution: "Solution Architect Agent",
  review: "Solution Reviewer Agent",
};

const RUN_STATUS_FILTERS = [
  { value: "all", label: "全部" },
  { value: "running", label: "运行中" },
  { value: "success", label: "LLM 成功" },
  { value: "fallback", label: "规则回退" },
  { value: "failed", label: "失败" },
  { value: "settled", label: "已结束" },
];

export function AgentsPanel({ projectId }: AgentsPanelProps) {
  const { canEdit } = useProjectAccess();
  const { runs, loadError, loading, reload, running, streaming, stages, deltaText, runRequirement, stopStreaming } = useProjectRuntime().agent;
  const [selected, setSelected] = useState<AgentRun | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [runFilter, setRunFilter] = useState("all");
  const filteredRuns = useMemo(() => {
    const all = runs ?? [];
    if (runFilter === "all") return all;
    if (runFilter === "settled") return all.filter((r) => r.status !== "running");
    return all.filter((r) => r.status === runFilter);
  }, [runs, runFilter]);
  const deltaRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => { if (streaming && deltaRef.current) deltaRef.current.scrollTop = deltaRef.current.scrollHeight; }, [deltaText, streaming]);

  async function openRun(run: AgentRun) {
    try {
      const full = await api.getAgentRun(projectId, run.id);
      setSelected(full);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "加载失败");
    }
  }

  async function handleDelete(run: AgentRun) {
    if (deletingId === run.id) return;
    setDeletingId(run.id);
    try {
      await api.deleteAgentRun(projectId, run.id);
      toast.success("Agent 运行记录已删除");
      if (selected?.id === run.id) setSelected(null);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeletingId(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载 Agent 运行记录…
      </div>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as an empty run list
  if (loadError && !runs) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  return (
    <div className="space-y-4">
      <EvaluationPanel projectId={projectId} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          AI 智能体运行记录 — 可单独触发流式执行并查看每次调用的模型、耗时与 token 统计。
        </p>
        {streaming ? (
          <Button size="sm" variant="destructive" onClick={stopStreaming}>
            <Square className="mr-1.5 h-3.5 w-3.5" />
            停止生成
          </Button>
        ) : (
          <Button size="sm" onClick={runRequirement} disabled={!canEdit || running}>
            {running ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Play className="mr-1.5 h-3.5 w-3.5" />}
            运行需求 Agent
          </Button>
        )}
      </div>

      {/* Sprint 28 A5: live streaming progress */}
      {streaming && (
        <Card className="rounded-xl border-blue-200/60 bg-blue-50/40 dark:border-blue-800/40 dark:bg-blue-950/20">
          <CardHeader className="px-4 py-2.5">
            <CardTitle className="flex items-center gap-2 text-[13px] font-semibold text-blue-700 dark:text-blue-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              正在流式生成…
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2.5 px-4 pb-4">
            <div className="flex flex-wrap items-center gap-1.5">
              {stages.map((s, i) => (
                <span
                  key={`${s.stage}-${i}`}
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] ${
                    i === stages.length - 1 && s.stage !== "done"
                      ? "border-blue-300/70 bg-blue-100/70 text-blue-700 dark:border-blue-700/60 dark:bg-blue-900/40 dark:text-blue-300"
                      : "border-muted bg-background/60 text-muted-foreground"
                  }`}
                  title={s.detail}
                >
                  {STAGE_LABELS[s.stage] ?? s.stage}
                </span>
              ))}
            </div>
            {deltaText && (
              <div
                ref={deltaRef}
                className="max-h-40 overflow-auto whitespace-pre-wrap rounded-lg border bg-background/80 p-2.5 font-mono text-[11.5px] leading-relaxed text-foreground/80"
              >
                {deltaText}
                <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-blue-500/80 align-middle" />
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        {/* Run list */}
        <Card className="rounded-xl self-start">
          <CardHeader className="px-4 py-2.5">
            <CardTitle className="text-[13px] font-semibold">Agent Runs（{(runs ?? []).length}）</CardTitle>
          </CardHeader>
          <CardContent className="px-2 pb-2">
            {(runs ?? []).length > 6 && (
              <div className="flex flex-wrap gap-1 px-2 pb-2">
                {RUN_STATUS_FILTERS.map((f) => (
                  <button
                    key={f.value}
                    type="button"
                    onClick={() => setRunFilter(f.value)}
                    className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                      runFilter === f.value
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border bg-card text-muted-foreground hover:bg-muted"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            )}
            {filteredRuns.length === 0 ? (
              <p className="px-2 py-4 text-center text-[12.5px] text-muted-foreground">
                {(runs ?? []).length === 0
                  ? "暂无执行记录（运行需求 Agent 触发）"
                  : "该筛选下暂无记录"}
              </p>
            ) : (
              <ul className="space-y-1">
                {filteredRuns.map((r) => (
                  <li key={r.id}>
                    <div
                      className={`group flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-muted/50 ${
                        selected?.id === r.id ? "bg-muted/60" : ""
                      }`}
                      onClick={() => openRun(r)}
                    >
                      <Bot className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <p className="truncate text-[12.5px] font-medium">
                            {AGENT_NAME_LABELS[r.agent_name] ?? r.agent_name}
                          </p>
                          <Badge variant="outline" className={`px-1.5 py-0 text-[10px] ${STATUS_STYLES[r.status] ?? ""}`}>
                            {STATUS_LABELS[r.status] ?? r.status}
                          </Badge>
                        </div>
                        <p className="text-[11px] text-muted-foreground">
                          {r.prompt_version} · {new Date(r.created_at).toLocaleString()} · {r.latency_ms}ms
                        </p>
                      </div>
                      <button
                        className="rounded p-1 text-muted-foreground opacity-60 hover:text-destructive group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleDelete(r);
                        }}
                        disabled={!canEdit || deletingId === r.id}
                        aria-label={`删除 ${AGENT_NAME_LABELS[r.agent_name] ?? r.agent_name} 运行记录`}
                      >
                        {deletingId === r.id ? (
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

        {/* Detail */}
        <Card className="rounded-xl">
          <CardHeader className="px-4 py-2.5">
            <CardTitle className="text-[13px] font-semibold">
              {selected ? (
                <>
                  {(AGENT_NAME_LABELS[selected.agent_name] ?? selected.agent_name)} · {selected.prompt_version}
                  <Badge variant="outline" className={`ml-2 ${STATUS_STYLES[selected.status] ?? ""}`}>
                    {STATUS_LABELS[selected.status] ?? selected.status}
                  </Badge>
                </>
              ) : (
                "AI 运行详情"
              )}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 px-4 pb-4">
            {selected ? (
              <>
                <div className="grid grid-cols-2 gap-2 text-[12px] sm:grid-cols-4">
                  <Meta label="执行模型" value={selected.model || "rule-engine"} />
                  <Meta label="请求模型" value={selected.requested_model ?? "—"} />
                  <Meta label="实际模型" value={selected.actual_model ?? "不可用"} />
                  <Meta label="Token 输入/输出" value={`${selected.tokens_in} / ${selected.tokens_out}`} />
                  <Meta label="延迟" value={`${selected.latency_ms} ms`} />
                  <Meta label="任务" value={selected.task || "—"} />
                </div>
                <div className="grid gap-2 md:grid-cols-2">
                  <div>
                    <p className="mb-1 text-[12px] font-medium text-muted-foreground">输入上下文</p>
                    <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded-lg border bg-muted/30 p-2.5 font-mono text-[11.5px] leading-relaxed">
                      {selected.input_context || "—"}
                    </pre>
                  </div>
                  <div>
                    <p className="mb-1 text-[12px] font-medium text-muted-foreground">输出</p>
                    <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded-lg border bg-muted/30 p-2.5 font-mono text-[11.5px] leading-relaxed">
                      {selected.output || "—"}
                    </pre>
                  </div>
                </div>
              </>
            ) : (
              <p className="py-10 text-center text-[13px] text-muted-foreground">
                选择左侧执行记录查看 input / output / tokens / latency 审计详情
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border px-2.5 py-1.5">
      <p className="text-[10.5px] text-muted-foreground">{label}</p>
      <p className="mt-0.5 truncate text-[12px] font-medium" title={value}>
        {value}
      </p>
    </div>
  );
}
