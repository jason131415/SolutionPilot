// ---- shared constants, helpers and dialog components for ArchitectureSVG ----
"use client";

import { ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { ArchitectureGraph } from "@/lib/types";

export type GraphNode = ArchitectureGraph["nodes"][string][number];
export type GraphReq = ArchitectureGraph["requirements"][number];

// semantic node colours per component type (dark-theme friendly)
export const TYPE_COLORS: Record<string, string> = {
  external_system: "#94A3B8",
  integration: "#F59E0B",
  ai: "#38BDF8",
  data: "#A78BFA",
  backend: "#60A5FA",
  frontend: "#34D399",
  security: "#FB7185",
  infrastructure: "#818CF8",
  other: "#CBD5E1",
};

export const LAYER_ORDER = [
  "external_system",
  "integration",
  "ai",
  "data",
  "backend",
  "frontend",
  "security",
  "infrastructure",
];

export const MAX_NODES_PER_ROW = 4;
export const NODE_W = 164;
export const NODE_H = 38;
export const NODE_GAP = 14;
export const LAYER_H = 60;
export const LAYER_COLLAPSED_H = 30;
export const NODE_X0 = 128;
export const REQ_X = 912;
export const REQ_W = 170;
export const REQ_H = 30;
export const REQ_GAP = 7;
export const CANVAS_W = 1100;

export function truncate(s: string, max: number): string {
  if (!s) return "";
  return s.length > max ? `${s.slice(0, max)}…` : s;
}

export function fill(color: string, alpha: string): string {
  return `${color}${alpha}`;
}

interface NodeDialogsProps {
  selectedNode: GraphNode | null;
  selectedReq: GraphReq | null;
  layerLabels: Record<string, string>;
  reqChipsFor: (cid: string) => Array<{ code: string; id: string }>;
  compChipsFor: (rid: string) => Array<{ name: string; id: string }>;
  flashAndScroll: (kind: "component" | "requirement", id: string) => void;
  onNavigate?: (tab: string, kind: "component" | "requirement", id: string) => void;
  onClose: () => void;
}

/** 点击节点后弹出的详情对话框（组件 / 需求各一个，含交叉定位与跨页跳转）。 */
export function ArchitectureNodeDialogs({
  selectedNode,
  selectedReq,
  layerLabels,
  reqChipsFor,
  compChipsFor,
  flashAndScroll,
  onNavigate,
  onClose,
}: NodeDialogsProps) {
  return (
    <>
      <Dialog open={selectedNode !== null} onOpenChange={(v) => !v && onClose()}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-[15px]">
              <span
                className="inline-block h-2.5 w-2.5 rounded-full"
                style={{ background: TYPE_COLORS[selectedNode?.type ?? "other"] ?? "#CBD5E1" }}
              />
              {selectedNode?.name}
            </DialogTitle>
            <DialogDescription>
              {selectedNode
                ? `${layerLabels[selectedNode.type] ?? selectedNode.type} 组件 · ${selectedNode.status}`
                : ""}
            </DialogDescription>
          </DialogHeader>
          {selectedNode && (
            <div className="grid gap-3 text-[13px]">
              <div>
                <p className="text-[11px] font-medium uppercase text-muted-foreground">技术栈</p>
                <p className="mt-0.5">{selectedNode.technology || "—"}</p>
              </div>
              <div>
                <p className="text-[11px] font-medium uppercase text-muted-foreground">职责</p>
                <p className="mt-0.5 whitespace-pre-line">
                  {selectedNode.responsibility || selectedNode.description || "—"}
                </p>
              </div>
              <div>
                <p className="text-[11px] font-medium uppercase text-muted-foreground">实现需求</p>
                {reqChipsFor(selectedNode.id).length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {reqChipsFor(selectedNode.id).map(({ code, id }) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => flashAndScroll("requirement", id)}
                        title="在架构图中定位该需求"
                        className="rounded-md bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-600 transition-colors hover:bg-amber-500/20 dark:text-amber-400"
                      >
                        {code}
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="mt-0.5 text-muted-foreground">未关联需求</p>
                )}
              </div>
              {onNavigate && (
                <div className="flex justify-end border-t pt-3">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5 text-[12px]"
                    onClick={() => {
                      onNavigate("solution", "component", selectedNode.id);
                      onClose();
                    }}
                  >
                    在方案页查看
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </Button>
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={selectedReq !== null} onOpenChange={(v) => !v && onClose()}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-[15px]">
              {selectedReq ? `${selectedReq.code} ${selectedReq.title}` : ""}
            </DialogTitle>
            <DialogDescription>
              {selectedReq
                ? `${selectedReq.category} · ${selectedReq.priority} · ${selectedReq.status}`
                : ""}
            </DialogDescription>
          </DialogHeader>
          {selectedReq && (
            <div className="grid gap-3 text-[13px]">
              <div>
                <p className="text-[11px] font-medium uppercase text-muted-foreground">描述</p>
                <p className="mt-0.5 whitespace-pre-line">{selectedReq.description || "—"}</p>
              </div>
              <div>
                <p className="text-[11px] font-medium uppercase text-muted-foreground">关联组件</p>
                {compChipsFor(selectedReq.id).length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {compChipsFor(selectedReq.id).map(({ name, id }) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => flashAndScroll("component", id)}
                        title="在架构图中定位该组件"
                        className="rounded-md bg-cyan-500/10 px-2 py-0.5 text-[11px] font-medium text-cyan-600 transition-colors hover:bg-cyan-500/20 dark:text-cyan-400"
                      >
                        {name}
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="mt-0.5 text-muted-foreground">未关联组件</p>
                )}
              </div>
              {onNavigate && (
                <div className="flex justify-end border-t pt-3">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5 text-[12px]"
                    onClick={() => {
                      onNavigate("requirements", "requirement", selectedReq.id);
                      onClose();
                    }}
                  >
                    在需求页查看
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </Button>
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

interface LayerHeaderProps {
  layer: string;
  label: string;
  count: number;
  y: number;
  collapsed: boolean;
  onToggle: () => void;
}

/** 图层泳道头：折叠/展开三角 + 层名 + 节点计数。 */
export function ArchitectureLayerHeader({
  layer,
  label,
  count,
  y,
  collapsed,
  onToggle,
}: LayerHeaderProps) {
  return (
    <g key={layer}>
      <rect
        x={0}
        y={y - 6}
        width={CANVAS_W}
        height={collapsed ? LAYER_COLLAPSED_H + 6 : 22}
        fill="transparent"
        style={{ cursor: "pointer" }}
        onClick={onToggle}
      >
        <title>{collapsed ? "展开该层" : "折叠该层"}</title>
      </rect>
      {collapsed ? (
        <path
          d="M 4 2 L 9 7 L 4 12"
          transform={`translate(8, ${y})`}
          fill="none"
          stroke="var(--muted-foreground)"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      ) : (
        <path
          d="M 2 4 L 7 9 L 12 4"
          transform={`translate(8, ${y + 1})`}
          fill="none"
          stroke="var(--muted-foreground)"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
      <text
        x={26}
        y={y + 12}
        fontSize="12"
        fill="var(--foreground)"
        className="font-medium select-none"
        style={{ cursor: "pointer" }}
        onClick={onToggle}
      >
        {label}
        <tspan fontSize="10" fill="var(--muted-foreground)">
          {"  "}
          {count} 个{collapsed ? "（已折叠）" : ""}
        </tspan>
      </text>
    </g>
  );
}

interface SvgDecorProps {
  canvasH: number;
  layerLabels: Record<string, string>;
  integrations: ArchitectureGraph["integrations"];
}

/** 画布内的静态装饰：外部集成条 + 图例。 */
export function ArchitectureSvgDecor({ canvasH, layerLabels, integrations }: SvgDecorProps) {
  return (
    <>
      {integrations.length > 0 && (
        <g>
          <line
            x1={NODE_X0 - 10}
            y1={canvasH - 6}
            x2={REQ_X - 10}
            y2={canvasH - 6}
            stroke="var(--border)"
            strokeDasharray="4 4"
          />
          {integrations.map((it, i) => {
            const x = NODE_X0 + i * 168;
            if (x + 160 > REQ_X) return null;
            return (
              <g key={`${it.name}-${i}`}>
                <rect
                  x={x}
                  y={canvasH - 26}
                  width={156}
                  height={22}
                  rx={6}
                  fill={fill(TYPE_COLORS.external_system, "16")}
                  stroke={TYPE_COLORS.external_system}
                  strokeOpacity="0.5"
                />
                <text x={x + 8} y={canvasH - 11} fontSize="10.5" fill="var(--foreground)">
                  {truncate(it.name, 12)}
                </text>
              </g>
            );
          })}
          <text x={8} y={canvasH - 8} fontSize="11" fill="var(--muted-foreground)">
            外部集成
          </text>
        </g>
      )}

      <g>
        <text x={8} y={canvasH - 40} fontSize="10.5" fill="var(--muted-foreground)">
          图例：
        </text>
        {LAYER_ORDER.map((l, i) => {
          const x = 58 + i * 112;
          return (
            <g key={l}>
              <rect
                x={x}
                y={canvasH - 46}
                width={10}
                height={10}
                rx={2}
                fill={fill(TYPE_COLORS[l] ?? TYPE_COLORS.other, "30")}
              />
              <text x={x + 14} y={canvasH - 37} fontSize="10" fill="var(--foreground)">
                {layerLabels[l] ?? l}
              </text>
            </g>
          );
        })}
      </g>
    </>
  );
}
