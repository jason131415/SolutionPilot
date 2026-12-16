"use client";
import Link from "next/link";
import { InputPanel } from "@/components/input/input-panel";
import { WorkflowPanel } from "@/components/workspace/workflow-panel";
import { DocumentsPanel } from "@/components/workspace/documents-panel";
import { NextActionsCard } from "@/components/workspace/next-actions-card";
import { Separator } from "@/components/ui/separator";
import { WORKSPACE_STEPS, workspaceHref, type WorkspaceStep } from "@/lib/workspace-navigation";
export function HappyPathView({ projectId, step, onNavigate }: {
  projectId: string; step: WorkspaceStep;
  onNavigate: (tab: string, kind: string, id: string) => void;
}) {
  const current = WORKSPACE_STEPS.find(s => s.key === step) ?? WORKSPACE_STEPS[0];
  const stepIndex = WORKSPACE_STEPS.findIndex(s => s.key === current.key);
  return <div className="space-y-5">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">解决方案工作流</h2>
        <p className="mt-1 text-sm text-muted-foreground">按步骤上传客户材料、生成架构与交付方案，并导出 Word / PDF 文档。</p>
      </div>
    </div>
    <nav aria-label="工作步骤" className="grid gap-2 md:grid-cols-3">
      {WORKSPACE_STEPS.map((item, i) => <Link key={item.key} href={workspaceHref(projectId, "start", item.key)} aria-current={step === item.key ? "step" : undefined}
        className={"flex items-center gap-2.5 rounded-lg border px-3.5 py-2.5 text-[13px] transition-colors " + (step === item.key ? "border-primary bg-accent font-medium text-foreground shadow-xs" : "bg-card hover:border-primary/40 text-muted-foreground hover:text-foreground")}>
        <span className={"flex size-6 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold " + (step === item.key ? "bg-primary text-primary-foreground" : "bg-muted")}>{i + 1}</span>
        <div className="min-w-0">
          <div className="truncate">{item.label}</div>
          <div className="truncate text-[11px] font-normal text-muted-foreground">{item.description}</div>
        </div>
      </Link>)}
    </nav>
    <NextActionsCard projectId={projectId} />
    <Separator />
    <section aria-label={current.label} className="space-y-3">
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[11px] font-semibold text-primary">{stepIndex + 1}</span>
        <h3 className="text-[14px] font-semibold">{current.label}</h3>
        <span className="text-[12px] text-muted-foreground">{current.description}</span>
      </div>
      {step === "inputs" ? <InputPanel projectId={projectId} /> : step === "workflow" ? <WorkflowPanel projectId={projectId} /> : <DocumentsPanel projectId={projectId} onNavigate={onNavigate} />}
    </section>
  </div>;
}
