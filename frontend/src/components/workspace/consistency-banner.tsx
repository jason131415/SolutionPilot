"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AlertTriangle, ChevronDown, RefreshCw, FileText } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { jobIsActive } from "@/lib/project-job-observer";
import { api } from "@/lib/api";
import { useConsistency } from "@/lib/use-consistency";
import { useProjectAccess } from "@/lib/project-access";
import type { ConsistencyStatus } from "@/lib/types";
import { workspaceHref } from "@/lib/workspace-navigation";

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function useRecompute(projectId: string) {
  const { observer } = useProjectRuntime();
  const [submitting, setSubmitting] = useState(false);
  const recompute = async () => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await observer.execute("workflow_run", () => api.recomputeConsistency(projectId));
      toast.success("已开始重新计算受影响内容，完成后页面会自动刷新");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "重新计算失败，请重试");
    } finally {
      setSubmitting(false);
    }
  };
  return { recompute, submitting };
}

function ImpactList({ state }: { state: ConsistencyStatus }) {
  return (
    <ul className="mt-2 space-y-1.5 border-t border-amber-300/50 pt-2">
      {state.impacted.map(item => (
        <li key={item.module} className="text-[12px] leading-relaxed text-amber-950/80">
          <span className="font-medium text-amber-950">· {item.label}</span>
          <span className="ml-1">— {item.reason}</span>
          {item.generated_at && (
            <span className="ml-1 text-amber-900/60">
              （生成于 {formatTime(item.generated_at)}）
            </span>
          )}
        </li>
      ))}
      {state.documents_impacted && state.stale_documents.length > 0 && (
        <li className="text-[12px] leading-relaxed text-amber-950/80">
          <span className="font-medium text-amber-950">· 受影响文档：</span>
          {state.stale_documents.map(d => d.doc_label).join("、")}
          （文档不会自动重算，请在文档中心重新生成）
        </li>
      )}
    </ul>
  );
}

/**
 * RC4-A 高优先级横幅（开始工作页）：上游数据变化后，明确告诉普通用户
 * 有多少下游结果需要复核、影响了什么、下一步如何恢复一致。
 * 优先级高于普通 pending 待办（在 NextActionsCard 顶部渲染）。
 *
 * RC4-B1 P0-2：同一条横幅还承担第二种「不一致」——项目有客户材料但尚未建立
 * 需求基线（`incomplete`）。两种状态的可执行入口都是「跑最早受影响的那一步」，
 * 但说话方式必须不同：一种是「上游变了」，另一种是「还没做完」，把后者说成
 * 前者是另一种形式的谎报。
 */
