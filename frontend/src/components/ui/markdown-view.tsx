"use client";

import React from "react";

interface MarkdownViewProps {
  content: string;
  className?: string;
}

function renderInline(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-foreground">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="rounded bg-muted px-1 py-0.5 font-mono text-[12px] text-foreground"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic">
          {token.slice(1, -1)}
        </em>,
      );
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = trimmed.replace(/^\|/, "").replace(/\|$/, "").split("|");
  return cells.length > 0 && cells.every((c) => /^:?-{3,}:?$/.test(c.trim()));
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

interface ArchSnapshotData {
  components?: Array<{
    name: string;
    type?: string;
    technology?: string;
    requirements?: string[];
  }>;
  integrations?: Array<{
    name?: string;
    scope?: string;
  }>;
}

const ARCH_LAYERS: Array<{
  label: string;
  types: string[];
  border: string;
  bg: string;
  badge: string;
}> = [
  {
    label: "用户交互与前端层",
    types: ["frontend"],
    border: "border-teal-500/30",
    bg: "bg-teal-500/5",
    badge: "bg-teal-500/15 text-teal-700 dark:text-teal-300",
  },
  {
    label: "AI 智能引擎与应用服务层",
    types: ["ai", "backend", "other"],
    border: "border-blue-500/30",
    bg: "bg-blue-500/5",
    badge: "bg-blue-500/15 text-blue-700 dark:text-blue-300",
  },
  {
    label: "知识处理与数据索引层",
    types: ["data"],
    border: "border-violet-500/30",
    bg: "bg-violet-500/5",
    badge: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
  },
  {
    label: "集成适配与数据接入层",
    types: ["integration"],
    border: "border-amber-500/30",
    bg: "bg-amber-500/5",
    badge: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  },
  {
    label: "权限安全与基础设施层",
    types: ["security", "infrastructure", "org_delivery"],
    border: "border-rose-500/30",
    bg: "bg-rose-500/5",
    badge: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
  },
];

function decodeArchSnapshot(b64: string): ArchSnapshotData | null {
  try {
    const bin = atob(b64);
    const bytes = Uint8Array.from(bin, (ch) => ch.charCodeAt(0));
    const jsonText = new TextDecoder("utf-8").decode(bytes);
    const parsed = JSON.parse(jsonText) as ArchSnapshotData;
    return parsed && Array.isArray(parsed.components) ? parsed : null;
  } catch {
    return null;
  }
}

