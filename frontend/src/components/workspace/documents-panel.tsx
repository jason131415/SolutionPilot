"use client";

import { useEffect, useState } from "react";
import { Archive, ChevronDown, CircleCheck, Loader2, TriangleAlert, Trash2, Wand2 } from "lucide-react";
import { toast } from "sonner";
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { useProjectAccess } from "@/lib/project-access";
import { useProjectRuntime } from "@/components/workspace/project-runtime";
import { jobIsActive } from "@/lib/project-job-observer";
import { AsyncError } from "@/components/async-error";
import { DocumentList, pickStaleDocs, type DocSummary } from "@/components/workspace/document-list";
import { DocumentPreview } from "@/components/workspace/document-preview";
import {
  DOCUMENT_TYPE_LABELS,
  type Confirmation,
  type DocumentType,
  type ProjectDocument,
} from "@/lib/types";

interface DocumentsPanelProps {
  projectId: string;
  onNavigate?: (tab: string, kind: string, id: string) => void;
}

const DOC_TYPES = Object.keys(DOCUMENT_TYPE_LABELS) as DocumentType[];

export function DocumentsPanel({ projectId, onNavigate }: DocumentsPanelProps) {
  const { canEdit } = useProjectAccess();
  const { jobs, observer } = useProjectRuntime();
  const {
    data: docs,
    error: loadError,
    loading,
    reload,
  } = useAsyncData<DocSummary[]>(() => api.listDocuments(projectId), [projectId, jobs.revision], {
    errorMessage: "文档加载失败",
  });
  const [generating, setGenerating] = useState<DocumentType | null>(null);
  const [active, setActive] = useState<ProjectDocument | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  // Sprint 61: bulk cleanup of non-latest versions (pickStaleDocs below).
  const [purging, setPurging] = useState(false);
  const [packaging, setPackaging] = useState(false);
  // 2026-09-16: confirm before generating/packaging while the data is a draft
  const [confirming, setConfirming] = useState<{
    title: string;
    description: string;
    onConfirm: () => void;
  } | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);
  // S5-08 移动阅读视图：窄屏先看目录，选中后进入阅读；lg 以上双栏常显
  const [mobileView, setMobileView] = useState<"tree" | "reading">("tree");
  // Sprint 33: packaging no longer fills in missing types, so the panel offers
  // an explicit batch action instead. `{done, total}` doubles as the progress
  // readout and the "a batch is running" flag.
  const batchJob = jobs.jobs.find(job => job.job_type === "documents_generate" && jobIsActive(job));
  const batchPending = jobs.submitting.includes("documents_generate");
  const batch = batchJob ? { done: batchJob.progress, total: 100 } : batchPending ? { done: 0, total: 100 } : null;

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  // Sprint 33: packaging no longer generates missing documents (it used to run
  // up to 8 LLM calls inside a GET). So the panel has to be honest about what
  // the ZIP contains instead of asserting "含全部 8 类".
  const missingTypes = DOC_TYPES.filter(
    (t) => !(docs ?? []).some((d) => d.doc_type === t),
  );
  // Sprint 61: history renders flat — these are the rows the bulk cleanup removes.
  const staleDocs = pickStaleDocs(docs ?? []);
  // Same confirmation snapshot applies to every document of the project.
  const confirmation: Confirmation | undefined = docs?.[0]?.confirmation;

  function requireConfirmed(action: () => void, what: string) {
    if (!confirmation?.draft) {
      action();
      return;
    }
    setConfirming({
      title: `当前为「草案」状态，${what}？`,
      description:
        `数据确认度：${confirmation.detail}。${confirmation.reasons.join("；")}。` +
        "生成/打包的文档将标记为「草案」，建议先完成需求确认与澄清闭环后再交付。",
      onConfirm: action,
    });
  }

  function handlePackage() {
    if ((docs ?? []).length === 0) {
      toast.error("尚未生成任何文档，请先生成再打包");
      return;
    }
    requireConfirmed(doPackage, "打包交付");
  }

  async function doPackage() {
    setPackaging(true);
    try {
      const blob = await api.downloadPackage(projectId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "SolutionPilot_交付文档包.zip";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);

      if (missingTypes.length > 0) {
        const names = missingTypes.map((t) => DOCUMENT_TYPE_LABELS[t]).join("、");
        toast.warning(
          `已下载 ${DOC_TYPES.length - missingTypes.length}/${DOC_TYPES.length} 类；` +
            `以下未生成、不在包内：${names}`,
        );
      } else {
        toast.success("交付文档包已下载（ZIP，含全部 8 类 md/docx/pdf）");
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "打包失败");
    } finally {
      setPackaging(false);
    }
  }

  async function doGenerateMissing() {
    try { await observer.execute("documents_generate", () => api.generateDocumentsBatch(projectId, missingTypes)); }
    catch (error) { toast.error(error instanceof Error ? error.message : "批量生成失败"); }
  }

  function handleGenerateMissing() {
    if (!missingTypes.length) return;
    requireConfirmed(doGenerateMissing, "生成缺失文档");
  }

  async function doGenerate(docType: DocumentType) {
    setGenerating(docType);
    try {
      const doc = await api.generateDocument(projectId, docType);
      toast.success(`${DOCUMENT_TYPE_LABELS[docType]} 已生成`);
      notifyProjectChanged(projectId);
      reload();
      setActive(doc);
      setMobileView("reading");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(null);
    }
  }

  function handleGenerate(docType: DocumentType) {
    requireConfirmed(() => doGenerate(docType), "生成文档");
  }

  async function openDoc(doc: DocSummary) {
    try {
      const full = await api.getDocument(projectId, doc.id);
      setActive(full);
      setMobileView("reading");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "加载失败");
    }
  }

  function handleDelete(doc: DocSummary) {
    if (deletingId === doc.id) return;
    setConfirming({
      title: "删除该文档？",
      description: `将永久删除「${doc.title}」（v${doc.version ?? "1.0"}），此操作不可恢复。`,
      onConfirm: () => {
        void doDelete(doc);
      },
    });
  }

  async function doDelete(doc: DocSummary) {
    if (deletingId === doc.id) return;
    setDeletingId(doc.id);
    try {
      await api.deleteDocument(projectId, doc.id);
      toast.success("文档已删除");
      if (active?.id === doc.id) {
        setActive(null);
        setMobileView("tree");
      }
      notifyProjectChanged(projectId);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeletingId(null);
    }
  }

  // Sprint 61: bulk cleanup — purge every non-latest version per doc_type.
  // Always confirms (irreversible), independent of the draft-data confirmation.
  function handlePurge() {
    if (staleDocs.length === 0) return;
    setConfirming({
      title: "清理旧版本文档？",
      description:
        `将删除 ${staleDocs.length} 个历史版本，每类文档只保留最新 1 版。` +
        "删除不可恢复，正在阅读的旧版本也会一并移除。",
      onConfirm: () => {
        void doPurge();
      },
    });
  }

  async function doPurge() {
    setPurging(true);
    try {
      const res = await api.purgeOldDocuments(projectId);
      toast.success(`已清理 ${res.deleted} 个旧版本，保留 ${res.kept} 份最新文档`);
      if (active && staleDocs.some((d) => d.id === active.id)) {
        setActive(null);
        setMobileView("tree");
      }
      notifyProjectChanged(projectId);
      reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "清理失败");
    } finally {
      setPurging(false);
    }
  }

  async function exportDoc(doc: ProjectDocument, fmt: "md" | "docx" | "pdf" | "pptx") {
    setExporting(fmt);
    try {
      const blob = await api.exportDocument(projectId, doc.id, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${doc.title.replace(/\s+/g, "_")}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(`已导出 .${fmt}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "导出失败");
    } finally {
      setExporting(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载文档…
      </div>
    );
  }

  // Sprint 49 (P0-5): a failed load must not render as "尚未生成文档" with
  // working generate buttons — that invites writes on top of a broken read.
  if (loadError && !docs) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  const list = (
    <DocumentList
      docs={docs ?? []}
      activeId={active?.id ?? null}
      canEdit={canEdit}
      generating={generating}
      deletingId={deletingId}
      onOpen={openDoc}
      onRegenerate={(d) => handleGenerate(d.doc_type)}
      onDelete={handleDelete}
    />
  );

  const preview = (
    <DocumentPreview
      active={active}
      onSaved={(doc) => {setActive(doc);reload();}}
      canEdit={canEdit}
      exporting={exporting}
      onExport={exportDoc}
      onNavigateGo={onNavigate}
      onRegenerate={(doc) => handleGenerate(doc.doc_type)}
      regenerating={active !== null && generating === active.doc_type}
      onBack={() => setMobileView("tree")}
    />
  );

  return (
    <div className="space-y-4">
      {confirmation &&
        (confirmation.draft ? (
          <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[12.5px] text-amber-700 dark:text-amber-400">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              <strong>数据确认度：草案</strong> —— {confirmation.reasons.join("；") || confirmation.detail}
            </span>
          </div>
        ) : (
          <div className="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[12.5px] text-emerald-700 dark:text-emerald-400">
            <CircleCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              <strong>数据确认度：已确认</strong> —— {confirmation.detail}
            </span>
          </div>
        ))}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-muted-foreground">
          基于当前项目方案生成客户可交付文档，支持在线排版预览及 Word（.docx）/ PDF / Markdown 导出。
        </p>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {missingTypes.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={handleGenerateMissing}
              disabled={!canEdit || !jobs.ready || !!jobs.error || batch !== null || packaging}
            >
              {batch ? (
                <>
                  <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  生成中 {batch.done}/{batch.total}
                </>
              ) : (
                <>
                  <Wand2 className="mr-1.5 h-3.5 w-3.5" />
                  生成缺失的 {missingTypes.length} 类
                </>
              )}
            </Button>
          )}
          {/* S5-05: 8 类生成入口收纳为单一菜单，目录区回归阅读 */}
          <DropdownMenu>
            <DropdownMenuTrigger
              render={
                <Button
                  size="sm"
                  disabled={!canEdit || generating !== null || batch !== null}
                  title={!canEdit ? "需要项目编辑权限" : undefined}
                />
              }
            >
              {generating ? (
                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : (
                <Wand2 className="mr-1.5 h-3.5 w-3.5" />
              )}
              生成文档
              <ChevronDown className="ml-1 h-3.5 w-3.5 opacity-60" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              {DOC_TYPES.map((t) => (
                <DropdownMenuItem
                  key={t}
                  disabled={generating !== null}
                  onClick={() => handleGenerate(t)}
                >
                  {generating === t ? (
                    <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Wand2 className="mr-1.5 h-3.5 w-3.5 text-muted-foreground" />
                  )}
                  {DOCUMENT_TYPE_LABELS[t]}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          <Button
            size="sm"
            onClick={handlePackage}
            disabled={packaging || (docs ?? []).length === 0 || batch !== null}
            title={(docs ?? []).length === 0 ? "尚未生成任何文档" : undefined}
          >
            {packaging ? (
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : (
              <Archive className="mr-1.5 h-3.5 w-3.5" />
            )}
            打包全部交付（ZIP）
          </Button>
          {/* Sprint 61: only shows when stale versions exist */}
          {staleDocs.length > 0 && (
            <Button
              size="sm"
              variant="outline"
              onClick={handlePurge}
              disabled={!canEdit || purging || batch !== null}
              title={!canEdit ? "需要项目编辑权限" : undefined}
            >
              {purging ? (
                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="mr-1.5 h-3.5 w-3.5" />
              )}
              清理旧版本（{staleDocs.length}）
            </Button>
          )}
        </div>
      </div>

      <div className="grid min-w-0 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        {/* 目录：窄屏按 mobileView 显隐，lg 双栏常显 */}
        <div data-docs-pane="list" className={mobileView === "reading" ? "hidden lg:block" : "block"}>{list}</div>
        <div data-docs-pane="reading" className={mobileView === "tree" ? "min-w-0 hidden lg:block" : "min-w-0 block"}>{preview}</div>
      </div>

      <AlertDialog
        open={confirming !== null}
        onOpenChange={(open) => {
          if (!open) setConfirming(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{confirming?.title}</AlertDialogTitle>
            <AlertDialogDescription>{confirming?.description}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const fn = confirming?.onConfirm;
                setConfirming(null);
                fn?.();
              }}
            >
              继续
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
