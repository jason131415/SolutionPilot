"use client";

import { Suspense, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { NavigationGuard } from "@/components/workspace/navigation-guard";
import { WorkspaceBreadcrumb } from "@/components/workspace/workspace-breadcrumb";
import { AppSidebar } from "@/components/app-sidebar";
import { MobileSidebarSheet } from "@/components/mobile-sidebar-sheet";

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const projectId = pathname.match(/^\/projects\/([0-9a-f-]{36})$/)?.[1];
  if (pathname.startsWith("/login")) return children;
  const location = pathname.startsWith("/admin") ? "管理后台" : pathname.startsWith("/projects/") ? "项目工作区" : pathname === "/projects" ? "项目" : "工作台";
  return <NavigationGuard><div className="min-h-dvh">
    <a href="#workspace-content" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded focus:bg-primary focus:p-3 focus:text-primary-foreground">跳至页面内容</a>
    <AppSidebar />
    <div className="min-w-0 lg:pl-60">
      <div className="sticky top-0 z-30 flex h-16 items-center gap-3 border-b bg-card px-4 md:px-6 lg:px-8">
        <MobileSidebarSheet />
        <nav aria-label="当前位置" className="flex items-center gap-3 text-xs">
          <span className="hidden text-muted-foreground sm:inline">解决方案工作区</span>
          <span className="hidden text-muted-foreground sm:inline" aria-hidden="true">/</span>
          {projectId ? <Suspense fallback={<span>项目工作区</span>}><WorkspaceBreadcrumb projectId={projectId} /></Suspense> : <span aria-current="page">{location}</span>}
        </nav>
      </div>
      <div id="workspace-content" tabIndex={-1} className="flex min-h-[calc(100dvh-4rem)] min-w-0 flex-col outline-none">{children}</div>
    </div>
  </div></NavigationGuard>;
}
