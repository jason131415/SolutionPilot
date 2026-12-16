"use client";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { notifyProjectChanged } from "@/lib/project-refresh";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/api-error";
import { useAsyncData } from "@/lib/use-async-data";
interface StageItem { stage: string; detail?: string }
export function useAgentStream(projectId: string) {
  const {
    data: runs,
    error: loadError,
    loading,
    reload,
    setData: setRuns,
  } = useAsyncData(() => api.listAgentRuns(projectId), [projectId], {
    errorMessage: "Agent 运行记录加载失败",
  });
  const [running, setRunning] = useState(false);
  // Sprint 28 A5: live streaming state
  const [streaming, setStreaming] = useState(false);
  useUnsavedChanges(streaming, "生成仍在进行，离开项目会中断当前连接。返回后可查看服务端执行记录。", `/projects/${projectId}`);
  const [stages, setStages] = useState<StageItem[]>([]);
  const [deltaText, setDeltaText] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const startingRef = useRef(false);
  useEffect(() => () => { abortRef.current?.abort(); }, []);

  useEffect(() => {
    if (loadError) toast.error(loadError);
  }, [loadError]);

  async function runRequirement() {
    if (startingRef.current) return;
    startingRef.current = true;
    setRunning(true);
    setStreaming(true);
    setStages([{ stage: "context", detail: "正在启动…" }]);
    setDeltaText("");
    const controller = new AbortController();
    abortRef.current = controller;

    const appendStage = (stage: string, detail?: string) => {
      setStages((prev) => {
        const next = [...prev];
        if (next.length && next[next.length - 1].stage === stage) {
          next[next.length - 1] = { stage, detail: detail ?? next[next.length - 1].detail };
        } else {
          next.push({ stage, detail });
        }
        return next;
      });
    };

    try {
      await api.runRequirementAgentStream(
        projectId,
        {
          onStage: appendStage,
          onDelta: (d) => setDeltaText((prev) => prev + d),
          onResult: (result) => {
            appendStage("done", result.detail);
            notifyProjectChanged(projectId);
            if (result.status === "success") {
              toast.success(`Requirement Agent 完成（新增 ${result.created.length} 条需求）`);
            } else if (result.status === "aborted") {
              toast.info("已取消，未写入需求");
            } else if (result.status === "fallback") {
              toast.success(`规则引擎回退（新增 ${result.created.length} 条需求）`);
            }
          },
          onError: (message) => {
            toast.error(message);
            appendStage("done", message);
          },
        },
        controller.signal,
      );
      reload();

    } catch (error) {
      if (controller.signal.aborted) {
        toast.info("已取消生成");
        // D3 fix: the `aborted` row lands server-side a beat after the
        // disconnect lands; poll briefly so the list refreshes live.
        await loadUntilAbortedRow();
      } else if (error instanceof ApiError && [404, 405, 501].includes(error.status)) {
        // 仅流式端点明确不支持时兼容旧服务；连接中断不重发生成写请求。
        try {
          const created = await api.runRequirementAgent(projectId);
          toast.success(`Requirement Agent 完成（新增 ${created.length} 条需求）`);
          reload();
        } catch (err2) {
          toast.error(err2 instanceof Error ? err2.message : "Agent 运行失败");
        }
      } else {
        toast.error("生成连接中断，请先查看执行记录确认结果，再决定是否重试。");
        reload();
      }
    } finally {
      setRunning(false);
      setStreaming(false);
      abortRef.current = null;
      startingRef.current = false;
    }
  }

  async function loadUntilAbortedRow(attempts = 5) {
    const start = Date.now();
    for (let i = 0; i < attempts; i++) {
      await new Promise((r) => setTimeout(r, 300));
      try {
        const list = await api.listAgentRuns(projectId);
        setRuns(list);
        if (list.some((r) => r.status === "aborted" && Date.parse(r.created_at) >= start)) {
          return;
        }
      } catch {
        // keep polling; next attempt may succeed
      }
    }
  }

  function stopStreaming() {
    abortRef.current?.abort();
  }


 return { runs, loadError, loading, reload, running, streaming, stages, deltaText, runRequirement, stopStreaming };
}
