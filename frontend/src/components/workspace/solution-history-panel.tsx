"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, History, Loader2, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { useProjectAccess } from "@/lib/project-access";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { jobIsActive } from "@/lib/project-job-observer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";

type SavedState = {
  blueprint?: Record<string, unknown> | null;
  components?: Record<string, unknown>[];
};

type VersionItem = {
  id: string;
  label: string;
  snapshot: unknown;
  created_at: string;
};

const FIELD_LABELS: Record<string, string> = {
  business_goal: "建设目标",
  design_principles: "设计原则",
  solution_overview: "总体方案",
  key_integrations: "关键集成",
  security_approach: "安全设计",
  deployment_approach: "部署方案",
  ai_approach: "AI 能力说明",
  key_assumptions: "关键假设",
  open_decisions: "待确认事项",
  name: "名称",
  type: "类型",
  description: "说明",
  responsibility: "职责",
  technology: "技术选型",
  capabilities: "能力",
  purpose: "定位",
  related_requirement_ids: "关联需求",
  status: "确认状态",
};

const JOB_STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  running: "生成中",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
};

function changedFieldCount(saved: unknown, current: unknown): string[] {
  const old = saved as SavedState | null;
  const now = current as SavedState | null;
  if (!old || !now) return [];
  const changed: string[] = [];
  const compare = (prefix: string, left: Record<string, unknown>, right: Record<string, unknown>) => {
    for (const key of Object.keys(left)) {
      if (key === "id" || key === "updated_at" || key === "created_at") continue;
      if (JSON.stringify(left[key] ?? null) !== JSON.stringify(right[key] ?? null)) {
        changed.push(`${prefix}${FIELD_LABELS[key] ?? key}`);
      }
    }
  };
  compare("蓝图 · ", old.blueprint ?? {}, now.blueprint ?? {});
  const existing = new Map((now.components ?? []).map((c) => [String(c.id), c]));
  for (const c of old.components ?? []) {
    const found = existing.get(String(c.id));
    if (found) compare(`${String(c.name)} · `, c, found);
    else changed.push(`移除组件：${String(c.name)}`);
  }
  const previous = new Set((old.components ?? []).map((c) => String(c.id)));
  for (const c of now.components ?? []) {
    if (!previous.has(String(c.id))) changed.push(`新增组件：${String(c.name)}`);
  }
  return changed;
}

