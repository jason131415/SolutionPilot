"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useState } from "react";
import { Folder, KeyRound, LayoutDashboard, LogOut, Settings2, ChevronsUpDown, SunMoon } from "lucide-react";
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { useAuth } from "@/app/providers";
import { useTheme } from "next-themes";
import { Brand } from "@/components/product/brand";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ChangePasswordDialog } from "@/components/change-password-dialog";
import { WorkspaceNav } from "@/components/workspace/workspace-nav";
import { STAGE_LABELS } from "@/lib/types";

export function AppSidebar({ forceVisible = false, onNavigate }: { forceVisible?: boolean; onNavigate?: () => void }) {
  const { theme, setTheme } = useTheme();
  const pathname = usePathname();
  const { user, org, logout } = useAuth();
  const [passwordOpen, setPasswordOpen] = useState(false);

  const projectIdFromPath = pathname.match(/^\/projects\/([0-9a-f-]{36})$/)?.[1] ?? null;

  // /projects/{id} → show the opened project as a context card (gated on path)
  // Sprint 49 (P0-5): the error used to be dropped — the card silently
  // vanished. Show a minimal failure note with retry instead.
  const {
    data: currentProject,
    error: currentProjectError,
    reload: reloadCurrentProject,
  } = useAsyncData(
    () => api.getProject(projectIdFromPath!),
    [projectIdFromPath],
    { enabled: !!projectIdFromPath },
  );

  const navItems = [
    {
      label: "工作台",
      icon: LayoutDashboard,
      href: "/",
      active: pathname === "/",
    },
    {
      label: "项目",
      icon: Folder,
      href: "/projects",
      active: pathname.startsWith("/projects"),
    },
    // Sprint 29: user & org management entry — platform superuser or org admin
    ...(user?.is_superuser || org?.role === "admin"
      ? [
          {
            label: "管理后台",
            icon: Settings2,
            href: "/admin",
            active: pathname.startsWith("/admin"),
          },
        ]
      : []),
  ];

  // Sprint 21: the login page renders full-screen without the app sidebar
  if (pathname.startsWith("/login")) return null;

  return (
    <aside aria-label="主导航" className={cn("flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground", forceVisible ? "flex h-full w-full" : "fixed inset-y-0 left-0 z-40 hidden w-60 lg:flex")}>
      <div className="flex h-16 shrink-0 items-center px-5"><Brand /></div>
      <div className="mx-3 rounded-lg border bg-card px-3 py-3">
        <p className="text-xs text-muted-foreground">组织空间</p>
        <p className="mt-1 truncate text-sm font-medium">{org?.name || "当前组织"}</p>
      </div>
      <nav aria-label="工作区" className="flex-1 space-y-1 overflow-y-auto px-3 py-5">
        {projectIdFromPath ? <Suspense fallback={<p className="p-3 text-sm">加载项目导航…</p>}><WorkspaceNav projectId={projectIdFromPath} onNavigate={onNavigate} /></Suspense> : <>
        <p className="mb-2 px-3 text-xs text-muted-foreground">工作区</p>
        {navItems.map((item) => <Link key={item.href} href={item.href} onClick={onNavigate}
          aria-current={item.active ? "page" : undefined}
          className={cn("flex min-h-11 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors", item.active ? "bg-sidebar-accent text-sidebar-accent-foreground" : "text-muted-foreground hover:bg-sidebar-accent hover:text-foreground")}>
          <item.icon className="size-4 shrink-0" aria-hidden="true" />{item.label}
        </Link>)}
        </>}
      </nav>
      {projectIdFromPath && currentProjectError && !currentProject && <div role="alert" className="mx-3 mb-3 rounded-lg border bg-card p-3 text-sm">
        <p>当前项目加载失败</p><button type="button" onClick={reloadCurrentProject} className="min-h-11 text-primary underline underline-offset-4">重试</button>
      </div>}
      {projectIdFromPath && currentProject && <Link href={`/projects/${currentProject.id}`} onClick={onNavigate} className="mx-3 mb-3 rounded-lg border bg-card p-3 hover:border-primary/40">
        <p className="text-xs text-muted-foreground">当前项目</p><p className="mt-1 truncate text-sm font-medium">{currentProject.name}</p>
        <p className="mt-1 truncate text-xs text-muted-foreground">{[currentProject.customer, STAGE_LABELS[currentProject.stage]].filter(Boolean).join(" · ")}</p>
      </Link>}
      <div className="border-t p-3">
        <DropdownMenu>
          <DropdownMenuTrigger className="flex min-h-12 w-full items-center gap-3 rounded-lg px-2 text-left hover:bg-sidebar-accent" aria-label="账户菜单">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent text-sm font-semibold text-accent-foreground">{(user?.display_name || user?.email || "?").slice(0, 1).toUpperCase()}</span>
            <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{user?.display_name || user?.email || "账户"}</span><span className="block truncate text-xs text-muted-foreground">{user?.email}</span></span>
            <ChevronsUpDown className="size-4 text-muted-foreground" aria-hidden="true" />
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" className="min-w-52">
            <DropdownMenuItem className="min-h-11 px-3" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><SunMoon />切换明暗主题</DropdownMenuItem>
            <DropdownMenuItem className="min-h-11 px-3" onClick={() => setPasswordOpen(true)}><KeyRound />修改密码</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="min-h-11 px-3" onClick={() => void logout()}><LogOut />退出登录</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <ChangePasswordDialog open={passwordOpen} onOpenChange={setPasswordOpen} />
    </aside>
  );
}
