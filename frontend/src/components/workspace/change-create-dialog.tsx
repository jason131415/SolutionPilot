"use client";

import { useState } from "react";
import { Loader2, Plus, XCircle } from "lucide-react";
import { toast } from "sonner";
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
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { useProjectAccess } from "@/lib/project-access";
import { api } from "@/lib/api";
import {
  CHANGE_TYPE_LABELS,
  REQUIREMENT_CATEGORY_LABELS,
  REQUIREMENT_PRIORITIES,
  REQUIREMENT_STATUS_LABELS,
  type ChangeType,
  type Requirement,
} from "@/lib/types";

const FIELD_LABELS: Record<string, string> = {
  title: "标题",
  description: "描述",
  priority: "优先级",
  category: "分类",
  status: "状态",
  assumption: "假设",
};

const CHANGE_FIELD_OPTIONS = Object.keys(FIELD_LABELS);

interface CreateChangeDialogProps {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  projectId: string;
  requirements: Requirement[];
  onCreated: () => Promise<void> | void;
}

export function CreateChangeDialog({
  open,
  onOpenChange,
  projectId,
  requirements,
  onCreated,
}: CreateChangeDialogProps) {
  const { canEdit } = useProjectAccess();
  const [saving, setSaving] = useState(false);
  const [title, setTitle] = useState("");
  const [changeType, setChangeType] = useState<ChangeType>("requirement_modify");
  const [description, setDescription] = useState("");
  const [rationale, setRationale] = useState("");
  const [requestedBy, setRequestedBy] = useState("");
  const [targetId, setTargetId] = useState<string>("");
  const [rows, setRows] = useState<Array<{ field: string; newValue: string }>>([
    { field: "priority", newValue: "" },
  ]);

  // render-time fallback: keep the select controlled without a synchronous
  // setState inside an effect (first confirmed requirement preselected)
  const effectiveTargetId = targetId || requirements[0]?.id || "";
  const dirty =
    !!title.trim() ||
    !!description.trim() ||
    !!rationale.trim() ||
    !!requestedBy.trim() ||
    rows.some((r) => r.newValue.trim() !== "");
  useUnsavedChanges(open && dirty, undefined, undefined, () => {
    onOpenChange(false);
    reset();
  });

  function reset() {
    setTitle("");
    setChangeType("requirement_modify");
    setDescription("");
    setRationale("");
    setRequestedBy("");
    setTargetId("");
    setRows([{ field: "priority", newValue: "" }]);
  }

  async function handleSubmit() {
    if (!title.trim()) {
      toast.error("请填写变更标题");
      return;
    }
    const changes = rows
      .filter((r) => r.newValue.trim() !== "")
      .map((r) => ({ field: r.field, new_value: r.newValue.trim() }));
    if (!effectiveTargetId) {
      toast.error("请选择目标需求");
      return;
    }
    if (changes.length === 0) {
      toast.error("请至少填写一项字段变更");
      return;
    }
    setSaving(true);
    try {
      await api.createChange(projectId, {
        title: title.trim(),
        change_type: changeType,
        description: description.trim() || null,
        rationale: rationale.trim() || null,
        requested_by: requestedBy.trim() || null,
        target_requirement_id: effectiveTargetId,
        changes,
      });
      toast.success("变更请求已创建（含影响分析）");
      onOpenChange(false);
      reset();
      await onCreated();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "创建失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        onOpenChange(v);
        if (v) reset();
      }}
    >
      <DialogTrigger render={<Button size="sm" disabled={!canEdit} />}>
        <Plus className="mr-1.5 h-4 w-4" />
        新建变更
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>新建变更请求</DialogTitle>
          <DialogDescription>
            针对已确认需求提出变更，创建时自动计算影响分析
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSubmit();
          }}
          className="grid max-h-[60vh] gap-4 overflow-y-auto py-2 pr-1"
        >
          <div className="grid gap-2">
            <Label htmlFor="cr-title">变更标题 *</Label>
            <Input
              id="cr-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="如：将 P95 响应时间要求调整为 2 秒"
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="cr-type">变更类型</Label>
              <Select
                value={changeType}
                onValueChange={(v) => setChangeType(v as ChangeType)}
              >
                <SelectTrigger id="cr-type">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(Object.keys(CHANGE_TYPE_LABELS) as ChangeType[]).map((t) => (
                    <SelectItem key={t} value={t}>
                      {CHANGE_TYPE_LABELS[t]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="cr-target">目标需求</Label>
              <Select
                value={effectiveTargetId}
                onValueChange={(v) => v && setTargetId(v)}
              >
                <SelectTrigger id="cr-target">
                  <SelectValue placeholder="选择需求" />
                </SelectTrigger>
                <SelectContent>
                  {requirements.map((r) => (
                    <SelectItem key={r.id} value={r.id}>
                      {r.code} {r.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid gap-2">
            <Label>字段变更 *</Label>
            <div className="space-y-2">
              {rows.map((row, i) => (
                <ChangeRow
                  key={i}
                  row={row}
                  onChange={(next) =>
                    setRows((prev) => prev.map((r, j) => (j === i ? next : r)))
                  }
                  onRemove={() => setRows((prev) => prev.filter((_, j) => j !== i))}
                />
              ))}
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="w-fit"
              onClick={() =>
                setRows((prev) => [...prev, { field: "description", newValue: "" }])
              }
            >
              <Plus className="mr-1 h-3.5 w-3.5" />
              添加变更项
            </Button>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="cr-rationale">变更理由</Label>
            <Textarea
              id="cr-rationale"
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              placeholder="为什么需要这项变更…"
              rows={2}
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="cr-desc">说明</Label>
              <Input
                id="cr-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="补充说明（可选）"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="cr-by">提出人</Label>
              <Input
                id="cr-by"
                value={requestedBy}
                onChange={(e) => setRequestedBy(e.target.value)}
                placeholder="如：售前顾问（可选）"
              />
            </div>
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={saving}
            >
              取消
            </Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              创建变更
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ChangeRow({
  row,
  onChange,
  onRemove,
}: {
  row: { field: string; newValue: string };
  onChange: (next: { field: string; newValue: string }) => void;
  onRemove: () => void;
}) {
  const field = row.field;
  return (
    <div className="flex items-center gap-2">
      <Select
        value={field}
        onValueChange={(v) => onChange({ field: v ?? field, newValue: "" })}
      >
        <SelectTrigger className="w-[140px] shrink-0">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {CHANGE_FIELD_OPTIONS.map((f) => (
            <SelectItem key={f} value={f}>
              {FIELD_LABELS[f]}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {field === "priority" ? (
        <Select
          value={row.newValue}
          onValueChange={(v) => onChange({ ...row, newValue: v ?? "" })}
        >
          <SelectTrigger className="flex-1">
            <SelectValue placeholder="选择新优先级" />
          </SelectTrigger>
          <SelectContent>
            {REQUIREMENT_PRIORITIES.map((p) => (
              <SelectItem key={p} value={p}>
                {p}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : field === "category" ? (
        <Select
          value={row.newValue}
          onValueChange={(v) => onChange({ ...row, newValue: v ?? "" })}
        >
          <SelectTrigger className="flex-1">
            <SelectValue placeholder="选择新分类" />
          </SelectTrigger>
          <SelectContent>
            {(Object.keys(REQUIREMENT_CATEGORY_LABELS) as string[]).map((c) => (
              <SelectItem key={c} value={c}>
                {REQUIREMENT_CATEGORY_LABELS[c as keyof typeof REQUIREMENT_CATEGORY_LABELS]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : field === "status" ? (
        <Select
          value={row.newValue}
          onValueChange={(v) => onChange({ ...row, newValue: v ?? "" })}
        >
          <SelectTrigger className="flex-1">
            <SelectValue placeholder="选择新状态" />
          </SelectTrigger>
          <SelectContent>
            {(Object.keys(REQUIREMENT_STATUS_LABELS) as string[]).map((s) => (
              <SelectItem key={s} value={s}>
                {REQUIREMENT_STATUS_LABELS[s as keyof typeof REQUIREMENT_STATUS_LABELS]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <Input
          className="flex-1"
          value={row.newValue}
          onChange={(e) => onChange({ ...row, newValue: e.target.value })}
          placeholder={
            field === "title" ? "新标题" : field === "assumption" ? "新假设" : "新内容"
          }
        />
      )}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="h-8 w-8 shrink-0 text-muted-foreground hover:text-destructive"
        onClick={onRemove}
        title="移除"
      >
        <XCircle className="h-3.5 w-3.5" />
      </Button>
    </div>
  );
}
