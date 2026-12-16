"use client";

import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { workspaceHref } from "@/lib/workspace-navigation";
import { MatrixImport } from "@/components/input/matrix-import";
import {
  FileText,
  Loader2,
  Plus,
  Trash2,
  UploadCloud,
} from "lucide-react";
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
import { AsyncError } from "@/components/async-error";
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
import { notifyProjectChanged } from "@/lib/project-refresh";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { useProjectAccess } from "@/lib/project-access";
import {
  INPUT_SOURCE_LABELS,
  INPUT_TYPE_LABELS,
  type CustomerInput,
  type InputSource,
} from "@/lib/types";

const SOURCE_OPTIONS = Object.keys(INPUT_SOURCE_LABELS) as InputSource[];
const TYPE_OPTIONS = Object.keys(INPUT_TYPE_LABELS) as (keyof typeof INPUT_TYPE_LABELS)[];

const ACCEPT = ".pdf,.docx,.txt,.md,.markdown";

function formatDate(iso: string): string {
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

interface InputPanelProps {
  projectId: string;
}

export function InputPanel({ projectId }: InputPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: inputs,
    error,
    reload,
  } = useAsyncData(() => api.listInputs(projectId), [projectId], {
    errorMessage: "客户输入加载失败",
  });
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState("");
  const [uploadSource, setUploadSource] = useState<InputSource>("customer");
  const [dragging, setDragging] = useState(false);
  const [deleting, setDeleting] = useState<CustomerInput | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [viewing, setViewing] = useState<CustomerInput | null>(null);
  const [filterText, setFilterText] = useState("");
  const [filterType, setFilterType] = useState<string>("all");
  const [filterSource, setFilterSource] = useState<string>("all");
  const fileRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    if (!inputs) return null;
    const kw = filterText.trim().toLowerCase();
    return inputs.filter((input) => {
      if (filterType !== "all" && input.type !== filterType) return false;
      if (filterSource !== "all" && input.source !== filterSource) return false;
      if (!kw) return true;
      return (
        input.title.toLowerCase().includes(kw) ||
        input.content.toLowerCase().includes(kw) ||
        (input.file_name ?? "").toLowerCase().includes(kw)
      );
    });
  }, [inputs, filterText, filterType, filterSource]);

  function resetFilter() {
    setFilterText("");
    setFilterType("all");
    setFilterSource("all");
  }

  async function handleUpload(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    let succeeded = 0;
    const list = Array.from(files);
    try {
      // Sequential requests retain the existing per-file body and parser limits.
      for (let i = 0; i < list.length; i++) {
        const file = list[i];
        setUploadProgress(`${i + 1}/${list.length}`);
        try {
          await api.uploadFile(projectId, file, uploadSource);
          succeeded++;
        } catch (err) {
          toast.error(`${file.name}：${err instanceof Error ? err.message : "上传失败"}`);
        }
      }
      if (succeeded) toast.success(`已上传并解析 ${succeeded}/${list.length} 个文件`);
      reload();
      notifyProjectChanged(projectId);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "上传失败");
    } finally {
      setUploading(false);
      setUploadProgress("");
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleDelete() {
    if (!deleting || deleteBusy) return;
    setDeleteBusy(true);
    try {
      await api.deleteInput(projectId, deleting.id);
      toast.success("输入已删除");
      setDeleting(null);
      reload();
      notifyProjectChanged(projectId);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setDeleteBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {canEdit && (
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (!uploading) void handleUpload(e.dataTransfer.files);
          }}
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 border-dashed px-4 py-3 text-xs transition-colors ${
            dragging ? "border-primary bg-primary/5" : "border-muted-foreground/25 bg-muted/20"
          }`}
        >
          <div className="flex items-center gap-2.5 text-muted-foreground">
            <UploadCloud className="h-4 w-4 shrink-0 text-primary" />
            <span>
              拖拽多个 <strong>PDF / DOCX / TXT / Markdown</strong> 文件到此处上传（单文件最大 50MB）
              {uploadProgress ? ` · 正在解析 ${uploadProgress}` : ""}
            </span>
          </div>
          <label className="flex items-center gap-1.5 text-muted-foreground">
            <span>来源标签</span>
            <select
              aria-label="上传文件来源标签"
              className="h-7 rounded-md border bg-background px-2 text-xs text-foreground outline-none focus:ring-1 focus:ring-ring"
              value={uploadSource}
              onChange={(e) => setUploadSource(e.target.value as InputSource)}
              disabled={uploading}
            >
              {SOURCE_OPTIONS.map((s) => (
                <option key={s} value={s}>{INPUT_SOURCE_LABELS[s]}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {canEdit && <MatrixImport projectId={projectId} onImported={()=>{reload();notifyProjectChanged(projectId);}}/>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          客户原始输入：文本、会议纪要、售前记录、个人笔记，以及 PDF / DOCX /
          TXT / Markdown 文件
        </p>
        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => handleUpload(e.target.files)}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => fileRef.current?.click()}
            disabled={!canEdit || uploading}
          >
            {uploading ? (
              <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
            ) : (
              <UploadCloud className="mr-1.5 h-4 w-4" />
            )}
            上传文件
          </Button>
          <CreateTextInputDialog projectId={projectId} onCreated={reload} />
        </div>
      </div>

      {inputs !== null && inputs.length > 0 && (
        <FilterBar
          searchValue={filterText}
          onSearchChange={setFilterText}
          searchPlaceholder="搜索标题、内容、文件名…"
          selects={[
            {
              value: filterType,
              onChange: setFilterType,
              ariaLabel: "按类型筛选",
              allLabel: "全部类型",
              options: TYPE_OPTIONS.map((t) => ({ value: t, label: INPUT_TYPE_LABELS[t] })),
            },
            {
              value: filterSource,
              onChange: setFilterSource,
              ariaLabel: "按来源筛选",
              allLabel: "全部来源",
              options: SOURCE_OPTIONS.map((s) => ({ value: s, label: INPUT_SOURCE_LABELS[s] })),
            },
          ]}
          matched={filtered?.length ?? 0}
          total={inputs.length}
          onClear={resetFilter}
        />
      )}

      {error ? (
        <AsyncError error={error} onRetry={reload} />
      ) : inputs === null ? (
        <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在加载输入…
        </div>
      ) : inputs.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-14 text-center">
          <FileText className="mb-2 h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm font-medium">暂无客户输入</p>
          <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
            粘贴客户需求文本或上传 PDF / DOCX / TXT / Markdown 文件，它们将进入
            需求提取。
          </p>
        </div>
      ) : filtered !== null && filtered.length === 0 ? (
        <FilterEmptyState onClear={resetFilter} />
      ) : (
        <div className="space-y-2.5">
          {filtered?.map((input) => (
            <div
              key={input.id}
              className="rounded-xl border bg-card p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="truncate text-sm font-medium">
                    {input.title}
                  </span>
                  <Badge variant="secondary">{INPUT_TYPE_LABELS[input.type]}</Badge>
                  <Badge variant="outline">{INPUT_SOURCE_LABELS[input.source]}</Badge>
                  {input.file_name && (
                    <span className="truncate text-[11px] text-muted-foreground">
                      {input.file_name}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="text-[11px] text-muted-foreground">
                    {formatDate(input.created_at)}
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 text-muted-foreground hover:text-destructive"
                    onClick={() => setDeleting(input)} disabled={!canEdit}
                    aria-label={`删除 ${input.title}`}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
              <div className="mt-2 flex items-center justify-between">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 px-2 text-muted-foreground"
                  onClick={() => setViewing(input)}
                >
                  查看内容（{input.content.length} 字符）
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {inputs && inputs.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-muted/20 px-4 py-3 text-[13px]">
          <span className="text-muted-foreground">
            已导入 <strong className="text-foreground">{inputs.length}</strong> 份客户材料，下一步可提取并确认结构化需求。
          </span>
          <Link
            href={workspaceHref(projectId, "requirements")}
            className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            下一步：提取与确认需求
          </Link>
        </div>
      )}

      <Dialog open={viewing !== null} onOpenChange={(open) => !open && setViewing(null)}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle className="pr-6">{viewing?.title}</DialogTitle>
            <DialogDescription className="flex flex-wrap items-center gap-2">
              {viewing && (
                <>
                  <Badge variant="secondary">{INPUT_TYPE_LABELS[viewing.type]}</Badge>
                  <Badge variant="outline">{INPUT_SOURCE_LABELS[viewing.source]}</Badge>
                  {viewing.file_name && (
                    <span className="font-mono text-[11px]">{viewing.file_name}</span>
                  )}
                  <span className="text-[11px]">创建于 {formatDate(viewing.created_at)}</span>
                </>
              )}
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-[60vh] overflow-y-auto rounded-lg bg-muted/50 p-3">
            <pre className="whitespace-pre-wrap font-mono text-[12px] leading-relaxed">
              {viewing?.content}
            </pre>
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>删除输入？</AlertDialogTitle>
            <AlertDialogDescription>
              &ldquo;{deleting?.title}&rdquo; 将被永久删除，无法撤销。
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleteBusy}>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDelete}
              disabled={deleteBusy}
              className="bg-destructive text-white hover:bg-destructive/90"
            >
              {deleteBusy && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              删除
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

interface CreateTextInputDialogProps {
  projectId: string;
  onCreated: () => void;
}

function CreateTextInputDialog({
  projectId,
  onCreated,
}: CreateTextInputDialogProps) {
  const { canEdit } = useProjectAccess();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [source, setSource] = useState<InputSource>("customer");
  useUnsavedChanges(open && (!!title || !!content || source !== "customer"), undefined, undefined, () => { setOpen(false); setTitle(""); setContent(""); setSource("customer"); });

  async function handleSubmit() {
    if (!title.trim() || !content.trim()) {
      toast.error("标题和内容均为必填");
      return;
    }
    setSaving(true);
    try {
      await api.createTextInput(projectId, {
        title: title.trim(),
        content: content.trim(),
        source,
      });
      toast.success("输入已添加");
      setOpen(false);
      setTitle("");
      setContent("");
      setSource("customer");
      onCreated();
      notifyProjectChanged(projectId);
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
        文本输入
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加客户输入</DialogTitle>
          <DialogDescription>
            客户需求、会议纪要、售前记录或个人笔记。
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); handleSubmit(); }} className="grid gap-4 py-2">
          <div className="grid gap-2">
            <Label htmlFor="i-title">标题 *</Label>
            <Input
              id="i-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. 客户会议纪要 2026-09-05"
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="i-source">来源</Label>
            <Select
              value={source}
              onValueChange={(v) => setSource(v as InputSource)}
            >
              <SelectTrigger className="w-full" id="i-source">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SOURCE_OPTIONS.map((s) => (
                  <SelectItem key={s} value={s}>
                    {INPUT_SOURCE_LABELS[s]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="i-content">内容 *</Label>
            <Textarea
              id="i-content"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="粘贴客户原始需求、会议要点…"
              rows={8}
            />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setOpen(false)}
              disabled={saving}
            >
              取消
            </Button>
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
