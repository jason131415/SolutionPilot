"use client";

import { useSyncExternalStore } from "react";
import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

const emptySubscribe = () => () => {};

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  // Hydration-safe mounted flag without a setState-in-effect (lint rule
  // react-hooks/set-state-in-effect): server renders the placeholder, client
  // immediately renders the real label.
  const mounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false,
  );

  const isDark = resolvedTheme === "dark";

  return (
    <button
      type="button"
      aria-label={isDark ? "切换到浅色主题" : "切换到深色主题"}
      title={isDark ? "切换到浅色主题" : "切换到深色主题"}
      onClick={() => setTheme(isDark ? "light" : "dark")}
      className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-[11px] font-medium text-sidebar-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-sidebar-foreground"
    >
      {mounted ? (
        isDark ? (
          <>
            <Sun className="h-3.5 w-3.5" />
            浅色模式
          </>
        ) : (
          <>
            <Moon className="h-3.5 w-3.5" />
            深色模式
          </>
        )
      ) : (
        <span className="h-3.5 w-3.5" />
      )}
    </button>
  );
}
