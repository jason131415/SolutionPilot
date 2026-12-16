import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";
import { useAsyncData } from "@/lib/use-async-data";

describe("useAsyncData", () => {
  it("成功加载：data 就绪、loading 归零", async () => {
    const { result } = renderHook(() =>
      useAsyncData(async () => "payload", ["p1"]),
    );
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toBe("payload");
    expect(result.current.error).toBeNull();
  });

  it("失败：error 取 Error.message，ApiError 写入 errorStatus", async () => {
    const { result } = renderHook(() =>
      useAsyncData(async () => {
        throw new ApiError("nope", 404);
      }, ["p1"]),
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("nope");
    expect(result.current.errorStatus).toBe(404);
  });

  it("非 Error 抛出 → 回退 errorMessage 选项", async () => {
    const { result } = renderHook(() =>
      useAsyncData(async () => {
        throw "boom";
      }, ["p1"], { errorMessage: "加载失败（自定义）" }),
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("加载失败（自定义）");
    expect(result.current.errorStatus).toBeNull();
  });

  it("竞态：慢请求 A 后到不得覆盖已完成的 B（过期者弃）", async () => {
    let resolveA: (v: string) => void;
    let resolveB: (v: string) => void;
    const fetcher = vi.fn(
      (tag: string) =>
        new Promise<string>((resolve) => {
          if (tag === "A") resolveA = resolve;
          else resolveB = resolve;
        }),
    );
    const { result, rerender } = renderHook(
      ({ dep }: { dep: string }) => useAsyncData(() => fetcher(dep), [dep]),
      { initialProps: { dep: "A" } },
    );
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
    // 切换依赖 → B 请求发出，A 变为过期
    rerender({ dep: "B" });
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
    // B 先完成并写入
    await act(async () => {
      resolveB!("B-data");
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current.data).toBe("B-data");
    // A 后到但已过期 → 不得写入
    await act(async () => {
      resolveA!("A-data");
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current.data).toBe("B-data");
  });

  it("deps 变更：清空旧数据再加载（不闪现上一项目内容）", async () => {
    const { result, rerender } = renderHook(
      ({ dep }: { dep: string }) =>
        useAsyncData(async () => `data-${dep}`, [dep]),
      { initialProps: { dep: "p1" } },
    );
    await waitFor(() => expect(result.current.data).toBe("data-p1"));
    rerender({ dep: "p2" });
    // 切换瞬间 data 清空（§防止跨项目串数据契约）
    expect(result.current.data).toBeNull();
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe("data-p2"));
  });

  it("enabled=false：从不请求、loading 恒 false", async () => {
    const fetcher = vi.fn(async () => "x");
    const { result } = renderHook(() =>
      useAsyncData(fetcher, ["p1"], { enabled: false }),
    );
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(fetcher).not.toHaveBeenCalled();
    expect(result.current.data).toBeNull();
  });

  it("reload：手动刷新重跑 fetcher", async () => {
    const fetcher = vi.fn(async () => `v${Math.random()}`);
    const { result } = renderHook(() => useAsyncData(fetcher, ["p1"]));
    await waitFor(() => expect(result.current.loading).toBe(false));
    const first = result.current.data;
    act(() => result.current.reload());
    await waitFor(() => expect(result.current.data !== first || result.current.loading).toBeTruthy());
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("sp:project-updated 事件：detail 命中 deps 时自动刷新", async () => {
    const fetcher = vi.fn(async () => "v1");
    const { result } = renderHook(() => useAsyncData(fetcher, ["proj-1"]));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(fetcher).toHaveBeenCalledTimes(1);
    await act(async () => {
      window.dispatchEvent(
        new CustomEvent("sp:project-updated", { detail: "proj-1" }),
      );
      await Promise.resolve();
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("sp:project-updated 事件：detail 不在 deps 中不刷新", async () => {
    const fetcher = vi.fn(async () => "v1");
    const { result } = renderHook(() => useAsyncData(fetcher, ["proj-1"]));
    await waitFor(() => expect(result.current.loading).toBe(false));
    await act(async () => {
      window.dispatchEvent(
        new CustomEvent("sp:project-updated", { detail: "proj-other" }),
      );
      await Promise.resolve();
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
