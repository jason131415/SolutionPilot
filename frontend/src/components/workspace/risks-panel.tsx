"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, Loader2, Plus, ShieldAlert, Trash2, Wand2 } from "lucide-react";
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
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { FilterBar, FilterEmptyState } from "@/components/workspace/filter-bar";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { useProjectAccess } from "@/lib/project-access";
import {
  RISK_SEVERITY_LABELS,
  RISK_STATUS_LABELS,
  type Risk,
  type RiskSeverity,
  type RiskStatus,
} from "@/lib/types";

const SEVERITY_OPTIONS = Object.keys(RISK_SEVERITY_LABELS) as RiskSeverity[];
const STATUS_OPTIONS = Object.keys(RISK_STATUS_LABELS) as RiskStatus[];
const SEVERITY_RANK: Record<RiskSeverity, number> = { critical: 0, high: 1, medium: 2, low: 3 };

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

interface RisksPanelProps {
  projectId: string;
}

export function RisksPanel({ projectId }: RisksPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: items,
    error,
    reload,
  } = useAsyncData(() => api.listRisks(projectId), [projectId], {
    errorMessage: "风险加载失败",
  });
  const [generating, setGenerating] = useState(false);
  const [deleting, setDeleting] = useState<Risk | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [filterText, setFilterText] = useState("");
  const [filterSeverity, setFilterSeverity] = useState("all");
  const [filterStatus, setFilterStatus] = useState("all");

  const { openItems, doneItems, filteredCount } = useMemo(() => {
    const kw = filterText.trim().toLowerCase();
    const matched = (items ?? []).filter((item) => {
      if (filterSeverity !== "all" && item.severity !== filterSeverity) return false;
      if (filterStatus !== "all" && item.status !== filterStatus) return false;
      if (!kw) return true;
      return (
        item.title.toLowerCase().includes(kw) ||
        (item.category ?? "").toLowerCase().includes(kw) ||
        (item.description ?? "").toLowerCase().includes(kw)
      );
    });
    const bySeverity = (a: Risk, b: Risk) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity];
    return {
      openItems: matched.filter((i) => i.status === "open").sort(bySeverity),
      doneItems: matched.filter((i) => i.status !== "open").sort(bySeverity),
      filteredCount: matched.length,
    };
  }, [items, filterText, filterSeverity, filterStatus]);

  function resetFilter() {
    setFilterText("");
    setFilterSeverity("all");
    setFilterStatus("all");
  }

  function renderCard(item: Risk) {
    return (
      <div key={item.id} className="rounded-xl border bg-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <SeverityBadge severity={item.severity} />
            <span className="text-sm font-medium">{item.title}</span>
            {item.category && (
              <span className="text-[11px] text-muted-foreground">{item.category}</span>
            )}
            <Badge variant={item.status === "open" ? "outline" : "secondary"}>
              {RISK_STATUS_LABELS[item.status]}
            </Badge>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {item.status === "open" && (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 text-amber-600 hover:text-amber-600"
                  onClick={() => handleStatus(item, "mitigated")} disabled={!canEdit}
                >缓解</Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 text-emerald-600 hover:text-emerald-600"
                  onClick={() => handleStatus(item, "closed")} disabled={!canEdit}
                >关闭</Button>
              </>
            )}
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-muted-foreground hover:text-destructive"
              onClick={() => setDeleting(item)}
              disabled={!canEdit}
              aria-label={`删除 ${item.title}`}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        {item.description && (
          <p className="mt-2 text-[12px] text-muted-foreground">{item.description}</p>
        )}
        <p className="mt-1.5 text-[11px] text-muted-foreground">
          更新于 {formatDate(item.updated_at)}
        </p>
      </div>
    );
  }

  async function handleGenerate() {
    setGenerating(true);
    try {
      const created = await api.generateRisks(projectId);
      toast.success(created.length ? `识别到 ${created.length} 条风险` : "无新风险（已去重）");
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  async function handleStatus(item: Risk, status: RiskStatus) {
    try {
      await api.updateRisk(projectId, item.id, { status });
      toast.success(RISK_STATUS_LABELS[status]);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "更新失败");
    }
  }

  async function handleDelete() {
    if (!deleting || deleteBusy) return;
    setDeleteBusy(true);
    try {
      await api.deleteRisk(projectId, deleting.id);
      toast.success("风险已删除");
      setDeleting(null);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          Risk Register：从输入识别关键风险并持续跟踪状态。
        </p>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            识别风险
          </Button>
          <Button size="sm" onClick={() => setAdding(true)} disabled={!canEdit}>
            <Plus className="mr-1.5 h-4 w-4" />
            添加风险
          </Button>
        </div>
      </div>

      {items !== null && items.length > 0 && (
        <FilterBar
          searchValue={filterText}
          onSearchChange={setFilterText}
          searchPlaceholder="搜索标题、分类、描述…"
          selects={[
            {
              value: filterSeverity,
              onChange: setFilterSeverity,
              ariaLabel: "按严重度筛选",
              allLabel: "全部严重度",
              options: SEVERITY_OPTIONS.map((s) => ({ value: s, label: RISK_SEVERITY_LABELS[s] })),
            },
            {
              value: filterStatus,
              onChange: setFilterStatus,
              ariaLabel: "按状态筛选",
              allLabel: "全部状态",
              options: STATUS_OPTIONS.map((s) => ({ value: s, label: RISK_STATUS_LABELS[s] })),
            },
          ]}
          matched={filteredCount}
          total={items.length}
          onClear={resetFilter}
        />
      )}

      {error ? (
        <AsyncError error={error} onRetry={reload} />
      ) : items === null ? (
        <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在加载风险…
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-14 text-center">
          <ShieldAlert className="mb-2 h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂未登记风险</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            点击 Detect 从 Customer Input 识别合规、集成、部署、周期与预算风险。
          </p>
          <Button size="sm" className="mt-4 gap-1.5" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
            立即识别风险
          </Button>
        </div>
      ) : filteredCount === 0 ? (
        <FilterEmptyState onClear={resetFilter} />
      ) : (
        <div className="space-y-5">
          {openItems.length > 0 && (
            <section className="space-y-2.5">
              <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                进行中
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-normal text-amber-700 dark:bg-amber-900/25 dark:text-amber-400">
                  {openItems.length}
                </span>
              </h3>
              {openItems.map((item) => renderCard(item))}
            </section>
          )}
          {doneItems.length > 0 && (
            <section className="space-y-2.5">
              <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                已缓解 / 已关闭
                <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-normal text-muted-foreground">
                  {doneItems.length}
                </span>
              </h3>
              {doneItems.map((item) => renderCard(item))}
            </section>
          )}
        </div>
      )}

      {adding && (
        <CreateRiskDialog
          projectId={projectId}
          onSaved={() => {
            setAdding(false);
            reload();
          }}
          onClose={() => setAdding(false)}
        />
      )}

      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除风险？</AlertDialogTitle>
            <AlertDialogDescription>&ldquo;{deleting?.title}&rdquo; 将被永久删除。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleteBusy}>取消</AlertDialogCancel>
            <AlertDialogAction onClick={handleDelete} disabled={deleteBusy} className="bg-destructive text-white hover:bg-destructive/90">
              {deleteBusy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function SeverityBadge({ severity }: { severity: RiskSeverity }) {
  const styles: Record<RiskSeverity, string> = {
    critical: "bg-red-100 text-red-700 border-red-200 dark:bg-red-900/25 dark:text-red-400 dark:border-red-700/60",
    high: "bg-orange-100 text-orange-700 border-orange-200 dark:bg-orange-900/25 dark:text-orange-400 dark:border-orange-700/60",
    medium: "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/25 dark:text-amber-400 dark:border-amber-700/60",
    low: "bg-muted text-muted-foreground",
  };
  return (
    <Badge variant="outline" className={styles[severity]}>
      <AlertTriangle className="mr-1 h-3 w-3" />
      {RISK_SEVERITY_LABELS[severity]}
    </Badge>
  );
}

interface CreateRiskDialogProps {
  projectId: string;
  onSaved: () => void;
  onClose: () => void;
}

function CreateRiskDialog({ projectId, onSaved, onClose }: CreateRiskDialogProps) {
  const [saving, setSaving] = useState(false);
  const [title, setTitle] = useState("");
  const [severity, setSeverity] = useState<RiskSeverity>("medium");
  const [category, setCategory] = useState("");
  const [description, setDescription] = useState("");
  useUnsavedChanges(!!title.trim() || !!category.trim() || !!description.trim(), undefined, undefined, onClose);

  async function handleSubmit() {
    if (!title.trim()) {
      toast.error("请填写标题");
      return;
    }
    setSaving(true);
    try {
      await api.createRisk(projectId, {
        title: title.trim(),
        severity,
        category: category.trim() || null,
        description: description.trim() || null,
      });
      toast.success("风险已添加");
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "创建失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加风险</DialogTitle>
          <DialogDescription>登记新的项目风险（Risk Register）。</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); handleSubmit(); }} className="grid gap-4 py-2">
          <div className="grid gap-2">
            <Label htmlFor="risk-title">标题 *</Label>
            <Input id="risk-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. 数据迁移失败风险" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-2">
              <Label htmlFor="risk-severity">严重度</Label>
              <Select value={severity} onValueChange={(v) => setSeverity(v as RiskSeverity)}>
                <SelectTrigger className="w-full" id="risk-severity"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {SEVERITY_OPTIONS.map((s) => (
                    <SelectItem key={s} value={s}>{RISK_SEVERITY_LABELS[s]}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="risk-category">分类</Label>
              <Input id="risk-category" value={category} onChange={(e) => setCategory(e.target.value)} placeholder="e.g. integration" />
            </div>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="risk-desc">描述</Label>
            <Textarea id="risk-desc" value={description} onChange={(e) => setDescription(e.target.value)} rows={3} />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>取消</Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              添加
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
