"use client";
import { DetailSurface, ErrorState, LoadingState } from "@/components/product/primitives";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";

export function LLMUsagePanel({ projectId, compact = false }: { projectId?: string; compact?: boolean }) {
  const { data, error, loading, reload } = useAsyncData(() => projectId ? api.getProjectUsage(projectId) : api.getGlobalUsage(), [projectId]);
  if (error) return <ErrorState error={error} onRetry={loading ? undefined : reload} />;
  if (!data || loading) return <LoadingState label="正在加载模型用量…" />;
  const cost = data.cost;
  const costAvailable = cost?.available && cost.total != null;
  const summary = [
    ["Agent 运行", `${data.total_runs} 次`],
    ["Token 用量", data.total_tokens.toLocaleString()],
    ["估算成本", costAvailable ? `${cost.currency ?? ""} ${cost.total!.toFixed(4)}` : "成本不可用"],
  ];
  const maxTokens = Math.max(1, ...data.by_agent.map(a => a.tokens));
  // B2-02 (P1-01): the UI shows requested / actual model attribution from the
  // new audit fields. The legacy `models` distribution is NOT shown as "actual
  // model" — historical rows mixed semantics. Wording stays neutral: a
  // requested/actual difference is a "模型路由差异", never a downgrade claim.
  const requestedModels = Object.entries(data.requested_models);
  const actualModels = Object.entries(data.actual_models);
  const fmtModels = (entries: [string, number][]) =>
    entries.map(([model, runs]) => `${model} × ${runs}`).join(" · ");
  return <DetailSurface>
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-semibold">模型用量{projectId ? " · 本项目" : " · 全部项目"}</h2><span className="text-xs text-muted-foreground">近 {data.window_days} 天 · 基于运行审计</span></div>
    <dl className="mt-5 grid gap-5 sm:grid-cols-3">{summary.map(([label, value]) => <div key={label}><dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-1 break-words text-lg font-semibold tabular-nums">{value}</dd></div>)}</dl>
    {!costAvailable && <p className="mt-3 break-words text-xs text-muted-foreground">成本不可用：{cost?.reason?.includes("LLM_") ? "尚未配置模型价格，请联系管理员" : cost?.reason || "未配置模型价格"}。Token 数量不代表免费用量。</p>}
    <details className="group mt-5 border-t pt-3" open={compact ? undefined : true}>
      <summary className="w-fit cursor-pointer py-2 text-sm text-primary">用量明细</summary>
      <dl className="my-4 grid grid-cols-2 gap-4 text-sm md:grid-cols-4">
        <div><dt className="text-xs text-muted-foreground">成功 / 回退 / 失败</dt><dd className="mt-1">{data.success} / {data.fallback} / {data.failed}</dd></div>
        <div><dt className="text-xs text-muted-foreground">成功率</dt><dd className="mt-1">{data.total_runs ? `${data.success_rate}%` : "—"}</dd></div>
        <div><dt className="text-xs text-muted-foreground">成功运行平均延迟</dt><dd className="mt-1">{data.success ? `${(data.avg_latency_ms / 1000).toFixed(1)} 秒` : "—"}</dd></div>
        <div><dt className="text-xs text-muted-foreground">输入 / 输出 Token</dt><dd className="mt-1 break-words">{data.tokens_in.toLocaleString()} / {data.tokens_out.toLocaleString()}</dd></div>
      </dl>
      {(requestedModels.length > 0 || actualModels.length > 0 || data.model_mismatch_runs > 0) && <div className="mb-4 space-y-1 break-words text-xs text-muted-foreground">
        {requestedModels.length > 0 && <p>请求模型：{fmtModels(requestedModels)}</p>}
        <p>实际模型：{actualModels.length > 0 ? fmtModels(actualModels) : "不可用"}</p>
        {data.model_mismatch_runs > 0 && <p>模型路由差异：{data.model_mismatch_runs} 次</p>}
      </div>}
      {data.by_agent.length ? <ul className="space-y-4">{data.by_agent.map(a => <li key={a.agent_name}><div className="mb-2 flex flex-wrap justify-between gap-2 text-xs"><span className="break-words font-medium">{a.label}</span><span className="text-muted-foreground">{a.tokens.toLocaleString()} Token · {a.runs} 次 · {(a.avg_latency_ms / 1000).toFixed(1)} 秒</span></div><div className="h-1.5 rounded bg-muted" aria-hidden="true"><div className="h-full rounded bg-primary" style={{ width: `${(a.tokens / maxTokens) * 100}%` }} /></div></li>)}</ul> : <p className="py-4 text-sm text-muted-foreground">此统计周期暂无 Agent 运行记录。</p>}
    </details>
  </DetailSurface>;
}
