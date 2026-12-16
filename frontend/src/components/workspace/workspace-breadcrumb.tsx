"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { parseWorkspaceLocation, WORKSPACE_MODULES, workspaceHref } from "@/lib/workspace-navigation";
export function WorkspaceBreadcrumb({ projectId }: { projectId: string }) {
  const query = useSearchParams();
  const { tab } = parseWorkspaceLocation(new URLSearchParams(query.toString()));
  const { data } = useAsyncData(() => api.getProject(projectId), [projectId]);
  return <>
    <Link href={workspaceHref(projectId, "overview")} title={data?.name} className="max-w-40 truncate text-muted-foreground hover:text-foreground">{data?.name ?? "项目工作区"}</Link>
    <span aria-hidden="true">/</span><span aria-current="page">{WORKSPACE_MODULES.find(module => module.key === tab)?.label}</span>
  </>;
}
