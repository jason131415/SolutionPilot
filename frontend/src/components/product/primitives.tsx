"use client";

import type { ComponentProps, ReactNode } from "react";
import { Loader2, FolderOpen } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
export { AsyncError as ErrorState } from "@/components/async-error";

export function PageHeader({ title, description, actions }: {
  title: string; description?: string; actions?: ReactNode;
}) {
  return <header className="flex flex-wrap items-start justify-between gap-4 border-b bg-card px-4 py-6 md:px-6 lg:px-8">
    <div className="min-w-0"><h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
    </div><div className="flex flex-wrap items-center gap-2">{actions}</div>
  </header>;
}

export function SectionHeader({ title, description, actions }: {
  title: string; description?: string; actions?: ReactNode;
}) {
  return <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
    <div><h2 className="text-lg font-semibold">{title}</h2>
      {description && <p className="mt-1 text-xs text-muted-foreground">{description}</p>}
    </div>{actions}
  </div>;
}

export function Toolbar({ children, className, ...props }: ComponentProps<"div">) {
  return <div className={cn("flex flex-wrap items-center justify-between gap-3", className)} {...props}>{children}</div>;
}

const tones = {
  neutral: "bg-muted text-muted-foreground", info: "bg-accent text-accent-foreground",
  success: "bg-[var(--success-surface)] text-[var(--success)]",
  warning: "bg-[var(--warning-surface)] text-[var(--warning)]",
  danger: "bg-destructive/10 text-destructive",
};
export function StatusBadge({ children, tone = "neutral" }: { children: ReactNode; tone?: keyof typeof tones }) {
  return <span className={cn("inline-flex items-center gap-1.5 rounded px-2 py-1 text-xs font-medium", tones[tone])}>
    <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />{children}
  </span>;
}

export function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <div className="flex flex-col items-center rounded-lg border bg-card px-6 py-12 text-center">
    <FolderOpen className="mb-4 size-7 text-muted-foreground" aria-hidden="true" />
    <h3 className="text-base font-medium">{title}</h3><p className="mt-2 max-w-md text-sm text-muted-foreground">{description}</p>
    {action && <div className="mt-5">{action}</div>}
  </div>;
}

export function LoadingState({ label = "正在加载…" }: { label?: string }) {
  return <div role="status" aria-label={label} className="space-y-4 rounded-lg border bg-card p-6">
    <span className="sr-only">{label}</span><Skeleton className="h-5 w-1/3" />
    <Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" />
  </div>;
}

export function AsyncActionButton({ busy, busyLabel = "处理中…", children, className, disabled, ...props }:
  ComponentProps<typeof Button> & { busy?: boolean; busyLabel?: string }) {
  return <Button {...props} disabled={disabled || busy} aria-busy={busy || undefined}
    className={cn("min-h-9 rounded-md px-4 text-sm max-md:min-h-11", className)}>
    {busy && <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />}
    {busy ? busyLabel : children}
  </Button>;
}

export function TableSurface({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("overflow-x-auto rounded-lg border bg-card", className)} {...props} />;
}

export function DetailSurface({ className, ...props }: ComponentProps<"section">) {
  return <section className={cn("min-w-0 rounded-lg border bg-card p-4 md:p-6", className)} {...props} />;
}
