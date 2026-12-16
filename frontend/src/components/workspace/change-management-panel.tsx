"use client";

import { useMemo, useState } from "react";
import { GitCommitHorizontal, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { AsyncError } from "@/components/async-error";
import { FilterBar, FilterEmptyState } from "@/components/workspace/filter-bar";
import { ChangeCard } from "@/components/workspace/change-card";
import { CreateChangeDialog } from "@/components/workspace/change-create-dialog";
import { VersionHistory } from "@/components/workspace/change-version-history";
import { useProjectAccess } from "@/lib/project-access";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import {
  CHANGE_STATUS_LABELS,
  CHANGE_TYPE_LABELS,
  type ChangeRequest,
  type ChangeStatus,
  type ChangeType,
} from "@/lib/types";

interface ChangeManagementPanelProps {
  projectId: string;
}

export function ChangeManagementPanel({ projectId }: ChangeManagementPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: cm,
    error: loadError,
    loading,
    reload,
  } = useAsyncData(
    async () => {
      const [list, reqs, vs] = await Promise.all([
        api.listChanges(projectId),
        api.listRequirements(projectId),
        api.listRecentVersions(projectId),
      ]);
      return { changes: list, requirements: reqs, versions: vs };
    },
    [projectId],
    { errorMessage: "变更加载失败" },
  );
  const changes = useMemo(() => cm?.changes ?? [], [cm]);
  const requirements = useMemo(() => cm?.requirements ?? [], [cm]);
  const versions = cm?.versions ?? [];
  const [busyId, setBusyId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [filterText, setFilterText] = useState("");
  const [filterStatus, setFilterStatus] = useState("all");
  const [filterType, setFilterType] = useState("all");

  const filtered = useMemo(() => {
    const kw = filterText.trim().toLowerCase();
    return changes.filter((cr) => {
      if (filterStatus !== "all" && cr.status !== filterStatus) return false;
      if (filterType !== "all" && cr.change_type !== filterType) return false;
      if (!kw) return true;
      const target = requirements.find((r) => r.id === cr.target_requirement_id);
      return (
        cr.title.toLowerCase().includes(kw) ||
        cr.code.toLowerCase().includes(kw) ||
        (cr.rationale ?? "").toLowerCase().includes(kw) ||
        (target ? `${target.code} ${target.title}`.toLowerCase().includes(kw) : false)
      );
    });
  }, [changes, requirements, filterText, filterStatus, filterType]);

  const proposed = useMemo(
    () => filtered.filter((cr) => cr.status === "proposed"),
    [filtered],
  );
  const settled = useMemo(
    () => filtered.filter((cr) => cr.status !== "proposed"),
    [filtered],
  );

  function resetFilter() {
    setFilterText("");
    setFilterStatus("all");
    setFilterType("all");
  }

  async function handleApprove(cr: ChangeRequest) {
    if (busyId) return;
    setBusyId(cr.id);
    try {
      await api.approveChange(projectId, cr.id);
      toast.success(`${cr.code} 已批准，变更已应用并记录版本`);
      await reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "批准失败");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(cr: ChangeRequest) {
    if (busyId) return;
    setBusyId(cr.id);
    try {
      await api.rejectChange(projectId, cr.id);
      toast.success(`${cr.code} 已拒绝`);
      await reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "拒绝失败");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(cr: ChangeRequest) {
    if (busyId) return;
    setBusyId(cr.id);
    try {
      await api.deleteChange(projectId, cr.id);
      toast.success(`${cr.code} 已删除`);
      await reload();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusyId(null);
    }
  }

  const confirmedReqs = requirements.filter((r) => r.status === "confirmed");

  if (loading) {
    return (
      <Card className="rounded-xl">
        <CardContent className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在加载变更…
        </CardContent>
      </Card>
    );
  }

  // Sprint 49 (P0-5): failed load must not render as "暂无变更" + create CTA
  if (loadError && !cm) {
    return <AsyncError error={loadError} onRetry={reload} />;
  }

  return (
    <div className="space-y-4">
      <Card className="rounded-xl">
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <div>
            <CardTitle className="flex items-center gap-2 text-[15px]">
              <GitCommitHorizontal className="h-4 w-4 text-muted-foreground" />
              变更请求
              <Badge variant="secondary">{changes.length}</Badge>
            </CardTitle>
            <CardDescription className="text-[12px]">
              已确认需求提出变更 → 影响分析 → 批准后应用并保留版本快照
            </CardDescription>
          </div>
          <CreateChangeDialog
            open={open}
            onOpenChange={setOpen}
            projectId={projectId}
            requirements={confirmedReqs}
            onCreated={reload}
          />
        </CardHeader>
        <CardContent className="space-y-4">
          {changes.length > 0 && (
            <FilterBar
              searchValue={filterText}
              onSearchChange={setFilterText}
              searchPlaceholder="搜索编号、标题、理由、目标需求…"
              selects={[
                {
                  value: filterStatus,
                  onChange: setFilterStatus,
                  ariaLabel: "按状态筛选",
                  allLabel: "全部状态",
                  options: (Object.keys(CHANGE_STATUS_LABELS) as ChangeStatus[]).map((s) => ({
                    value: s,
                    label: CHANGE_STATUS_LABELS[s],
                  })),
                },
                {
                  value: filterType,
                  onChange: setFilterType,
                  ariaLabel: "按类型筛选",
                  allLabel: "全部类型",
                  options: (Object.keys(CHANGE_TYPE_LABELS) as ChangeType[]).map((t) => ({
                    value: t,
                    label: CHANGE_TYPE_LABELS[t],
                  })),
                },
              ]}
              matched={filtered.length}
              total={changes.length}
              onClear={resetFilter}
            />
          )}

          {changes.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-1 px-6 py-10 text-center">
              <GitCommitHorizontal className="h-8 w-8 text-muted-foreground/40" />
              <p className="text-[13px] font-medium">暂无变更请求</p>
              <p className="text-[12px] text-muted-foreground">
                对已确认需求提出变更时，先创建变更请求并查看影响分析
              </p>
            </div>
          ) : filtered.length === 0 ? (
            <FilterEmptyState onClear={resetFilter} />
          ) : (
            <div className="space-y-4">
              {proposed.length > 0 && (
                <section className="space-y-2.5">
                  <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                    待审批
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-normal text-amber-700 dark:bg-amber-900/25 dark:text-amber-400">
                      {proposed.length}
                    </span>
                  </h3>
                  {proposed.map((cr) => renderCard(cr))}
                </section>
              )}
              {settled.length > 0 && (
                <section className="space-y-2.5">
                  <h3 className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wide text-muted-foreground">
                    已批准 / 已拒绝
                    <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-normal text-muted-foreground">
                      {settled.length}
                    </span>
                  </h3>
                  {settled.map((cr) => renderCard(cr))}
                </section>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <VersionHistory versions={versions} requirements={requirements} onRefresh={reload} />
    </div>
  );

  function renderCard(cr: ChangeRequest) {
    const target = requirements.find((r) => r.id === cr.target_requirement_id);
    return (
      <ChangeCard
        cr={cr}
        targetTitle={target ? `${target.code} ${target.title}` : null}
        canEdit={canEdit}
        busy={busyId === cr.id}
        onApprove={handleApprove}
        onReject={handleReject}
        onDelete={handleDelete}
      />
    );
  }
}
