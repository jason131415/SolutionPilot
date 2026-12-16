"use client";
import { useEffect } from "react";
import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { CreateProjectDialog } from "./create-project-dialog";
import { ProjectTable } from "./project-table";
import { TemplateSection } from "./template-section";
import { PageHeader, Toolbar, LoadingState, ErrorState, EmptyState } from "@/components/product/primitives";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { Pagination } from "@/components/pagination";
import { readProjectQuery, projectQueryHref, projectListPage, PROJECT_STAGE_NAMES } from "@/lib/project-list";

export function ProjectsDirectory() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const search = searchParams.toString();
  const query = readProjectQuery(new URLSearchParams(search));
  const { data, error, loading, reload } = useAsyncData(() => api.getDashboard(), []);
  const access = useAsyncData(() => api.listProjects(), []);
  const result = projectListPage(data?.projects ?? [], query);
  const roleMap = new Map(access.data?.map(p => [p.id, p.my_role]));
  function refresh() { reload(); access.reload(); }
  function change(changes: Record<string, string | number | null>) {
    window.history.pushState(null, "", projectQueryHref(window.location.search, { page: 1, ...changes }));
  }
  useEffect(() => {
    if (data && !loading && !error && query.page !== result.page) {
      router.replace(projectQueryHref(search, { page: result.page }), { scroll: false });
    }
  }, [data, loading, error, query.page, result.page, router, search]);
  const filtered = query.q || query.status !== "all" || query.stage !== "all";
  const fieldClass = "min-h-11 w-full rounded-md border border-input bg-card px-3 text-sm md:min-h-9";
  return <div className="flex min-w-0 flex-1 flex-col">
    <PageHeader title="项目" description="管理客户项目，复用团队积累的解决方案。" actions={<CreateProjectDialog onCreated={refresh} />} />
    <div className="mx-auto w-full max-w-[1440px] space-y-6 p-4 md:p-6 lg:p-8">
      <nav aria-label="项目目录" className="flex gap-6 border-b">
        {[["projects", "项目列表"], ["templates", "项目模板"]].map(([key, label]) => <Link key={key} href={projectQueryHref(search, { section: key })} scroll={false} aria-current={query.section === key ? "page" : undefined} className={`min-h-11 border-b-2 px-1 pb-3 pt-2 text-sm ${query.section === key ? "border-primary font-medium text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>{label}</Link>)}
      </nav>
      {query.section === "templates" ? <TemplateSection onCreated={refresh} /> : <>
        <Toolbar className="items-end">
          <label className="grid w-full gap-2 text-xs text-muted-foreground md:max-w-xs">搜索项目<Input value={query.q} maxLength={200} onChange={e => change({ q: e.target.value })} placeholder="项目名称或客户" className="min-h-11 bg-card md:min-h-9" /></label>
          <div className="grid w-full grid-cols-2 gap-3 md:w-auto md:grid-cols-3">
            <label className="grid gap-2 text-xs text-muted-foreground">状态<select className={fieldClass} value={query.status} onChange={e => change({ status: e.target.value })}><option value="all">全部状态</option><option value="active">活跃</option><option value="archived">已归档</option></select></label>
            <label className="grid gap-2 text-xs text-muted-foreground">阶段<select className={fieldClass} value={query.stage} onChange={e => change({ stage: e.target.value })}><option value="all">全部阶段</option>{Object.entries(PROJECT_STAGE_NAMES).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label>
            <label className="col-span-2 grid gap-2 text-xs text-muted-foreground md:col-span-1">排序<select className={fieldClass} value={query.sort} onChange={e => change({ sort: e.target.value })}><option value="newest">最近更新优先</option><option value="oldest">最早更新优先</option></select></label>
          </div>
        </Toolbar>
        {error && <ErrorState error={error} onRetry={loading ? undefined : reload} />}
        {access.error && <ErrorState error={`项目权限加载失败，写入操作已禁用：${access.error}`} onRetry={access.loading ? undefined : access.reload} />}
        {loading && !data && <LoadingState label="正在加载项目…" />}
        {data && <>
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground" aria-live="polite"><span>共 {result.total} 个项目{loading ? " · 正在更新…" : ""}</span>{filtered && <Button variant="ghost" className="min-h-11 md:min-h-9" onClick={() => change({ q: null, status: null, stage: null })}>清空筛选</Button>}</div>
          {result.total ? <ProjectTable projects={result.rows.map(p => ({ ...p, my_role: access.error || access.loading ? null : roleMap.get(p.id) ?? null }))} onChanged={refresh} /> : !error && <EmptyState title={filtered ? "没有匹配的项目" : "还没有项目"} description={filtered ? "试试其他关键词，或清空筛选条件。" : "创建一个项目，开始整理客户需求与方案。"} action={filtered ? <Button variant="outline" onClick={() => change({ q: null, status: null, stage: null })}>清空筛选</Button> : <CreateProjectDialog onCreated={refresh} />} />}
          {result.total > 0 && <Pagination label="项目分页" page={result.page} pages={result.pages} disabled={loading} note="每页 20 条" onPageChange={(p) => change({ page: p })} />}
        </>}
      </>}
    </div>
  </div>;
}
