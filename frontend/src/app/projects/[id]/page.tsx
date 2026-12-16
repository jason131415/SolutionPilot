"use client";

import { Suspense, use, useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { InputPanel } from "@/components/input/input-panel";
import { SaveTemplateDialog } from "@/components/project/save-template-dialog";
import { UpdateProjectDialog } from "@/components/project/update-project-dialog";
import { AIDesignPanel } from "@/components/workspace/ai-design-panel";
import { ADRsPanel } from "@/components/workspace/adrs-panel";
import { AgentsPanel } from "@/components/workspace/agents-panel";
import { ArchitecturePanel } from "@/components/workspace/architecture-panel";
import { ChangeManagementPanel } from "@/components/workspace/change-management-panel";
import { HealthPanel } from "@/components/workspace/health-panel";
import { HealthSummaryCard } from "@/components/workspace/health-summary";
import { RecentActivityCard } from "@/components/workspace/recent-activity-card";
import { WorkflowSummaryCard } from "@/components/workspace/workflow-summary-card";
import { LLMUsagePanel } from "@/components/workspace/llm-usage-panel";
import { ClarificationsPanel } from "@/components/workspace/clarifications-panel";
import { DeliveryPanel } from "@/components/workspace/delivery-panel";
import { DocumentsPanel } from "@/components/workspace/documents-panel";
import { PoCPanel } from "@/components/workspace/poc-panel";
import { RequirementsPanel } from "@/components/workspace/requirements-panel";
import { RisksPanel } from "@/components/workspace/risks-panel";
import { ReviewPanel } from "@/components/workspace/review-panel";
import { SolutionPanel } from "@/components/workspace/solution-panel";
import { HappyPathView } from "@/components/workspace/happy-path-view";
import { ModuleStaleNotice } from "@/components/workspace/consistency-banner";
import { TemplateDiffCard } from "@/components/workspace/template-diff-card";
import { ProjectRuntimeProvider, ProjectTaskStatus } from "@/components/workspace/project-runtime";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { ProjectAccessProvider, projectAccessFromRole } from "@/lib/project-access";
import { STAGE_LABELS } from "@/lib/types";

import { WORKSPACE_MODULES, normalizeWorkspaceQuery, parseWorkspaceLocation, workspaceHref } from "@/lib/workspace-navigation";

function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

function ProjectWorkspacePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id: projectId } = use(params);
  const searchParams = useSearchParams();
  const queryString = searchParams.toString();
  const location = useMemo(() => parseWorkspaceLocation(new URLSearchParams(queryString)), [queryString]);
  const activeTab = location.tab;
  const focusKey = location.focus ? `${location.tab}:${location.kind}:${location.focus}` : null;
  const [dismissedFocusKey, setDismissedFocusKey] = useState<string | null>(null);
  const focusTarget = useMemo(
    () => (location.focus && dismissedFocusKey !== focusKey
      ? { tab: location.tab, kind: location.kind, id: location.focus }
      : null),
    [location, dismissedFocusKey, focusKey],
  );
  const onFocusConsumed = useCallback(() => {
    setDismissedFocusKey(focusKey);
    const params = new URLSearchParams(window.location.search);
    if (params.has("focus") || params.has("kind")) {
      params.delete("focus");
      params.delete("kind");
      const next = params.toString();
      window.history.replaceState(null, "", next ? `/projects/${projectId}?${next}` : `/projects/${projectId}`);
    }
  }, [focusKey, projectId]);
  const navigateTo = useCallback((tab: string, kind: string, id: string) => {
    window.history.pushState(null, "", workspaceHref(projectId, tab, undefined, kind, id));
  }, [projectId]);
  useEffect(() => {
    const normalized = normalizeWorkspaceQuery(new URLSearchParams(queryString)).toString();
    if (normalized !== queryString) window.history.replaceState(null, "", '/projects/' + projectId + '?' + normalized);
  }, [projectId, queryString]);

  const {
    data: project,
    error: projectError,
    errorStatus: projectErrorStatus,
    reload,
  } = useAsyncData(() => api.getProject(projectId!), [projectId], {
    enabled: !!projectId,
  });
  const refresh = reload;

  // Sprint 49 (P0-5): ANY error used to render as "项目不存在或已被删除" —
  // one backend hiccup and the user thought their project was gone. Only a
  // real 404 is "not found"; everything else is an error with a retry entry.
  if (projectError) {
    const isNotFound = projectErrorStatus === 404;
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
        {isNotFound ? (
          <>
            <p className="text-sm font-medium">项目不存在或不可访问</p>
            <Link href="/" className="text-[13px] text-muted-foreground hover:underline">
              ← 返回工作台
            </Link>
          </>
        ) : (
          <>
            <p className="text-sm font-medium text-destructive">
              {projectErrorStatus === 403 ? "当前账号无权访问该项目" : projectErrorStatus === 429 ? "操作过于频繁，请稍后重试" : projectErrorStatus && projectErrorStatus >= 500 ? "服务暂时不可用，请稍后重试" : `项目加载失败：${projectError}`}
            </p>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={refresh}
                className="rounded-md border px-3 py-1.5 text-[13px] hover:bg-muted"
              >
                重试
              </button>
              <Link href="/" className="text-[13px] text-muted-foreground hover:underline">
                ← 返回工作台
              </Link>
            </div>
          </>
        )}
      </div>
    );
  }

  const canEdit = projectAccessFromRole(project?.my_role).canEdit;

  return (
    <ProjectAccessProvider role={project?.my_role}>
      <ProjectRuntimeProvider key={projectId} projectId={projectId}>
      <div className="flex flex-1 flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <Link
            href="/"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border text-muted-foreground hover:bg-muted"
            title="返回工作台"
          >
            <ArrowLeft className="h-4 w-4" />
          </Link>
          <div className="min-w-0">
            {project ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 title={project.name} className="truncate text-lg font-semibold tracking-tight">
                    {project.name}
                  </h1>
                  <Badge variant="secondary">{STAGE_LABELS[project.stage]}</Badge>
                  {project.status === "archived" && (
                    <Badge variant="outline">已归档</Badge>
                  )}
                </div>
                <p className="truncate text-[13px] text-muted-foreground">
                  {[project.customer, project.industry].filter(Boolean).join(" · ") || "—"}
                </p>
              </>
            ) : (
              <Skeleton className="h-6 w-64" />
            )}
          </div>
        </div>
      </header>

      <ProjectTaskStatus />
      <main className="mx-auto w-full max-w-[1400px] flex-1 space-y-6 p-4 md:p-6">
        {!project ? (
          <div className="grid gap-4 lg:grid-cols-2">
            <Skeleton className="h-56 rounded-xl" />
            <Skeleton className="h-56 rounded-xl" />
          </div>
        ) : activeTab === "start" ? (
          <HappyPathView projectId={project.id} step={location.step} onNavigate={navigateTo} />
        ) : activeTab === "health" ? (
          <HealthPanel projectId={project.id} />
        ) : activeTab === "overview" ? (
          <>
            <section className="grid gap-4 lg:grid-cols-2">
              <Card className="rounded-xl">
                {/* Sprint 63：编辑/沉淀为模板属低频操作，从常驻 header 移到概览页信息卡就地呈现 */}
                <CardHeader className="flex flex-row items-start justify-between gap-2 space-y-0">
                  <div className="space-y-1.5">
                    <CardTitle className="text-[15px]">项目信息</CardTitle>
                    <CardDescription>项目根实体信息</CardDescription>
                  </div>
                  <UpdateProjectDialog project={project} onUpdated={refresh} disabled={!canEdit} />
                </CardHeader>
                <CardContent className="space-y-2.5 text-[13px]">
                  <InfoRow label="客户" value={project.customer} />
                  <InfoRow label="行业" value={project.industry} />
                  <InfoRow label="背景" value={project.background} block />
                  <InfoRow label="目标" value={project.goals} block />
                  <InfoRow label="阶段" value={STAGE_LABELS[project.stage]} />
                  <InfoRow label="状态" value={project.status} />
                  <InfoRow label="创建时间" value={formatDateTime(project.created_at)} />
                  <InfoRow label="更新时间" value={formatDateTime(project.updated_at)} />
                  <div className="flex justify-end pt-3">
                    <SaveTemplateDialog project={project} disabled={!canEdit} />
                  </div>
                </CardContent>
              </Card>

              <div className="flex flex-col gap-4">
                <HealthSummaryCard
                  projectId={project.id}
                  onOpenDetail={() => navigateTo("health", "", "")}
                />

                {/* flex-1：把剩余高度让给最近动态，右列底部与左列项目信息卡对齐 */}
                <div className="flex-1">
                  <RecentActivityCard projectId={project.id} />
                </div>
              </div>
            </section>
            {project.source_template_id && (
              <div className="mt-4">
                <TemplateDiffCard projectId={project.id} />
              </div>
            )}
            <div className="mt-4">
              {/* 概览只报状态；完整操作台（模式切换 / 运行 / 单步重跑）在「开始工作」第 2 步 */}
              <WorkflowSummaryCard
                projectId={project.id}
                onOpenRunner={() =>
                  window.history.pushState(
                    null,
                    "",
                    workspaceHref(project.id, "start", "workflow"),
                  )
                }
              />
            </div>
            <div className="mt-4">
              <LLMUsagePanel projectId={project.id} />
            </div>
          </>
        ) : activeTab === "inputs" ? (
          <InputPanel projectId={project.id} />
        ) : activeTab === "requirements" ? (
          <RequirementsPanel
            projectId={project.id}
            onNavigate={navigateTo}
            focusTarget={focusTarget?.tab === "requirements" ? focusTarget : null}
            onFocusConsumed={onFocusConsumed}
          />
        ) : activeTab === "clarification" ? (
          <ClarificationsPanel projectId={project.id} />
        ) : activeTab === "changes" ? (
          <ChangeManagementPanel projectId={project.id} />
        ) : activeTab === "solution" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="solution" />
            <SolutionPanel
              projectId={project.id}
              onNavigate={navigateTo}
              focusTarget={focusTarget?.tab === "solution" ? focusTarget : null}
              onFocusConsumed={onFocusConsumed}
            />
          </>
        ) : activeTab === "architecture" ? (
          <ArchitecturePanel
            projectId={project.id}
            onNavigate={navigateTo}
            focusTarget={focusTarget?.tab === "architecture" ? focusTarget : null}
            onFocusConsumed={onFocusConsumed}
          />
        ) : activeTab === "ai-design" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="ai_design" />
            <AIDesignPanel projectId={project.id} />
          </>
        ) : activeTab === "adrs" ? (
          <ADRsPanel projectId={project.id} />
        ) : activeTab === "agents" ? (
          <AgentsPanel projectId={project.id} />
        ) : activeTab === "poc" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="poc" />
            <PoCPanel projectId={project.id} />
          </>
        ) : activeTab === "delivery" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="delivery" />
            <DeliveryPanel projectId={project.id} />
          </>
        ) : activeTab === "risks" ? (
          <RisksPanel projectId={project.id} />
        ) : activeTab === "documents" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="documents" />
            <DocumentsPanel projectId={project.id} onNavigate={navigateTo} />
          </>
        ) : activeTab === "review" ? (
          <>
            <ModuleStaleNotice projectId={project.id} module="review" />
            <ReviewPanel projectId={project.id} />
          </>
        ) : (
          <Card className="rounded-xl">
            <CardContent className="flex flex-col items-center justify-center px-6 py-14 text-center">
              <p className="text-sm font-medium">
                {WORKSPACE_MODULES.find((t) => t.key === activeTab)?.label} 模块
              </p>
              <p className="mt-1 text-[13px] text-muted-foreground">
                已实现（工作台模块）
              </p>
            </CardContent>
          </Card>
        )}
      </main>
      </div>
      </ProjectRuntimeProvider>
    </ProjectAccessProvider>
  );
}

function InfoRow({
  label,
  value,
  block,
}: {
  label: string;
  value: string | null;
  block?: boolean;
}) {
  if (block) {
    return (
      <div className="border-b pb-2 last:border-0 last:pb-0">
        <span className="text-[12px] text-muted-foreground">{label}</span>
        <div className="mt-0.5 whitespace-pre-wrap text-[13px] font-medium leading-relaxed">
          {value ?? "—"}
        </div>
      </div>
    );
  }
  return (
    <div className="flex items-start justify-between gap-4 border-b pb-2 last:border-0 last:pb-0">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="text-right font-medium">{value ?? "—"}</span>
    </div>
  );
}

export default function ProjectWorkspaceRoute(props: { params: Promise<{ id: string }> }) {
  return <Suspense fallback={<div role="status" className="p-8">正在加载项目…</div>}><ProjectWorkspacePage {...props} /></Suspense>;
}
