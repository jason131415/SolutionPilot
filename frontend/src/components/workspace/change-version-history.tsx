"use client";

import { useMemo, useState } from "react";
import { History, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  REQUIREMENT_CATEGORY_LABELS,
  type Requirement,
  type RequirementVersion,
} from "@/lib/types";

interface VersionHistoryProps {
  versions: RequirementVersion[];
  requirements: Requirement[];
  onRefresh: () => Promise<void> | void;
}

/** 批准变更时自动留档的需求版本快照列表。 */
export function VersionHistory({ versions, requirements, onRefresh }: VersionHistoryProps) {
  const [refreshing, setRefreshing] = useState(false);
  const reqById = useMemo(
    () => new Map(requirements.map((r) => [r.id, r])),
    [requirements],
  );

  async function refresh() {
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <Card className="rounded-xl">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <div>
          <CardTitle className="flex items-center gap-2 text-[15px]">
            <History className="h-4 w-4 text-muted-foreground" />
            需求版本快照
            <Badge variant="secondary">{versions.length}</Badge>
          </CardTitle>
          <CardDescription className="text-[12px]">
            批准变更时自动留档，展示最近 {versions.length} 条
          </CardDescription>
        </div>
        <Button
          variant="ghost"
          size="icon"
          onClick={refresh}
          disabled={refreshing}
          title="刷新"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
        </Button>
      </CardHeader>
      <CardContent>
        {versions.length === 0 ? (
          <p className="px-2 py-6 text-center text-[13px] text-muted-foreground">
            暂无版本记录——批准变更后自动生成
          </p>
        ) : (
          <div className="space-y-2">
            {versions.map((v) => {
              const req = reqById.get(v.requirement_id);
              return (
                <div
                  key={v.id}
                  className="flex items-center gap-3 rounded-lg border px-3 py-2 text-[13px]"
                >
                  <Badge variant="outline" className="shrink-0">
                    v{v.version}
                  </Badge>
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">
                      {req?.code ?? v.code} {v.title}
                    </div>
                    <div className="truncate text-[12px] text-muted-foreground">
                      {REQUIREMENT_CATEGORY_LABELS[v.category as keyof typeof REQUIREMENT_CATEGORY_LABELS] ?? v.category}{" "}
                      · {v.priority}
                      {v.description ? ` · ${v.description.slice(0, 60)}` : ""}
                    </div>
                  </div>
                  <span className="shrink-0 text-[12px] text-muted-foreground">
                    {new Date(v.created_at).toLocaleString("zh-CN", {
                      month: "2-digit",
                      day: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
