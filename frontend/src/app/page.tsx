"use client";

import Link from "next/link";
import { ArrowUpRight, ShieldAlert, MessageSquareText } from "lucide-react";
import { HealthStatus } from "@/components/health-status";
import { CreateProjectDialog } from "@/components/project/create-project-dialog";
import { LLMUsagePanel } from "@/components/workspace/llm-usage-panel";
import { PageHeader, SectionHeader, DetailSurface, EmptyState, LoadingState, ErrorState, StatusBadge } from "@/components/product/primitives";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { attentionProjects, recentlyUpdated, PROJECT_STAGE_NAMES } from "@/lib/project-list";

export default function DashboardPage() {
  const { data, error, loading, reload } = useAsyncData(() => api.getDashboard(), []);
  const recent = [...(data?.projects ?? [])].sort(recentlyUpdated).slice(0, 5);
  const attention = attentionProjects(data?.projects ?? []);
  const stats = data ? [
    ["全部项目", data.stats.total_projects], ["活跃项目", data.stats.active_projects],
    ["已确认需求", data.stats.confirmed_requirements], ["待澄清问题", data.stats.open_clarifications],
    ["高危风险", data.stats.critical_risks], ["评审均分", data.stats.avg_review_score ?? "—"],
  ] : [];
  return <div className="flex min-w-0 flex-1 flex-col">
    <PageHeader title="工作台" description="掌握项目进展，聚焦需要处理的事项。" actions={<><HealthStatus /><CreateProjectDialog onCreated={reload} /></>} />
    <div className="mx-auto w-full max-w-[1440px] space-y-8 p-4 md:p-6 lg:p-8">
      {error && <ErrorState error={error} onRetry={loading ? undefined : reload} />}
      {!data && loading && <LoadingState label="正在加载工作台…" />}
      {data && (data.projects.length === 0 ? <EmptyState title="从第一个项目开始" description="整理客户材料，将需求、方案和交付文档放在同一个工作区。" action={<CreateProjectDialog onCreated={reload} />} /> : <>
        <dl className="grid grid-cols-2 overflow-hidden rounded-lg border bg-card md:grid-cols-3 xl:grid-cols-6">
          {stats.map(([label, value]) => <div key={label} className="min-w-0 border-b border-r border-border/60 px-5 py-5">
            <dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{value}</dd>
          </div>)}
        </dl>
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <DetailSurface><SectionHeader title="最近项目" description="按最近更新时间排序" actions={<Link href="/projects" className="inline-flex min-h-11 items-center gap-1 text-sm text-primary">全部项目 <ArrowUpRight className="size-4" /></Link>} />
            <ul className="divide-y">{recent.map(p => <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-4 first:pt-0 last:pb-0">
              <div className="min-w-0 flex-1"><Link href={`/projects/${p.id}`} className="break-words font-medium hover:text-primary">{p.name}</Link>
                <p className="mt-1 break-words text-xs text-muted-foreground">{p.customer || "未填写客户"} · 更新于 {new Date(p.updated_at).toLocaleDateString("zh-CN")}</p>
                <div className="mt-2 flex flex-wrap gap-2"><StatusBadge tone={p.status === "archived" ? "neutral" : "info"}>{p.status === "archived" ? "已归档" : PROJECT_STAGE_NAMES[p.stage]}</StatusBadge></div>
              </div><Link href={`/projects/${p.id}`} aria-label={`打开项目：${p.name}`} className="inline-flex min-h-11 shrink-0 items-center rounded-md border px-3 text-xs hover:bg-muted">打开项目</Link>
            </li>)}</ul>
          </DetailSurface>
          <DetailSurface><SectionHeader title="需要关注" description="优先展示高危风险，其次为待澄清问题" />
            {attention.length ? <ul className="divide-y">{attention.map(p => <li key={p.id} className="py-4 first:pt-0 last:pb-0">
              <p className="break-words font-medium">{p.name}</p><div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                {p.critical_risks > 0 && <Link href={`/projects/${p.id}?tab=risks`} className="inline-flex min-h-9 items-center gap-1 text-destructive hover:underline"><ShieldAlert className="size-3.5" />{p.critical_risks} 项高危风险</Link>}
                {p.open_clarifications > 0 && <Link href={`/projects/${p.id}?tab=clarification`} className="inline-flex min-h-9 items-center gap-1 text-primary hover:underline"><MessageSquareText className="size-3.5" />{p.open_clarifications} 项待澄清</Link>}
              </div></li>)}</ul> : <p className="py-8 text-center text-sm text-muted-foreground">目前没有高危风险或待澄清问题。</p>}
          </DetailSurface>
        </div>
      </>)}
      <LLMUsagePanel compact />
    </div>
  </div>;
}
