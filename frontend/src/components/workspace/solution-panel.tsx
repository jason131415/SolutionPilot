"use client";

import { SolutionHistoryPanel } from "@/components/workspace/solution-history-panel";
import { businessText } from "@/lib/business-text";
import { MarkdownView } from "@/components/ui/markdown-view";
import { SolutionRecoveryEditor } from "@/components/workspace/solution-recovery-editor";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { workspaceHref } from "@/lib/workspace-navigation";
import {
  Boxes,
  ChevronDown,
  GitBranch,
  KeyRound,
  Loader2,
  Lock,
  Network,
  Pencil,
  Rocket,
  Sparkles,
  Trash2,
  Wand2,
  Check,
  Cpu,
} from "lucide-react";
import { toast } from "sonner";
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
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { AsyncError } from "@/components/async-error";
import { useProjectAccess } from "@/lib/project-access";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import {
  COMPONENT_TYPE_LABELS,
  type SolutionBlueprint,
  type SolutionComponent,
} from "@/lib/types";

interface SolutionPanelProps {
  projectId: string;
  onNavigate?: (tab: string, kind: "component" | "requirement", id: string) => void;
  focusTarget?: { tab: string; kind: string; id: string } | null;
  onFocusConsumed?: () => void;
}

export function SolutionPanel({
  projectId,
  onNavigate,
  focusTarget,
  onFocusConsumed,
}: SolutionPanelProps) {
  const { canEdit } = useProjectAccess();
  const { observer, jobs } = useProjectRuntime();
  const {
    data: sol,
    error,
    loading,
    reload,
  } = useAsyncData(
    async () => {
      const [data, reqs] = await Promise.all([
        api.getSolution(projectId),
        api.listRequirements(projectId),
      ]);
      return {
        blueprint: data.blueprint,
        components: data.components,
        requirements: reqs,
      };
    },
    [projectId, jobs.revision],
    { errorMessage: "方案加载失败" },
  );
  const blueprint = sol?.blueprint ?? null;
  const components = sol?.components ?? [];
  const requirements = sol?.requirements ?? [];
  const [generating, setGenerating] = useState(false);
  const [confirmRebuild, setConfirmRebuild] = useState(false);
  const [editing, setEditing] = useState(false);
  const [focusId, setFocusId] = useState<string | null>(null);

  // cross-page focus: scroll + highlight the targeted component card
  useEffect(() => {
    if (!focusTarget || focusTarget.kind !== "component" || loading) return;
    const targetExists = components.some((c) => c.id === focusTarget.id);
    if (!targetExists) {
      toast.info("定位的方案组件不存在或不可访问");
      onFocusConsumed?.();
      return;
    }
    const t = window.setTimeout(() => {
      const el = document.querySelector(`[data-comp-id="${CSS.escape(focusTarget.id)}"]`);
      if (el) {
        setFocusId(focusTarget.id);
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        window.setTimeout(() => setFocusId(null), 2600);
      }
      onFocusConsumed?.();
    }, 120);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTarget, components, loading]);


  async function handleGenerate(rebuild = false) {
    setGenerating(true);
    try {
      await observer.execute("solution_generate", () =>
        api.generateSolutionJob(projectId, rebuild),
      );
      toast.success("已提交方案生成任务，正在后台处理");
      notifyProjectChanged(projectId);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载方案…
      </div>
    );
  }

  if (error) {
    return <AsyncError error={error} onRetry={reload} />;
  }

  if (!blueprint) {
    return (
      <div className="space-y-4">
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-16 text-center">
          <Boxes className="mb-2 h-9 w-9 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂无方案蓝图</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            完成需求提取与梳理后，先生成方案蓝图与组件架构，再基于蓝图产出完整技术方案、PoC 与交付计划。
          </p>
          <Button className="mt-4" onClick={() => handleGenerate()} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            生成方案蓝图
          </Button>
        </div>
        <SolutionHistoryPanel projectId={projectId} onRestored={reload} />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          方案蓝图与系统组件清单 — 作为架构图、技术方案书、PoC 与交付计划的统一设计基线。
        </p>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setEditing((v) => !v)} disabled={!canEdit}>
            <Pencil className="mr-1.5 h-3.5 w-3.5" />
            {editing ? "完成编辑" : "编辑蓝图"}
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger
              render={
                <Button variant="outline" size="sm" disabled={!canEdit || generating} />
              }
            >
              {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
              重新生成
              <ChevronDown className="ml-0.5 h-3.5 w-3.5 text-muted-foreground" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64 min-w-64">
              <DropdownMenuItem onClick={() => handleGenerate(false)} disabled={!canEdit}>
                <span className="min-w-0">
                  <span className="block text-[13px] font-medium">增量补齐</span>
                  <span className="mt-0.5 block text-[11.5px] leading-4 text-muted-foreground">
                    保留已有组件（含人工编辑），只新增缺失的
                  </span>
                </span>
              </DropdownMenuItem>
              <DropdownMenuItem variant="destructive" onClick={() => setConfirmRebuild(true)} disabled={!canEdit}>
                <span className="min-w-0">
                  <span className="block text-[13px] font-medium">全量重建（清掉旧组件）</span>
                  <span className="mt-0.5 block text-[11.5px] leading-4 text-muted-foreground">
                    删除全部现有组件，按当前需求重新生成
                  </span>
                </span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {!editing && (
        <div className="flex flex-wrap items-center gap-1.5" aria-label="蓝图章节目录">
          {BLUEPRINT_TOC.map((s) => (
            <Button
              key={s.id}
              variant="secondary"
              size="sm"
              className="h-6 rounded-full px-2.5 text-[11px] font-normal"
              onClick={() => jumpToSection(s.id)}
            >
              {s.label}
            </Button>
          ))}
        </div>
      )}

      {editing ? (
        <BlueprintEditor
          projectId={projectId}
          blueprint={blueprint}
          onSaved={() => {
            notifyProjectChanged(projectId);
            reload();
          }}
          onClose={() => setEditing(false)}
        />
      ) : (
        <BlueprintView blueprint={blueprint} />
      )}

      <div className="space-y-2.5">
        <div className="flex items-center gap-2">
          <h3 className="text-[14px] font-semibold">方案组件</h3>
          <span className="text-[12px] text-muted-foreground">（已关联对应需求编号）</span>
        </div>
        {components.length === 0 ? (
          <div className="rounded-xl border border-dashed px-4 py-6 text-center text-[13px] text-muted-foreground">
            生成后自动关联对应需求（需求追溯）
          </div>
        ) : (
          <div className="grid gap-2.5 md:grid-cols-2">
            {components.map((c) => (
              <Card
                key={c.id}
                data-comp-id={c.id}
                className={
                  "rounded-xl transition-shadow " +
                  (focusId === c.id ? "ring-2 ring-cyan-500/70 shadow-md" : "")
                }
              >
                <CardHeader className="flex-row items-center justify-between space-y-0 px-4 py-3">
                  <CardTitle className="flex items-center gap-2 text-[13px]">
                    <span className="font-medium">{c.name}</span>
                    <Badge variant="secondary">{COMPONENT_TYPE_LABELS[c.type] ?? c.type}</Badge>
                    {c.status === "confirmed" && (
                      <Badge variant="outline" className="bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-400">
                        <Check className="mr-0.5 h-3 w-3" /> 已确认
                      </Badge>
                    )}
                  </CardTitle>
                  <ComponentActions projectId={projectId} component={c} onChanged={reload} />
                </CardHeader>
                <CardContent className="space-y-1.5 px-4 pb-3.5 text-[12px] text-muted-foreground">
                  {c.description && <p>{c.description}</p>}
                  {c.responsibility && <p>职责：{c.responsibility}</p>}
                  {c.technology && <p>技术：{c.technology}</p>}
                  {c.related_requirement_ids.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {c.related_requirement_ids.map((rid) => {
                        const r = requirements.find((x) => x.id === rid);
                        return r ? (
                          <button
                            key={rid}
                            type="button"
                            title={`查看需求 ${r.code}`}
                            className="rounded-full border bg-card px-2 py-0.5 text-[10px] text-muted-foreground transition-colors hover:border-foreground/30 hover:text-foreground"
                            onClick={() => onNavigate?.("requirements", "requirement", rid)}
                          >
                            {r.code}
                          </button>
                        ) : null;
                      })}
                    </div>
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-muted/20 px-4 py-3 text-[13px]">
        <span className="text-muted-foreground">
          蓝图与组件已就绪，可按顺序查看架构图、完善 AI 设计与评审，或直接生成交付文档。
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href={workspaceHref(projectId, "architecture")}
            className="inline-flex h-8 items-center rounded-md border bg-background px-3 text-xs font-medium hover:bg-muted"
          >
            查看架构图
          </Link>
          <Link
            href={workspaceHref(projectId, "ai-design")}
            className="inline-flex h-8 items-center rounded-md border bg-background px-3 text-xs font-medium hover:bg-muted"
          >
            AI 能力设计
          </Link>
          <Link
            href={workspaceHref(projectId, "review")}
            className="inline-flex h-8 items-center rounded-md border bg-background px-3 text-xs font-medium hover:bg-muted"
          >
            方案评审
          </Link>
          <Link
            href={workspaceHref(projectId, "documents")}
            className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            前往文档中心
          </Link>
        </div>
      </div>

      <SolutionRecoveryEditor
        projectId={projectId}
        blueprint={blueprint}
        components={components}
        requirements={requirements}
        onSaved={() => {
          notifyProjectChanged(projectId);
          reload();
        }}
      />
      <SolutionHistoryPanel
        projectId={projectId}
        onRestored={() => {
          notifyProjectChanged(projectId);
          reload();
        }}
      />

      <AlertDialog open={confirmRebuild} onOpenChange={setConfirmRebuild}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>全量重建方案组件？</AlertDialogTitle>
            <AlertDialogDescription>
              将删除当前全部 {components.length} 个组件（包括人工编辑与手工新增的），
              然后按当前需求、澄清与风险重新生成。蓝图本身不受影响（人工编辑过的蓝图仍受保护）。此操作不可撤销。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setConfirmRebuild(false);
                handleGenerate(true);
              }}
            >
              清掉旧组件并重建
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** 章节目录：长蓝图快速定位。 */
const BLUEPRINT_TOC: Array<{ id: string; label: string }> = [
  { id: "bp-goal", label: "建设目标" },
  { id: "bp-principles", label: "设计原则" },
  { id: "bp-overview", label: "总体方案" },
  { id: "bp-integrations", label: "关键集成" },
  { id: "bp-security", label: "安全设计" },
  { id: "bp-deployment", label: "部署方案" },
  { id: "bp-ai", label: "AI 能力" },
  { id: "bp-assumptions", label: "关键假设" },
  { id: "bp-decisions", label: "待确认事项" },
];

function jumpToSection(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function BlueprintView({ blueprint }: { blueprint: SolutionBlueprint }) {
  return (
    <div className="grid gap-3">
      <BlueprintSection id="bp-goal" icon={Rocket} title="建设目标" text={blueprint.business_goal} />
      <BlueprintSection id="bp-principles" icon={Sparkles} title="设计原则" items={blueprint.design_principles} />
      <BlueprintSection id="bp-overview" icon={Boxes} title="总体方案" text={blueprint.solution_overview?.split("[requirement-dispositions/v1]")[0].trim() ?? null} />
      <BlueprintSection
        id="bp-integrations"
        icon={Network}
        title="关键集成与范围边界"
        items={blueprint.key_integrations.map((i) => {
          if (typeof i === "string") return i;
          const scopeMap: Record<string, string> = {
            delivery_scope: "【本期交付】",
            existing_context: "【既有背景】",
            pending_confirmation: "【待确认】",
            excluded: "【本期不含】",
          };
          const tag = i.scope ? (scopeMap[i.scope] ?? "") : "";
          return `${tag}${i.name}${i.purpose ? ` — ${i.purpose}` : ""}`;
        })}
      />
      <BlueprintSection id="bp-security" icon={Lock} title="安全设计" text={blueprint.security_approach} />
      <BlueprintSection id="bp-deployment" icon={Rocket} title="部署安排" text={blueprint.deployment_approach} />
      <BlueprintSection id="bp-ai" icon={Cpu} title="AI能力说明" text={blueprint.ai_approach} />
      <BlueprintSection id="bp-assumptions" icon={GitBranch} title="关键假设" items={blueprint.key_assumptions} />
      <BlueprintSection id="bp-decisions" icon={KeyRound} title="待确认事项" items={blueprint.open_decisions} />
    </div>
  );
}

function BlueprintSection({
  id,
  icon: Icon,
  title,
  text,
  items,
}: {
  id: string;
  icon: typeof Boxes;
  title: string;
  text?: string | null;
  items?: string[];
}) {
  return (
    <Card id={id} className="scroll-mt-20 rounded-xl">
      <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        <CardTitle className="text-[13px] font-semibold">{title}</CardTitle>
      </CardHeader>
      <CardContent className="px-4 pb-3.5 text-[13px] leading-relaxed text-muted-foreground">
        {text ? (
          <MarkdownView content={businessText(text)} className="text-[13px]" />
        ) : items && items.length > 0 ? (
          <ul className="list-disc space-y-1 pl-4">
            {items.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground/60">—</p>
        )}
      </CardContent>
    </Card>
  );
}

function BlueprintEditor({
  projectId,
  blueprint,
  onSaved,
  onClose,
}: {
  projectId: string;
  blueprint: SolutionBlueprint;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    business_goal: blueprint.business_goal ?? "",
    design_principles: (blueprint.design_principles ?? []).join("\n"),
    solution_overview: blueprint.solution_overview?.split("[requirement-dispositions/v1]")[0].trim() ?? "",
    security_approach: blueprint.security_approach ?? "",
    deployment_approach: blueprint.deployment_approach ?? "",
    ai_approach: blueprint.ai_approach ?? "",
    key_assumptions: (blueprint.key_assumptions ?? []).join("\n"),
    open_decisions: (blueprint.open_decisions ?? []).join("\n"),
  });
  const dirty = useMemo(() => {
    const original: Record<keyof typeof form, string> = {
      business_goal: blueprint.business_goal ?? "",
      design_principles: (blueprint.design_principles ?? []).join("\n"),
      solution_overview: blueprint.solution_overview?.split("[requirement-dispositions/v1]")[0].trim() ?? "",
      security_approach: blueprint.security_approach ?? "",
      deployment_approach: blueprint.deployment_approach ?? "",
      ai_approach: blueprint.ai_approach ?? "",
      key_assumptions: (blueprint.key_assumptions ?? []).join("\n"),
      open_decisions: (blueprint.open_decisions ?? []).join("\n"),
    };
    return (Object.keys(original) as Array<keyof typeof form>).some(
      (k) => form[k] !== original[k],
    );
  }, [form, blueprint]);
  useUnsavedChanges(dirty, undefined, undefined, onClose);

  async function handleSave() {
    setSaving(true);
    try {
      let existingDispositions = [];
      if (blueprint.solution_overview?.includes("[requirement-dispositions/v1]")) {
        try {
          existingDispositions = JSON.parse(
            blueprint.solution_overview.split("[requirement-dispositions/v1]")[1],
          );
        } catch {
          existingDispositions = [];
        }
      }
      await api.updateSolution(projectId, {
        requirement_dispositions: existingDispositions,
        business_goal: form.business_goal.trim() || null,
        design_principles: form.design_principles.split("\n").map((s) => s.trim()).filter(Boolean),
        solution_overview: form.solution_overview.trim() || null,
        security_approach: form.security_approach.trim() || null,
        deployment_approach: form.deployment_approach.trim() || null,
        ai_approach: form.ai_approach.trim() || null,
        key_assumptions: form.key_assumptions.split("\n").map((s) => s.trim()).filter(Boolean),
        open_decisions: form.open_decisions.split("\n").map((s) => s.trim()).filter(Boolean),
      });
      toast.success("方案蓝图已更新");
      onSaved();
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  const fields: Array<{ key: keyof typeof form; label: string }> = [
    { key: "business_goal", label: "建设目标" },
    { key: "design_principles", label: "设计原则（每行一条）" },
    { key: "solution_overview", label: "总体方案" },
    { key: "security_approach", label: "安全设计" },
    { key: "deployment_approach", label: "部署方案" },
    { key: "ai_approach", label: "AI 能力说明" },
    { key: "key_assumptions", label: "关键假设（每行一条）" },
    { key: "open_decisions", label: "待确认事项（每行一条）" },
  ];

  return (
    <div className="space-y-3 rounded-xl border p-4">
      {fields.map((f) => (
        <div key={f.key} className="grid gap-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">{f.label}</label>
          <textarea
            className="min-h-[64px] w-full rounded-lg border bg-card px-3 py-2 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form[f.key]}
            onChange={(e) => setForm((v) => ({ ...v, [f.key]: e.target.value }))}
          />
        </div>
      ))}
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>
          取消
        </Button>
        <Button size="sm" onClick={handleSave} disabled={saving}>
          {saving && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          保存蓝图
        </Button>
      </div>
    </div>
  );
}

function ComponentActions({
  projectId,
  component,
  onChanged,
}: {
  projectId: string;
  component: SolutionComponent;
  onChanged: () => void;
}) {
  const { canEdit } = useProjectAccess();
  const [confirming, setConfirming] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function toggleConfirm() {
    setConfirming(true);
    try {
      await api.updateComponent(projectId, component.id, {
        status: component.status === "confirmed" ? "proposed" : "confirmed",
      });
      toast.success(component.status === "confirmed" ? "已恢复为候选" : "组件已确认");
      notifyProjectChanged(projectId);
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "更新失败");
    } finally {
      setConfirming(false);
    }
  }

  async function handleDelete() {
    if (confirming) return;
    setConfirming(true);
    try {
      await api.deleteComponent(projectId, component.id);
      toast.success("组件已删除");
      setConfirmDelete(false);
      notifyProjectChanged(projectId);
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setConfirming(false);
    }
  }

  return (
    <>
      <div className="flex items-center gap-1">
        <Button variant="ghost" size="sm" className="h-6 text-[11px]" onClick={toggleConfirm} disabled={!canEdit || confirming}>
          {component.status === "confirmed" ? "取消确认" : "确认"}
        </Button>
        <Button
          variant="ghost"
          size="icon"
          className="h-6 w-6 text-muted-foreground hover:text-destructive"
          onClick={() => setConfirmDelete(true)}
          disabled={!canEdit || confirming}
          aria-label={`删除组件 ${component.name}`}
        >
          {confirming ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
        </Button>
      </div>
      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除组件「{component.name}」？</AlertDialogTitle>
            <AlertDialogDescription>
              删除后该组件将从架构图与方案蓝图中移除，此操作不可撤销。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={confirming}>取消</AlertDialogCancel>
            <AlertDialogAction variant="destructive" disabled={confirming} onClick={() => void handleDelete()}>
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
