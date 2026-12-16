"use client";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
type Blocker = { message: string; blocks: (url: URL) => boolean; discard?: () => void };
type Pending = { message: string; proceed: () => void };
const Context = createContext<((key: string, blocker: Blocker | null) => void) | null>(null);

/** 表单仅登记是否有修改，不把表单内容存入浏览器持久存储。 */
export function NavigationGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const blockers = useRef(new Map<string, Blocker>());
  const [pending, setPending] = useState<Pending | null>(null);
  const register = useCallback((key: string, blocker: Blocker | null) => {
    if (blocker) blockers.current.set(key, blocker); else blockers.current.delete(key);
  }, []);
  useEffect(() => {
    const history = window.history;
    const push = history.pushState.bind(history), replace = history.replaceState.bind(history);
    let index = typeof history.state?.sp_index === "number" ? history.state.sp_index : 0;
    let current = window.location.href;
    let restoring: Pending | null = null;
    let allowPop = false;
    let alive = true;
    replace({ ...history.state, sp_index: index }, "", current);
    const blocked = (url: URL) => [...blockers.current.values()].find(entry => entry.blocks(url));
    const accept = (url: URL, proceed: () => void) => {
      for (const [key, blocker] of blockers.current) if (blocker.blocks(url)) { blocker.discard?.(); blockers.current.delete(key); }
      proceed();
    };
    const offer = (blocker: Blocker, proceed: () => void) => setPending(previous => previous ?? { message: blocker.message, proceed });
    const pushGuard: History["pushState"] = (data, unused, url) => {
      if (!alive) { push(data, unused, url); return; }
      const target = new URL(url?.toString() ?? current, current);
      const commit = () => { index++; push({ ...data, sp_index: index }, unused, url); current = window.location.href; };
      const blocker = target.href !== current ? blocked(target) : undefined;
      if (blocker) offer(blocker, () => accept(target, commit)); else commit();
    };
    const replaceGuard: History["replaceState"] = (data, unused, url) => {
      if (!alive) { replace(data, unused, url); return; }
      replace({ ...data, sp_index: index }, unused, url); current = window.location.href;
    };
    history.pushState = pushGuard; history.replaceState = replaceGuard;
    const click = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target instanceof Element ? event.target.closest("a[href]") : null) as HTMLAnchorElement | null;
      if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
      const url = new URL(link.href, current);
      if (url.href === current || (url.pathname === window.location.pathname && url.search === window.location.search && url.hash)) return;
      const blocker = blocked(url);
      if (!blocker) return;
      event.preventDefault(); event.stopImmediatePropagation();
      offer(blocker, () => accept(url, () => {
        if (url.origin === window.location.origin) router.push(url.pathname + url.search + url.hash);
        else window.location.assign(url.href);
      }));
    };
    const pop = (event: PopStateEvent) => {
      const next = typeof event.state?.sp_index === "number" ? event.state.sp_index : index - 1;
      if (restoring) {
        event.stopImmediatePropagation(); const restored = restoring; restoring = null;
        setPending(previous => previous ?? restored); return;
      }
      if (allowPop) { allowPop = false; index = next; current = window.location.href; return; }
      const target = new URL(window.location.href);
      const blocker = blocked(target);
      if (!blocker) { index = next; current = window.location.href; return; }
      event.stopImmediatePropagation();
      const delta = next - index || -1;
      restoring = { message: blocker.message, proceed: () => accept(target, () => { allowPop = true; history.go(delta); }) };
      history.go(-delta);
    };
    const unload = (event: BeforeUnloadEvent) => {
      if (blockers.current.size) { event.preventDefault(); event.returnValue = ""; }
    };
    document.addEventListener("click", click, true);
    window.addEventListener("popstate", pop, true);
    window.addEventListener("beforeunload", unload);
    return () => {
      alive = false;
      if (history.pushState === pushGuard) history.pushState = push;
      if (history.replaceState === replaceGuard) history.replaceState = replace;
      document.removeEventListener("click", click, true); window.removeEventListener("popstate", pop, true); window.removeEventListener("beforeunload", unload);
    };
  }, [router]);
  return <Context.Provider value={register}>{children}
    <AlertDialog open={!!pending} onOpenChange={open => { if (!open) setPending(null); }}>
      <AlertDialogContent><AlertDialogHeader><AlertDialogTitle>离开当前内容？</AlertDialogTitle><AlertDialogDescription>{pending?.message}</AlertDialogDescription></AlertDialogHeader>
        <AlertDialogFooter><AlertDialogCancel>继续编辑</AlertDialogCancel><Button variant="destructive" onClick={() => {
          const next = pending; setPending(null); next?.proceed();
        }}>放弃修改并离开</Button></AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </Context.Provider>;
}
export function useUnsavedChanges(dirty: boolean, message = "当前内容尚未保存，离开将丢失修改。", projectPath?: string, discard?: () => void) {
  const register = useContext(Context);
  const id = useId();
  const discardRef = useRef(discard);
  useEffect(() => { discardRef.current = discard; }, [discard]);
  useEffect(() => {
    register?.(id, dirty ? { message, blocks: url => !projectPath || url.pathname !== projectPath, discard: () => discardRef.current?.() } : null);
    return () => register?.(id, null);
  }, [register, id, dirty, message, projectPath]);
}
