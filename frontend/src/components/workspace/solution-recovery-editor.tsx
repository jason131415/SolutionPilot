"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, Layers, Plus, RefreshCw, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { useProjectAccess } from "@/lib/project-access";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  COMPONENT_TYPE_LABELS,
  type Requirement,
  type SolutionBlueprint,
  type SolutionComponent,
} from "@/lib/types";

const SCOPE_LABELS: Record<string, string> = {
  delivery_scope: "本期交付",
  existing_context: "客户既有系统",
  pending_confirmation: "待客户确认",
  excluded: "不在本期范围",
};

export function SolutionRecoveryEditor({
  projectId,
  blueprint,
  components,
  requirements,
  onSaved,
}: {
  projectId: string;
  blueprint: SolutionBlueprint;
  components: SolutionComponent[];
  requirements: Requirement[];
  onSaved: () => void;
}) {
  const { data, error, reload } = useAsyncData(
    () => api.solutionRecovery(projectId),
    [projectId, blueprint.updated_at, components.length],
  );
  const { canEdit } = useProjectAccess();
  const [open, setOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<"components" | "integrations" | "coverage">("components");

  if (error) {
    return (
      <div className="flex items-center justify-between rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-[13px]">
        <span className="text-destructive">需求承接信息加载失败：{error}</span>
        <Button size="sm" variant="outline" onClick={reload}>重试</Button>
      </div>
    );
  }

  const rows = data?.gate.solution_semantics.requirements ?? [];
  const coveredCount = rows.filter((r) => r.obligation_proven).length;

  function handleSaved() {
    notifyProjectChanged(projectId);
    onSaved();
    reload();
  }

  return (
    <section className="rounded-xl border bg-card">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left hover:bg-muted/40"
      >
        <div className="flex items-center gap-2 text-[13px] font-medium">
          {open ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
          <Layers className="h-4 w-4 text-muted-foreground" />
          组件管理、关键集成与需求承接明细
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="secondary" className="text-[11px]">
            组件 {components.length} 个
          </Badge>
          {rows.length > 0 && (
            <Badge
              variant={coveredCount === rows.length ? "secondary" : "outline"}
              className="text-[11px]"
            >
              需求承接 {coveredCount} / {rows.length}
            </Badge>
          )}
        </div>
      </button>

      {open && (
        <div className="space-y-4 border-t p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {(
                [
                  ["components", `维护组件（${components.length}）`],
                  ["integrations", `集成与假设（${blueprint.key_integrations.length}）`],
                  ["coverage", `需求承接对照（${coveredCount}/${rows.length}）`],
                ] as const
              ).map(([key, label]) => (
                <Button
                  key={key}
                  size="sm"
                  variant={activeTab === key ? "default" : "outline"}
                  className="h-7 text-xs"
                  onClick={() => setActiveTab(key)}
                >
                  {label}
                </Button>
              ))}
            </div>
            <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={reload}>
              <RefreshCw className="mr-1 h-3 w-3" />
              刷新核对
            </Button>
          </div>

          {activeTab === "components" && (
            <div className="space-y-2.5">
              {components.map((c) => (
                <ComponentForm
                  key={c.id + c.updated_at}
                  item={c}
                  requirements={requirements}
                  projectId={projectId}
                  onSaved={handleSaved}
                  disabled={!canEdit}
                />
              ))}
              <ComponentForm
                item={null}
                requirements={requirements}
                projectId={projectId}
                onSaved={handleSaved}
                disabled={!canEdit}
              />
            </div>
          )}

          {activeTab === "integrations" && (
            <BlueprintStructure
              key={blueprint.updated_at}
              blueprint={blueprint}
              requirements={requirements}
              projectId={projectId}
              onSaved={handleSaved}
              disabled={!canEdit}
            />
          )}

          {activeTab === "coverage" && (
            <div className="space-y-2">
              {rows.length === 0 ? (
                <p className="py-4 text-center text-xs text-muted-foreground">当前项目暂无需求条目。</p>
              ) : (
                rows.map((row) => {
                  const req = requirements.find((r) => r.id === row.requirement_id);
                  if (!req) return null;
                  return (
                    <details
                      key={row.requirement_id}
                      className="rounded-lg border px-3 py-2 text-[13px]"
                      id={`landing-${row.requirement_id}`}
                    >
                      <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
                        <span className="font-medium">
                          {row.code} · {req.title}
                        </span>
                        <Badge
                          variant={row.obligation_proven ? "secondary" : "outline"}
                          className="text-[11px]"
                        >
                          {row.obligation_proven ? "已承接" : "待补充承接"}
                        </Badge>
                      </summary>
                      <div className="mt-2.5 space-y-2 border-t pt-2.5 text-xs">
                        {row.content && (
                          <p className="whitespace-pre-wrap text-muted-foreground">
                            当前承接：{row.content}
                          </p>
                        )}
                        <DispositionForm
                          key={row.requirement_id + blueprint.updated_at}
                          projectId={projectId}
                          requirement={req}
                          records={data?.dispositions ?? []}
                          onSaved={handleSaved}
                          disabled={!canEdit}
                        />
                      </div>
                    </details>
                  );
                })
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

function Links({
  requirements,
  value,
  onChange,
}: {
  requirements: Requirement[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  if (requirements.length === 0) return null;
  return (
    <div className="space-y-1">
      <span className="text-xs font-medium text-muted-foreground">关联需求（已选 {value.length} 条）</span>
      <div className="max-h-36 space-y-1 overflow-auto rounded-lg border bg-muted/20 p-2">
        {requirements.map((r) => (
          <label key={r.id} className="flex cursor-pointer items-center gap-2 text-xs">
            <input
              type="checkbox"
              className="rounded border-input"
              checked={value.includes(r.id)}
              onChange={(e) =>
                onChange(
                  e.target.checked
                    ? [...value, r.id]
                    : value.filter((id) => id !== r.id),
                )
              }
            />
            <span className="font-mono text-[11px] text-muted-foreground">{r.code}</span>
            <span className="truncate">{r.title}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

function BlueprintStructure({
  blueprint,
  requirements,
  projectId,
  onSaved,
  disabled,
}: {
  blueprint: SolutionBlueprint;
  requirements: Requirement[];
  projectId: string;
  onSaved: () => void;
  disabled: boolean;
}) {
  const [integrations, setIntegrations] = useState(blueprint.key_integrations);
  const [assumptions, setAssumptions] = useState(blueprint.key_assumptions.join("\n"));
  const [decisions, setDecisions] = useState(blueprint.open_decisions.join("\n"));
  const [busy, setBusy] = useState(false);

  return (
    <div className="space-y-3">
      {integrations.map((i, n) => (
        <div key={n} className="space-y-2.5 rounded-lg border p-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold">集成项 {n + 1}</span>
            <Button
              size="sm"
              variant="ghost"
              className="h-6 text-xs text-muted-foreground hover:text-destructive"
              disabled={disabled}
              onClick={() => setIntegrations(integrations.filter((_, k) => k !== n))}
            >
              <Trash2 className="mr-1 h-3 w-3" />
              移除
            </Button>
          </div>
          <div className="grid gap-2.5 sm:grid-cols-2">
            <label className="grid gap-1 text-xs">
              <span className="text-muted-foreground">系统 / 平台名称</span>
              <input
                aria-label={`集成名称 ${n + 1}`}
                className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
                value={i.name}
                onChange={(e) =>
                  setIntegrations(integrations.map((v, k) => (k === n ? { ...v, name: e.target.value } : v)))
                }
              />
            </label>
            <label className="grid gap-1 text-xs">
              <span className="text-muted-foreground">交付范围</span>
              <select
                aria-label={`集成范围 ${n + 1}`}
                className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
                value={i.scope ?? "pending_confirmation"}
                onChange={(e) =>
                  setIntegrations(integrations.map((v, k) => (k === n ? { ...v, scope: e.target.value } : v)))
                }
              >
                {Object.entries(SCOPE_LABELS).map(([val, lbl]) => (
                  <option key={val} value={val}>{lbl}</option>
                ))}
              </select>
            </label>
          </div>
          <label className="grid gap-1 text-xs">
            <span className="text-muted-foreground">集成用途与数据流说明</span>
            <textarea
              aria-label={`集成说明 ${n + 1}`}
              rows={2}
              className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
              value={i.purpose}
              onChange={(e) =>
                setIntegrations(integrations.map((v, k) => (k === n ? { ...v, purpose: e.target.value } : v)))
              }
            />
          </label>
          <Links
            requirements={requirements}
            value={i.related_requirement_ids ?? []}
            onChange={(ids) =>
              setIntegrations(
                integrations.map((v, k) => (k === n ? { ...v, related_requirement_ids: ids } : v)),
              )
            }
          />
        </div>
      ))}

      <Button
        size="sm"
        variant="outline"
        disabled={disabled}
        onClick={() =>
          setIntegrations([
            ...integrations,
            { name: "", purpose: "", scope: "pending_confirmation", related_requirement_ids: [] },
          ])
        }
      >
        <Plus className="mr-1 h-3.5 w-3.5" />
        添加集成系统
      </Button>

      <div className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-xs">
          <span className="font-medium text-muted-foreground">关键假设（每行一项）</span>
          <textarea
            aria-label="关键假设"
            rows={4}
            className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={assumptions}
            onChange={(e) => setAssumptions(e.target.value)}
          />
        </label>
        <label className="grid gap-1 text-xs">
          <span className="font-medium text-muted-foreground">待确认事项（每行一项）</span>
          <textarea
            aria-label="待确认事项"
            rows={4}
            className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={decisions}
            onChange={(e) => setDecisions(e.target.value)}
          />
        </label>
      </div>

      <div className="flex justify-end">
        <Button
          size="sm"
          disabled={disabled || busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api.updateSolution(projectId, {
                key_integrations: integrations,
                key_assumptions: assumptions.split("\n").map((s) => s.trim()).filter(Boolean),
                open_decisions: decisions.split("\n").map((s) => s.trim()).filter(Boolean),
              });
              onSaved();
              toast.success("集成与待决事项已保存");
            } catch (e) {
              toast.error(e instanceof Error ? e.message : "保存失败");
            } finally {
              setBusy(false);
            }
          }}
        >
          保存集成与决策
        </Button>
      </div>
    </div>
  );
}

function ComponentForm({
  item,
  requirements,
  projectId,
  onSaved,
  disabled,
}: {
  item: SolutionComponent | null;
  requirements: Requirement[];
  projectId: string;
  onSaved: () => void;
  disabled: boolean;
}) {
  const [form, setForm] = useState({
    capabilities: item?.capabilities ?? [],
    purpose: item?.purpose ?? "",
    name: item?.name ?? "",
    type: item?.type ?? "backend",
    description: item?.description ?? "",
    responsibility: item?.responsibility ?? "",
    technology: item?.technology ?? "",
    related_requirement_ids: item?.related_requirement_ids ?? [],
  });
  const [busy, setBusy] = useState(false);

  return (
    <details className="rounded-lg border px-3 py-2">
      <summary className="cursor-pointer text-[13px] font-medium">
        {item ? `${item.name}（${COMPONENT_TYPE_LABELS[item.type] ?? item.type}）` : "+ 新增架构组件"}
      </summary>
      <div className="mt-3 space-y-2.5 border-t pt-3">
        <div className="grid gap-2.5 sm:grid-cols-2">
          <label className="grid gap-1 text-xs">
            <span className="text-muted-foreground">组件名称</span>
            <input
              aria-label={`${item?.name ?? "新增"} name`}
              className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label className="grid gap-1 text-xs">
            <span className="text-muted-foreground">组件层级</span>
            <select
              aria-label="组件类型"
              className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
              value={form.type}
              onChange={(e) => setForm({ ...form, type: e.target.value as SolutionComponent["type"] })}
            >
              {Object.entries(COMPONENT_TYPE_LABELS).map(([v, l]) => (
                <option key={v} value={v}>{l}</option>
              ))}
            </select>
          </label>
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2">
          <label className="grid gap-1 text-xs">
            <span className="text-muted-foreground">一句话定位</span>
            <input
              aria-label="组件用途"
              className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
              value={form.purpose}
              onChange={(e) => setForm({ ...form, purpose: e.target.value })}
            />
          </label>
          <label className="grid gap-1 text-xs">
            <span className="text-muted-foreground">技术选型</span>
            <input
              aria-label={`${item?.name ?? "新增"} technology`}
              className="h-8 rounded-md border bg-background px-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
              value={form.technology}
              onChange={(e) => setForm({ ...form, technology: e.target.value })}
            />
          </label>
        </div>

        <label className="grid gap-1 text-xs">
          <span className="text-muted-foreground">核心职责</span>
          <textarea
            aria-label={`${item?.name ?? "新增"} responsibility`}
            rows={2}
            className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form.responsibility}
            onChange={(e) => setForm({ ...form, responsibility: e.target.value })}
          />
        </label>

        <label className="grid gap-1 text-xs">
          <span className="text-muted-foreground">详细说明</span>
          <textarea
            aria-label={`${item?.name ?? "新增"} description`}
            rows={2}
            className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </label>

        <label className="grid gap-1 text-xs">
          <span className="text-muted-foreground">核心能力清单（每行一项）</span>
          <textarea
            aria-label="组件能力"
            rows={3}
            className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form.capabilities.join("\n")}
            onChange={(e) => setForm({ ...form, capabilities: e.target.value.split("\n") })}
          />
        </label>

        <Links
          requirements={requirements}
          value={form.related_requirement_ids}
          onChange={(ids) => setForm({ ...form, related_requirement_ids: ids })}
        />

        <div className="flex justify-end">
          <Button
            size="sm"
            disabled={disabled || busy || !form.name.trim()}
            onClick={async () => {
              setBusy(true);
              try {
                const payload = {
                  ...form,
                  capabilities: form.capabilities.map((s) => s.trim()).filter(Boolean),
                };
                if (item) await api.updateComponent(projectId, item.id, payload);
                else await api.createComponent(projectId, payload);
                onSaved();
                toast.success(item ? "组件已更新" : "组件已新增");
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "保存失败");
              } finally {
                setBusy(false);
              }
            }}
          >
            {item ? "保存修改" : "添加组件"}
          </Button>
        </div>
      </div>
    </details>
  );
}

function DispositionForm({
  projectId,
  requirement,
  records,
  onSaved,
  disabled,
}: {
  projectId: string;
  requirement: Requirement;
  records: { requirement_id: string; disposition: string; source_quote?: string; content: string }[];
  onSaved: () => void;
  disabled: boolean;
}) {
  const previous = records.find(
    (r) => r.requirement_id === requirement.id || r.requirement_id === requirement.code,
  );
  const [content, setContent] = useState(previous?.content ?? "");
  const [busy, setBusy] = useState(false);

  return (
    <div className="space-y-2">
      <label className="grid gap-1 text-xs">
        <span className="text-muted-foreground">非组件承接说明（如服务 SLA、资质、范围边界或待确认答复）</span>
        <textarea
          aria-label={`承接 ${requirement.code}`}
          rows={3}
          className="w-full rounded-md border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
          value={content}
          onChange={(e) => setContent(e.target.value)}
        />
      </label>
      <Button
        size="sm"
        variant="outline"
        disabled={disabled || busy || !content.trim()}
        onClick={async () => {
          setBusy(true);
          try {
            const nextRecords = [
              ...records.filter(
                (r) => r.requirement_id !== requirement.id && r.requirement_id !== requirement.code,
              ),
              {
                requirement_id: requirement.id,
                disposition: "non_component",
                ...(requirement.source_quote ? { source_quote: requirement.source_quote } : {}),
                content: content.trim(),
              },
            ];
            await api.updateSolution(projectId, {
              requirement_dispositions: nextRecords as Array<{
                requirement_id: string;
                disposition: string;
                source_quote: string;
                content: string;
              }>,
            });
            onSaved();
            toast.success(`${requirement.code} 承接说明已保存`);
          } catch (e) {
            toast.error(e instanceof Error ? e.message : "保存失败");
          } finally {
            setBusy(false);
          }
        }}
      >
        保存 {requirement.code} 承接说明
      </Button>
    </div>
  );
}