export function ConsistencyAlert({ projectId }: { projectId: string }) {
  const router = useRouter();
  const { data: state, loading, error } = useConsistency(projectId);
  const { jobs } = useProjectRuntime();
  const { canEdit } = useProjectAccess();
  const { recompute, submitting } = useRecompute(projectId);
  const [showImpact, setShowImpact] = useState(false);
  if (loading || error || !state || state.overall !== "stale") return null;

  const incomplete = state.incomplete ?? null;
  const busy = submitting || jobs.jobs.some(j => jobIsActive(j));
  const impactedCount = state.impacted.length;
  const hasPipelineWork = state.recompute_steps.length > 0;

  return (
    <div
      data-testid="rc4-consistency-alert"
      className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 text-amber-950 shadow-sm"
      role="alert"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 size-5 shrink-0 text-amber-600" aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <p className="text-[13.5px] font-semibold">
            {incomplete ? "项目尚未完成" : "上游数据已经变化"}
          </p>
          <p className="mt-0.5 text-[12.5px] text-amber-900/80">
            {incomplete
              ? incomplete.reason
              : `${impactedCount} 个下游结果可能基于旧数据，需要复核或重新计算，` +
                "系统不会把它们继续显示为「当前有效」。"}
          </p>
          {showImpact && <ImpactList state={state} />}
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-8 border-amber-400 bg-white/70 text-[12px] text-amber-900 hover:bg-amber-100"
              onClick={() => setShowImpact(v => !v)}
              aria-expanded={showImpact}
            >
              {showImpact ? "收起影响" : "查看影响"}
              <ChevronDown className={`ml-1 size-3.5 transition-transform ${showImpact ? "rotate-180" : ""}`} aria-hidden="true" />
            </Button>
            {hasPipelineWork && canEdit && (
              <Button
                type="button"
                size="sm"
                className="h-8 bg-amber-600 text-[12px] text-white hover:bg-amber-700"
                disabled={busy}
                onClick={recompute}
              >
                <RefreshCw className={`mr-1 size-3.5 ${busy ? "animate-spin" : ""}`} aria-hidden="true" />
                {busy
                  ? "正在重新计算…"
                  : incomplete
                    ? `运行${incomplete.label}分析`
                    : "重新计算受影响内容"}
              </Button>
            )}
            {!hasPipelineWork && canEdit && (
              <Button
                type="button"
                size="sm"
                className="h-8 bg-amber-600 text-[12px] text-white hover:bg-amber-700"
                onClick={() => router.push(workspaceHref(projectId, "documents"))}
              >
                <FileText className="mr-1 size-3.5" aria-hidden="true" />
                前往文档中心重新生成
              </Button>
            )}
            {!canEdit && (
              <span className="text-[12px] text-amber-900/70">
                你当前为查看权限，请联系项目负责人/编辑重新计算。
              </span>
            )}
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-8 text-[12px] text-amber-900 hover:bg-amber-100"
              onClick={() => router.push(workspaceHref(projectId, "start", "workflow"))}
            >
              打开工作流
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * RC4-A 专业模块内联提示：当前结果可能基于旧数据。
 * module 取值与后端一致性接口一致：solution / ai_design / review / poc /
 * delivery / documents。
 */
export function ModuleStaleNotice({
  projectId,
  module,
}: {
  projectId: string;
  module: "solution" | "ai_design" | "review" | "poc" | "delivery" | "documents";
}) {
  const router = useRouter();
  const { data: state, loading, error } = useConsistency(projectId);
  const { jobs } = useProjectRuntime();
  const { canEdit } = useProjectAccess();
  const { recompute, submitting } = useRecompute(projectId);
  if (loading || error || !state || state.overall !== "stale") return null;
  const item = state.impacted.find(i => i.module === module);
  if (!item) return null;

  const busy = submitting || jobs.jobs.some(j => jobIsActive(j));
  const isDocuments = module === "documents";

  return (
    <div
      data-testid={`rc4-stale-notice-${module}`}
      className="mb-3 flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-950"
      role="status"
    >
      <AlertTriangle className="size-4 shrink-0 text-amber-600" aria-hidden="true" />
      <span className="font-medium">当前结果可能基于旧数据</span>
      <span className="text-amber-900/75">— {item.reason}</span>
      <span className="ml-auto flex flex-wrap items-center gap-2">
        {isDocuments ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 border-amber-400 bg-white/70 text-[11.5px] text-amber-900 hover:bg-amber-100"
            onClick={() => router.push(workspaceHref(projectId, "start", "workflow"))}
          >
            查看影响
          </Button>
        ) : canEdit ? (
          <Button
            type="button"
            size="sm"
            className="h-7 bg-amber-600 text-[11.5px] text-white hover:bg-amber-700"
            disabled={busy}
            onClick={recompute}
          >
            <RefreshCw className={`mr-1 size-3 ${busy ? "animate-spin" : ""}`} aria-hidden="true" />
            {busy ? "重新计算中…" : "重新计算"}
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 border-amber-400 bg-white/70 text-[11.5px] text-amber-900 hover:bg-amber-100"
            onClick={() => router.push(workspaceHref(projectId, "start", "workflow"))}
          >
            查看如何恢复
          </Button>
        )}
      </span>
    </div>
  );
}
