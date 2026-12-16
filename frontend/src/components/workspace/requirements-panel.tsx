"use client";

import { useState } from "react";
import { Check, Loader2, Plus, RefreshCw, Search, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { useProjectAccess } from "@/lib/project-access";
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
import { AsyncError } from "@/components/async-error";
import { EditRequirementDialog } from "@/components/workspace/edit-requirement-dialog";
import {
  REQUIREMENT_CATEGORY_LABELS,
  REQUIREMENT_STATUS_LABELS,
  type Requirement,
} from "@/lib/types";

const RISK: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
};

const RISK_BADGE_CLASS: Record<string, string> = {
  low: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/20",
  medium: "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/20",
  high: "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/20",
};

const PRIORITY_BADGE_CLASS: Record<string, string> = {
  P0: "bg-rose-500/10 text-rose-700 dark:text-rose-300",
  P1: "bg-amber-500/10 text-amber-700 dark:text-amber-300",
  P2: "bg-muted text-muted-foreground",
};

export function RequirementsPanel({
  projectId,
  onNavigate,
  focusTarget,
  onFocusConsumed,
}: {
  projectId: string;
  onNavigate?: (tab: string, kind: "component" | "requirement", id: string) => void;
  focusTarget?: { tab: string; kind: string; id: string } | null;
  onFocusConsumed?: () => void;
}) {
  const { canEdit } = useProjectAccess();
  const { data, error, reload, setData } = useAsyncData(async () => {
    const [rows, report, history] = await Promise.all([
      api.listRequirements(projectId),
      api.requirementReviewTimed(projectId),
      api.requirementReviewHistory(projectId),
    ]);
    return { rows, risks: report.risks, history };
  }, [projectId]);

  const [editing, setEditing] = useState<Requirement | null | undefined>();
  const [confirmDelete, setConfirmDelete] = useState<Requirement | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [risk, setRisk] = useState("all");
  const [category, setCategory] = useState("all");
  const [source, setSource] = useState("all");
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [module, setModule] = useState("all");
  const [obligation, setObligation] = useState("all");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");
  const [groupReview, setGroupReview] = useState(false);

  if (error) return <AsyncError error={error} onRetry={reload} />;
  if (!data) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载需求清单…
      </div>
    );
  }

  const { rows, risks, history } = data;
  const visibleEditing =
    editing !== undefined
      ? editing
      : focusTarget?.kind === "requirement"
        ? rows.find((r) => r.id === focusTarget.id)
        : undefined;

  const sortedRows = [...rows].sort((a, b) => a.code.localeCompare(b.code, undefined, { numeric: true }));
  const q = search.trim().toLowerCase();
  const filtered = sortedRows.filter(
    (r) =>
      (obligation === "all" || risks[r.id]?.obligation_types?.includes(obligation)) &&
      (module === "all" || (r.title.includes("·") && r.title.split("·")[0].trim() === module)) &&
      (risk === "all" || risks[r.id]?.risk === risk) &&
      (category === "all" || r.category === category) &&
      (source === "all" || (r.source_id ?? "unknown") === source) &&
      (status === "all" || r.status === status) &&
      (!q || `${r.code} ${r.title} ${r.description ?? ""}`.toLowerCase().includes(q)),
  );

  const chosen = sortedRows.filter((r) => selected.includes(r.id));
  const lowRiskChosen = chosen.filter((r) => risks[r.id]?.risk === "low");
  const restricted = chosen.filter((r) => risks[r.id]?.risk !== "low").length;
  const confirmedCount = rows.filter((r) => r.status === "confirmed").length;
  const pendingRows = sortedRows.filter((r) => r.status === "proposed");

  async function run(action: () => Promise<unknown>, successMsg?: string, refresh = true) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      if (successMsg) toast.success(successMsg);
      notifyProjectChanged(projectId);
      if (refresh) reload();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  function resetPage(setter: (v: string) => void, value: string) {
    setter(value);
    setPage(0);
  }

  async function batch(action: "confirm" | "return" | "clarify", group_reviewed = false) {
    await run(
      async () => {
        const res = await api.batchReview(projectId, {
          group_reviewed,
          request_id: crypto.randomUUID(),
          requirement_ids: selected,
          action,
          fingerprints: Object.fromEntries(
            chosen
              .filter((r) => risks[r.id]?.fingerprint)
              .map((r) => [r.id, risks[r.id].fingerprint]),
          ),
        });
        const failText = res.failures
          .map((f) => `${rows.find((r) => r.id === f.id)?.code ?? f.id}：${f.reason}`)
          .join("；");
        setResult(`批量操作完成：成功 ${res.succeeded} 条${res.failed ? `，跳过/失败 ${res.failed} 条（${failText}）` : ""}`);
        if (res.failures.some((f) => !f.reason.includes("中高风险"))) {
          reload();
        } else {
          const statuses = new Map(res.changes.map((c) => [c.id, c.after]));
          const nextHistory = await api.requirementReviewHistory(projectId);
          setData({
            ...data!,
            history: nextHistory,
            rows: rows.map((r) => (statuses.has(r.id) ? { ...r, status: statuses.get(r.id)! } : r)),
            risks: Object.fromEntries(
              Object.entries(risks).map(([id, value]) => [
                id,
                statuses.has(id) ? { ...value, human_confirmed: statuses.get(id) === "confirmed" } : value,
              ]),
            ),
          });
        }
        setSelected([]);
        setGroupReview(false);
      },
      undefined,
      false,
    );
  }

  const modules = Array.from(
    new Set(
      rows
        .filter((r) => r.title.includes("·"))
        .map((r) => r.title.split("·")[0].trim())
        .filter(Boolean),
    ),
  );
  const sources = Array.from(new Set(rows.map((r) => r.source_id).filter((id): id is string => Boolean(id))));

  async function confirmOneInPlace(r: Requirement) {
    await run(
      async () => {
        await api.confirmRequirement(projectId, r.id);
        setData({
          ...data!,
          rows: rows.map((item) => (item.id === r.id ? { ...item, status: "confirmed" } : item)),
          risks: {
            ...risks,
            ...(risks[r.id] ? { [r.id]: { ...risks[r.id], human_confirmed: true } } : {}),
          },
        });
      },
      `${r.code} 已确认`,
      false,
    );
  }

  async function confirmSelectedIndividually() {
    const targets = chosen.filter((r) => r.status !== "confirmed");
    if (!targets.length) {
      toast.info("所选需求均已确认");
      return;
    }
    await run(
      async () => {
        const doneIds = new Set<string>();
        for (const item of targets) {
          await api.confirmRequirement(projectId, item.id);
          doneIds.add(item.id);
        }
        setData({
          ...data!,
          rows: rows.map((item) => (doneIds.has(item.id) ? { ...item, status: "confirmed" } : item)),
        });
        setResult(`已批量确认 ${doneIds.size} 条需求`);
        setSelected([]);
      },
      `已确认 ${targets.length} 条需求`,
      false,
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-0.5">
          <p className="text-[13px] text-muted-foreground">
            共 <strong className="text-foreground">{rows.length}</strong> 条需求，已人工确认{" "}
            <strong className="text-foreground">{confirmedCount}</strong> 条。低风险支持一键批量确认，中风险支持对照后整组确认，高风险建议逐条审核。
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            disabled={!canEdit || busy}
            onClick={() => run(() => api.analyzeRequirements(projectId), "需求提取完成")}
          >
            {busy ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Wand2 className="mr-1.5 h-3.5 w-3.5" />}
            从材料提取需求
          </Button>
          <Button size="sm" variant="outline" disabled={!canEdit || busy} onClick={() => setEditing(null)}>
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            新增需求
          </Button>
          <Button size="sm" variant="ghost" onClick={reload}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            刷新
          </Button>
        </div>
      </div>

      {/* 筛选栏 */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-xl border bg-card p-3 text-xs">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />
          <input
            aria-label="搜索需求"
            placeholder="按编号、标题或描述搜索…"
            className="h-8 w-full rounded-md border bg-background pl-8 pr-2.5 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={search}
            onChange={(e) => resetPage(setSearch, e.target.value)}
          />
        </div>
        <select
          aria-label="风险筛选"
          className="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          value={risk}
          onChange={(e) => resetPage(setRisk, e.target.value)}
        >
          <option value="all">全部风险</option>
          {Object.entries(RISK).map(([v, l]) => (
            <option key={v} value={v}>{l}</option>
          ))}
        </select>
        <select
          aria-label="状态筛选"
          className="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          value={status}
          onChange={(e) => resetPage(setStatus, e.target.value)}
        >
          <option value="all">全部状态</option>
          {Object.entries(REQUIREMENT_STATUS_LABELS).map(([v, l]) => (
            <option key={v} value={v}>{l}</option>
          ))}
        </select>
        <select
          aria-label="类型筛选"
          className="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          value={category}
          onChange={(e) => resetPage(setCategory, e.target.value)}
        >
          <option value="all">全部分类</option>
          {Object.entries(REQUIREMENT_CATEGORY_LABELS).map(([v, l]) => (
            <option key={v} value={v}>{l}</option>
          ))}
        </select>
        {modules.length > 1 && (
          <select
            aria-label="模块筛选"
            className="h-8 max-w-[160px] rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
            value={module}
            onChange={(e) => resetPage(setModule, e.target.value)}
          >
            <option value="all">全部模块</option>
            {modules.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
        )}
        <select
          aria-label="义务类型筛选"
          className="h-8 rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
          value={obligation}
          onChange={(e) => resetPage(setObligation, e.target.value)}
        >
          <option value="all">全部义务类型</option>
          {Object.entries({
            sla: "SLA 服务",
            qualification: "资质与评分",
            scope: "范围边界",
            integration: "系统集成",
            deployment: "部署约束",
            general: "常规功能",
          }).map(([v, l]) => (
            <option key={v} value={v}>{l}</option>
          ))}
        </select>
        {sources.length > 0 && (
          <select
            aria-label="来源筛选"
            className="h-8 max-w-[160px] rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
            value={source}
            onChange={(e) => resetPage(setSource, e.target.value)}
          >
            <option value="all">全部来源</option>
            <option value="unknown">未关联来源</option>
            {sources.map((id) => {
              const matched = rows.find((r) => r.source_id === id);
              const title = matched ? risks[matched.id]?.source_title : undefined;
              return (
                <option key={id} value={id}>
                  {title || "客户材料"}
                </option>
              );
            })}
          </select>
        )}
      </div>

      {/* 批量操作栏 */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-muted/20 px-3 py-2 text-xs">
        <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => setSelected(filtered.map((r) => r.id))}>
          全选当前筛选（{filtered.length}）
        </Button>
        {selected.length > 0 && (
          <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setSelected([])}>
            清空选择
          </Button>
        )}
        <span className="text-muted-foreground">
          已选 <strong className="text-foreground">{selected.length}</strong> 条
          {restricted > 0 && `（含 ${restricted} 条中高风险）`}
        </span>
        <div className="ml-auto flex flex-wrap gap-1.5">
          {lowRiskChosen.length > 0 && restricted === 0 ? (
            <Button
              size="sm"
              className="h-7 text-xs"
              disabled={!canEdit || busy || !selected.length}
              onClick={() => batch("confirm")}
            >
              <Check className="mr-1 h-3 w-3" />
              批量确认低风险（{lowRiskChosen.length}）
            </Button>
          ) : (
            <Button
              size="sm"
              className="h-7 text-xs"
              disabled={!canEdit || busy || !chosen.some((r) => r.status !== "confirmed")}
              onClick={confirmSelectedIndividually}
            >
              <Check className="mr-1 h-3 w-3" />
              批量确认已选（{chosen.filter((r) => r.status !== "confirmed").length}）
            </Button>
          )}
          <Button
            size="sm"
            variant="secondary"
            className="h-7 text-xs"
            disabled={
              !canEdit ||
              busy ||
              !chosen.length ||
              chosen.length > 50 ||
              chosen.some((r) => risks[r.id]?.risk !== "medium")
            }
            onClick={() => setGroupReview(true)}
          >
            对照确认中风险组
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs"
            disabled={!canEdit || busy || !selected.length}
            onClick={() => batch("clarify")}
          >
            标记待澄清
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs"
            disabled={!canEdit || busy || !selected.length}
            onClick={() => batch("return")}
          >
            撤销确认
          </Button>
        </div>
      </div>

      {groupReview && (
        <section
          role="dialog"
          aria-label="中风险原文并列审核"
          className="space-y-3 rounded-xl border border-amber-500/40 bg-card p-4 shadow-sm"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">中风险对照审核（{chosen.length} 条）</h3>
            <Button size="sm" variant="ghost" onClick={() => setGroupReview(false)}>取消</Button>
          </div>
          <div className="max-h-80 divide-y overflow-auto rounded-lg border">
            {chosen.map((r) => (
              <div className="grid gap-3 p-3 text-xs md:grid-cols-2" key={r.id}>
                <div className="space-y-1">
                  <p className="font-semibold">{r.code} {r.title}</p>
                  <p className="text-muted-foreground">{r.description}</p>
                  {risks[r.id]?.reasons?.length ? (
                    <p className="text-amber-700 dark:text-amber-300">{risks[r.id].reasons.join("；")}</p>
                  ) : null}
                </div>
                <blockquote className="border-l-2 pl-3 text-muted-foreground">
                  <p className="font-medium text-foreground">{risks[r.id]?.source_title || "来源原文"}</p>
                  <p className="mt-1 whitespace-pre-wrap">{r.source_quote || "无摘录"}</p>
                </blockquote>
              </div>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => setGroupReview(false)}>取消</Button>
            <Button
              size="sm"
              disabled={busy || !chosen.length || chosen.length > 50 || chosen.some((r) => risks[r.id]?.risk !== "medium")}
              onClick={() => batch("confirm", true)}
            >
              我已对照原文，整组确认
            </Button>
          </div>
        </section>
      )}

      {result && (
        <p role="status" className="rounded-lg border bg-muted/40 px-3 py-2 text-xs text-foreground">
          {result}
        </p>
      )}

      {/* 需求列表 */}
      {filtered.length === 0 ? (
        <div className="rounded-xl border border-dashed px-6 py-12 text-center text-[13px] text-muted-foreground">
          {rows.length === 0
            ? "暂无需求。请先在「客户材料」上传需求文档，再点击上方「从材料提取需求」。"
            : "当前筛选条件下没有匹配的需求。"}
        </div>
      ) : (
        <div className="space-y-2">
          {filtered.slice(page * 30, (page + 1) * 30).map((r) => {
            const info = risks[r.id];
            const riskKey = info?.risk ?? "low";
            return (
              <details key={r.id} className="rounded-xl border bg-card px-4 py-2.5" data-req-id={r.id}>
                <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-[13px]">
                  <input
                    aria-label={`选择 ${r.code}`}
                    type="checkbox"
                    className="rounded border-input"
                    checked={selected.includes(r.id)}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) =>
                      setSelected(
                        e.target.checked
                          ? [...selected, r.id]
                          : selected.filter((id) => id !== r.id),
                      )
                    }
                  />
                  <span className="font-mono text-xs font-semibold text-muted-foreground">{r.code}</span>
                  <span className="min-w-0 flex-1 font-medium">{r.title}</span>
                  <Badge variant="secondary" className={`text-[10.5px] ${PRIORITY_BADGE_CLASS[r.priority] ?? ""}`}>
                    {r.priority}
                  </Badge>
                  <Badge variant="outline" className={`text-[10.5px] ${RISK_BADGE_CLASS[riskKey] ?? ""}`}>
                    {RISK[riskKey] ?? "待评估"}
                  </Badge>
                  <Badge variant={r.status === "confirmed" ? "default" : "outline"} className="text-[10.5px]">
                    {REQUIREMENT_STATUS_LABELS[r.status]}
                  </Badge>
                </summary>
                <div className="mt-3 space-y-2.5 border-t pt-3 text-[13px]">
                  <p className="whitespace-pre-wrap leading-relaxed text-foreground/90">
                    {r.description || "未填写详细描述"}
                  </p>
                  <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
                    <span>分类：{REQUIREMENT_CATEGORY_LABELS[r.category]}</span>
                    {info?.source_title && <span>来源：{info.source_title}</span>}
                    {r.assumption && <span>待确认 / 假设：{r.assumption}</span>}
                  </div>
                  {r.source_quote && (
                    <blockquote className="rounded-md border-l-2 border-primary/40 bg-muted/30 px-3 py-2 text-xs whitespace-pre-wrap text-muted-foreground">
                      原文摘录：{r.source_quote}
                    </blockquote>
                  )}
                  {info?.reasons && info.reasons.length > 0 && (
                    <p className="text-xs text-amber-700 dark:text-amber-300">
                      风险提示：{info.reasons.join("；")}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button size="sm" variant="outline" className="h-7 text-xs" disabled={!canEdit || busy} onClick={() => setEditing(r)}>
                      编辑需求
                    </Button>
                    <Button
                      size="sm"
                      className="h-7 text-xs"
                      disabled={!canEdit || busy || r.status === "confirmed"}
                      onClick={() => confirmOneInPlace(r)}
                    >
                      确认 {r.code}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 text-xs"
                      disabled={!canEdit || busy || r.status === "rejected"}
                      onClick={() => run(() => api.rejectRequirement(projectId, r.id), `${r.code} 已驳回`)}
                    >
                      驳回
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 text-xs"
                      onClick={() => onNavigate?.("architecture", "requirement", r.id)}
                    >
                      查看架构关联
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto h-7 text-xs text-muted-foreground hover:text-destructive"
                      disabled={!canEdit || busy}
                      onClick={() => setConfirmDelete(r)}
                      aria-label={`删除需求 ${r.code}`}
                    >
                      <Trash2 className="mr-1 h-3 w-3" />
                      删除
                    </Button>
                  </div>
                </div>
              </details>
            );
          })}
        </div>
      )}

      {filtered.length > 30 && (
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            第 {page + 1} / {Math.max(1, Math.ceil(filtered.length / 30))} 页（共 {filtered.length} 条）
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>
              上一页
            </Button>
            <Button size="sm" variant="outline" disabled={(page + 1) * 30 >= filtered.length} onClick={() => setPage(page + 1)}>
              下一页
            </Button>
          </div>
        </div>
      )}

      {rows.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-muted/20 px-4 py-3 text-[13px]">
          <span className="text-muted-foreground">
            {pendingRows.length === 0
              ? `全部 ${rows.length} 条需求已确认，可进入下一步生成方案蓝图。`
              : `已确认 ${confirmedCount}/${rows.length} 条需求（剩余 ${pendingRows.length} 条待确认）。`}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            {pendingRows.length > 0 && canEdit && (
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => setSelected(pendingRows.map((r) => r.id))}
              >
                选中全部待确认（{pendingRows.length}）
              </Button>
            )}
            {onNavigate && (
              <Button
                size="sm"
                onClick={() => onNavigate("solution", "requirement", rows[0].id)}
              >
                下一步：生成方案蓝图
              </Button>
            )}
          </div>
        </div>
      )}

      {history.length > 0 && (
        <details className="rounded-xl border bg-card px-4 py-2.5 text-xs">
          <summary className="cursor-pointer font-medium text-muted-foreground">
            审核记录（最近 {Math.min(history.length, 20)} 条）
          </summary>
          <div className="mt-2 space-y-1.5 border-t pt-2 text-muted-foreground">
            {history.slice(0, 20).map((h) => (
              <p key={h.id}>
                {new Date(h.created_at).toLocaleString()} ·{" "}
                {({ confirm: "确认", return: "撤销确认", clarify: "标记待澄清", edit: "编辑" } as Record<string, string>)[h.action] ?? h.action}{" "}
                · 成功 {h.details.succeeded} 条
                {h.details.changes.length > 0 && `（${h.details.changes.map((c) => c.code).slice(0, 5).join("、")}${h.details.changes.length > 5 ? "…" : ""}）`}
              </p>
            ))}
          </div>
        </details>
      )}

      {visibleEditing !== undefined && (
        <EditRequirementDialog
          projectId={projectId}
          item={visibleEditing}
          onClose={() => {
            setEditing(undefined);
            onFocusConsumed?.();
          }}
          onSaved={() => {
            setEditing(undefined);
            onFocusConsumed?.();
            notifyProjectChanged(projectId);
            reload();
          }}
        />
      )}

      <AlertDialog open={confirmDelete !== null} onOpenChange={(v) => !v && setConfirmDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除需求「{confirmDelete?.code}」？</AlertDialogTitle>
            <AlertDialogDescription>
              将永久删除需求「{confirmDelete?.title}」，此操作不可撤销。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>取消</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={busy}
              onClick={() => {
                if (!confirmDelete) return;
                const target = confirmDelete;
                setConfirmDelete(null);
                void run(() => api.deleteRequirement(projectId, target.id), `${target.code} 已删除`);
              }}
            >
              确认删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
