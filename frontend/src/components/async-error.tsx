"use client";

import { AlertCircle, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * Sprint 49 (P0-5): the single honest failure state for data panels (§5.13) —
 * an explicit error plus a retry entry. A failed load must never render as an
 * empty state ("暂无数据" + write CTA), which reads as "no data yet" and
 * invites writes on top of a broken read.
 *
 * Usage: panels consuming `useAsyncData` render
 *   if (error && !data) return <AsyncError error={error} onRetry={reload} />;
 * When stale data exists (a later refresh failed), keep showing the data and
 * signal via toast instead — the panel is not empty then.
 */
export function AsyncError({
  error,
  onRetry,
  compact,
}: {
  error: string;
  onRetry?: () => void;
  compact?: boolean;
}) {
  return (
    <div
      role="alert"
      className={`flex flex-col items-center justify-center gap-3 rounded-xl border border-destructive/30 bg-destructive/5 text-center ${
        compact ? "px-4 py-4" : "px-4 py-8"
      }`}
    >
      <div className="flex items-center gap-2 text-[13px] text-destructive">
        <AlertCircle className="h-4 w-4 shrink-0" />
        <span>{error}</span>
      </div>
      {onRetry && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="min-h-9 gap-1.5 text-sm max-md:min-h-11"
          onClick={onRetry}
        >
          <RotateCw className="h-3 w-3" />
          重试
        </Button>
      )}
    </div>
  );
}