export function SolutionHistoryPanel({
  projectId,
  onRestored,
}: {
  projectId: string;
  onRestored: () => void;
}) {
  const { canEdit } = useProjectAccess();
  const { jobs } = useProjectRuntime();
  const [open, setOpen] = useState(false);
  const [confirmVersion, setConfirmVersion] = useState<VersionItem | null>(null);
  const [restoring, setRestoring] = useState(false);

  const solutionJobs = jobs.jobs.filter((j) => j.job_type === "solution_generate");
  const activeJob = solutionJobs.find(jobIsActive);

  const { data: historyData, loading, reload: refreshVersions } = useAsyncData(
    async () => {
      const [v, c] = await Promise.all([
        api.solutionVersions(projectId),
        api.getSolution(projectId),
      ]);
      return { versions: v as VersionItem[], current: c };
    },
    [projectId, jobs.revision, open],
    { enabled: open, errorMessage: "历史版本加载失败" },
  );
  const versions = historyData?.versions ?? [];
  const current = historyData?.current ?? null;

  async function doRestore(v: VersionItem) {
    setRestoring(true);
    try {
      await api.restoreSolution(projectId, v.id);
      toast.success("已恢复到选定历史版本（当前版本已自动备份）");
      setConfirmVersion(null);
      refreshVersions();
      onRestored();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "恢复失败");
    } finally {
      setRestoring(false);
    }
  }

  return (
    <div className="space-y-2.5">
      {activeJob && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-primary/30 bg-primary/5 px-4 py-2.5 text-[13px]">
          <div className="flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin text-primary" />
            <span className="font-medium">
              方案蓝图正在后台生成（{activeJob.progress}%）
            </span>
            {activeJob.message && (
              <span className="text-muted-foreground">· {activeJob.message}</span>
            )}
          </div>
          {activeJob.status === "pending" && canEdit && (
            <Button
              size="sm"
              variant="outline"
              className="h-7 text-xs"
              onClick={async () => {
                try {
                  await api.cancelJob(projectId, activeJob.id);
                  toast.info("已取消排队任务");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "取消失败");
                }
              }}
            >
              取消排队
            </Button>
          )}
        </div>
      )}

      <div className="rounded-xl border bg-card">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-[13px] font-medium hover:bg-muted/40"
        >
          <span className="flex items-center gap-2">
            {open ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
            <History className="h-4 w-4 text-muted-foreground" />
            历史版本与生成记录
          </span>
          <span className="text-xs font-normal text-muted-foreground">
            {versions.length > 0 ? `${versions.length} 个快照` : "点击展开"}
          </span>
        </button>

        {open && (
          <div className="space-y-4 border-t px-4 py-3 text-[13px]">
            {loading ? (
              <div className="flex items-center gap-2 py-2 text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                正在加载历史快照…
              </div>
            ) : (
              <>
                {solutionJobs.length > 0 && (
                  <div className="space-y-1.5">
                    <p className="text-xs font-medium text-muted-foreground">最近后台生成记录</p>
                    <div className="space-y-1.5">
                      {solutionJobs.slice(0, 5).map((j) => (
                        <div
                          key={j.id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge variant={j.status === "failed" ? "destructive" : "secondary"} className="text-[10.5px]">
                              {JOB_STATUS_LABELS[j.status] ?? j.status}
                            </Badge>
                            <span className="text-muted-foreground">
                              {j.created_at ? new Date(j.created_at).toLocaleString() : "—"}
                            </span>
                            {j.message && <span>{j.message}</span>}
                            {j.error && <span className="text-destructive">{j.error}</span>}
                          </div>
                          {j.status === "completed" && (
                            <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={onRestored}>
                              刷新结果
                            </Button>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="space-y-1.5">
                  <p className="text-xs font-medium text-muted-foreground">
                    历史版本快照（{versions.length}）
                  </p>
                  {versions.length === 0 ? (
                    <p className="text-xs text-muted-foreground">暂无历史快照，后续编辑或重建方案时会自动保存。</p>
                  ) : (
                    <div className="space-y-2">
                      {versions.map((v) => {
                        const diffLabels = changedFieldCount(v.snapshot, current);
                        return (
                          <div
                            key={v.id}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2"
                          >
                            <div className="min-w-0 space-y-0.5">
                              <p className="font-medium">{v.label || "方案快照"}</p>
                              <p className="text-xs text-muted-foreground">
                                {new Date(v.created_at).toLocaleString()} · 与当前差异 {diffLabels.length} 处
                                {diffLabels.length > 0 && `（${diffLabels.slice(0, 3).join("、")}${diffLabels.length > 3 ? "…" : ""}）`}
                              </p>
                            </div>
                            <Button
                              size="sm"
                              variant="outline"
                              className="h-7 text-xs"
                              disabled={!canEdit}
                              onClick={() => setConfirmVersion(v)}
                            >
                              <RotateCcw className="mr-1 h-3 w-3" />
                              恢复此版本
                            </Button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>

      <AlertDialog open={confirmVersion !== null} onOpenChange={(v) => !v && setConfirmVersion(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>恢复历史方案版本？</AlertDialogTitle>
            <AlertDialogDescription>
              将使用「{confirmVersion?.label || "历史快照"}」覆盖当前方案蓝图与组件列表。系统会先自动备份当前版本，随时可切回。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={restoring}>取消</AlertDialogCancel>
            <AlertDialogAction
              disabled={restoring}
              onClick={() => confirmVersion && void doRestore(confirmVersion)}
            >
              {restoring && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
              确认恢复
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
