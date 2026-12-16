// ---- architecture panel: loads the graph, composes toolbar / svg / detail ----
"use client";

import { useEffect, useRef, useState } from "react";
import {
  Boxes,
  Download,
  GitBranch,
  Layers,
  Loader2,
  Network,
  Search,
} from "lucide-react";
import { toast } from "sonner";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { ArchitectureSVG } from "./architecture-svg";
import { ArchitectureSvgToolbar } from "./architecture-toolbar";

interface ArchitecturePanelProps {
  projectId: string;
  onNavigate?: (tab: string, kind: "component" | "requirement", id: string) => void;
  focusTarget?: { tab: string; kind: string; id: string } | null;
  onFocusConsumed?: () => void;
}

export function ArchitecturePanel({
  projectId,
  onNavigate,
  focusTarget,
  onFocusConsumed,
}: ArchitecturePanelProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [allCollapsed, setAllCollapsed] = useState(false);
  const [query, setQuery] = useState("");

  const {
    data: arch,
    error: loadError,
    loading,
    reload,
  } = useAsyncData(
    () => api.getArchitectureGraph(projectId),
    [projectId],
    { errorMessage: "架构数据加载失败" },
  );
  const graph = arch ?? null;

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  if (loading) {
    return (
      <Card className="rounded-xl">
        <CardContent className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在加载架构视图…
        </CardContent>
      </Card>
    );
  }

  // Sprint 49 (P0-5): a failed load used to `return null` — a blank panel
  // with no signal and no way back. Error + retry instead.
  if (loadError && !graph) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  if (!graph) return null;

  const stats = graph.stats;
  const statCards = [
    { label: "方案组件", value: stats.components, icon: Boxes, tint: "bg-cyan-500/10 text-cyan-600 dark:text-cyan-400" },
    { label: "需求关联组件", value: stats.linked_components, icon: GitBranch, tint: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" },
    { label: "需求数", value: stats.requirements, icon: Layers, tint: "bg-sky-500/10 text-sky-600 dark:text-sky-400" },
    { label: "外部集成", value: stats.integrations, icon: Network, tint: "bg-amber-500/10 text-amber-600 dark:text-amber-400" },
  ];

  return (
    <div className="space-y-4">
      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {statCards.map((s) => (
          <Card key={s.label} className="rounded-xl transition-all duration-150 hover:-translate-y-0.5 hover:shadow-md">
            <CardHeader className="flex-row items-start justify-between space-y-0 pb-2">
              <div className="min-w-0">
                <CardTitle className="text-[13px] font-medium text-muted-foreground">
                  {s.label}
                </CardTitle>
                <div className="mt-1 text-2xl font-semibold tracking-tight">
                  {s.value}
                </div>
              </div>
              <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${s.tint}`}>
                <s.icon className="h-[18px] w-[18px]" />
              </span>
            </CardHeader>
          </Card>
        ))}
      </section>

      <Card className="rounded-xl">
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <CardTitle className="flex flex-wrap items-center gap-2 text-[15px]">
            <Layers className="h-4 w-4 text-muted-foreground" />
            分层架构图
            <span className="text-[12px] font-normal text-muted-foreground">
              悬停节点查看详情并高亮关联 · 点击节点查看完整信息 · 可搜索过滤
            </span>
          </CardTitle>
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索组件或需求…"
                className="h-8 w-48 pl-8 text-[12.5px]"
              />
            </div>
            <ArchitectureSvgToolbar
              allCollapsed={allCollapsed}
              onToggle={() => setAllCollapsed((v) => !v)}
            />
            <Button
              variant="outline"
              size="sm"
              onClick={() => exportArchitecturePng(svgRef)}
            >
              <Download className="mr-1.5 h-3.5 w-3.5" />
              导出 PNG
            </Button>
          </div>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <ArchitectureSVG
            graph={graph}
            query={query}
            allCollapsed={allCollapsed}
            svgRef={svgRef}
            onNavigate={onNavigate}
            focusTarget={focusTarget}
            onFocusConsumed={onFocusConsumed}
          />
        </CardContent>
      </Card>
    </div>
  );
}

// ---- export PNG (receives the svg ref lifted into ArchitecturePanel) ----

async function exportArchitecturePng(svgRef: React.RefObject<SVGSVGElement | null>) {
  const svg = svgRef.current;
  if (!svg) {
    toast.error("架构图尚未渲染完成");
    return;
  }
  try {
    // clone + inline computed colours (oklch → rgb) so canvas can rasterize
    const clone = svg.cloneNode(true) as SVGSVGElement;
    const srcEls = svg.querySelectorAll<SVGElement>("*");
    const dstEls = clone.querySelectorAll<SVGElement>("*");
    srcEls.forEach((el, i) => {
      const d = dstEls[i];
      if (!d) return;
      const cs = getComputedStyle(el);
      const fill = cs.fill;
      if (fill && fill !== "none") d.setAttribute("fill", fill);
      const stroke = cs.stroke;
      if (stroke && stroke !== "none") d.setAttribute("stroke", stroke);
    });
    const vb = svg.viewBox.baseVal;
    clone.setAttribute("width", String(vb.width));
    clone.setAttribute("height", String(vb.height));
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");

    const blob = new Blob([new XMLSerializer().serializeToString(clone)], {
      type: "image/svg+xml;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("SVG 栅格化失败"));
      img.src = url;
    });

    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = vb.width * scale;
    canvas.height = vb.height * scale;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas 不可用");
    const isDark = document.documentElement.classList.contains("dark");
    ctx.fillStyle = isDark ? "#0B1120" : "#FFFFFF";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    URL.revokeObjectURL(url);

    const a = document.createElement("a");
    a.download = "architecture.png";
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast.success("架构图已导出 PNG");
  } catch (err) {
    toast.error(err instanceof Error ? err.message : "导出失败");
  }
}
