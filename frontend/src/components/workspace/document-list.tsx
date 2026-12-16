"use client";

import { FileText, Loader2, RotateCw, Trash2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Confirmation, DocumentType } from "@/lib/types";
import { DOCUMENT_TYPE_LABELS_CN } from "@/lib/types";

export interface DocSummary {
  id: string;
  doc_type: DocumentType;
  title: string;
  source_type: "llm" | "template" | "manual";
  verification_status: string;
  missing_facts: string[];
  version?: string;
  stale: boolean;
  confirmation?: Confirmation;
  created_at: string;
}

interface DocumentListProps {
  docs: DocSummary[];
  activeId: string | null;
  canEdit: boolean;
  generating: DocumentType | null;
  deletingId: string | null;
  onOpen: (doc: DocSummary) => void;
  onRegenerate: (doc: DocSummary) => void;
  onDelete: (doc: DocSummary) => void;
}

/**
 * Sprint 61: every generation persists a new row and the list renders the
 * full history flat, so regenerating piles up stale versions. The newest
 * row per doc_type is kept; the rest is what「清理旧版本」bulk-deletes.
 */
export function pickStaleDocs(docs: DocSummary[]): DocSummary[] {
  const newest = new Map<string, DocSummary>();
  for (const d of docs) {
    const cur = newest.get(d.doc_type);
    if (!cur || Date.parse(d.created_at) > Date.parse(cur.created_at)) {
      newest.set(d.doc_type, d);
    }
  }
  return docs.filter(
    (d) => newest.get(d.doc_type)?.id !== d.id && d.source_type !== "manual",
  );
}

/** 文档目录：按类型排序，展示来源/核验/旧版本徽章与版本号。 */
export function DocumentList({
  docs,
  activeId,
  canEdit,
  generating,
  deletingId,
  onOpen,
  onRegenerate,
  onDelete,
}: DocumentListProps) {
  return (
    <Card className="rounded-xl self-start">
      <CardHeader className="px-4 py-2.5">
        <CardTitle className="text-[13px] font-semibold">
          已生成文档（{docs.length}）
        </CardTitle>
      </CardHeader>
      <CardContent className="px-2 pb-2">
        {docs.length === 0 ? (
          <p className="px-2 py-4 text-center text-[12.5px] text-muted-foreground">
            尚未生成文档
          </p>
        ) : (
          <ul className="space-y-1">
            {docs.map((d) => (
              <li key={d.id}>
                <div
                  className={`group flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-muted/50 ${
                    activeId === d.id ? "bg-muted/60" : ""
                  }`}
                  onClick={() => onOpen(d)}
                >
                  <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-1.5 text-[12.5px] font-medium">
                      <span className="truncate">
                        {DOCUMENT_TYPE_LABELS_CN[d.doc_type] ?? d.doc_type}
                      </span>
                      {d.source_type === "manual" && <span className="rounded bg-muted px-1 py-0.5 text-[10px]">人工编辑</span>}
                      {d.source_type === "llm" && (
                        <span className="rounded bg-indigo-500/10 px-1 py-0.5 text-[10px] font-medium text-indigo-600 dark:text-indigo-400">
                          AI 成稿
                        </span>
                      )}
                      {d.verification_status === "needs_review" && (
                        <span
                          className="rounded bg-amber-500/10 px-1 py-0.5 text-[10px] font-semibold text-amber-600 dark:text-amber-400"
                          title={d.missing_facts.join("；") || "存在关键事实缺失"}
                        >
                          待核对
                        </span>
                      )}
                      {d.confirmation?.draft && (
                        <span
                          className="rounded bg-rose-500/10 px-1 py-0.5 text-[10px] font-semibold text-rose-600 dark:text-rose-400"
                          title={(d.confirmation.reasons ?? []).join("；") || d.confirmation.detail}
                        >
                          草案
                        </span>
                      )}
                      {d.stale && (
                        <span
                          className="rounded bg-rose-500/10 px-1 py-0.5 text-[10px] font-semibold text-rose-600 dark:text-rose-400"
                          title="来源数据已更新，本文档基于旧版本生成"
                        >
                          旧版本
                        </span>
                      )}
                    </p>
                    <p className="truncate text-[11px] text-muted-foreground" title={d.title}>
                      {d.title}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      v{d.version ?? "1.0"} · {new Date(d.created_at).toLocaleString()}
                    </p>
                  </div>
                  <button
                    className="rounded p-1 text-muted-foreground opacity-60 hover:text-foreground group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                    onClick={(e) => {
                      e.stopPropagation();
                      onRegenerate(d);
                    }}
                    disabled={!canEdit || generating !== null}
                    aria-label={`重新生成文档 ${d.title}`}
                  >
                    {generating === d.doc_type ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <RotateCw className="h-3 w-3" />
                    )}
                  </button>
                  <button
                    className="rounded p-1 text-muted-foreground opacity-60 hover:text-destructive group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDelete(d);
                    }}
                    disabled={!canEdit || deletingId === d.id}
                    aria-label={`删除文档 ${d.title}`}
                  >
                    {deletingId === d.id ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Trash2 className="h-3 w-3" />
                    )}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
