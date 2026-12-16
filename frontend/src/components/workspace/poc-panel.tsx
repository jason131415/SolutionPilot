"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  CircleX,
  Database,
  FlaskConical,
  ListChecks,
  Loader2,
  Pencil,
  Play,
  Server,
  Trash2,
  Users,
  Wand2,
  Workflow,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import type { PoC, PoCTestCase } from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";

interface PoCPanelProps {
  projectId: string;
}

const STATUS_STYLES: Record<string, string> = {
  pending: "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
  executed: "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/20 dark:text-blue-400 dark:border-blue-700/60",
  passed: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
  failed: "bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-400 dark:border-red-700/60",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "待执行",
  executed: "已执行",
  passed: "通过",
  failed: "失败",
};

const STATUS_FILTERS = [
  { value: "all", label: "全部" },
  { value: "pending", label: "待执行" },
  { value: "executed", label: "已执行" },
  { value: "passed", label: "通过" },
  { value: "failed", label: "失败" },
];

export function PoCPanel({ projectId }: PoCPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: pocData,
    error: loadError,
    loading,
    reload,
    setData: setPocData,
  } = useAsyncData(() => api.getPoC(projectId), [projectId], {
    errorMessage: "PoC 设计加载失败",
  });
  const poc = pocData?.poc ?? null;
  const testCases = pocData?.test_cases ?? [];
  const [generating, setGenerating] = useState(false);
  const [editing, setEditing] = useState(false);
  const [adding, setAdding] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");

  const filteredCases =
    statusFilter === "all"
      ? testCases
      : testCases.filter((tc) => tc.status === statusFilter);
  const passedN = testCases.filter((tc) => tc.status === "passed").length;
  const settledN = testCases.filter(
    (tc) => tc.status === "passed" || tc.status === "failed",
  ).length;
  const passRate = settledN > 0 ? Math.round((passedN / settledN) * 100) : 0;

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  async function handleGenerate() {
    setGenerating(true);
    try {
      const data = await api.generatePoC(projectId);
      setPocData(data);
      toast.success("PoC 设计已生成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  // Sprint 66: 待办「确认 PoC 设计」的落点动作——核对设计后确认，pending 计数随之清零。
  async function handleConfirm() {
    setConfirming(true);
    try {
      await api.updatePoC(projectId, { status: "confirmed" });
      toast.success("PoC 设计已确认");
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "确认失败");
    } finally {
      setConfirming(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载 PoC…
      </div>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as "暂无 PoC" + generate CTA
  if (loadError && !pocData) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  if (!poc) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-16 text-center">
        <FlaskConical className="mb-2 h-9 w-9 text-muted-foreground/50" />
        <p className="text-sm font-medium">暂无 PoC 设计</p>
        <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
          PoC Designer：Objective / Scope / Out of Scope / Environment / Data / Users /
          Integrations + Test Case（可验证指标）。
        </p>
        <Button className="mt-4" onClick={handleGenerate} disabled={!canEdit || generating}>
          {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
          生成 PoC
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          PoC Design — Acceptance Criteria 必须是可验证指标。
        </p>
        <div className="flex items-center gap-2">
          {poc.status === "confirmed" ? (
            <Badge variant="outline" className="border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-700/60 dark:bg-emerald-900/20 dark:text-emerald-400">
              <Check className="mr-1 h-3 w-3" />
              已确认
            </Badge>
          ) : (
            <Button size="sm" onClick={handleConfirm} disabled={!canEdit || confirming}>
              {confirming ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Check className="mr-1.5 h-3.5 w-3.5" />}
              确认 PoC 设计
            </Button>
          )}
          <Button variant="outline" size="sm" onClick={() => setAdding(true)} disabled={!canEdit}>
            <ListChecks className="mr-1.5 h-3.5 w-3.5" />
            添加测试用例
          </Button>
          <Button variant="outline" size="sm" onClick={() => setEditing((v) => !v)} disabled={!canEdit}>
            <Pencil className="mr-1.5 h-3.5 w-3.5" />
            {editing ? "完成编辑" : "编辑设计"}
          </Button>
          <Button variant="outline" size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            重新生成
          </Button>
        </div>
      </div>

      {editing ? (
        <PoCEditor projectId={projectId} poc={poc} onSaved={reload} onClose={() => setEditing(false)} />
      ) : (
        <div className="grid gap-3">
          <PoCSection icon={FlaskConical} title="Objective" text={poc.objective} />
          <div className="grid gap-3 md:grid-cols-2">
            <PoCSection icon={CheckCircle2} title="Scope" items={poc.scope} />
            <PoCSection icon={CircleX} title="Out of Scope" items={poc.out_of_scope} />
          </div>
          <PoCSection icon={Server} title="Environment" text={poc.environment} />
          <div className="grid gap-3 md:grid-cols-2">
            <PoCSection icon={Database} title="Data" items={poc.data} />
            <PoCSection icon={Users} title="Users" items={poc.users} />
          </div>
          <PoCSection
            icon={Workflow}
            title="Integrations"
            items={poc.integrations.map((i) => `${i.name} — ${i.purpose}（${i.scope}）`)}
          />
        </div>
      )}

      {adding && (
        <AddTestCaseDialog
          projectId={projectId}
          onClose={() => setAdding(false)}
          onCreated={reload}
        />
      )}

      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-[14px] font-semibold">测试用例</h3>
          <span className="text-[12px] text-muted-foreground">（可验证指标）</span>
          {settledN > 0 && (
            <Badge
              variant="outline"
              className={
                passRate >= 80
                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-400"
                  : passRate >= 60
                    ? "bg-amber-50 text-amber-700 dark:bg-amber-900/20 dark:text-amber-400"
                    : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400"
              }
            >
              通过率 {passRate}%（{passedN}/{settledN} 已判定）
            </Badge>
          )}
          <div className="ml-auto flex flex-wrap gap-1">
            {STATUS_FILTERS.map((f) => (
              <button
                key={f.value}
                type="button"
                onClick={() => setStatusFilter(f.value)}
                className={`rounded-full border px-2.5 py-0.5 text-[11.5px] transition-colors ${
                  statusFilter === f.value
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-card text-muted-foreground hover:bg-muted"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>
        {testCases.length === 0 ? (
          <div className="rounded-xl border border-dashed px-4 py-6 text-center text-[13px] text-muted-foreground">
            Generate 后自动创建测试用例
          </div>
        ) : filteredCases.length === 0 ? (
          <div className="rounded-xl border border-dashed px-4 py-6 text-center text-[13px] text-muted-foreground">
            该状态下暂无用例
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-[12.5px]">
              <thead className="border-b bg-muted/40 text-[12px] text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">编号</th>
                  <th className="px-3 py-2 font-medium">场景</th>
                  <th className="hidden px-3 py-2 font-medium sm:table-cell">指标</th>
                  <th className="px-3 py-2 font-medium">目标</th>
                  <th className="hidden px-3 py-2 font-medium md:table-cell">方式</th>
                  <th className="px-3 py-2 font-medium">状态</th>
                  <th className="px-3 py-2 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {filteredCases.map((tc) => (
                  <TestCaseRow key={tc.id} projectId={projectId} tc={tc} onChanged={reload} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function TestCaseRow({
  projectId,
  tc,
  onChanged,
}: {
  projectId: string;
  tc: PoCTestCase;
  onChanged: () => void;
}) {
  const { canEdit } = useProjectAccess();
  const [busy, setBusy] = useState(false);

  async function setStatus(status: string) {
    setBusy(true);
    try {
      await api.updateTestCase(projectId, tc.id, { status });
      toast.success(`TC ${tc.code} → ${status}`);
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (busy) return;
    setBusy(true);
    try {
      await api.deleteTestCase(projectId, tc.id);
      toast.success("测试用例已删除");
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  }

  const statusButton =
    tc.status === "pending" ? (
      <Button variant="ghost" size="sm" className="h-6 text-[11px]" title="人工完成该验证后点击" onClick={() => setStatus("executed")} disabled={!canEdit || busy}>
        <Play className="mr-1 h-3 w-3" /> 执行
      </Button>
    ) : tc.status === "executed" ? (
      <div className="flex gap-1">
        <Button variant="ghost" size="sm" className="h-6 text-[11px] text-emerald-700" onClick={() => setStatus("passed")} disabled={!canEdit || busy}>
          通过
        </Button>
        <Button variant="ghost" size="sm" className="h-6 text-[11px] text-red-700" onClick={() => setStatus("failed")} disabled={!canEdit || busy}>
          失败
        </Button>
      </div>
    ) : (
      <Button variant="ghost" size="sm" className="h-6 text-[11px]" onClick={() => setStatus("executed")} disabled={!canEdit || busy}>
        重跑
      </Button>
    );

  return (
    <tr className="border-b last:border-0 hover:bg-muted/30">
      <td className="whitespace-nowrap px-3 py-2.5 font-medium">{tc.code}</td>
      <td className="px-3 py-2.5">
        <div className="font-medium">{tc.scenario}</div>
        {tc.description && <div className="text-[11.5px] text-muted-foreground">{tc.description}</div>}
      </td>
      <td className="hidden px-3 py-2.5 text-muted-foreground sm:table-cell">{tc.metric ?? "—"}</td>
      <td className="whitespace-nowrap px-3 py-2.5 font-medium">{tc.target}</td>
      <td className="hidden px-3 py-2.5 text-muted-foreground md:table-cell">{tc.test_method ?? "—"}</td>
      <td className="px-3 py-2.5">
        <Badge variant="outline" className={STATUS_STYLES[tc.status] ?? ""}>
          {STATUS_LABELS[tc.status] ?? tc.status}
        </Badge>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 text-right">
        <div className="flex items-center justify-end gap-1">
          {statusButton}
          <Button variant="ghost" size="icon" className="h-6 w-6 text-muted-foreground hover:text-destructive" onClick={handleDelete} disabled={!canEdit || busy} aria-label={`删除测试用例 ${tc.code}`}>
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
          </Button>
        </div>
      </td>
    </tr>
  );
}

function PoCSection({
  icon: Icon,
  title,
  text,
  items,
}: {
  icon: typeof FlaskConical;
  title: string;
  text?: string | null;
  items?: string[];
}) {
  return (
    <Card className="rounded-xl">
      <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        <CardTitle className="text-[13px] font-semibold">{title}</CardTitle>
      </CardHeader>
      <CardContent className="px-4 pb-3.5 text-[13px] leading-relaxed text-muted-foreground">
        {text ? (
          <p>{text}</p>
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

function PoCEditor({
  projectId,
  poc,
  onSaved,
  onClose,
}: {
  projectId: string;
  poc: PoC;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    objective: poc.objective ?? "",
    environment: poc.environment ?? "",
    scope: poc.scope.join("\n"),
    out_of_scope: poc.out_of_scope.join("\n"),
    data: poc.data.join("\n"),
    users: poc.users.join("\n"),
  });
  const dirty = useMemo(() => {
    const original = {
      objective: poc.objective ?? "",
      environment: poc.environment ?? "",
      scope: poc.scope.join("\n"),
      out_of_scope: poc.out_of_scope.join("\n"),
      data: poc.data.join("\n"),
      users: poc.users.join("\n"),
    };
    return (Object.keys(original) as Array<keyof typeof form>).some(
      (k) => form[k] !== original[k],
    );
  }, [form, poc]);
  useUnsavedChanges(dirty, undefined, undefined, onClose);

  async function handleSave() {
    setSaving(true);
    try {
      await api.updatePoC(projectId, {
        objective: form.objective.trim() || null,
        environment: form.environment.trim() || null,
        scope: form.scope.split("\n").map((s) => s.trim()).filter(Boolean),
        out_of_scope: form.out_of_scope.split("\n").map((s) => s.trim()).filter(Boolean),
        data: form.data.split("\n").map((s) => s.trim()).filter(Boolean),
        users: form.users.split("\n").map((s) => s.trim()).filter(Boolean),
      });
      toast.success("PoC 已更新");
      onSaved();
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  const fields: Array<{ key: keyof typeof form; label: string; lines?: boolean }> = [
    { key: "objective", label: "Objective" },
    { key: "environment", label: "Environment" },
    { key: "scope", label: "Scope（每行一项）", lines: true },
    { key: "out_of_scope", label: "Out of Scope（每行一项）", lines: true },
    { key: "data", label: "Data（每行一项）", lines: true },
    { key: "users", label: "Users（每行一项）", lines: true },
  ];

  return (
    <div className="space-y-3 rounded-xl border p-4">
      {fields.map((f) => (
        <div key={f.key} className="grid gap-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">{f.label}</label>
          <textarea
            className={`w-full rounded-lg border bg-card px-3 py-2 text-[13px] outline-none focus:ring-1 focus:ring-ring ${f.lines ? "min-h-[72px]" : "min-h-[56px]"}`}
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
          保存
        </Button>
      </div>
    </div>
  );
}

function AddTestCaseDialog({
  projectId,
  onClose,
  onCreated,
}: {
  projectId: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    scenario: "",
    description: "",
    metric: "",
    target: "",
    test_method: "",
  });
  useUnsavedChanges(
    Object.values(form).some((v) => v.trim() !== ""),
    undefined,
    undefined,
    () => {
      setForm({ scenario: "", description: "", metric: "", target: "", test_method: "" });
      onClose();
    },
  );

  async function handleCreate() {
    if (!form.scenario.trim()) {
      toast.error("请填写测试场景");
      return;
    }
    setSaving(true);
    try {
      await api.createTestCase(projectId, {
        scenario: form.scenario.trim(),
        description: form.description.trim() || null,
        metric: form.metric.trim() || null,
        target: form.target.trim() || null,
        test_method: form.test_method.trim() || null,
      });
      toast.success("测试用例已添加");
      onCreated();
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "创建失败");
    } finally {
      setSaving(false);
    }
  }

  const fields: Array<{ key: keyof typeof form; label: string }> = [
    { key: "scenario", label: "Scenario（必填）" },
    { key: "description", label: "Description" },
    { key: "metric", label: "Metric" },
    { key: "target", label: "Target（可验证指标，如 ≥ 90%）" },
    { key: "test_method", label: "Test Method" },
  ];

  return (
    <div className="space-y-3 rounded-xl border bg-card p-4">
      {fields.map((f) => (
        <div key={f.key} className="grid gap-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">{f.label}</label>
          <input
            className="w-full rounded-lg border bg-card px-3 py-2 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form[f.key]}
            onChange={(e) => setForm((v) => ({ ...v, [f.key]: e.target.value }))}
          />
        </div>
      ))}
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>
          取消
        </Button>
        <Button size="sm" onClick={handleCreate} disabled={saving}>
          {saving && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          添加
        </Button>
      </div>
    </div>
  );
}
