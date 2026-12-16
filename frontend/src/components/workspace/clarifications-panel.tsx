"use client";

import { useMemo, useState } from "react";
import { HelpCircle, Loader2, MessageCircleQuestion, Plus, Trash2, Wand2 } from "lucide-react";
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
  DialogTrigger,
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
  CLARIFICATION_PRIORITY_LABELS,
  type Clarification,
  type ClarificationPriority,
} from "@/lib/types";

const PRIORITY_OPTIONS = Object.keys(CLARIFICATION_PRIORITY_LABELS) as ClarificationPriority[];
const PRIORITY_RANK: Record<ClarificationPriority, number> = { critical: 0, high: 1, medium: 2 };

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

interface ClarificationsPanelProps {
  projectId: string;
}

export function ClarificationsPanel({ projectId }: ClarificationsPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: items,
    error,
    reload,
  } = useAsyncData(() => api.listClarifications(projectId), [projectId], {
    errorMessage: "澄清问题加载失败",
  });
  const [generating, setGenerating] = useState(false);
  const [deleting, setDeleting] = useState<Clarification | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [answering, setAnswering] = useState<Clarification | null>(null);
  const [filterText, setFilterText] = useState("");
  const [filterStatus, setFilterStatus] = useState("all");
  const [filterPriority, setFilterPriority] = useState("all");

  const { openItems, answeredItems, filteredCount } = useMemo(() => {
    const kw = filterText.trim().toLowerCase();
    const matched = (items ?? []).filter((item) => {
      if (filterStatus !== "all" && item.status !== filterStatus) return false;
      if (filterPriority !== "all" && item.priority !== filterPriority) return false;
      if (!kw) return true;
      return (
        item.question.toLowerCase().includes(kw) ||
        (item.why ?? "").toLowerCase().includes(kw) ||
        (item.answer ?? "").toLowerCase().includes(kw)
      );
    });
    const byPriority = (a: Clarification, b: Clarification) =>
      PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority];
    return {
      openItems: matched.filter((i) => i.status === "open").sort(byPriority),
      answeredItems: matched.filter((i) => i.status === "answered").sort(byPriority),
      filteredCount: matched.length,
    };
  }, [items, filterText, filterStatus, filterPriority]);

  function resetFilter() {
    setFilterText("");
    setFilterStatus("all");
    setFilterPriority("all");
  }

  function renderCard(item: Clarification) {
    return (
      <div key={item.id} className="rounded-xl border bg-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <PriorityBadge priority={item.priority} />
            <span className="text-sm font-medium">{item.question}</span>
            <Badge variant={item.status === "answered" ? "secondary" : "outline"}>
              {item.status === "answered" ? "已回答" : "Open"}
            </Badge>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {item.status === "open" && (
              <Button variant="ghost" size="sm" className="h-7" onClick={() => setAnswering(item)} disabled={!canEdit}>答复</Button>
            )}
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-muted-foreground hover:text-destructive"
              onClick={() => setDeleting(item)}
              disabled={!canEdit}
              aria-label={`删除 ${item.question}`}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        {item.why && (
          <p className="mt-2 text-[12px] text-muted-foreground">
            <span className="font-medium text-foreground/70">为什么需要：</span>
            {item.why}
          </p>
        )}
        {item.answer && (
          <p className="mt-1.5 rounded-lg bg-emerald-50/70 px-3 py-2 text-[12px] dark:bg-emerald-900/20">
            <span className="font-medium text-emerald-700">回答：</span>
            {item.answer}
          </p>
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
      const created = await api.generateClarifications(projectId);
      toast.success(created.length ? `生成 ${created.length} 个待澄清问题` : "无新问题（已全部覆盖）");
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  async function handleDelete() {
    if (!deleting || deleteBusy) return;
    setDeleteBusy(true);
    try {
      await api.deleteClarification(projectId, deleting.id);
      toast.success("澄清问题已删除");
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
          Clarification Agent 找出会影响方案设计的未知项；按 Critical → High →
          Medium 排序，Answer 后进入下一轮客户会议输入。
        </p>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            生成澄清问题
          </Button>
          <CreateClarificationDialog projectId={projectId} onCreated={reload} />
        </div>
      </div>

      {items !== null && items.length > 0 && (
        <FilterBar
          searchValue={filterText}
          onSearchChange={setFilterText}
          searchPlaceholder="搜索问题、回答…"
          selects={[
            {
              value: filterStatus,
              onChange: setFilterStatus,
              ariaLabel: "按状态筛选",
              allLabel: "全部状态",
              options: [
                { value: "open", label: "待答复" },
                { value: "answered", label: "已回答" },
              ],
            },
            {
              value: filterPriority,
              onChange: setFilterPriority,
              ariaLabel: "按优先级筛选",
              allLabel: "全部优先级",
              options: PRIORITY_OPTIONS.map((p) => ({ value: p, label: CLARIFICATION_PRIORITY_LABELS[p] })),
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
          正在加载澄清问题…
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-14 text-center">
          <MessageCircleQuestion className="mb-2 h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂无待澄清问题</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            点击 Generate 检测当前输入中尚未覆盖的关键信息（预算、时间线、集成清单等）。
          </p>
          <Button size="sm" className="mt-4 gap-1.5" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
            立即生成澄清问题
          </Button>
        </div>
      ) : filteredCount === 0 ? (
        <FilterEmptyState onClear={resetFilter} />
      ) : (
        <div className="space-y-5">
          {openItems.length > 0 && (
            <section className="space-y-2.5">
              <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                待答复
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-normal text-amber-700 dark:bg-amber-900/25 dark:text-amber-400">
                  {openItems.length}
                </span>
              </h3>
              {openItems.map((item) => renderCard(item))}
            </section>
          )}
          {answeredItems.length > 0 && (
            <section className="space-y-2.5">
              <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                已回答
                <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-normal text-muted-foreground">
                  {answeredItems.length}
                </span>
              </h3>
              {answeredItems.map((item) => renderCard(item))}
            </section>
          )}
        </div>
      )}

      {answering && (
        <AnswerClarificationDialog
          projectId={projectId}
          item={answering}
          onSaved={() => {
            setAnswering(null);
            reload();
          }}
          onClose={() => setAnswering(null)}
        />
      )}

      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除澄清问题？</AlertDialogTitle>
            <AlertDialogDescription>
              &ldquo;{deleting?.question}&rdquo; 将被永久删除。
            </AlertDialogDescription>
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

function PriorityBadge({ priority }: { priority: ClarificationPriority }) {
  const styles: Record<ClarificationPriority, string> = {
    critical: "bg-red-100 text-red-700 border-red-200 dark:bg-red-900/25 dark:text-red-400 dark:border-red-700/60",
    high: "bg-amber-100 text-amber-700 border-amber-200 dark:bg-amber-900/25 dark:text-amber-400 dark:border-amber-700/60",
    medium: "bg-blue-100 text-blue-700 border-blue-200 dark:bg-blue-900/25 dark:text-blue-400 dark:border-blue-700/60",
  };
  return <Badge variant="outline" className={styles[priority]}>{CLARIFICATION_PRIORITY_LABELS[priority]}</Badge>;
}

interface CreateClarificationDialogProps {
  projectId: string;
  onCreated: () => void;
}

function CreateClarificationDialog({ projectId, onCreated }: CreateClarificationDialogProps) {
  const { canEdit } = useProjectAccess();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [question, setQuestion] = useState("");
  const [why, setWhy] = useState("");
  const [priority, setPriority] = useState<ClarificationPriority>("high");
  useUnsavedChanges(open && (!!question.trim() || !!why.trim() || priority !== "high"), undefined, undefined, () => {
    setOpen(false); setQuestion(""); setWhy(""); setPriority("high");
  });

  async function handleSubmit() {
    if (!question.trim()) {
      toast.error("请填写澄清问题");
      return;
    }
    setSaving(true);
    try {
      await api.createClarification(projectId, {
        question: question.trim(),
        why: why.trim() || null,
        priority,
      });
      toast.success("澄清问题已添加");
      setOpen(false);
      setQuestion("");
      setWhy("");
      setPriority("high");
      onCreated();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "创建失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button size="sm" disabled={!canEdit} />}>
        <Plus className="mr-1.5 h-4 w-4" />
        添加问题
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加澄清问题</DialogTitle>
          <DialogDescription>手动补充待澄清问题。</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); handleSubmit(); }} className="grid gap-4 py-2">
          <div className="grid gap-2">
            <Label htmlFor="cl-q">问题 *</Label>
            <Input id="cl-q" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. 是否需要多语言支持？" />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="cl-p">优先级</Label>
            <Select value={priority} onValueChange={(v) => setPriority(v as ClarificationPriority)}>
              <SelectTrigger className="w-full" id="cl-p"><SelectValue /></SelectTrigger>
              <SelectContent>
                {PRIORITY_OPTIONS.map((p) => (
                  <SelectItem key={p} value={p}>{CLARIFICATION_PRIORITY_LABELS[p]}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="cl-why">为什么需要</Label>
            <Textarea id="cl-why" value={why} onChange={(e) => setWhy(e.target.value)} rows={3} placeholder="该信息将如何影响方案设计" />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)} disabled={saving}>取消</Button>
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

interface AnswerClarificationDialogProps {
  projectId: string;
  item: Clarification;
  onSaved: () => void;
  onClose: () => void;
}

function AnswerClarificationDialog({ projectId, item, onSaved, onClose }: AnswerClarificationDialogProps) {
  const [saving, setSaving] = useState(false);
  const [answer, setAnswer] = useState(item.answer ?? "");
  const dirty = answer.trim() !== (item.answer ?? "").trim() && !!answer.trim();
  useUnsavedChanges(dirty, undefined, undefined, onClose);

  async function handleSubmit() {
    if (!answer.trim()) {
      toast.error("请填写答复");
      return;
    }
    setSaving(true);
    try {
      await api.answerClarification(projectId, item.id, answer.trim());
      toast.success("已答复");
      onSaved();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "答复失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <HelpCircle className="h-4 w-4 text-muted-foreground" />
            {item.question}
          </DialogTitle>
          <DialogDescription>记录客户回答，作为下一轮会议与方案设计的输入。</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); handleSubmit(); }} className="grid gap-4 py-2">
          <Textarea value={answer} onChange={(e) => setAnswer(e.target.value)} rows={5} placeholder="客户回答…" />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>取消</Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              保存回答
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
