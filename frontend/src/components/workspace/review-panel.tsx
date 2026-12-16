"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ClipboardList,
  Gauge,
  Info,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Target,
  Wand2,
} from "lucide-react";
import { toast } from "sonner";
import { TrendingUp } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { ReviewTrendChart } from "@/components/workspace/review-trend-chart";
import type {
  Review,
  ReviewFinding,
  ReviewGateDecision,
  ReviewGateStatus,
} from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";

interface ReviewPanelProps {
  projectId: string;
}

const SEVERITY_STYLES: Record<string, string> = {
  high: "bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-400 dark:border-red-700/60",
  medium: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  low: "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
};

const SEVERITY_LABELS: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};

/** 阻断类别的展示标签（纯文案映射；Gate 判定一律来自后端 decisions）。 */
const BLOCKING_CATEGORY_LABELS: Record<string, string> = {
  scope_conflict: "范围冲突",
  unsupported_customer_fact: "无依据断言",
  critical_hallucination: "严重臆造",
  requirement_conflict: "需求冲突",
  security_compliance_conflict: "安全合规冲突",
};

function blockingCategoryLabel(category: string | null): string {
  if (!category) return "";
  return BLOCKING_CATEGORY_LABELS[category] ?? category;
}

/** 评审评分趋势（复用架构面板抽出的图表组件；无记录时不占位）。 */
function ReviewTrendCard({ projectId, hasReviews }: { projectId: string; hasReviews: boolean }) {
  const { data: trend, error, reload } = useAsyncData(
    () => api.getReviewTrend(projectId),
    [projectId],
    { errorMessage: "评审趋势加载失败", enabled: hasReviews },
  );
  if (!hasReviews) return null;
  if (error) return <AsyncError error={error} onRetry={reload} compact />;
  if (!trend || trend.count === 0) return null;
  return (
    <Card className="rounded-xl">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0 px-4 py-3">
        <CardTitle className="flex flex-wrap items-center gap-2 text-[14px]">
          <TrendingUp className="h-4 w-4 text-muted-foreground" />
          评审评分趋势
          <span className="text-[12px] font-normal text-muted-foreground">
            全部 {trend.count} 次评审（含三维分）
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="overflow-x-auto px-4 pb-4">
        <ReviewTrendChart trend={trend} />
      </CardContent>
    </Card>
  );
}

function scoreColor(score: number) {
  if (score >= 80) return "text-emerald-600";
  if (score >= 65) return "text-amber-600";
  return "text-red-600";
}

/**
 * B2-03 (P1-03): Review Gate banner — renders the backend gate state, nothing
 * is re-derived here. Review Gate is a separate mechanism from Project Health
 * Gate and from Release Gate: “无阻断项” never reads as “项目已可发布”.
 */
