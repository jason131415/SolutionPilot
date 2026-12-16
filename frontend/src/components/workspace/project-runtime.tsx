"use client";
import { createContext, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { toast } from "sonner";
import { useAuth } from "@/app/providers";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { ProjectJobObserver, jobIsActive } from "@/lib/project-job-observer";
import { useAgentStream } from "@/lib/use-agent-stream";
import { notifyProjectChanged } from "@/lib/project-refresh";
import type { JobCreated, WorkflowRun } from "@/lib/types";

function useRuntime(projectId: string) {
  const { user, org } = useAuth();
  const scope = `sp_jobs:${user?.id ?? "anonymous"}:${org?.id ?? "none"}:${projectId}`;
  const observer = useMemo(() => new ProjectJobObserver(projectId, scope, api, () => document.hidden), [projectId, scope]);
  const jobs = useSyncExternalStore(observer.subscribe, observer.getSnapshot, observer.getSnapshot);
  const seenRevision = useRef(0);
  useEffect(() => {
    if (jobs.revision !== seenRevision.current) { seenRevision.current = jobs.revision; notifyProjectChanged(projectId); }
  }, [jobs.revision, projectId]);
  useEffect(() => {
    let storage: Storage | undefined;
    try { storage = window.sessionStorage; } catch { /* 隐私模式 */ }
    observer.start(storage);
    const visible = () => { if (!document.hidden) observer.retry(); };
    document.addEventListener("visibilitychange", visible);
    const forget = () => observer.forget();
    window.addEventListener("sp:session-cleared", forget);
    return () => { observer.stop(); document.removeEventListener("visibilitychange", visible); window.removeEventListener("sp:session-cleared", forget); };
  }, [observer]);
  const agent = useAgentStream(projectId);
  const [runningStep, setRunningStep] = useState<string | null>(null);
  const summary = useAsyncData(async () => {
    const [inputs, documents] = await Promise.all([api.listInputs(projectId), api.listDocuments(projectId)]);
    return { inputs: inputs.length, documents: documents.length };
  }, [projectId, jobs.revision]);
  const autoJobs = jobs.jobs.filter(job => job.job_type === "workflow_run");
  const autoRuns = autoJobs.flatMap(job => job.result && "overall" in job.result ? [job.result] : []);
  const autoRun = autoRuns[0];
  const stepResults: WorkflowRun["steps"] = Object.assign({}, ...[...autoRuns].reverse().map(run => run.steps));
  const active = jobs.jobs.find(job => jobIsActive(job) && job.job_type.startsWith("workflow_"));
  const running = !!active || jobs.submitting.some(type => type.startsWith("workflow_"));
  const unavailable = !jobs.ready || !!jobs.error;
  // Sprint 66: gated（逐步确认）UI 退役——launch 只服务全自动与单步重跑。
  const launch = async (type: "workflow_run", start: () => Promise<JobCreated>, step?: string) => {
    setRunningStep(step ?? null);
    try {
      await observer.execute(type, start);
    } catch (error) { toast.error(error instanceof Error ? error.message : "启动失败"); }
    finally { setRunningStep(null); }
  };
  const workflow = {
    running, runningStep, busy: running || unavailable || agent.running,
    overall: autoRun?.overall ?? null, stepResults,
    jobStatus: active ? { progress: active.progress, message: active.message ?? "" } : null,
    handleRun: () => launch("workflow_run", () => api.runWorkflow(projectId)),
    handleRerunStep: (step: string) => launch("workflow_run", () => api.runWorkflow(projectId, step), step),
  };
  return { projectId, observer, jobs, workflow, agent, summary };
}
type Runtime = ReturnType<typeof useRuntime>;
const Context = createContext<Runtime | null>(null);
export function ProjectRuntimeProvider({ projectId, children }: { projectId: string; children: React.ReactNode }) {
  const runtime = useRuntime(projectId);
  return <Context.Provider value={runtime}>{children}</Context.Provider>;
}
export function useProjectRuntime() {
  const runtime = useContext(Context);
  if (!runtime) throw new Error("项目运行上下文未加载");
  return runtime;
}
export function ProjectTaskStatus() {
  const { jobs, observer } = useProjectRuntime();
  const active = jobs.jobs.filter(jobIsActive);
  const last = jobs.jobs.find(job => job.status === "failed" || job.status === "interrupted");
  return <div className="space-y-2 px-4 pt-3 md:px-6" aria-live="polite">
    {!jobs.ready && !jobs.error && <p className="text-xs text-muted-foreground">正在恢复项目任务状态…</p>}
    {jobs.error && <div role="alert" className="rounded-lg border p-3 text-sm">{jobs.error}<button type="button" onClick={observer.retry} className="ml-3 min-h-11 text-primary underline">恢复同步</button></div>}
    {active.map(job => <p key={job.id} className="text-sm text-muted-foreground">{job.job_type === "documents_generate" ? "文档生成" : "方案流水线"} · {job.progress}% · {job.message || "后台执行中"}</p>)}
    {last && <p className="text-xs text-destructive">最近异常任务：{last.status === "interrupted" ? "执行被中断" : "执行失败"} · {last.error || last.message || "请检查执行记录后重试"}</p>}
  </div>;
}
