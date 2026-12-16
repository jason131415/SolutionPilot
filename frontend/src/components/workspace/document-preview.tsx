"use client";

import { useState } from "react";
import { businessText } from "@/lib/business-text";
import { DocumentEditor } from "@/components/workspace/document-editor";
import { MarkdownView } from "@/components/ui/markdown-view";
import { ArrowLeft, Code2, Download, Eye, Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DOCUMENT_TYPE_LABELS, type ProjectDocument } from "@/lib/types";

const TAB_GO = {
  requirements: "需求页",
  risks: "风险页",
  poc: "PoC 页",
  delivery: "交付页",
  clarification: "澄清页",
  solution: "方案页",
  review: "评审页",
} as const;

// Sprint 20-B: map a missing-fact entry to the workspace tab that holds
// the data. Backend target wins (structured), regex is the fallback for
// legacy docs stored before missing_targets existed.
function missingTarget(m: string, t?: string | null): string | null {
  if (t && t in TAB_GO) return t as string;
  if (/(编号|来源引用|指标|RQ-|来源)/.test(m)) return "requirements";
  if (/(评审|阻塞|验收标准)/.test(m)) return "review";
  if (/(里程碑|WBS|阶段工期)/.test(m)) return "delivery";
  if (/(PoC|TC-|测试|数据)/.test(m)) return "poc";
  if (/风险/.test(m)) return "risks";
  if (/(澄清|疑问|确认|待客户)/.test(m)) return "clarification";
  if (/(方案|架构|模型|决策)/.test(m)) return "solution";
  return null;
}

interface DocumentPreviewProps {
  active: ProjectDocument | null;
  onSaved?: (doc: ProjectDocument) => void;
  canEdit: boolean;
  exporting: string | null;
  onExport: (doc: ProjectDocument, fmt: "md" | "docx" | "pdf" | "pptx") => void;
  onNavigateGo?: (tab: string, kind: string, id: string) => void;
  /** Re-run generation for this document type (the actionable fix when the
   * body failed to cover facts the source data already carries). */
  onRegenerate?: (doc: ProjectDocument) => void;
  regenerating?: boolean;
  onBack?: () => void;
}

/** 文档正文预览：核验警示 + 缺失信息 + 来源核对/重新生成 + 导出操作。 */
export function DocumentPreview({
  active,
  onSaved,
  canEdit,
  exporting,
  onExport,
  onNavigateGo,
  onRegenerate,
  regenerating,
  onBack,
}: DocumentPreviewProps) {
  const [rawMode, setRawMode] = useState(false);

  return (
    <Card className="min-w-0 rounded-xl">
      <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
        {onBack && (
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 shrink-0 lg:hidden"
            onClick={onBack}
            aria-label="返回目录"
          >
            <ArrowLeft className="h-4 w-4" />
          </Button>
        )}
        <CardTitle className="min-w-0 flex-1 truncate text-[13px] font-semibold">
          {active ? active.title : "文档预览"}
        </CardTitle>
        {active && (
          <Badge variant="outline" className="shrink-0 text-[11px]">
            {DOCUMENT_TYPE_LABELS[active.doc_type]}
          </Badge>
        )}
      </CardHeader>
      <CardContent className="px-4 pb-4">
        {active && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {(["docx", "pdf", "md"] as const).map((fmt) => (
                <Button
                  key={fmt}
                  variant={fmt === "docx" || fmt === "pdf" ? "secondary" : "outline"}
                  size="sm"
                  className="h-7 text-[11.5px]"
                  onClick={() => onExport(active, fmt)}
                  disabled={exporting !== null}
                >
                  {exporting === fmt ? (
                    <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                  ) : (
                    <Download className="mr-1 h-3 w-3" />
                  )}
                  导出 {fmt.toUpperCase()}
                </Button>
              ))}
            </div>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 text-[11.5px] text-muted-foreground"
              onClick={() => setRawMode((v) => !v)}
            >
              {rawMode ? (
                <>
                  <Eye className="mr-1 h-3.5 w-3.5" />
                  排版预览
                </>
              ) : (
                <>
                  <Code2 className="mr-1 h-3.5 w-3.5" />
                  Markdown 源码
                </>
              )}
            </Button>
          </div>
        )}
        {active ? (
          <>
            {canEdit && onSaved && <DocumentEditor key={active.id} doc={active} onSaved={onSaved}/>}
            {active.verification_status === "needs_review" && (
              <div className="mb-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[12px] text-amber-700 dark:text-amber-300">
                <p className="font-medium">
                  以下要点建议交付前核对（共 {active.missing_facts?.length ?? 0} 项）：
                </p>
                {active.missing_facts && active.missing_facts.length > 0 && (
                  <ul className="mt-1 list-disc pl-4">
                    {active.missing_facts.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                )}
                {(() => {
                  const tabs =
                    onNavigateGo &&
                    active.missing_facts &&
                    active.missing_facts.length > 0
                      ? [
                          ...new Set(
                            active.missing_facts
                              .map((m, i) => missingTarget(m, active.missing_targets?.[i]))
                              .filter((t): t is string => t !== null),
                          ),
                        ]
                      : [];
                  return (
                    <>
                      <p className="mt-1.5 text-amber-700/90 dark:text-amber-300/90">
                        常见有两种成因：来源数据本身不完整，或文档生成时没有完整写入。
                        先核对来源数据，再重新生成一次；若提示仍在，再按清单手工补写。
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        {canEdit && onRegenerate && (
                          <Button
                            size="sm"
                            className="h-6 text-[11px]"
                            disabled={regenerating}
                            onClick={() => onRegenerate(active)}
                          >
                            {regenerating && (
                              <Loader2 className="mr-1 h-3 w-3 animate-spin" />
                            )}
                            重新生成本文档
                          </Button>
                        )}
                        {tabs.map((tab) => (
                          <Button
                            key={tab}
                            variant="outline"
                            size="sm"
                            className="h-6 text-[11px] border-amber-500/40 bg-amber-500/10 text-amber-700 hover:bg-amber-500/20 dark:text-amber-300"
                            onClick={() => onNavigateGo?.(tab, "doc", active.id)}
                          >
                            去{TAB_GO[tab as keyof typeof TAB_GO]}核对
                          </Button>
                        ))}
                      </div>
                    </>
                  );
                })()}
              </div>
            )}
            {rawMode ? (
              <pre className="max-h-[640px] min-w-0 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-muted/30 p-3 font-mono text-[12px] leading-relaxed text-foreground">
                {businessText(active.content).replace(/<!-- SP_ARCH:[A-Za-z0-9+/=]+ -->/g, "[架构图将在导出 DOCX / PDF 时嵌入]")}
              </pre>
            ) : (
              <div className="max-h-[640px] min-w-0 overflow-auto rounded-lg border bg-card p-5">
                <MarkdownView content={businessText(active.content)} />
              </div>
            )}
          </>
        ) : (
          <p className="py-10 text-center text-[13px] text-muted-foreground">
            从「生成文档」菜单选择类型生成，或从左侧目录选择已生成文档预览
          </p>
        )}
      </CardContent>
    </Card>
  );
}
