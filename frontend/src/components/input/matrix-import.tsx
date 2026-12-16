"use client";

import { useState } from "react";
import { FileSpreadsheet, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { Button } from "@/components/ui/button";

type Sheet = {
  name: string;
  headers: string[];
  rows: { row: number; values: string[] }[];
};

export function MatrixImport({
  projectId,
  onImported,
}: {
  projectId: string;
  onImported: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [sheets, setSheets] = useState<Sheet[]>([]);
  const [mapping, setMapping] = useState<Record<string, Record<string, number>>>({});
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");

  async function preview(f: File) {
    setBusy(true);
    setSheets([]);
    setMapping({});
    setResult("");
    setFile(f);
    try {
      const p = await api.matrixUpload(projectId, f);
      setSheets(p.sheets ?? []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "需求矩阵解析失败");
    } finally {
      setBusy(false);
    }
  }

  const canImport =
    !busy &&
    !!file &&
    Object.keys(mapping).length > 0 &&
    !Object.values(mapping).some(
      (m) =>
        m.title === undefined ||
        m.description === undefined ||
        m.title < 0 ||
        m.description < 0 ||
        m.title === m.description,
    );

  return (
    <details className="rounded-xl border bg-card px-4 py-3 text-[13px]">
      <summary className="flex cursor-pointer items-center gap-2 font-medium">
        <FileSpreadsheet className="h-4 w-4 text-primary" />
        导入 Excel / CSV 需求矩阵（支持字段映射与预览）
      </summary>
      <div className="mt-3 space-y-3 border-t pt-3">
        <p className="text-xs text-muted-foreground">
          支持 .xlsx / .csv（最多 2000 行、每表 50 列，公式需转为纯值）。首个非空行为表头，勾选工作表并指定「标题」「正文」列即可导入为项目需求。
        </p>

        <div className="flex flex-wrap items-center gap-3">
          <input
            aria-label="选择需求矩阵"
            type="file"
            accept=".xlsx,.csv"
            disabled={busy}
            className="text-xs file:mr-3 file:rounded-md file:border file:border-input file:bg-background file:px-3 file:py-1.5 file:text-xs file:font-medium hover:file:bg-accent"
            onChange={(e) => {
              if (e.target.files?.[0]) void preview(e.target.files[0]);
            }}
          />
          {busy && (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              正在解析…
            </span>
          )}
        </div>

        {sheets.map((s) => (
          <section key={s.name} className="space-y-2.5 rounded-lg border bg-muted/20 p-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs font-medium">
              <input
                type="checkbox"
                className="rounded border-input"
                checked={!!mapping[s.name]}
                onChange={(e) =>
                  setMapping((old) => {
                    const next = { ...old };
                    if (e.target.checked) next[s.name] = {};
                    else delete next[s.name];
                    return next;
                  })
                }
              />
              工作表「{s.name}」（共 {s.rows.length} 行）
            </label>

            {mapping[s.name] && (
              <div className="flex flex-wrap gap-3 text-xs">
                {(["title", "description", "module"] as const).map((k) => (
                  <label key={k} className="flex items-center gap-1.5">
                    <span className="text-muted-foreground">
                      {({ title: "标题列*", description: "正文列*", module: "模块列（可选）" } as Record<string, string>)[k]}
                    </span>
                    <select
                      aria-label={`${s.name}-${k}`}
                      className="h-7 rounded-md border bg-background px-2 text-xs outline-none focus:ring-1 focus:ring-ring"
                      value={mapping[s.name][k] ?? -1}
                      onChange={(e) =>
                        setMapping((old) => ({
                          ...old,
                          [s.name]: { ...old[s.name], [k]: Number(e.target.value) },
                        }))
                      }
                    >
                      <option value={-1}>请选择</option>
                      {s.headers.map((h, i) => (
                        <option key={i} value={i}>
                          {i + 1}. {h}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
            )}

            <div className="max-h-56 overflow-auto rounded-md border bg-background">
              <table className="w-full border-collapse text-xs">
                <thead className="bg-muted/50 text-left">
                  <tr>
                    <th className="border-b px-2 py-1.5 font-medium text-muted-foreground">行号</th>
                    {s.headers.map((h, i) => (
                      <th key={i} className="border-b px-2 py-1.5 font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.rows.slice(0, 10).map((r) => (
                    <tr key={r.row} className="border-b last:border-0">
                      <td className="px-2 py-1 text-muted-foreground">{r.row}</td>
                      {r.values.map((v, i) => (
                        <td className="max-w-[200px] truncate px-2 py-1" key={i} title={v}>
                          {v}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-muted-foreground">仅预览前 10 行，正式导入会保留全部数据行。</p>
          </section>
        ))}

        <div className="flex flex-wrap items-center gap-3">
          <Button
            size="sm"
            disabled={!canImport}
            onClick={async () => {
              if (!file) return;
              setBusy(true);
              try {
                const r = await api.matrixUpload(projectId, file, mapping);
                setResult(`已导入 ${r.created} 条需求${r.duplicates ? `，跳过重复 ${r.duplicates} 条` : ""}。`);
                toast.success(`成功导入 ${r.created} 条需求`);
                notifyProjectChanged(projectId);
                onImported();
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "导入失败");
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
            {busy ? "正在导入…" : "按当前映射导入需求"}
          </Button>
          {result && (
            <p role="status" className="text-xs text-muted-foreground">
              {result}
            </p>
          )}
        </div>
      </div>
    </details>
  );
}
