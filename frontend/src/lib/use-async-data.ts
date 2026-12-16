"use client";

/**
 * Sprint 35C — unified async data hook.
 *
 * Replaces the per-panel boilerplate that every workspace panel used to
 * repeat (useState x2 + useEffect + cancelled flag + error mapping):
 *
 *   const [data, setData] = useState<T | null>(null);
 *   const [error, setError] = useState<string | null>(null);
 *   useEffect(() => { let cancelled = false; ... }, [projectId]);
 *
 * with a single call:
 *
 *   const { data, error, loading, reload } = useAsyncData(
 *     () => api.listRequirements(projectId!),
 *     [projectId],
 *   );
 *
 * Semantics:
 *   - `data`  — latest resolved value; null until first success.
 *   - `error` — string message on failure, null otherwise.
 *   - `loading` — true while a request is in flight (true on first mount);
 *     false when `enabled` is false (disabled ⇒ never loading).
 *   - `reload` — re-run the fetcher for manual refresh; note it bypasses the
 *     `enabled` gate (callers with gated loads should not call it while idle).
 *   - `setData` — direct setter for optimistic updates after a mutation.
 *   - `enabled: false` — skip loading entirely (conditional mounts such as a
 *     tab that only loads when a mode is active).
 *   - Race safety: a stale (superseded) request can never write state;
 *     unmount invalidates any in-flight request.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api-error";

export interface AsyncDataState<T> {
  data: T | null;
  error: string | null;
  errorStatus: number | null;
  loading: boolean;
  reload: () => void;
  /** Direct setter — for optimistic updates after a mutation (generate/accept…). */
  setData: (d: T | null) => void;
}

export interface AsyncDataOptions {
  errorMessage?: string;
  /**
   * When false, the fetcher is never called and state stays idle.
   * reload() intentionally bypasses the gate (manual refresh).
   */
  enabled?: boolean;
}

export function useAsyncData<T>(
  fetcher: () => Promise<T>,
  deps: ReadonlyArray<unknown>,
  options?: AsyncDataOptions,
): AsyncDataState<T> {
  const enabled = options?.enabled ?? true;
  const [data, setDataState] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [loading, setLoading] = useState(enabled);
  const seq = useRef(0);

  const load = useCallback(() => {
    const mySeq = ++seq.current;
    setLoading(true);
    setError(null);
    setErrorStatus(null);
    Promise.resolve()
      .then(() => fetcher())
      .then(
        (d) => {
          if (mySeq === seq.current) {
            setDataState(d);
            setLoading(false);
          }
        },
        (e) => {
          if (mySeq === seq.current) {
            setErrorStatus(e instanceof ApiError ? e.status : null);
            setError(
              e instanceof Error
                ? e.message
                : (options?.errorMessage ?? "数据加载失败"),
            );
            setLoading(false);
          }
        },
      );
    // deps is a parameter, not a literal; the caller owns the dep contract.
    // eslint-disable-next-line react-hooks/exhaustive-deps, react-hooks/use-memo
  }, deps);

  // 请求身份改变时先清空旧数据；避免切换项目后短暂展示上一项目内容。
  const [previousLoad, setPreviousLoad] = useState(() => load);
  if (previousLoad !== load) {
    setPreviousLoad(() => load);
    setDataState(null);
    setError(null);
    setErrorStatus(null);
    setLoading(enabled);
  }

  // enabled→disabled: reset loading during render (official adjust-state
  // pattern) so a gate switch never leaves a permanent spinner. No seq bump
  // needed here: the effect cleanup below already invalidates in-flight work.
  const [prevEnabled, setPrevEnabled] = useState(enabled);
  if (enabled !== prevEnabled) {
    setPrevEnabled(enabled);
    if (!enabled) setLoading(false);
  }

  useEffect(() => {
    if (!enabled) {
      // Idle: no request. Keep seq bumped so nothing can write late state.
      seq.current += 1;
      return;
    }
    load();
    return () => {
      // Invalidate any in-flight request from this effect instance.
      seq.current += 1;
    };
  }, [load, enabled]);

  const reload = useCallback(() => load(), [load]);

  useEffect(() => {
    if (!enabled) return;
    const changed = (event: Event) => {
      if (deps.includes((event as CustomEvent<string>).detail)) load();
    };
    window.addEventListener("sp:project-updated", changed);
    return () => window.removeEventListener("sp:project-updated", changed);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, enabled]);

  const setData = useCallback((d: T | null) => {
    setDataState(d);
  }, []);

  return { data, error, errorStatus, loading, reload, setData };
}
