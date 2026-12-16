/**
 * 模块的唯一名称、分组、路由与渐进披露层级注册表。
 * RC4-C：Beta 默认导航只优先暴露 primary 模块；其余专业模块全部保留，
 * 收进「专业工具 / Advanced」折叠区。任何模块都不删除，deep link 不变。
 */
export const WORKSPACE_MODULES = [
  // —— 主流程导航（按售前方案端到端推进顺序直接展示）——
  { key: "start", label: "开始工作", group: "总览", tier: "primary" },
  { key: "overview", label: "项目概览", group: "总览", tier: "primary" },
  { key: "inputs", label: "客户材料", group: "需求分析", tier: "primary" },
  { key: "requirements", label: "需求", group: "需求分析", tier: "primary" },
  { key: "clarification", label: "澄清", group: "需求分析", tier: "primary" },
  { key: "solution", label: "方案蓝图", group: "方案设计", tier: "primary" },
  { key: "architecture", label: "架构图", group: "方案设计", tier: "primary" },
  { key: "ai-design", label: "AI 设计", group: "方案设计", tier: "primary" },
  { key: "review", label: "方案评审", group: "验证交付", tier: "primary" },
  { key: "poc", label: "概念验证", group: "验证交付", tier: "primary" },
  { key: "delivery", label: "交付计划", group: "验证交付", tier: "primary" },
  { key: "documents", label: "文档中心", group: "验证交付", tier: "primary" },
  // —— 更多工具（默认折叠，可展开，URL 直达不受影响）——
  { key: "health", label: "健康度", group: "总览", tier: "advanced" },
  { key: "changes", label: "变更", group: "需求分析", tier: "advanced" },
  { key: "risks", label: "风险", group: "需求分析", tier: "advanced" },
  { key: "adrs", label: "架构决策", group: "方案设计", tier: "advanced" },
  { key: "agents", label: "AI 执行", group: "执行记录", tier: "advanced" },
] as const;
export type WorkspaceModule = typeof WORKSPACE_MODULES[number]["key"];
export type WorkspaceModuleTier = typeof WORKSPACE_MODULES[number]["tier"];

/** RC4-C: Beta 默认导航优先暴露的模块（顺序即展示顺序）。 */
export const PRIMARY_MODULES = WORKSPACE_MODULES.filter(m => m.tier === "primary");
/** RC4-C: 其余专业模块，收进「专业工具 / Advanced」折叠区，全部保留可用。 */
export const ADVANCED_MODULES = WORKSPACE_MODULES.filter(m => m.tier === "advanced");
export const WORKSPACE_STEPS = [
  { key: "inputs", label: "整理材料", description: "添加客户材料，检查分析依据。" },
  { key: "workflow", label: "运行与审核", description: "执行分析与方案生成，人工确认关键结论。" },
  { key: "documents", label: "交付文档", description: "生成、核验与审核文档，再选择格式导出。" },
] as const;
export type WorkspaceStep = typeof WORKSPACE_STEPS[number]["key"];
export function parseWorkspaceLocation(params: URLSearchParams) {
  const tab = WORKSPACE_MODULES.find(m => m.key === params.get("tab"))?.key ?? "start";
  const step = WORKSPACE_STEPS.find(s => s.key === params.get("step"))?.key ?? "inputs";
  const kind = params.get("kind") ?? "";
  const focus = params.get("focus") ?? "";
  const kinds: Partial<Record<WorkspaceModule, string[]>> = { requirements: ["requirement"], solution: ["component"], architecture: ["requirement", "component"] };
  const validFocus = !!kinds[tab]?.includes(kind) && /^[a-z0-9_-]{1,128}$/i.test(focus);
  return { tab, step, kind: validFocus ? kind : "", focus: validFocus ? focus : "" };
}
export function normalizeWorkspaceQuery(input: URLSearchParams): URLSearchParams {
  const params = new URLSearchParams(input);
  const state = parseWorkspaceLocation(params);
  params.set("tab", state.tab);
  if (state.tab === "start") params.set("step", state.step); else params.delete("step");
  if (state.kind && state.focus) { params.set("kind", state.kind); params.set("focus", state.focus); }
  else { params.delete("kind"); params.delete("focus"); }
  return params;
}
export function workspaceHref(projectId: string, tab: string = "start", step?: string, kind?: string, focus?: string): string {
  const params = new URLSearchParams({ tab });
  if (step) params.set("step", step);
  if (kind && focus) { params.set("kind", kind); params.set("focus", focus); }
  return `/projects/${encodeURIComponent(projectId)}?${normalizeWorkspaceQuery(params)}`;
}
