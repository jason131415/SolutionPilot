"use client";
import { useRef, useState } from "react";
import { Archive, MoreHorizontal, Trash2, Pencil, Loader2 } from "lucide-react";
import Link from "next/link";
import { toast } from "sonner";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { TableSurface, StatusBadge, AsyncActionButton } from "@/components/product/primitives";
import { UpdateProjectDialog } from "./update-project-dialog";
import { api } from "@/lib/api";
import { PROJECT_STAGE_NAMES, projectRowAccess, type ProjectRow } from "@/lib/project-list";

export function ProjectTable({ projects, onChanged }: { projects: ProjectRow[]; onChanged: () => void }) {
  const [deleting, setDeleting] = useState<ProjectRow | null>(null);
  const [editing, setEditing] = useState<ProjectRow | null>(null);
  const [busyIds, setBusyIds] = useState<string[]>([]);
  const pending = useRef(new Set<string>());
  const [deleteError, setDeleteError] = useState("");
  async function mutate(project: ProjectRow, action: "archive" | "delete") {
    const access = projectRowAccess(project.my_role);
    if (pending.current.has(project.id) || (action === "delete" ? !access.canManage : !access.canEdit)) return;
    pending.current.add(project.id);
    setBusyIds([...pending.current]);
    setDeleteError("");
    try {
      if (action === "delete") {
        await api.deleteProject(project.id);
        setDeleting(null);
        toast.success("项目已删除");
      } else {
        await api.updateProject(project.id, { status: project.status === "archived" ? "active" : "archived" });
        toast.success(project.status === "archived" ? "项目已恢复" : "项目已归档");
      }
      onChanged();
    } catch (err) {
      const message = err instanceof Error ? err.message : "操作失败，请重试";
      if (action === "delete") setDeleteError(message);
      toast.error(message);
    } finally {
      pending.current.delete(project.id);
      setBusyIds([...pending.current]);
    }
  }
  function actions(p: ProjectRow) {
    const access = projectRowAccess(p.my_role);
    const busy = busyIds.includes(p.id);
    return <DropdownMenu><DropdownMenuTrigger render={<Button variant="ghost" size="icon" className="size-11 md:size-9" disabled={busy} aria-label={`管理项目：${p.name}`} />}>
      {busy ? <Loader2 className="size-4 animate-spin" /> : <MoreHorizontal className="size-4" />}
    </DropdownMenuTrigger><DropdownMenuContent align="end">
      <DropdownMenuItem disabled={!access.canEdit || busy} onClick={() => setEditing(p)}><Pencil className="size-4" />编辑项目{!access.canEdit && "（只读或权限未确认）"}</DropdownMenuItem>
      <DropdownMenuItem disabled={!access.canEdit || busy} onClick={() => mutate(p, "archive")}><Archive className="size-4" />{p.status === "archived" ? "恢复项目" : "归档项目"}{!access.canEdit && "（需要编辑权限）"}</DropdownMenuItem>
      <DropdownMenuItem variant="destructive" disabled={!access.canManage || busy} onClick={() => { setDeleteError(""); setDeleting(p); }}><Trash2 className="size-4" />删除项目{!access.canManage && "（需要管理权限）"}</DropdownMenuItem>
    </DropdownMenuContent></DropdownMenu>;
  }
  function concerns(p: ProjectRow) {
    return <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
      <Link href={`/projects/${p.id}?tab=risks`} className={`${p.critical_risks ? "text-destructive" : "text-muted-foreground"} inline-flex min-h-9 items-center hover:underline`}>高危 {p.critical_risks}</Link>
      <Link href={`/projects/${p.id}?tab=clarification`} className="inline-flex min-h-9 items-center text-muted-foreground hover:underline">待澄清 {p.open_clarifications}</Link>
    </div>;
  }
  const date = (p: ProjectRow) => new Date(p.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  return <>
    <div className="space-y-3 md:hidden">{projects.map(p => <article key={p.id} className="rounded-lg border bg-card p-4">
      <div className="flex items-start gap-2"><Link href={`/projects/${p.id}`} className="min-w-0 flex-1 break-words font-medium">{p.name}</Link>{actions(p)}</div>
      <p className="mt-1 break-words text-xs text-muted-foreground">{p.customer || "未填写客户"} · {p.industry || "未填写行业"}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2"><StatusBadge tone={p.status === "archived" ? "neutral" : "info"}>{p.status === "archived" ? "已归档" : "活跃"}</StatusBadge><span className="text-xs">{PROJECT_STAGE_NAMES[p.stage]}</span></div>
      {concerns(p)}<p className="mt-2 text-xs text-muted-foreground">更新于 {date(p)}</p>
    </article>)}</div>
    <TableSurface className="hidden md:block"><table className="w-full table-fixed text-left text-sm"><caption className="sr-only">项目列表及管理操作</caption>
      <thead className="border-b bg-muted/40 text-xs text-muted-foreground"><tr><th scope="col" className="w-[28%] px-4 py-3 font-medium">项目 / 客户</th><th scope="col" className="w-[14%] px-3 py-3 font-medium">行业</th><th scope="col" className="w-[16%] px-3 py-3 font-medium">阶段 / 状态</th><th scope="col" className="px-3 py-3 font-medium">需要关注</th><th scope="col" className="w-[15%] px-3 py-3 font-medium">更新时间</th><th scope="col" className="w-16 py-3 font-medium"><span className="sr-only">操作</span></th></tr></thead>
      <tbody>{projects.map(p => <tr key={p.id} aria-busy={busyIds.includes(p.id)} className="border-b last:border-0 hover:bg-muted/30">
        <td className="px-4 py-4 align-top"><Link href={`/projects/${p.id}`} className="break-words font-medium hover:text-primary">{p.name}</Link><p className="mt-1 break-words text-xs text-muted-foreground">{p.customer || "未填写客户"}</p></td>
        <td className="break-words px-3 py-4 text-xs text-muted-foreground">{p.industry || "—"}</td>
        <td className="px-3 py-4"><p className="mb-1 text-xs">{PROJECT_STAGE_NAMES[p.stage]}</p><StatusBadge tone={p.status === "archived" ? "neutral" : "info"}>{p.status === "archived" ? "已归档" : "活跃"}</StatusBadge></td>
        <td className="px-3 py-4">{concerns(p)}</td><td className="px-3 py-4 text-xs text-muted-foreground">{date(p)}</td><td className="py-4 pr-3">{actions(p)}</td>
      </tr>)}</tbody>
    </table></TableSurface>
    {editing && <UpdateProjectDialog key={editing.id} project={editing} defaultOpen onClosed={() => setEditing(null)} onUpdated={onChanged} disabled={!projectRowAccess(projects.find(p => p.id === editing.id)?.my_role).canEdit} />}
    <AlertDialog open={!!deleting} onOpenChange={open => { if (!open && !busyIds.includes(deleting?.id ?? "")) setDeleting(null); }}>
      <AlertDialogContent><AlertDialogHeader><AlertDialogTitle>删除项目？</AlertDialogTitle><AlertDialogDescription className="break-words">“{deleting?.name}”及其需求、方案和交付数据将被永久删除，无法撤销。需要保留记录时，可选择归档。</AlertDialogDescription></AlertDialogHeader>
        {deleteError && <p role="alert" className="text-sm text-destructive">{deleteError}</p>}
        <AlertDialogFooter><AlertDialogCancel disabled={busyIds.includes(deleting?.id ?? "")}>取消</AlertDialogCancel><AsyncActionButton variant="destructive" busy={busyIds.includes(deleting?.id ?? "")} busyLabel="正在删除…" onClick={() => deleting && mutate(deleting, "delete")}>确认删除</AsyncActionButton></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </>;
}
