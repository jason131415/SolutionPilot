"use client";
import { useRef, useState } from "react";
import { History, Trash2, FileStack } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { SectionHeader, DetailSurface, LoadingState, EmptyState, ErrorState, StatusBadge, AsyncActionButton } from "@/components/product/primitives";
import { CreateProjectDialog } from "./create-project-dialog";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import type { ProjectTemplate } from "@/lib/types";

export function TemplateSection({ onCreated }: { onCreated: () => void }) {
  const { data, error, loading, reload } = useAsyncData(() => api.listTemplates(), []);
  const [family, setFamily] = useState<ProjectTemplate | null>(null);
  const [deleting, setDeleting] = useState<ProjectTemplate | null>(null);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [deleteError, setDeleteError] = useState("");
  const versions = useAsyncData(() => api.listTemplateVersions(family!.id), [family?.id], { enabled: !!family });
  async function remove() {
    if (!deleting?.can_delete || pending.current) return;
    pending.current = true; setBusy(true); setDeleteError("");
    try {
      await api.deleteTemplate(deleting.id);
      toast.success(`模板“${deleting.name}”v${deleting.version} 已删除`);
      setDeleting(null); reload();
      // 被删除的版本可能正是 family.id；重新从最新版列表进入版本历史。
      setFamily(null);
    } catch (err) { setDeleteError(err instanceof Error ? err.message : "删除失败，请重试"); }
    finally { pending.current = false; setBusy(false); }
  }
  const deleteButton = (tpl: ProjectTemplate) => <Button variant="ghost" size="icon" className="size-11 md:size-9" disabled={!tpl.can_delete || busy} aria-label={`删除模板 ${tpl.name} v${tpl.version}`} title={tpl.can_delete ? "删除此版本" : "仅模板创建者、源项目所有者或超级管理员可删除"} onClick={() => { setDeleteError(""); setDeleting(tpl); }}><Trash2 className="size-4" /></Button>;
  return <section>
    <SectionHeader title="项目模板" description="复用已沉淀的需求、蓝图与组件，保留模板版本和继承关系。" />
    {error && <ErrorState error={error} onRetry={loading ? undefined : reload} />}
    {loading && !data && <LoadingState label="正在加载模板…" />}
    {data && !error && !data.length && <EmptyState title="还没有项目模板" description="进入项目概览，选择“沉淀为模板”，将可复用的方案保存到这里。" />}
    {data && <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">{data.map(tpl => <DetailSurface key={tpl.id}>
      <div className="flex items-start gap-3"><FileStack className="mt-1 size-5 shrink-0 text-muted-foreground" /><div className="min-w-0 flex-1"><h3 className="break-words font-semibold">{tpl.name}</h3><div className="mt-2 flex flex-wrap gap-2"><StatusBadge>v{tpl.version}</StatusBadge><span className="break-words text-xs text-muted-foreground">{tpl.industry || "未指定行业"}</span></div></div></div>
      <p className="mt-4 break-words text-sm text-muted-foreground">{tpl.description || "暂无模板说明"}</p>
      <dl className="my-4 flex flex-wrap gap-x-6 gap-y-3 border-y py-3 text-xs"><div><dt className="text-muted-foreground">需求</dt><dd className="mt-1 font-medium">{tpl.snapshot.requirements.length}</dd></div><div><dt className="text-muted-foreground">组件</dt><dd className="mt-1 font-medium">{tpl.snapshot.components.length}</dd></div><div><dt className="text-muted-foreground">方案蓝图</dt><dd className="mt-1 font-medium">{tpl.snapshot.blueprint ? "已包含" : "未包含"}</dd></div></dl>
      <div className="flex flex-wrap items-center justify-between gap-2"><CreateProjectDialog initialTemplate={tpl} onCreated={onCreated} /><div className="flex gap-1"><Button variant="ghost" className="min-h-11 md:min-h-9" onClick={() => setFamily(tpl)}><History className="size-4" />历史版本</Button>{deleteButton(tpl)}</div></div>
      {!tpl.can_delete && <p className="mt-2 text-xs text-muted-foreground">可复用；删除需模板创建者、源项目所有者或超级管理员权限。</p>}
    </DetailSurface>)}</div>}
    <Dialog open={!!family} onOpenChange={open => !open && setFamily(null)}><DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl"><DialogHeader><DialogTitle className="break-words">{family?.name} · 历史版本</DialogTitle><DialogDescription>列表按版本倒序排列，可选择任一版本创建项目。</DialogDescription></DialogHeader>
      {versions.error ? <ErrorState error={versions.error} onRetry={versions.reload} /> : versions.loading ? <LoadingState label="正在加载版本…" /> : versions.data?.length ? <div className="space-y-3">{versions.data.map(v => <div key={v.id} className="rounded-lg border p-4"><div className="flex flex-wrap items-center justify-between gap-2"><StatusBadge>v{v.version}</StatusBadge><span className="text-xs text-muted-foreground">{new Date(v.created_at).toLocaleString("zh-CN")}</span></div><p className="my-3 text-xs text-muted-foreground">{v.snapshot.requirements.length} 需求 · {v.snapshot.components.length} 组件 · {v.snapshot.blueprint ? "含蓝图" : "无蓝图"}</p><div className="flex items-center justify-between gap-2"><CreateProjectDialog initialTemplate={v} onCreated={onCreated} />{deleteButton(v)}</div></div>)}</div> : <p className="text-sm text-muted-foreground">暂无历史版本。</p>}
    </DialogContent></Dialog>
    <AlertDialog open={!!deleting} onOpenChange={open => { if (!open && !pending.current) setDeleting(null); }}><AlertDialogContent><AlertDialogHeader><AlertDialogTitle>删除模板版本？</AlertDialogTitle><AlertDialogDescription className="break-words">将删除“{deleting?.name}”v{deleting?.version}。已创建项目的数据保留，但此模板版本将无法再复用。</AlertDialogDescription></AlertDialogHeader>{deleteError && <p role="alert" className="text-sm text-destructive">{deleteError}</p>}<AlertDialogFooter><AlertDialogCancel disabled={busy}>取消</AlertDialogCancel><AsyncActionButton variant="destructive" busy={busy} busyLabel="正在删除…" onClick={remove}>确认删除</AsyncActionButton></AlertDialogFooter></AlertDialogContent></AlertDialog>
  </section>;
}
