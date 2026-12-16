"use client";

import { Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

export interface FilterSelectConfig {
  value: string;
  onChange: (value: string) => void;
  ariaLabel: string;
  allLabel: string;
  options: { value: string; label: string }[];
  className?: string;
}

interface FilterBarProps {
  searchValue: string;
  onSearchChange: (value: string) => void;
  searchPlaceholder?: string;
  selects?: FilterSelectConfig[];
  matched: number;
  total: number;
  onClear: () => void;
}

/** 列表面板的公共筛选栏：关键词 + 若干下拉筛选 + 计数与清除。 */
export function FilterBar({
  searchValue,
  onSearchChange,
  searchPlaceholder = "搜索…",
  selects = [],
  matched,
  total,
  onClear,
}: FilterBarProps) {
  const hasFilter =
    searchValue.trim() !== "" || selects.some((s) => s.value !== "all");
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-muted/30 px-3 py-2">
      <div className="relative min-w-[160px] flex-1">
        <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={searchValue}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder={searchPlaceholder}
          className="h-8 bg-background pl-8 text-[13px]"
          aria-label={searchPlaceholder}
        />
      </div>
      {selects.map((select) => (
        <Select
          key={select.ariaLabel}
          value={select.value}
          onValueChange={(value) => select.onChange(value ?? "all")}
        >
          <SelectTrigger
            className={"h-8 w-[120px] bg-background text-[13px] " + (select.className ?? "")}
            aria-label={select.ariaLabel}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">{select.allLabel}</SelectItem>
            {select.options.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ))}
      <span className="text-[11px] text-muted-foreground">
        {matched} / {total} 条
      </span>
      {hasFilter && (
        <Button
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-muted-foreground"
          onClick={onClear}
        >
          <X className="mr-1 h-3.5 w-3.5" /> 清除
        </Button>
      )}
    </div>
  );
}

/** 筛选后为空的提示块。 */
export function FilterEmptyState({ onClear }: { onClear: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-10 text-center">
      <Search className="mb-2 h-6 w-6 text-muted-foreground/50" />
      <p className="text-sm font-medium">没有匹配的结果</p>
      <p className="mt-1 text-[13px] text-muted-foreground">调整搜索关键词或筛选条件。</p>
      <Button size="sm" variant="outline" className="mt-3" onClick={onClear}>
        清除筛选
      </Button>
    </div>
  );
}
