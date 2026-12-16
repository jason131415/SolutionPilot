"use client";

import { useEffect, useState } from "react";
import {
  CalendarRange,
  Check,
  Coins,
  GitBranch,
  LayoutDashboard,
  ListTree,
  Loader2,
  Milestone,
  ShieldAlert,
  Users,
  Wand2,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { useProjectAccess } from "@/lib/project-access";

interface DeliveryPanelProps {
  projectId: string;
}

const PHASE_COLORS: Record<number, string> = {
  1: "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/20 dark:text-blue-400 dark:border-blue-700/60",
  2: "bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-900/20 dark:text-violet-400 dark:border-violet-700/60",
  3: "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  4: "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
};

export function DeliveryPanel({ projectId }: DeliveryPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: dlv,
    error: loadError,
    loading,
    reload,
    setData: setDlv,
  } = useAsyncData(
    async () => {
      const data = await api.getDelivery(projectId);
      if (!data.plan) return { plan: null, estimate: null, board: null };
      const [est, brd] = await Promise.allSettled([
        api.getCostEstimate(projectId),
        api.getDeliveryBoard(projectId),
      ]);
      return {
        plan: data.plan,
        estimate: est.status === "fulfilled" ? est.value : null,
        board: brd.status === "fulfilled" ? brd.value : null,
      };
    },
    [projectId],
    { errorMessage: "交付计划加载失败" },
  );
  const plan = dlv?.plan ?? null;
  const estimate = dlv?.estimate ?? null;
  const board = dlv?.board ?? null;
  const [generating, setGenerating] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [genError, setGenError] = useState<string | null>(null);

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  async function handleConfirm() {
    setConfirming(true);
    try {
      await api.updateDelivery(projectId, { status: "confirmed" });
      toast.success("交付计划已确认");
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "确认失败");
    } finally {
      setConfirming(false);
    }
  }

  async function handleGenerate() {
    setGenerating(true);
    setGenError(null);
    try {
      await api.generateDelivery(projectId);
      toast.success("交付计划已生成");
      setDlv({ plan: dlv?.plan ?? null, estimate: null, board: null });
      reload();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "交付计划生成失败，请稍后重试";
      setGenError(msg);
      toast.error(msg);
    } finally {
      setGenerating(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载交付方案…
      </div>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as "暂无交付方案" + generate CTA
  if (loadError && !dlv) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  if (!plan) {
    return (
      <div className="space-y-4">
        {genError && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
            <p className="font-medium">交付计划生成未成功</p>
            <p className="mt-1 text-xs opacity-90">{genError}</p>
          </div>
        )}
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-16 text-center">
          <ListTree className="mb-2 h-9 w-9 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂无交付计划</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            基于当前已确认需求、方案蓝图与组件清单，自动生成项目阶段划分、里程碑、WBS 工作分解、资源配置与交付风险。
          </p>
          <Button className="mt-4" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            生成交付计划
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {genError && (
        <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
          <p className="font-medium">重新生成交付计划失败</p>
          <p className="mt-1 text-xs opacity-90">{genError}</p>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          交付计划 — 涵盖实施阶段、里程碑、WBS 任务拆解、人力配置与风险应对。
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {plan.status === "confirmed" ? (
            <Badge variant="outline" className="border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-700/60 dark:bg-emerald-900/20 dark:text-emerald-400">
              <Check className="mr-1 h-3 w-3" />
              已确认
            </Badge>
          ) : (
            <Button size="sm" onClick={handleConfirm} disabled={!canEdit || confirming}>
              {confirming ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Check className="mr-1.5 h-3.5 w-3.5" />}
              确认交付计划
            </Button>
          )}
          <Button variant="outline" size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Wand2 className="mr-1.5 h-3.5 w-3.5" />}
            重新生成
          </Button>
        </div>
      </div>

      {/* D2 交付看板：阶段泳道 + 里程碑时间线 */}
      {board && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <LayoutDashboard className="h-3.5 w-3.5 text-muted-foreground" />
            <h3 className="text-[14px] font-semibold">交付看板</h3>
            <span className="ml-auto text-[12px] text-muted-foreground">
              {board.stats.tasks} 任务 · 总工作量 {board.stats.total_days} 人日 · 关键路径{" "}
              {board.stats.critical_days} 天
            </span>
          </div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {board.phases.map((p, pi) => {
              const order = p.order ?? pi + 1;
              const items = board.wbs_by_phase[String(order)] ?? [];
              return (
                <div
                  key={order}
                  className={
                    "flex min-h-[120px] flex-col rounded-xl border p-2.5 " +
                    (items.length === 0
                      ? "border-dashed bg-transparent opacity-60"
                      : "border-border bg-muted/20")
                  }
                >
                  <div className="mb-2 flex items-center gap-2">
                    <Badge variant="outline" className={PHASE_COLORS[order] ?? ""}>
                      P{order}
                    </Badge>
                    <span className="text-[12.5px] font-semibold">{p.name}</span>
                    <span className="ml-auto text-[11px] text-muted-foreground">
                      {p.duration}
                    </span>
                  </div>
                  <div className="space-y-1.5">
                    {items.map((w) => {
                      const isCritical = board.critical_path.includes(w.code);
                      return (
                        <div
                          key={w.code}
                          className={
                            "rounded-lg border bg-card px-2.5 py-1.5 text-[12px] shadow-sm " +
                            (isCritical
                              ? "border-sky-300 ring-1 ring-sky-200 dark:border-sky-700 dark:ring-sky-800"
                              : "border-border")
                          }
                        >
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-[10.5px] text-muted-foreground">
                              {w.code}
                            </span>
                            {isCritical && (
                              <Badge
                                variant="outline"
                                className="px-1.5 py-0 text-[9.5px] text-sky-700 dark:text-sky-400"
                              >
                                关键路径
                              </Badge>
                            )}
                            <span className="ml-auto whitespace-nowrap text-[11px] text-muted-foreground">
                              {w.duration_days}d
                            </span>
                          </div>
                          <p className="mt-0.5 leading-snug text-foreground">{w.task}</p>
                          <div className="mt-1 flex items-center gap-1.5 text-[10.5px] text-muted-foreground">
                            <span>{w.owner}</span>
                            {w.depends_on.length > 0 && (
                              <span className="ml-auto font-mono">
                                ← {w.depends_on.join(", ")}
                              </span>
                            )}
                          </div>
                        </div>
                      );
                    })}
                    {items.length === 0 && (
                      <p className="py-2 text-center text-[11.5px] text-muted-foreground/50">
                        无任务
                      </p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          {/* 里程碑时间线 */}
          <div className="overflow-x-auto rounded-xl border bg-card px-4 py-3">
            <div className="flex items-center">
              {board.milestones.map((m, mi) => (
                <div key={m.name} className="flex flex-1 items-center last:flex-none">
                  <div className="flex min-w-[130px] flex-col items-center text-center">
                    <div className="flex h-3.5 w-3.5 items-center justify-center rounded-full bg-sky-500 ring-4 ring-sky-100 dark:ring-sky-950">
                      <div className="h-1.5 w-1.5 rounded-full bg-white" />
                    </div>
                    <p className="mt-1.5 text-[11.5px] font-medium leading-tight">{m.name}</p>
                    <p className="text-[10.5px] text-muted-foreground">{m.due_week ?? m.due}</p>
                  </div>
                  {mi < board.milestones.length - 1 && (
                    <div className="mx-1 mb-6 h-px flex-1 bg-sky-200 dark:bg-sky-900" />
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* B2-05 (P1-05): 工期依据 — every deadline carries a provenance */}
      {plan.schedule_basis && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <CalendarRange className="h-3.5 w-3.5 text-muted-foreground" />
            <h3 className="text-[14px] font-semibold">工期依据</h3>
          </div>
          <div className="rounded-xl border bg-card p-3">
            {plan.schedule_basis.customer_constraints.length > 0 ? (
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
                {plan.schedule_basis.customer_constraints.map((c, i) => (
                  <div key={i} className="flex items-center gap-1.5 text-[12.5px]">
                    <span className="font-medium">项目总周期 {c.period}</span>
                    <Badge
                      variant="outline"
                      className="border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-700/60 dark:bg-emerald-900/20 dark:text-emerald-400"
                    >
                      客户要求
                    </Badge>
                  </div>
                ))}
              </div>
            ) : (
              <p className="flex items-center text-[12.5px] text-muted-foreground">
                客户未提供正式项目周期
                <Badge
                  variant="outline"
                  className="ml-1.5 border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-700/60 dark:bg-amber-900/20 dark:text-amber-400"
                >
                  待确认
                </Badge>
              </p>
            )}
            {plan.schedule_basis.planning_estimates.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
                {plan.schedule_basis.planning_estimates.map((e, i) => (
                  <span key={i} className="flex items-center">
                    {e.name} {e.duration ?? e.due_week}
                    <ProvenanceBadge basis={e.basis} />
                  </span>
                ))}
              </div>
            )}
            <p className="mt-2 text-[11.5px] leading-relaxed text-muted-foreground">
              {plan.schedule_basis.notice}
            </p>
          </div>
        </div>
      )}

      {/* P2 成本估算 */}
      {estimate && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <Coins className="h-3.5 w-3.5 text-muted-foreground" />
            <h3 className="text-[14px] font-semibold">成本估算</h3>
            <span className="ml-auto text-[12px] text-muted-foreground">
              总投入 {estimate.total_effort_days} 人日 · {estimate.currency}
            </span>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            {[
              { label: "预算下限（无缓冲）", value: estimate.cost.low, cls: "text-emerald-600 dark:text-emerald-400" },
              { label: "预算中值（确定性估算）", value: estimate.cost.mid, cls: "text-sky-600 dark:text-sky-400" },
              { label: "预算上限（含风险缓冲）", value: estimate.cost.high, cls: "text-amber-600 dark:text-amber-400" },
            ].map((b) => (
              <Card key={b.label} className="rounded-xl">
                <CardContent className="px-4 py-3">
                  <p className="text-[11.5px] text-muted-foreground">{b.label}</p>
                  <p className={"mt-0.5 text-[20px] font-semibold tabular-nums " + b.cls}>
                    ¥{b.value.toLocaleString()}
                  </p>
                </CardContent>
              </Card>
            ))}
          </div>
          <div className="rounded-xl border bg-card p-3">
            <p className="text-[12px] font-medium text-muted-foreground">按角色人力投入</p>
            <div className="mt-2 space-y-1.5">
              {estimate.roles.map((r) => (
                <div key={r.role} className="flex items-center gap-2">
                  <span className="w-32 shrink-0 truncate text-[11.5px]">{r.role}</span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-sky-500/80"
                      style={{ width: `${Math.max(r.pct, 2)}%` }}
                    />
                  </div>
                  <span className="w-14 shrink-0 text-right text-[11px] tabular-nums text-muted-foreground">
                    {r.days} 人日
                  </span>
                  <span className="w-20 shrink-0 text-right text-[11.5px] font-medium tabular-nums">
                    ¥{r.cost.toLocaleString()}
                  </span>
                </div>
              ))}
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-muted-foreground">
              {estimate.basis}。{estimate.assumptions.join("；")}
            </p>
          </div>
        </div>
      )}

      {/* Phases */}
      <div className="grid gap-3">
        <div className="flex items-center gap-2">
          <CalendarRange className="h-3.5 w-3.5 text-muted-foreground" />
          <h3 className="text-[14px] font-semibold">阶段</h3>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          {plan.phases.map((p, pi) => (
            <Card key={p.order ?? pi + 1} className="rounded-xl">
              <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
                <Badge variant="outline" className={PHASE_COLORS[p.order ?? pi + 1] ?? ""}>
                  P{p.order ?? pi + 1}
                </Badge>
                <CardTitle className="text-[13px] font-semibold">{p.name}</CardTitle>
                <span className="ml-auto flex items-center">
                  <span className="text-[12px] text-muted-foreground">{p.duration}</span>
                  <ProvenanceBadge basis={p.duration_basis} />
                </span>
              </CardHeader>
              <CardContent className="px-4 pb-3.5">
                <p className="text-[12.5px] leading-relaxed text-muted-foreground">
                  {p.description ?? p.objective ?? ""}
                </p>
                {(p.deliverables ?? []).length > 0 && (
                  <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[12.5px] text-muted-foreground">
                    {(p.deliverables ?? []).map((d, i) => (
                      <li key={i}>{d}</li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      </div>

      {/* 里程碑 */}
      <Section icon={Milestone} title="里程碑">
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-[12.5px]">
            <thead className="border-b bg-muted/40 text-[12px] text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">里程碑</th>
                <th className="px-3 py-2 font-medium">截止</th>
                <th className="px-3 py-2 font-medium">验收标准</th>
              </tr>
            </thead>
            <tbody>
              {plan.milestones.map((m) => (
                <tr key={m.name} className="border-b last:border-0 hover:bg-muted/30">
                  <td className="whitespace-nowrap px-3 py-2.5 font-medium">{m.name}</td>
                  <td className="whitespace-nowrap px-3 py-2.5">
                    <span className="flex items-center">
                      {m.due_week ?? m.due ?? ""}
                      <ProvenanceBadge basis={m.due_basis} />
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-muted-foreground">{m.criteria}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {/* WBS */}
      <Section icon={ListTree} title={`WBS（${plan.wbs.length} 任务）`}>
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-[12.5px]">
            <thead className="border-b bg-muted/40 text-[12px] text-muted-foreground">
              <tr>
                <th className="px-3 py-2 font-medium">编号</th>
                <th className="px-3 py-2 font-medium">任务</th>
                <th className="hidden px-3 py-2 font-medium sm:table-cell">阶段</th>
                <th className="hidden px-3 py-2 font-medium md:table-cell">负责人</th>
                <th className="px-3 py-2 font-medium">天数</th>
                <th className="hidden px-3 py-2 font-medium lg:table-cell">依赖</th>
              </tr>
            </thead>
            <tbody>
              {plan.wbs.map((w) => (
                <tr key={w.code} className="border-b last:border-0 hover:bg-muted/30">
                  <td className="whitespace-nowrap px-3 py-2.5 font-medium">{w.code}</td>
                  <td className="px-3 py-2.5">{w.task}</td>
                  <td className="hidden px-3 py-2.5 sm:table-cell">
                    <Badge variant="outline" className={PHASE_COLORS[w.phase] ?? ""}>
                      P{w.phase}
                    </Badge>
                  </td>
                  <td className="hidden px-3 py-2.5 text-muted-foreground md:table-cell">{w.owner}</td>
                  <td className="whitespace-nowrap px-3 py-2.5">{w.duration_days}d</td>
                  <td className="hidden px-3 py-2.5 text-muted-foreground lg:table-cell">
                    {w.depends_on.length > 0 ? w.depends_on.join(", ") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <div className="grid gap-3 md:grid-cols-2">
        {/* Dependencies */}
        <Section icon={GitBranch} title="依赖">
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-[12.5px]">
              <thead className="border-b bg-muted/40 text-[12px] text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">来源</th>
                  <th className="px-3 py-2 font-medium">至</th>
                  <th className="px-3 py-2 font-medium">类型</th>
                </tr>
              </thead>
              <tbody>
                {plan.dependencies.map((d, i) => (
                  <tr key={i} className="border-b last:border-0 hover:bg-muted/30">
                    <td className="whitespace-nowrap px-3 py-2 font-medium">{d.from_wbs}</td>
                    <td className="whitespace-nowrap px-3 py-2 font-medium">{d.to_wbs}</td>
                    <td className="px-3 py-2 text-muted-foreground">{d.type}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        {/* Resources */}
        <Section icon={Users} title="资源">
          <div className="overflow-x-auto rounded-xl border">
            <table className="w-full text-left text-[12.5px]">
              <thead className="border-b bg-muted/40 text-[12px] text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">角色</th>
                  <th className="px-3 py-2 font-medium">数量</th>
                  <th className="px-3 py-2 font-medium">投入</th>
                  <th className="hidden px-3 py-2 font-medium sm:table-cell">重点</th>
                </tr>
              </thead>
              <tbody>
                {plan.resources.map((r, i) => (
                  <tr key={i} className="border-b last:border-0 hover:bg-muted/30">
                    <td className="px-3 py-2.5 font-medium">{r.role}</td>
                    <td className="px-3 py-2.5">{r.count}</td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-muted-foreground">{r.allocation}</td>
                    <td className="hidden px-3 py-2.5 text-muted-foreground sm:table-cell">{r.focus}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        {/* Risks */}
        <Section icon={ShieldAlert} title="风险">
          <div className="space-y-2">
            {plan.risks.map((r, i) => (
              <div key={i} className="rounded-xl border p-3">
                <p className="text-[12.5px] font-medium">{r.name}</p>
                <p className="mt-1 text-[12px] text-muted-foreground">
                  <span className="font-medium">影响：</span>
                  {r.impact}
                </p>
                <p className="mt-0.5 text-[12px] text-muted-foreground">
                  <span className="font-medium">缓解：</span>
                  {r.mitigation}
                </p>
              </div>
            ))}
          </div>
        </Section>

        {/* Assumptions */}
        <Section icon={Wand2} title="Assumptions">
          <ul className="list-disc space-y-1 pl-4 text-[12.5px] text-muted-foreground">
            {plan.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </Section>
      </div>
    </div>
  );
}

function Section({
  icon: Icon,
  title,
  children,
}: {
  icon: typeof Users;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        <h3 className="text-[14px] font-semibold">{title}</h3>
      </div>
      {children}
    </div>
  );
}

// B2-05 (P1-05): light provenance badge — 客户要求 / 规划估算 / 待确认 / 人工确认.
// The backend stays the single source of truth; the panel only renders what
// the DeliveryPlan carries (defaulting legacy rows to 规划估算, which is
// semantically correct: every planner-produced duration is an estimate).
const PROVENANCE_BADGE_STYLES: Record<string, string> = {
  customer_constraint:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-700/60 dark:bg-emerald-900/20 dark:text-emerald-400",
  planning_estimate:
    "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-700/60 dark:bg-sky-900/20 dark:text-sky-400",
  pending_confirmation:
    "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-700/60 dark:bg-amber-900/20 dark:text-amber-400",
  human_confirmed_decision:
    "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-700/60 dark:bg-violet-900/20 dark:text-violet-400",
};

const PROVENANCE_LABELS: Record<string, string> = {
  customer_constraint: "客户要求",
  planning_estimate: "规划估算",
  pending_confirmation: "待确认",
  human_confirmed_decision: "人工确认",
};

function ProvenanceBadge({ basis }: { basis?: string }) {
  const key = basis ?? "planning_estimate";
  return (
    <Badge
      variant="outline"
      className={
        "ml-1.5 whitespace-nowrap " +
        (PROVENANCE_BADGE_STYLES[key] ?? PROVENANCE_BADGE_STYLES.planning_estimate)
      }
    >
      {PROVENANCE_LABELS[key] ?? "规划估算"}
    </Badge>
  );
}
