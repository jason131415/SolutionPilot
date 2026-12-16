// ---- layered architecture SVG (layout + interactions; dialogs/decor in
// architecture-svg-parts.tsx) ----
"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import type { ArchitectureGraph } from "@/lib/types";
import {
  ArchitectureLayerHeader,
  ArchitectureNodeDialogs,
  ArchitectureSvgDecor,
  CANVAS_W,
  LAYER_COLLAPSED_H,
  LAYER_H,
  LAYER_ORDER,
  MAX_NODES_PER_ROW,
  NODE_GAP,
  NODE_H,
  NODE_W,
  NODE_X0,
  REQ_GAP,
  REQ_H,
  REQ_W,
  REQ_X,
  TYPE_COLORS,
  fill,
  truncate,
  type GraphNode,
  type GraphReq,
} from "./architecture-svg-parts";

type Hover = { kind: "component" | "requirement"; id: string } | null;
type Selected = { kind: "component" | "requirement"; id: string } | null;

interface TipInfo {
  title: string;
  sub: string;
  lines: string[];
  color: string;
  x: number;
  y: number;
}

export function ArchitectureSVG({
  graph,
  query,
  allCollapsed,
  svgRef,
  onNavigate,
  focusTarget,
  onFocusConsumed,
}: {
  graph: ArchitectureGraph;
  query: string;
  allCollapsed: boolean;
  svgRef: React.RefObject<SVGSVGElement | null>;
  onNavigate?: (tab: string, kind: "component" | "requirement", id: string) => void;
  focusTarget?: { tab: string; kind: string; id: string } | null;
  onFocusConsumed?: () => void;
}) {
  const nodes = graph.nodes;
  const layerLabels = graph.layer_labels ?? {};

  const [hover, setHover] = useState<Hover>(null);
  const [tip, setTip] = useState<TipInfo | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<Selected>(null);
  const [flash, setFlash] = useState<Hover>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  const q = query.trim().toLowerCase();
  const matchComp = (n: GraphNode) =>
    !q || [n.name, n.type, n.technology ?? ""].some((s) => s.toLowerCase().includes(q));
  const matchReq = (r: GraphReq) =>
    !q ||
    [r.code, r.title, r.priority, r.category, r.status].some((s) => s.toLowerCase().includes(q));

  const layers = LAYER_ORDER.filter((l) => (nodes[l] ?? []).some(matchComp));
  const otherKeys = Object.keys(nodes).filter((k) => !LAYER_ORDER.includes(k));
  for (const k of otherKeys) if ((nodes[k] ?? []).some(matchComp)) layers.push(k);
  const layersAll = layers;

  // collapse-all is now driven by lifted React state (ArchitecturePanel).
  // Adjust state during render (official pattern) instead of an effect so the
  // collapse toggle is applied in the same commit as the toolbar click.
  const [prevAllCollapsed, setPrevAllCollapsed] = useState(allCollapsed);
  if (allCollapsed !== prevAllCollapsed) {
    setPrevAllCollapsed(allCollapsed);
    setCollapsed(allCollapsed ? new Set(layersAll) : new Set<string>());
  }

  // ---- layout geometry (filtered + collapsed layers) ----
  let y = 16;
  let totalH = 16;
  const nodePos = new Map<string, { x: number; y: number }>();
  const layerY: Record<string, number> = {};
  const layerH: Record<string, number> = {};
  const nodeInfo = new Map<string, GraphNode>();
  const reqInfo = new Map<string, GraphReq>();

  for (const layer of layers) {
    layerY[layer] = y;
    const items = (nodes[layer] ?? []).filter(matchComp);
    if (collapsed.has(layer)) {
      layerH[layer] = LAYER_COLLAPSED_H;
      y += LAYER_COLLAPSED_H + 8;
      totalH = y;
      continue;
    }
    const rows = Math.max(1, Math.ceil(items.length / MAX_NODES_PER_ROW));
    items.forEach((n, i) => {
      const r = Math.floor(i / MAX_NODES_PER_ROW);
      const c = i % MAX_NODES_PER_ROW;
      nodePos.set(n.id, {
        x: NODE_X0 + c * (NODE_W + NODE_GAP),
        y: y + 4 + r * (NODE_H + 8),
      });
      nodeInfo.set(n.id, n);
    });
    layerH[layer] = rows * (NODE_H + 8) + LAYER_H - 16;
    y += layerH[layer];
    totalH = y;
  }

  // ---- requirements column (right side) ----
  const linkedReqIds = new Set<string>();
  graph.edges.forEach((e) => linkedReqIds.add(e.requirement_id));
  const reqList = (graph.requirements ?? []).filter(matchReq);
  const reqY0 = 16;
  const reqPos = new Map<string, { x: number; y: number }>();
  reqList.forEach((r, i) => {
    reqPos.set(r.id, { x: REQ_X, y: reqY0 + i * (REQ_H + REQ_GAP) });
    reqInfo.set(r.id, r);
  });
  const reqColH = reqList.length > 0 ? reqY0 + reqList.length * (REQ_H + REQ_GAP) : 0;
  const canvasH = Math.max(totalH + 12, reqColH + 12);

  // ---- hover highlight sets ----
  const compByReq = useMemo(() => {
    const m = new Map<string, Set<string>>();
    graph.edges.forEach((e) => {
      if (!m.has(e.requirement_id)) m.set(e.requirement_id, new Set());
      m.get(e.requirement_id)!.add(e.component_id);
    });
    return m;
  }, [graph.edges]);

  const reqByComp = useMemo(() => {
    const m = new Map<string, Set<string>>();
    graph.edges.forEach((e) => {
      if (!m.has(e.component_id)) m.set(e.component_id, new Set());
      m.get(e.component_id)!.add(e.requirement_id);
    });
    return m;
  }, [graph.edges]);

  // highlighted sets derived from hover
  const hlComps = new Set<string>();
  const hlReqs = new Set<string>();
  if (hover) {
    if (hover.kind === "component") {
      hlComps.add(hover.id);
      (reqByComp.get(hover.id) ?? []).forEach((r) => hlReqs.add(r));
    } else {
      hlReqs.add(hover.id);
      (compByReq.get(hover.id) ?? []).forEach((c) => hlComps.add(c));
    }
  }

  // in-graph flash highlight (from chip click or cross-tab focus)
  const flashComps = new Set<string>();
  const flashReqs = new Set<string>();
  if (flash) {
    if (flash.kind === "component") {
      flashComps.add(flash.id);
      (reqByComp.get(flash.id) ?? []).forEach((r) => flashReqs.add(r));
    } else {
      flashReqs.add(flash.id);
      (compByReq.get(flash.id) ?? []).forEach((c) => flashComps.add(c));
    }
  }

  function flashAndScroll(kind: "component" | "requirement", id: string) {
    setSelected(null);
    setHover(null);
    setTip(null);
    setFlash({ kind, id });
    const sel =
      kind === "component"
        ? `[data-node-id="${CSS.escape(id)}"]`
        : `[data-req-id="${CSS.escape(id)}"]`;
    window.setTimeout(() => {
      const el = wrapRef.current?.querySelector(sel);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
      else toast.info("定位的架构节点不存在或当前图层不可见");
    }, 60);
    window.setTimeout(() => setFlash(null), 2600);
  }

  // cross-tab focus: highlight + scroll to the targeted node
  useEffect(() => {
    if (!focusTarget) return;
    if (focusTarget.kind !== "component" && focusTarget.kind !== "requirement") {
      onFocusConsumed?.();
      return;
    }
    const t = window.setTimeout(() => {
      flashAndScroll(focusTarget.kind as "component" | "requirement", focusTarget.id);
      onFocusConsumed?.();
    }, 120);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusTarget]);

  function onNodeEnter(kind: "component" | "requirement", id: string) {
    setHover({ kind, id });
    if (kind === "component") {
      const n = nodeInfo.get(id);
      const p = nodePos.get(id);
      if (!n || !p) return;
      setTip({
        title: n.name,
        sub: `${layerLabels[n.type] ?? n.type} · ${n.technology ?? "—"}`,
        lines: [
          n.description || n.responsibility
            ? n.description || n.responsibility || ""
            : "暂无描述",
        ],
        color: TYPE_COLORS[n.type] ?? TYPE_COLORS.other,
        x: p.x,
        y: p.y,
      });
    } else {
      const r = reqInfo.get(id);
      const p = reqPos.get(id);
      if (!r || !p) return;
      setTip({
        title: `${r.code} ${r.title}`,
        sub: `${r.category} · ${r.priority} · ${r.status}`,
        lines: [r.description || "暂无描述"],
        color: TYPE_COLORS.integration,
        x: p.x,
        y: p.y,
      });
    }
  }

  function onNodeLeave() {
    setHover(null);
    setTip(null);
  }

  const selectedNode: GraphNode | null =
    selected?.kind === "component" ? nodeInfo.get(selected.id) ?? null : null;
  const selectedReq: GraphReq | null =
    selected?.kind === "requirement" ? reqInfo.get(selected.id) ?? null : null;

  const reqChipsFor = (cid: string): Array<{ code: string; id: string }> =>
    Array.from(reqByComp.get(cid) ?? [])
      .map((rid) => ({ code: reqInfo.get(rid)?.code ?? "", id: rid }))
      .filter((x) => x.code);
  const compChipsFor = (rid: string): Array<{ name: string; id: string }> =>
    Array.from(compByReq.get(rid) ?? [])
      .map((cid) => ({ name: nodeInfo.get(cid)?.name ?? "", id: cid }))
      .filter((x) => x.name);

  // tooltip placement
  const tipW = 268;
  const tipLeft = tip
    ? Math.max(8, Math.min(tip.x, Math.max(8, CANVAS_W - tipW - 8)))
    : 0;
  const tipTop = tip ? tip.y + NODE_H + 10 : 0;
  const showTip = tip !== null;

  const noResults = q !== "" && layers.length === 0 && reqList.length === 0;

  return (
    <div ref={wrapRef} className="relative" style={{ width: "100%", minWidth: 900 }}>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${CANVAS_W} ${canvasH}`}
        className="min-w-[900px]"
        role="img"
        aria-label="分层架构图"
        onMouseLeave={onNodeLeave}
      >
        {/* layer swim lanes */}
        {layers.map((layer) => {
          const isCollapsed = collapsed.has(layer);
          const items = (nodes[layer] ?? []).filter(matchComp);
          const ly = layerY[layer];
          const toggleLayer = () =>
            setCollapsed((prev) => {
              const next = new Set(prev);
              if (next.has(layer)) next.delete(layer);
              else next.add(layer);
              return next;
            });
          return (
            <g key={layer}>
              <ArchitectureLayerHeader
                layer={layer}
                label={layerLabels[layer] ?? layer}
                count={items.length}
                y={ly}
                collapsed={isCollapsed}
                onToggle={toggleLayer}
              />

              {!isCollapsed &&
                items.map((n) => {
                  const p = nodePos.get(n.id)!;
                  const color = TYPE_COLORS[n.type] ?? TYPE_COLORS.other;
                  const dim = hover !== null && !hlComps.has(n.id);
                  const lit = hover !== null && hlComps.has(n.id);
                  const fl = flash !== null && flashComps.has(n.id);
                  return (
                    <g
                      key={n.id}
                      data-node-id={n.id}
                      onMouseEnter={() => onNodeEnter("component", n.id)}
                      onClick={() => setSelected({ kind: "component", id: n.id })}
                      style={{ cursor: "pointer" }}
                    >
                      <title>{`${n.name}（点击查看详情）`}</title>
                      <rect
                        x={p.x}
                        y={p.y}
                        width={NODE_W}
                        height={NODE_H}
                        rx={8}
                        fill={fl ? fill(color, "28") : fill(color, "14")}
                        stroke={fl ? "#38BDF8" : color}
                        strokeOpacity={fl ? "1" : dim ? "0.18" : lit ? "1" : "0.65"}
                        strokeWidth={fl ? "2.5" : lit ? "2" : "1"}
                        opacity={fl ? "1" : dim ? "0.35" : "1"}
                      />
                      <text
                        x={p.x + 8}
                        y={p.y + 15}
                        fontSize="11.5"
                        fontWeight="600"
                        fill="var(--foreground)"
                        opacity={dim ? "0.4" : "1"}
                      >
                        {truncate(n.name, 11)}
                      </text>
                      <text
                        x={p.x + 8}
                        y={p.y + 29}
                        fontSize="9.5"
                        fill="var(--muted-foreground)"
                        opacity={dim ? "0.4" : "1"}
                      >
                        {n.technology ? truncate(n.technology, 13) : n.type}
                      </text>
                    </g>
                  );
                })}
            </g>
          );
        })}

        {/* requirement nodes */}
        {reqList.map((r) => {
          const p = reqPos.get(r.id)!;
          const linked = linkedReqIds.has(r.id);
          const color = linked ? TYPE_COLORS.integration : "#64748B";
          const dim = hover !== null && !hlReqs.has(r.id);
          const active = hover !== null && hlReqs.has(r.id);
          const fl = flash !== null && flashReqs.has(r.id);
          return (
            <g
              key={r.id}
              data-req-id={r.id}
              onMouseEnter={() => onNodeEnter("requirement", r.id)}
              onClick={() => setSelected({ kind: "requirement", id: r.id })}
              style={{ cursor: "pointer" }}
            >
              <title>{`${r.code} ${r.title}（点击查看详情）`}</title>
              <rect
                x={p.x}
                y={p.y}
                width={REQ_W}
                height={REQ_H}
                rx={7}
                fill={fl ? fill(color, "28") : fill(color, "10")}
                stroke={fl ? "#38BDF8" : color}
                strokeOpacity={fl ? "1" : active ? "1" : linked ? "0.5" : "0.3"}
                strokeWidth={fl ? "2" : "1"}
                opacity={fl ? "1" : dim ? "0.35" : "1"}
              />
              <text
                x={p.x + 8}
                y={p.y + 13}
                fontSize="10"
                fontWeight="600"
                fill={color}
                opacity={dim ? "0.4" : "1"}
              >
                {r.code}
              </text>
              <text
                x={p.x + 8}
                y={p.y + 24}
                fontSize="9.5"
                fill="var(--foreground)"
                opacity={dim ? "0.4" : "1"}
              >
                {truncate(r.title, 16)}
              </text>
            </g>
          );
        })}

        {/* edges (drawn under a dimmed group when hovering) */}
        {graph.edges.map((e, i) => {
          const cp = nodePos.get(e.component_id);
          const rp = reqPos.get(e.requirement_id);
          if (!cp || !rp) return null;
          const x1 = cp.x + NODE_W;
          const y1 = cp.y + NODE_H / 2;
          const x2 = rp.x;
          const y2 = rp.y + REQ_H / 2;
          const mx = (x1 + x2) / 2;
          const active =
            hover !== null && hlComps.has(e.component_id) && hlReqs.has(e.requirement_id);
          return (
            <path
              key={i}
              d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
              fill="none"
              stroke={active ? "#0284C7" : "var(--muted-foreground)"}
              strokeOpacity={active ? "0.9" : hover !== null ? "0.08" : "0.35"}
              strokeWidth={active ? "1.8" : "1"}
            />
          );
        })}

        {/* external integrations strip + legend */}
        <ArchitectureSvgDecor
          canvasH={canvasH}
          layerLabels={layerLabels}
          integrations={graph.integrations}
        />
      </svg>

      {/* hover detail tooltip (HTML overlay, positioned above the node) */}
      {showTip && tip && (
        <div
          className="pointer-events-none absolute z-10 max-w-[268px] rounded-lg border bg-popover/95 p-2.5 text-popover-foreground shadow-lg backdrop-blur"
          style={{ left: tipLeft, top: tipTop, width: tipW }}
        >
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: tip.color }} />
            <p className="truncate text-[12px] font-semibold text-foreground">{tip.title}</p>
          </div>
          <p className="mt-0.5 text-[10.5px] text-muted-foreground">{tip.sub}</p>
          {tip.lines.map((l, i) => (
            <p
              key={i}
              className="mt-1 line-clamp-3 whitespace-pre-line text-[11px] leading-snug text-muted-foreground"
            >
              {l || "—"}
            </p>
          ))}
        </div>
      )}

      {/* no search results */}
      {noResults && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
          <p className="rounded-lg bg-background/90 px-4 py-2 text-[13px] text-muted-foreground">
            没有匹配“{query.trim()}”的组件或需求
          </p>
        </div>
      )}

      {/* click-to-inspect dialogs */}
      <ArchitectureNodeDialogs
        selectedNode={selectedNode}
        selectedReq={selectedReq}
        layerLabels={layerLabels}
        reqChipsFor={reqChipsFor}
        compChipsFor={compChipsFor}
        flashAndScroll={flashAndScroll}
        onNavigate={onNavigate}
        onClose={() => setSelected(null)}
      />
    </div>
  );
}
