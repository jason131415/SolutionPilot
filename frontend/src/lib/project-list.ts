import type { DashboardOverview } from "./types";
export type ProjectRow = DashboardOverview["projects"][number];
export const PAGE_SIZE = 20;
export const PROJECT_STAGE_NAMES: Record<string, string> = {
  discovery: "探索", requirements: "需求分析", clarification: "需求澄清",
  solution: "方案设计", review: "方案评审", poc: "概念验证", delivery: "交付",
};
export function readProjectQuery(params: URLSearchParams) {
  const page = Number(params.get("page"));
  const status = params.get("status") ?? "all";
  const stage = params.get("stage") ?? "all";
  return {
    q: params.get("q") ?? "",
    status: ["active", "archived"].includes(status) ? status : "all",
    stage: Object.hasOwn(PROJECT_STAGE_NAMES, stage) ? stage : "all",
    sort: params.get("sort") === "oldest" ? "oldest" : "newest",
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
    section: params.get("section") === "templates" ? "templates" : "projects",
  };
}
export function projectQueryHref(current: string, changes: Record<string, string | number | null>) {
  const params = new URLSearchParams(current);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === "" || ((key === "status" || key === "stage") && value === "all")) params.delete(key);
    else params.set(key, String(value));
  }
  const query = params.toString();
  return `/projects${query ? `?${query}` : ""}`;
}
export function recentlyUpdated(a: ProjectRow, b: ProjectRow) {
  return Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id);
}
export function attentionProjects(projects: ProjectRow[]) {
  return projects.filter(p => p.critical_risks > 0 || p.open_clarifications > 0)
    .sort((a, b) => b.critical_risks - a.critical_risks || b.open_clarifications - a.open_clarifications || recentlyUpdated(a, b)).slice(0, 5);
}
export function projectListPage(projects: ProjectRow[], query: ReturnType<typeof readProjectQuery>) {
  const term = query.q.trim().toLocaleLowerCase();
  const filtered = projects.filter(p =>
    (!term || `${p.name}\n${p.customer ?? ""}`.toLocaleLowerCase().includes(term)) &&
    (query.status === "all" || p.status === query.status) &&
    (query.stage === "all" || p.stage === query.stage),
  ).sort((a, b) => query.sort === "oldest" ? -recentlyUpdated(a, b) : recentlyUpdated(a, b));
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const page = Math.min(query.page, pages);
  return { total: filtered.length, pages, page, rows: filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE) };
}
// dashboard 尚未填充角色，写入必须依据 /projects 返回的实际角色。
export function projectRowAccess(role: string | null | undefined) {
  return {
    canEdit: ["editor", "owner", "org_admin", "superuser"].includes(role ?? ""),
    canManage: ["owner", "org_admin", "superuser"].includes(role ?? ""),
  };
}
