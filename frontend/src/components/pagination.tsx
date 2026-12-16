"use client";

import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import { Button } from "@/components/ui/button";

interface PaginationProps {
  page: number;
  pages: number;
  disabled?: boolean;
  onPageChange: (page: number) => void;
  /** aria-label，如「项目分页」。 */
  label?: string;
  /** 可选附注，如「每页 20 条」。 */
  note?: string;
  size?: "sm" | "default";
}

/** 生成页码序列：始终含首尾页，当前页 ±1，间隔以 … 表示。 */
export function pageSequence(page: number, pages: number): (number | "…")[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const set = new Set<number>([1, pages, page - 1, page, page + 1]);
  if (page <= 3) [2, 3, 4].forEach((p) => set.add(p));
  if (page >= pages - 2) [pages - 3, pages - 2, pages - 1].forEach((p) => set.add(p));
  const sorted = [...set].filter((p) => p >= 1 && p <= pages).sort((a, b) => a - b);
  const out: (number | "…")[] = [];
  let prev = 0;
  for (const p of sorted) {
    if (p - prev > 1) out.push("…");
    out.push(p);
    prev = p;
  }
  return out;
}

const BTN = "min-h-11 md:min-h-9";

/** 通用分页：首页/上一页/页码（带省略）/下一页/末页，当前页 aria-current 高亮。 */
export function Pagination({ page, pages, disabled = false, onPageChange, label = "分页", note, size }: PaginationProps) {
  if (pages <= 1) return null;
  const btnSize = size === "sm" ? { variant: "outline" as const, size: "sm" as const, className: BTN } : { variant: "outline" as const, className: BTN };
  const go = (p: number) => {
    if (!disabled && p >= 1 && p <= pages && p !== page) onPageChange(p);
  };
  return (
    <nav aria-label={label} className="flex flex-wrap items-center justify-between gap-3 text-xs text-muted-foreground">
      <span>
        第 {page} / {pages} 页{note ? ` · ${note}` : ""}
      </span>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button {...btnSize} disabled={disabled || page === 1} onClick={() => go(1)} aria-label="跳到首页">
          <ChevronsLeft className="h-3.5 w-3.5" />
          首页
        </Button>
        <Button {...btnSize} disabled={disabled || page === 1} onClick={() => go(page - 1)} aria-label="上一页">
          <ChevronLeft className="h-3.5 w-3.5" />
          上一页
        </Button>
        <div className="hidden items-center gap-1 md:flex" aria-label="页码跳转">
          {pageSequence(page, pages).map((p, i) =>
            p === "…" ? (
              <span key={`e${i}`} className="px-1 select-none">
                …
              </span>
            ) : (
              <Button
                key={p}
                variant={p === page ? "default" : "outline"}
                {...(size === "sm" ? { size: "sm" as const } : {})}
                className={BTN + " min-w-9 px-2"}
                disabled={disabled}
                aria-current={p === page ? "page" : undefined}
                aria-label={`第 ${p} 页`}
                onClick={() => go(p)}
              >
                {p}
              </Button>
            ),
          )}
        </div>
        {/* 窄屏：页码序列收起，只显示当前页号 */}
        <span className="px-1 md:hidden" aria-hidden="true">
          {page} / {pages}
        </span>
        <Button {...btnSize} disabled={disabled || page === pages} onClick={() => go(page + 1)} aria-label="下一页">
          下一页
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
        <Button {...btnSize} disabled={disabled || page === pages} onClick={() => go(pages)} aria-label="跳到末页">
          末页
          <ChevronsRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    </nav>
  );
}
