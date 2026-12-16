"use client";

import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";

type HealthState = "loading" | "ok" | "degraded" | "error";

const badgeVariant: Record<
  HealthState,
  "default" | "secondary" | "destructive" | "outline"
> = {
  loading: "secondary",
  ok: "default",
  degraded: "outline",
  error: "destructive",
};

const label: Record<HealthState, string> = {
  loading: "检查中…",
  ok: "后端正常",
  degraded: "数据库异常",
  error: "后端不可用",
};

export function HealthStatus() {
  const [state, setState] = useState<HealthState>("loading");
  const [detail, setDetail] = useState("正在连接 /api/v1/health…");

  useEffect(() => {
    let cancelled = false;
    fetch("/api/v1/health")
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((body) => {
        if (cancelled) return;
        if (body.status === "ok") {
          setState("ok");
          setDetail(`API v${body.version} · 数据库状态 ${body.database?.status}`);
        } else {
          setState("degraded");
          setDetail(`数据库状态 ${body.database?.status ?? "未知"}`);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setState("error");
          setDetail("后端服务暂不可用，请稍后重试");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <Badge variant={badgeVariant[state]} title={detail}>
      <span className="flex items-center gap-1.5">
        <span className="h-1.5 w-1.5 rounded-full bg-current" />
        {label[state]}
      </span>
    </Badge>
  );
}
