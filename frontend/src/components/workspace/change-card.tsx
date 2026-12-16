"use client";

import { CheckCircle2, Loader2, Trash2, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  CHANGE_STATUS_LABELS,
  CHANGE_TYPE_LABELS,
  type ChangeRequest,
  type ChangeStatus,
} from "@/lib/types";

export const CHANGE_STATUS_STYLES: Record<ChangeStatus, string> = {
  proposed:
    "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-400 dark:border-amber-700/60",
  approved:
    "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-400 dark:border-emerald-700/60",
  rejected:
    "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-900/20 dark:text-rose-400 dark:border-rose-700/60",
};

export const CHANGE_FIELD_LABELS: Record<string, string> = {
  title: "标题",
  description: "描述",
  priority: "优先级",
  category: "分类",
  status: "状态",
  assumption: "假设",
};

interface ChangeCardProps {
  cr: ChangeRequest;
  targetTitle: string | null;
  canEdit: boolean;
  busy: boolean;
  onApprove: (cr: ChangeRequest) => void;
  onReject: (cr: ChangeRequest) => void;
  onDelete: (cr: ChangeRequest) => void;
}

/** 单条变更请求卡片：标识、目标需求、字段 diff、影响分析与处理动作。 */
export function ChangeCard({
  cr,
  targetTitle,
  canEdit,
  busy,
  onApprove,
  onReject,
  onDelete,
}: ChangeCardProps) {
  return (
    <div className="rounded-lg border p-3.5 transition-colors hover:bg-muted/30">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-semibold">{cr.code}</span>
        <Badge variant="outline">
          {CHANGE_TYPE_LABELS[cr.change_type] ?? cr.change_type}
        </Badge>
        <Badge className={CHANGE_STATUS_STYLES[cr.status]}>
          {CHANGE_STATUS_LABELS[cr.status]}
        </Badge>
        {targetTitle && (
          <span className="text-[12px] text-muted-foreground">
            目标：{targetTitle}
          </span>
        )}
        <span className="ml-auto text-[12px] text-muted-foreground">
          {new Date(cr.created_at).toLocaleString("zh-CN", {
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
      </div>
      <div className="mt-1.5 text-[14px] font-medium">{cr.title}</div>
      {cr.rationale && (
        <p className="mt-0.5 text-[12px] text-muted-foreground">理由：{cr.rationale}</p>
      )}

      {cr.changes.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {cr.changes.map((ch, i) => (
            <span key={i} className="rounded-md border bg-muted/40 px-2 py-0.5 text-[12px]">
              {CHANGE_FIELD_LABELS[ch.field] ?? ch.field}:{" "}
              <span className="text-muted-foreground line-through">{ch.old_value ?? "—"}</span> →{" "}
              <b>{ch.new_value ?? "—"}</b>
            </span>
          ))}
        </div>
      )}

      {cr.impact && (
        <div className="mt-2 rounded-md border border-amber-200/60 bg-amber-50/60 px-2.5 py-1.5 text-[12px] text-amber-800 dark:border-amber-700/40 dark:bg-amber-900/15 dark:text-amber-300">
          <span className="font-medium">影响：</span>
          {cr.impact.summary}
          {cr.impact.components.length > 0 && (
            <span className="ml-1.5">（{cr.impact.components.map((c) => c.name).join("、")}）</span>
          )}
        </div>
      )}

      {cr.status === "proposed" && (
        <div className="mt-2.5 flex gap-1.5">
          <Button
            size="sm"
            variant="default"
            onClick={() => onApprove(cr)}
            disabled={!canEdit || busy}
          >
            {busy ? (
              <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />
            ) : (
              <CheckCircle2 className="mr-1 h-3.5 w-3.5" />
            )}
            批准并应用
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => onReject(cr)}
            disabled={!canEdit || busy}
          >
            <XCircle className="mr-1 h-3.5 w-3.5" />
            拒绝
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="text-muted-foreground"
            onClick={() => onDelete(cr)}
            disabled={!canEdit || busy}
          >
            <Trash2 className="mr-1 h-3.5 w-3.5" />
            删除
          </Button>
        </div>
      )}
    </div>
  );
}