function ReviewGateBanner({
  gate,
  loading,
  syncing = false,
  error,
  onRetry,
}: {
  gate: ReviewGateStatus | null;
  loading: boolean;
  /** 有旧 Gate 数据但正等待与最新 Review 重新对齐（ID 不匹配）。 */
  syncing?: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  if (loading && !gate) {
    return (
      <div className="flex items-center gap-2 rounded-xl border px-4 py-3 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        {syncing ? "正在同步 Review Gate…" : "正在加载 Review Gate…"}
      </div>
    );
  }
  if (error && !gate) return <AsyncError error={error} onRetry={onRetry} compact />;
  if (!gate) return null;

  if (gate.state === "no_review") {
    return (
      <div className="rounded-xl border bg-muted/40 px-4 py-3">
        <div className="flex items-center gap-2">
          <Info className="h-4 w-4 text-muted-foreground" />
          <span className="text-[13.5px] font-semibold">Review Gate：尚未建立</span>
        </div>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">
          运行 Review 后才能判断当前方案是否允许自动生成下游正式结果。
        </p>
      </div>
    );
  }

  if (gate.state === "blocked") {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 dark:border-red-700/60 dark:bg-red-900/20">
        <div className="flex flex-wrap items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-red-600 dark:text-red-400" />
          <span className="text-[13.5px] font-semibold text-red-700 dark:text-red-400">
            Review Gate：已阻断
          </span>
          <Badge
            className="border-red-200 bg-red-100 text-red-700 dark:border-red-700/60 dark:bg-red-900/30 dark:text-red-400"
          >
            {gate.blockers.length} 项有效阻断
          </Badge>
        </div>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-red-700/80 dark:text-red-300/80">
          PoC / Delivery / Document 等自动正式生成会被阻断（409），直至重新运行 Review 消除阻断项。
        </p>
        <ul className="mt-2 space-y-2">
          {gate.blockers.map((b) => (
            <li
              key={b.finding_index}
              className="rounded-lg border border-red-200 bg-white/70 px-3 py-2 dark:border-red-800/50 dark:bg-red-950/20"
            >
              <p className="text-[12.5px] font-medium text-red-800 dark:text-red-200">
                {b.title}
                {b.category ? (
                  <span className="ml-1.5 rounded bg-red-100 px-1 py-0.5 text-[10.5px] font-semibold text-red-700 dark:bg-red-900/40 dark:text-red-300">
                    {blockingCategoryLabel(b.category)}
                  </span>
                ) : null}
              </p>
              <p className="mt-1 text-[12px] leading-relaxed text-red-700/80 dark:text-red-300/70">
                {b.reason}
              </p>
              {b.recommendation ? (
                <p className="mt-1 text-[12px] leading-relaxed text-red-700/80 dark:text-red-300/70">
                  <span className="font-medium">建议：</span>
                  {b.recommendation}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
        {gate.next_actions?.length ? (
          <ul className="mt-2 space-y-0.5 text-[12px] text-red-700/80 dark:text-red-300/70">
            {gate.next_actions.map((a) => (
              <li key={a} className="list-inside list-disc">
                {a}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    );
  }

  if (gate.state === "needs_review") {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 dark:border-amber-700/50 dark:bg-amber-900/20">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
          <span className="text-[13.5px] font-semibold text-amber-700 dark:text-amber-400">
            Review Gate：未阻断 · 有评审事项待处理
          </span>
        </div>
        <p className="mt-1.5 text-[12.5px] leading-relaxed text-amber-700/80 dark:text-amber-300/80">
          这些 finding 不会阻止下游生成，但输出仍可能需要人工处理后再交付。
        </p>
      </div>
    );
  }

  // state === "clear"
  return (
    <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 dark:border-emerald-700/50 dark:bg-emerald-900/20">
      <div className="flex items-center gap-2">
        <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
        <span className="text-[13.5px] font-semibold text-emerald-700 dark:text-emerald-400">
          Review Gate：无阻断项
        </span>
      </div>
      <p className="mt-1.5 text-[12.5px] leading-relaxed text-emerald-700/80 dark:text-emerald-300/80">
        当前最新 Review 没有阻断 finding。Review Gate 不是发布门槛，也不代表项目健康度。
      </p>
    </div>
  );
}

/**
 * Per-finding gate badge (latest Review only). Three classes:
 *  1. effective_blocking=true           → 阻断
 *  2. review_blocking && !effective     → Review 标记阻断 · Gate 已清除
 *  3. !review_blocking                  → 非阻断评审意见（severity=high 亦然）
 */
function FindingGateBadge({ decision }: { decision: ReviewGateDecision | undefined }) {
  if (!decision) return null;
  if (decision.effective_blocking) {
    return (
      <Badge
        variant="outline"
        className="border-red-200 bg-red-50 text-red-700 dark:border-red-700/60 dark:bg-red-900/20 dark:text-red-400"
      >
        <ShieldAlert className="mr-0.5 h-3 w-3" />
        阻断
        {decision.category ? ` · ${blockingCategoryLabel(decision.category)}` : ""}
      </Badge>
    );
  }
  if (decision.review_blocking) {
    return (
      <Badge
        variant="outline"
        className="border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-700/60 dark:bg-amber-900/20 dark:text-amber-400"
      >
        <AlertTriangle className="mr-0.5 h-3 w-3" />
        Review 标记阻断 · Gate 已清除
      </Badge>
    );
  }
  return (
    <Badge
      variant="outline"
      className="border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
    >
      非阻断评审意见
    </Badge>
  );
}

export function ReviewPanel({ projectId }: ReviewPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: reviews,
    error: loadError,
    loading,
    reload,
    setData: setReviews,
  } = useAsyncData(() => api.listReviews(projectId), [projectId], {
    errorMessage: "评审记录加载失败",
  });
  const {
    data: gate,
    error: gateError,
    loading: gateLoading,
    reload: reloadGate,
  } = useAsyncData(() => api.getReviewGate(projectId), [projectId], {
    errorMessage: "Review Gate 状态加载失败",
  });
  const [running, setRunning] = useState(false);

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  async function handleRun() {
    setRunning(true);
    try {
      const review = await api.createReview(projectId);
      setReviews([review, ...(reviews ?? [])]);
      // a new Review decides a new Gate state — refresh both
      reloadGate();
      toast.success("评审已完成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "评审失败");
    } finally {
      setRunning(false);
    }
  }

  // B2-03 follow-up (Gap A): the Gate must be ID-bound to the LATEST Review.
  // useAsyncData.reload() keeps the old resolved data while loading, so after a
  // new Review is created there is a deterministic window where reviews[0] is
  // R2 but `gate` still describes R1. Only a backend Gate whose review_id
  // equals the latest Review's id may render as the current Gate; otherwise the
  // UI shows a syncing state and never guesses blocked/clear/needs_review.
  const latestReview = (reviews ?? [])[0] ?? null;
  const gateMatchesLatest = latestReview
    ? gate?.review_id === latestReview.id
    : gate?.review_id == null;
  const currentGate = gateMatchesLatest ? gate : null;
  const gateSyncing = gateLoading || (gate != null && !gateMatchesLatest);

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载评审…
      </div>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as "暂无评审" + generate CTA
  if (loadError && !reviews) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          Solution Reviewer 独立于 Solution Architect，扮演 Enterprise Architecture Review Board。
        </p>
        <Button onClick={handleRun} disabled={!canEdit || running}>
          {running ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
          {(reviews ?? []).length ? "运行新评审" : "运行评审"}
        </Button>
      </div>

      <ReviewGateBanner
        gate={currentGate}
        loading={gateSyncing}
        syncing={gate != null && !gateMatchesLatest}
        error={gateError}
        onRetry={reloadGate}
      />

      <ReviewTrendCard projectId={projectId} hasReviews={(reviews ?? []).length > 0} />

      {(reviews ?? []).length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-16 text-center">
          <ShieldCheck className="mb-2 h-9 w-9 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂无评审记录</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            评审输出 overall_score、三维 scores（需求覆盖 / 安全 / 交付可行性）与 findings（含整改建议）。
            建议在 Blueprint 与 AI Design 生成后运行。
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {(reviews ?? []).map((review, idx) => (
            <ReviewCard
              key={review.id}
              projectId={projectId}
              review={review}
              isLatest={idx === 0}
              decisions={
                idx === 0 && gateMatchesLatest ? (gate?.decisions ?? null) : null
              }
              onChanged={reload}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function ReviewCard({
  projectId,
  review,
  isLatest,
  decisions,
  onChanged,
}: {
  projectId: string;
  review: Review;
  isLatest: boolean;
  /** Gate decisions for the LATEST review only; historical reviews stay
   *  untouched and never render a current blocking status. */
  decisions: ReviewGateDecision[] | null;
  onChanged: () => void;
}) {
  const { canEdit } = useProjectAccess();
  const [acknowledging, setAcknowledging] = useState(false);
  const [clarifyingIdx, setClarifyingIdx] = useState<number | null>(null);

  async function handleAcknowledge() {
    setAcknowledging(true);
    try {
      await api.acknowledgeReview(review.id);
      toast.success("评审已确认");
      onChanged();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "操作失败");
    } finally {
      setAcknowledging(false);
    }
  }

  async function handleClarify(findingIndex: number) {
    setClarifyingIdx(findingIndex);
    try {
      await api.clarifyFinding(projectId, review.id, findingIndex);
      // B2-03: 转 Clarification 不会清除旧 Review 的 Gate —— 需更新事实后重跑 Review
      toast.success("已转为 Clarification（Clarification 页签可见）。事实更新完成后请重新运行 Review。");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "操作失败");
    } finally {
      setClarifyingIdx(null);
    }
  }

  const created = new Date(review.created_at).toLocaleString("zh-CN", { hour12: false });

  return (
    <Card className="rounded-xl">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-3 space-y-0 px-4 py-3">
        <CardTitle className="flex items-center gap-3 text-[14px]">
          <Gauge className="h-4 w-4 text-muted-foreground" />
          <span>
            综合得分
            <span className={`ml-2 text-xl font-bold ${scoreColor(review.overall_score)}`}>
              {review.overall_score}
            </span>
            <span className="text-[12px] font-normal text-muted-foreground">/100</span>
          </span>
          {isLatest && <Badge variant="secondary">最新</Badge>}
          {review.status === "acknowledged" ? (
            <Badge variant="outline" className="bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-400">
              <Check className="mr-0.5 h-3 w-3" /> 已确认
            </Badge>
          ) : (
            <Badge variant="outline">待处理</Badge>
          )}
        </CardTitle>
        <div className="flex items-center gap-3 text-[12px] text-muted-foreground">
          <span>{created}</span>
          {review.status === "open" && (
            <Button variant="outline" size="sm" onClick={handleAcknowledge} disabled={!canEdit || acknowledging}>
              {acknowledging && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
              确认评审
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3 px-4 pb-4">
        <div className="grid gap-2 sm:grid-cols-3">
          <DimensionScore
            icon={Target}
            label="需求覆盖率"
            score={review.scores.requirement_coverage}
          />
          <DimensionScore icon={ShieldCheck} label="安全" score={review.scores.security} />
          <DimensionScore
            icon={AlertTriangle}
            label="交付可行性"
            score={review.scores.delivery_feasibility}
          />
        </div>

        <div className="space-y-2">
          <h4 className="text-[13px] font-semibold">Findings（{review.findings.length}）</h4>
          {review.findings.map((f: ReviewFinding, i) => (
            <FindingItem
              key={i}
              finding={f}
              // explicit ID match — never rely on array position staying coupled
              decision={decisions?.find((d) => d.finding_index === i)}
              clarifying={clarifyingIdx === i}
              canEdit={canEdit}
              onClarify={() => handleClarify(i)}
            />
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function FindingItem({
  finding,
  decision,
  clarifying,
  canEdit,
  onClarify,
}: {
  finding: ReviewFinding;
  decision: ReviewGateDecision | undefined;
  clarifying: boolean;
  canEdit: boolean;
  onClarify: () => void;
}) {
  const cleared = decision?.review_blocking && !decision?.effective_blocking;
  const blocked = decision?.effective_blocking;
  return (
    <div className="rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" className={SEVERITY_STYLES[finding.severity]}>
          {SEVERITY_LABELS[finding.severity] ?? finding.severity}
        </Badge>
        {decision && <FindingGateBadge decision={decision} />}
        <span className="text-[13px] font-medium">{finding.title}</span>
      </div>
      <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">
        {finding.description}
      </p>
      {cleared && decision?.reason ? (
        <p className="mt-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1.5 text-[12px] leading-relaxed text-amber-700 dark:border-amber-700/40 dark:bg-amber-900/20 dark:text-amber-300">
          <span className="font-medium">为何不再阻断：</span>
          {decision.reason}
        </p>
      ) : null}
      {blocked && decision?.reason ? (
        <p className="mt-1.5 rounded-md border border-red-200 bg-red-50 px-2 py-1.5 text-[12px] leading-relaxed text-red-700 dark:border-red-700/40 dark:bg-red-900/20 dark:text-red-300">
          <span className="font-medium">阻断原因：</span>
          {decision.reason}
        </p>
      ) : null}
      {cleared && decision ? (
        <details className="mt-1.5">
          <summary className="flex cursor-pointer items-center gap-0.5 text-[11.5px] text-muted-foreground">
            <ChevronDown className="h-3 w-3" />
            查看 grounding / scope 核验详情
          </summary>
          <div className="mt-1 rounded-md bg-muted/40 px-2 py-1.5 text-[11.5px] leading-relaxed text-muted-foreground">
            <p>
              grounding：{decision.grounding.checked ? "已核验" : "未核验"} · supported：{" "}
              {String(decision.grounding.supported)}
            </p>
            {decision.grounding.entities.length ? (
              <p>实体：{decision.grounding.entities.join("、")}</p>
            ) : null}
            <p>scope decision：{decision.scope_grounding.decision}</p>
          </div>
        </details>
      ) : null}
      <div className="mt-1.5 flex flex-wrap items-start justify-between gap-2">
        <p className="text-[12.5px] leading-relaxed text-muted-foreground">
          <span className="font-medium text-foreground/80">建议：</span>
          {finding.recommendation}
        </p>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 shrink-0 text-[11px]"
          disabled={!canEdit || clarifying}
          onClick={onClarify}
        >
          {clarifying ? (
            <Loader2 className="mr-1 h-3 w-3 animate-spin" />
          ) : (
            <ClipboardList className="mr-1 h-3 w-3" />
          )}
          转为 Clarification
        </Button>
      </div>
    </div>
  );
}

function DimensionScore({
  icon: Icon,
  label,
  score,
}: {
  icon: typeof Target;
  label: string;
  score: number;
}) {
  return (
    <div className="rounded-lg border bg-muted/30 px-3 py-2.5">
      <div className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />
        {label}
      </div>
      <div className={`mt-1 text-lg font-bold ${scoreColor(score)}`}>{score}</div>
    </div>
  );
}
