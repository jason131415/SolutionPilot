// ---- review trend chart (split out of architecture-panel.tsx) ----
"use client";

import { useMemo, useState } from "react";
import type { ReviewTrend, ReviewTrendPoint } from "@/lib/types";

const SERIES: Array<{ key: keyof ReviewTrendPoint; label: string; color: string; dashed?: boolean }> = [
  { key: "overall_score", label: "Overall", color: "#38BDF8" },
  { key: "requirement_coverage", label: "需求覆盖", color: "#A78BFA", dashed: true },
  { key: "security", label: "安全", color: "#FB7185", dashed: true },
  { key: "delivery_feasibility", label: "交付可行", color: "#34D399", dashed: true },
];

export function ReviewTrendChart({ trend }: { trend: ReviewTrend }) {
  const W = 1060;
  const H = 300;
  const PAD_L = 44;
  const PAD_R = 16;
  const PAD_T = 16;
  const PAD_B = 44;
  const innerW = W - PAD_L - PAD_R;
  const innerH = H - PAD_T - PAD_B;

  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const n = trend.series.length;

  const points = useMemo(() => {
    const xAt = (i: number) =>
      n === 1 ? PAD_L + innerW / 2 : PAD_L + (i * innerW) / (n - 1);
    const yAt = (v: number | null) =>
      PAD_T + innerH - (Math.min(100, Math.max(0, v ?? 0)) / 100) * innerH;
    return SERIES.map((s) => ({
      ...s,
      data: trend.series
        .map((p, i) => {
          const v = p[s.key] as number | null;
          return v === null || v === undefined
            ? null
            : { x: xAt(i), y: yAt(v), v };
        })
        .filter((d): d is { x: number; y: number; v: number } => d !== null),
    }));
  }, [trend, n, innerW, innerH]);

  const gridLines = [0, 25, 50, 75, 100];
  const xAt = (i: number) =>
    n === 1 ? PAD_L + innerW / 2 : PAD_L + (i * innerW) / (n - 1);
  const yAt = (v: number | null) =>
    PAD_T + innerH - (Math.min(100, Math.max(0, v ?? 0)) / 100) * innerH;

  const hovered = hoverIdx !== null ? trend.series[hoverIdx] : null;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="min-w-[760px]" role="img" aria-label="评审评分趋势">
      {/* grid */}
      {gridLines.map((g) => (
        <g key={g}>
          <line
            x1={PAD_L}
            y1={yAt(g)}
            x2={W - PAD_R}
            y2={yAt(g)}
            stroke="oklch(1 0 0 / 10%)"
            strokeDasharray="3 4"
          />
          <text x={PAD_L - 8} y={yAt(g) + 3} fontSize="9.5" textAnchor="end" fill="oklch(0.72 0.03 250)">
            {g}
          </text>
        </g>
      ))}

      {/* hover vertical guide */}
      {hovered && (
        <line
          x1={xAt(hoverIdx ?? 0)}
          y1={PAD_T}
          x2={xAt(hoverIdx ?? 0)}
          y2={PAD_T + innerH}
          stroke="oklch(0.85 0.05 220)"
          strokeOpacity="0.5"
          strokeDasharray="3 4"
        />
      )}

      {/* series */}
      {points.map((s) => {
        const d = s.data;
        if (d.length === 0) return null;
        const path = d
          .map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`)
          .join(" ");
        return (
          <g key={s.key}>
            <path
              d={path}
              fill="none"
              stroke={s.color}
              strokeWidth={s.key === "overall_score" ? 2.4 : 1.4}
              strokeDasharray={s.dashed ? "5 4" : undefined}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            {s.key === "overall_score" &&
              d.map((p, i) => (
                <g key={i}>
                  <circle
                    cx={p.x}
                    cy={p.y}
                    r={hoverIdx === i ? "5" : "3.2"}
                    fill={s.color}
                    style={{ cursor: "pointer" }}
                    onMouseEnter={() => setHoverIdx(i)}
                    onMouseLeave={() => setHoverIdx(null)}
                  >
                    <title>{`${new Date(trend.series[i].created_at ?? "").toLocaleDateString("zh-CN")} · Overall ${p.v}`}</title>
                  </circle>
                  <text
                    x={p.x}
                    y={p.y - 9}
                    fontSize="9.5"
                    fontWeight="600"
                    textAnchor="middle"
                    fill="oklch(0.88 0.02 250)"
                    opacity={hoverIdx === null || hoverIdx === i ? "1" : "0.35"}
                  >
                    {p.v}
                  </text>
                </g>
              ))}
          </g>
        );
      })}

      {/* hover tooltip: all series at the hovered review */}
      {hovered && hoverIdx !== null && (
        <g transform={`translate(${Math.min(xAt(hoverIdx) + 12, W - 190)}, ${PAD_T + 8})`}>
          <rect
            x={-8}
            y={-6}
            width={190}
            height={16 + SERIES.length * 15}
            rx={6}
            fill="#0B1120"
            stroke="oklch(1 0 0 / 14%)"
          />
          <text x={0} y={5} fontSize="10.5" fontWeight="600" fill="oklch(0.9 0.02 250)">
            {new Date(hovered.created_at ?? "").toLocaleDateString("zh-CN", {
              year: "numeric",
              month: "2-digit",
              day: "2-digit",
            })}
          </text>
          {SERIES.map((s, si) => {
            const v = hovered[s.key] as number | null;
            return (
              <g key={s.key} transform={`translate(0, ${16 + si * 15})`}>
                <line x1={0} y1={0} x2={12} y2={0} stroke={s.color} strokeWidth={2} strokeDasharray={s.dashed ? "3 3" : undefined} />
                <text x={18} y={3.5} fontSize="10" fill="oklch(0.72 0.03 250)">
                  {s.label}
                </text>
                <text x={150} y={3.5} fontSize="10" fontWeight="600" textAnchor="end" fill={s.color}>
                  {v === null || v === undefined ? "—" : String(v)}
                </text>
              </g>
            );
          })}
        </g>
      )}

      {/* x labels */}
      {trend.series.map((p, i) => (
        <text
          key={p.id}
          x={xAt(i)}
          y={H - 18}
          fontSize="9.5"
          textAnchor="middle"
          fill="oklch(0.72 0.03 250)"
          style={{ cursor: "pointer" }}
          onMouseEnter={() => setHoverIdx(i)}
          onMouseLeave={() => setHoverIdx(null)}
        >
          {p.created_at
            ? new Date(p.created_at).toLocaleDateString("zh-CN", {
                month: "2-digit",
                day: "2-digit",
              })
            : "—"}
        </text>
      ))}

      {/* legend */}
      <g>
        {SERIES.map((s, i) => (
          <g key={s.key} transform={`translate(${PAD_L + i * 150}, ${H - 30})`}>
            <line
              x1={0}
              y1={0}
              x2={16}
              y2={0}
              stroke={s.color}
              strokeWidth={2}
              strokeDasharray={s.dashed ? "4 3" : undefined}
            />
            <text x={22} y={3.5} fontSize="10.5" fill="oklch(0.78 0.02 250)">
              {s.label}
            </text>
          </g>
        ))}
      </g>
    </svg>
  );
}

