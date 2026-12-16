"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowLeft, ChevronDown } from "lucide-react";
import {
  ADVANCED_MODULES,
  PRIMARY_MODULES,
  parseWorkspaceLocation,
  workspaceHref,
} from "@/lib/workspace-navigation";

const ADVANCED_STORAGE_KEY = "sp.workspace.advancedOpen";

/**
 * 项目内模块导航。
 * 层级约定：分组名 = 一级（短竖条 + 加粗），模块 = 二级（缩进并挂在竖线上）。
 * 选中态只出现在二级项上，组头永不选中。
 *
 * RC4-C（Beta 渐进披露）：默认只直接展示 primary 模块（开始工作 / 项目概览 /
 * 客户材料 / 需求 / 澄清 / 方案蓝图 / 文档中心）；其余专业模块全部保留，收进
 * 「专业工具 / Advanced」折叠区，可展开、刷新后保持，URL deep link 直达不受
 * 影响（直达 advanced 模块时自动展开并高亮）。
 */
export function WorkspaceNav({ projectId, onNavigate }: { projectId: string; onNavigate?: () => void }) {
  const query = useSearchParams();
  const { tab } = parseWorkspaceLocation(new URLSearchParams(query.toString()));
  const activeIsAdvanced = ADVANCED_MODULES.some(m => m.key === tab);

  // 懒初始化读取一次本地偏好（不在 effect 里 setState）。
  const [advancedOpen, setAdvancedOpen] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    try {
      return window.localStorage.getItem(ADVANCED_STORAGE_KEY) === "1";
    } catch {
      return false;
    }
  });
  // 展开状态派生：用户偏好 OR 当前 deep link 落在 advanced 模块（必须可见可高亮）。
  const effectiveOpen = advancedOpen || activeIsAdvanced;

  // 仅把用户的显式折叠选择同步到外部存储（localStorage），不在 effect 里 setState。
  useEffect(() => {
    try {
      window.localStorage.setItem(ADVANCED_STORAGE_KEY, advancedOpen ? "1" : "0");
    } catch {
      /* ignore persistence failure */
    }
  }, [advancedOpen]);

  const toggleAdvanced = () => setAdvancedOpen(v => !v);

  const primaryGroups = [...new Set(PRIMARY_MODULES.map(m => m.group))];
  const advancedGroups = [...new Set(ADVANCED_MODULES.map(m => m.group))];

  const itemClass = (active: boolean) =>
    `flex min-h-11 items-center rounded-md px-2 text-sm transition-colors ${
      active
        ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
        : "text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
    }`;

  return <>
    <Link href="/projects" onClick={onNavigate} className="mb-5 flex min-h-11 items-center gap-2 rounded-md px-3 text-[13px] text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground">
      <ArrowLeft className="size-3.5 shrink-0" aria-hidden="true" />
      全部项目
    </Link>

    {primaryGroups.map(group => <section key={group} className="mb-5" aria-label={group}>
      <p className="mb-1.5 flex items-center gap-2 px-3 text-[11px] font-medium tracking-wide text-foreground/70">
        <span aria-hidden="true" className="h-3 w-[3px] shrink-0 rounded-full bg-muted-foreground/40" />
        {group}
      </p>
      <div className="ml-3 space-y-0.5 border-l border-sidebar-border pl-2">
        {PRIMARY_MODULES.filter(m => m.group === group).map(module => <Link key={module.key} href={workspaceHref(projectId, module.key)} onClick={onNavigate}
          aria-current={tab === module.key ? "page" : undefined}
          className={itemClass(tab === module.key)}>{module.label}</Link>)}
      </div>
    </section>)}

    {/* 更多治理与审计工具折叠区 */}
    <section className="mb-5" aria-label="更多工具">
      <button type="button" onClick={toggleAdvanced} aria-expanded={effectiveOpen}
        className="mb-1.5 flex w-full min-h-11 items-center gap-2 rounded-md px-3 text-left text-[11px] font-medium tracking-wide text-foreground/70 transition-colors hover:bg-sidebar-accent">
        <span aria-hidden="true" className="h-3 w-[3px] shrink-0 rounded-full bg-muted-foreground/40" />
        <span className="flex-1">更多工具</span>
        <ChevronDown className={`size-3.5 shrink-0 transition-transform ${effectiveOpen ? "rotate-180" : ""}`} aria-hidden="true" />
      </button>
      {effectiveOpen && <div className="ml-3 space-y-3 border-l border-sidebar-border pl-2">
        {advancedGroups.map(group => <div key={group}>
          <p className="px-2 pt-1 text-[10px] uppercase tracking-wider text-muted-foreground/60">{group}</p>
          <div className="space-y-0.5">
            {ADVANCED_MODULES.filter(m => m.group === group).map(module => <Link key={module.key} href={workspaceHref(projectId, module.key)} onClick={onNavigate}
              aria-current={tab === module.key ? "page" : undefined}
              className={itemClass(tab === module.key)}>{module.label}</Link>)}
          </div>
        </div>)}
      </div>}
    </section>
  </>;
}