function EmbeddedArchDiagram({ b64 }: { b64: string }) {
  const data = decodeArchSnapshot(b64);
  if (!data?.components?.length) {
    return (
      <div className="my-3 rounded-lg border border-dashed border-primary/40 bg-primary/5 px-4 py-3 text-center text-[12.5px] text-muted-foreground">
        [系统分层架构图 — 导出 DOCX / PDF 时将自动嵌入高清架构图]
      </div>
    );
  }
  const comps = data.components;
  const used = new Set<number>();
  const bands = ARCH_LAYERS.map((layer) => {
    const items = comps.filter((c, idx) => {
      if (used.has(idx)) return false;
      const t = (c.type ?? "other").toLowerCase();
      if (layer.types.includes(t)) {
        used.add(idx);
        return true;
      }
      return false;
    });
    return { ...layer, items };
  }).filter((b) => b.items.length > 0);
  const integrations = (data.integrations ?? []).filter(
    (it) => it && it.name && it.scope !== "excluded",
  );
  const scopeLabel: Record<string, string> = {
    delivery_scope: "本期对接",
    existing_context: "既有系统",
    pending_confirmation: "待确认",
  };

  return (
    <div className="my-4 space-y-2.5 rounded-xl border bg-background p-4 shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
        <div>
          <p className="text-[13.5px] font-semibold text-foreground">总体分层技术架构图</p>
          <p className="text-[11.5px] text-muted-foreground">
            与导出 DOCX / PDF 中的高清内嵌架构图同源（共 {comps.length} 个核心组件）
          </p>
        </div>
      </div>
      <div className="space-y-2">
        {bands.map((band) => (
          <div
            key={band.label}
            className={`rounded-lg border p-2.5 ${band.border} ${band.bg}`}
          >
            <p className="mb-2 text-[11.5px] font-semibold text-foreground/85">{band.label}</p>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {band.items.map((c, idx) => (
                <div
                  key={`${c.name}-${idx}`}
                  className="rounded-md border bg-card px-2.5 py-2 shadow-2xs"
                >
                  <p className="text-[12px] font-semibold text-foreground">{c.name}</p>
                  {c.technology && (
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-muted-foreground">
                      {c.technology}
                    </p>
                  )}
                  {c.requirements && c.requirements.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {c.requirements.slice(0, 5).map((req) => (
                        <span
                          key={req}
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${band.badge}`}
                        >
                          {req}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
        {integrations.length > 0 && (
          <div className="rounded-lg border border-border bg-muted/30 p-2.5">
            <p className="mb-1.5 text-[11.5px] font-semibold text-foreground/80">外部系统对接边界</p>
            <div className="flex flex-wrap gap-2">
              {integrations.map((it, idx) => (
                <span
                  key={`${it.name}-${idx}`}
                  className="rounded-md border bg-card px-2.5 py-1 text-[11px] text-foreground"
                >
                  {it.name}
                  <span className="ml-1.5 text-muted-foreground">
                    （{scopeLabel[it.scope ?? ""] ?? "待确认"}）
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/** 轻量安全 Markdown 渲染器（支持标题、表格、代码块、有序/无序列表、引用、行内样式与实时分层架构图）。 */
export function MarkdownView({ content, className = "" }: MarkdownViewProps) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let key = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    const archMatch = /^<!--\s*SP_ARCH:([A-Za-z0-9+/=]+)\s*-->$/.exec(trimmed);
    if (archMatch) {
      blocks.push(<EmbeddedArchDiagram key={key++} b64={archMatch[1]} />);
      i++;
      continue;
    }

    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length) i++;
      blocks.push(
        <div key={key++} className="my-3 overflow-x-auto rounded-lg border bg-muted/60">
          {lang && (
            <div className="border-b px-3 py-1 text-[11px] font-medium text-muted-foreground">
              {lang}
            </div>
          )}
          <pre className="p-3 font-mono text-[12px] leading-relaxed text-foreground">
            <code>{codeLines.join("\n")}</code>
          </pre>
        </div>,
      );
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2].trim();
      const styles: Record<number, string> = {
        1: "mt-5 mb-2.5 border-b pb-1.5 text-lg font-bold tracking-tight text-foreground first:mt-0",
        2: "mt-5 mb-2 text-[15px] font-semibold tracking-tight text-foreground",
        3: "mt-3.5 mb-1.5 text-[13.5px] font-semibold text-foreground",
        4: "mt-2.5 mb-1 text-[13px] font-medium text-foreground",
      };
      blocks.push(
        <div key={key++} className={styles[level]}>
          {renderInline(text)}
        </div>,
      );
      i++;
      continue;
    }

    if (/^[-*_]{3,}$/.test(trimmed)) {
      blocks.push(<hr key={key++} className="my-4 border-border" />);
      i++;
      continue;
    }

    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes("|") && lines[i].trim() !== "") {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      blocks.push(
        <div key={key++} className="my-3 overflow-x-auto rounded-lg border">
          <table className="w-full border-collapse text-[12.5px]">
            <thead className="bg-muted/60 text-left">
              <tr>
                {headers.map((h, idx) => (
                  <th
                    key={idx}
                    className="border-b px-3 py-2 font-semibold text-foreground"
                  >
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx} className="border-b last:border-0 odd:bg-background even:bg-muted/20">
                  {headers.map((_, cIdx) => (
                    <td key={cIdx} className="px-3 py-1.5 align-top text-foreground/90">
                      {renderInline(r[cIdx] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push(
        <blockquote
          key={key++}
          className="my-2.5 border-l-3 border-primary/40 bg-muted/30 py-1.5 pl-3 pr-2 text-[12.5px] leading-relaxed text-muted-foreground"
        >
          {quoteLines.map((ql, idx) => (
            <p key={idx}>{renderInline(ql)}</p>
          ))}
        </blockquote>,
      );
      continue;
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*+]\s+/, ""));
        i++;
      }
      blocks.push(
        <ul key={key++} className="my-2 list-disc space-y-1 pl-5 text-[13px] leading-relaxed text-foreground/90">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ""));
        i++;
      }
      blocks.push(
        <ol key={key++} className="my-2 list-decimal space-y-1 pl-5 text-[13px] leading-relaxed text-foreground/90">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{1,4}\s|```|>|[-*+]\s|\d+[.)]\s|[-*_]{3,}$|<!--\s*SP_ARCH:)/.test(lines[i].trim()) &&
      !(lines[i].trim().includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i++;
    }
    if (paraLines.length > 0) {
      blocks.push(
        <p key={key++} className="my-2 text-[13px] leading-relaxed text-foreground/90">
          {renderInline(paraLines.join(" "))}
        </p>,
      );
    } else {
      i++;
    }
  }

  return <div className={`space-y-1 ${className}`}>{blocks}</div>;
}
