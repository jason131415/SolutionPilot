export type ProjectStage =
  | "discovery"
  | "requirements"
  | "clarification"
  | "solution"
  | "review"
  | "poc"
  | "delivery";

export type ProjectStatus = "active" | "archived";

export interface Project {
  id: string;
  name: string;
  customer: string | null;
  industry: string | null;
  background: string | null;
  goals: string | null;
  stage: ProjectStage;
  status: ProjectStatus;
  source_template_id: string | null;
  brand_color: string | null;
  created_at: string;
  updated_at: string;
  /** Sprint 35A: effective role of the caller on this project. */
  my_role: string | null;
}

// Sprint 19-C: template-vs-project inheritance diff
export interface TemplateDiff {
  source_template_id: string;
  template_name: string;
  template_version: number;
  completion: number;
  requirements: {
    template_count: number;
    project_count: number;
    matched: number;
    missing: string[];
  };
  components: {
    template_count: number;
    project_count: number;
    matched: number;
    missing: string[];
  };
  blueprint: { total: number; inherited: number; missing_sections: string[] };
  ai_design: { total: number; inherited: number; missing_sections: string[] };
}

export interface ProjectCreatePayload {
  name: string;
  customer?: string | null;
  industry?: string | null;
  background?: string | null;
  goals?: string | null;
  stage?: ProjectStage;
  brand_color?: string | null;
}

export type ProjectUpdatePayload = Partial<ProjectCreatePayload> & {
  status?: ProjectStatus;
};

// Sprint 18 A: reusable project template (经验复用)
// Sprint 19 A: versioned — same group_key = same family, version increments per re-save
export interface ProjectTemplate {
  can_delete: boolean;
  id: string;
  name: string;
  group_key: string;
  version: number;
  description: string | null;
  industry: string | null;
  source_project_id: string | null;
  snapshot: {
    requirements: Array<{
      title: string;
      category: string;
      priority: string;
      description: string | null;
      assumption: string | null;
    }>;
    blueprint: {
      business_goal: string | null;
      design_principles: string[];
      solution_overview: string | null;
      key_integrations: Array<{ name: string; purpose: string; scope?: string; related_requirement_ids?: string[] }>;
      security_approach: string | null;
      deployment_approach: string | null;
      ai_approach: string | null;
      key_assumptions: string[];
      open_decisions: string[];
    } | null;
    components: Array<{
      name: string;
      type: string;
      description: string | null;
      responsibility: string | null;
      technology: string | null;
      capabilities: string[];
      purpose: string | null;
      requirement_titles: string[];
    }>;
    ai_design: {
      capabilities: string[];
      model_strategy: string | null;
      rag_strategy: string | null;
      agent_strategy: string | null;
      tool_strategy: string | null;
      evaluation_strategy: string | null;
      safety_strategy: string | null;
      rationale: string[];
    } | null;
  };
  created_at: string;
  updated_at: string;
}

export const STAGE_LABELS: Record<ProjectStage, string> = {
  discovery: "需求调研",
  requirements: "需求分析",
  clarification: "问题澄清",
  solution: "方案设计",
  review: "方案评审",
  poc: "概念验证",
  delivery: "交付实施",
};

export type InputType = "text" | "pdf" | "docx" | "txt" | "markdown";
export type InputSource =
  | "customer"
  | "meeting"
  | "presales"
  | "notes"
  | "other";

export interface CustomerInput {
  id: string;
  project_id: string;
  type: InputType;
  title: string;
  content: string;
  file_name: string | null;
  source: InputSource;
  created_at: string;
  updated_at: string;
}

export const INPUT_TYPE_LABELS: Record<InputType, string> = {
  text: "Text",
  pdf: "PDF",
  docx: "DOCX",
  txt: "TXT",
  markdown: "Markdown",
};

export const INPUT_SOURCE_LABELS: Record<InputSource, string> = {
  customer: "客户需求",
  meeting: "会议纪要",
  presales: "售前记录",
  notes: "个人笔记",
  other: "其他",
};

export type RequirementCategory =
  | "functional"
  | "non_functional"
  | "constraint"
  | "business"
  | "security"
  | "integration"
  | "compliance";
export type RequirementPriority = "P0" | "P1" | "P2" | "P3";
export type RequirementStatus = "proposed" | "confirmed" | "rejected";

export const REQUIREMENT_PRIORITIES: RequirementPriority[] = [
  "P0",
  "P1",
  "P2",
  "P3",
];

export interface Requirement {
  id: string;
  project_id: string;
  code: string;
  category: RequirementCategory;
  title: string;
  description: string | null;
  priority: RequirementPriority;
  source_type: "customer_input" | "manual" | "template";
  source_id: string | null;
  source_quote: string | null;
  confidence: number | null;
  status: RequirementStatus;
  assumption: string | null;
  created_at: string;
  updated_at: string;
}

export const REQUIREMENT_CATEGORY_LABELS: Record<RequirementCategory, string> = {
  functional: "功能需求",
  non_functional: "非功能",
  constraint: "约束",
  business: "业务目标",
  security: "安全",
  integration: "集成",
  compliance: "合规",
};

export const REQUIREMENT_STATUS_LABELS: Record<RequirementStatus, string> = {
  proposed: "待确认",
  confirmed: "已确认",
  rejected: "已驳回",
};

// Sprint 18 B: 需求变更管理
export type ChangeType =
  | "requirement_modify"
  | "requirement_add"
  | "scope_change"
  | "priority_change"
  | "schedule_change"
  | "other";
export type ChangeStatus = "proposed" | "approved" | "rejected";

export const CHANGE_TYPE_LABELS: Record<ChangeType, string> = {
  requirement_modify: "需求修改",
  requirement_add: "新增需求",
  scope_change: "范围变更",
  priority_change: "优先级调整",
  schedule_change: "计划调整",
  other: "其他",
};

export const CHANGE_STATUS_LABELS: Record<ChangeStatus, string> = {
  proposed: "待批准",
  approved: "已批准",
  rejected: "已拒绝",
};

export interface ChangeRequest {
  id: string;
  project_id: string;
  code: string;
  title: string;
  change_type: ChangeType;
  status: ChangeStatus;
  description: string | null;
  rationale: string | null;
  requested_by: string | null;
  target_requirement_id: string | null;
  changes: Array<{
    field: string;
    old_value: string | null;
    new_value: string | null;
  }>;
  impact: {
    components: Array<{ id: string; name: string; type: string; status: string }>;
    reviews_count: number;
    documents_count: number;
    summary: string;
  } | null;
  created_at: string;
  updated_at: string;
}

export interface RequirementVersion {
  id: string;
  requirement_id: string;
  version: number;
  change_request_id: string | null;
  code: string;
  title: string;
  category: string;
  priority: string;
  description: string | null;
  status: string;
  assumption: string | null;
  created_at: string;
}

// Sprint 18 C: 架构可视化
export interface ArchitectureGraph {
  project_id: string;
  layers: string[];
  layer_labels: Record<string, string>;
  nodes: Record<
    string,
    Array<{
      id: string;
      name: string;
      type: string;
      status: string;
      technology: string | null;
      description: string | null;
      responsibility: string | null;
      requirement_ids: string[];
    }>
  >;
  integrations: Array<{ name: string; purpose: string }>;
  requirements: Array<{
    id: string;
    code: string;
    title: string;
    priority: string;
    category: string;
    status: string;
    description: string | null;
  }>;
  edges: Array<{
    component_id: string;
    requirement_id: string;
    requirement_code: string;
    type: string;
  }>;
  stats: {
    components: number;
    linked_components: number;
    requirements: number;
    integrations: number;
  };
}

export interface ReviewTrendPoint {
  id: string;
  overall_score: number;
  requirement_coverage: number | null;
  security: number | null;
  delivery_feasibility: number | null;
  created_at: string | null;
}

export interface ReviewTrend {
  project_id: string;
  series: ReviewTrendPoint[];
  count: number;
}

export type ClarificationPriority = "critical" | "high" | "medium";

export interface Clarification {
  id: string;
  project_id: string;
  question: string;
  answer: string | null;
  why: string | null;
  priority: ClarificationPriority;
  status: "open" | "answered";
  created_at: string;
  updated_at: string;
}

export const CLARIFICATION_PRIORITY_LABELS: Record<ClarificationPriority, string> = {
  critical: "紧急",
  high: "高",
  medium: "中",
};

export type RiskSeverity = "critical" | "high" | "medium" | "low";
export type RiskStatus = "open" | "mitigated" | "closed";

export interface Risk {
  id: string;
  project_id: string;
  title: string;
  description: string | null;
  category: string | null;
  severity: RiskSeverity;
  status: RiskStatus;
  created_at: string;
  updated_at: string;
}

export const RISK_SEVERITY_LABELS: Record<RiskSeverity, string> = {
  critical: "严重",
  high: "高",
  medium: "中",
  low: "低",
};

export const RISK_STATUS_LABELS: Record<RiskStatus, string> = {
  open: "待处理",
  mitigated: "已缓解",
  closed: "已关闭",
};

export interface WorkflowStepResult {
  // RC4-B1 P0-Q5: "blocked" = the Review gate refused this step for a blocking
  // quality finding (scope conflict / unsupported customer fact / hallucination
  // / requirement conflict / hard security-compliance conflict). Nothing was
  // generated; the blocker list and next actions explain what to do.
  status: "ok" | "error" | "blocked";
  detail: string;
  elapsed_ms: number;
  /** Present only on failures (Sprint 30): which layer faulted —
   *  "agent" = upstream LLM/agent 502, "database" = DB error,
   *  "internal" = unexpected bug. Backend: workflows/pipeline.py::run_single_step. */
  error_type?: "agent" | "database" | "internal";
  /** Present only when status === "blocked" (P0-Q5). */
  blockers?: Array<{
    severity: string | null;
    title: string | null;
    category: string | null;
    reason: string | null;
    recommendation?: string | null;
  }>;
  next_actions?: string[];
}

export interface WorkflowRun {
  project_id: string;
  steps: Record<string, WorkflowStepResult>;
  // P0-Q5: "blocked" is reported instead of "completed" when the review gate
  // stopped a downstream step; the pipeline never claims success it did not earn.
  overall: "completed" | "partial" | "blocked";
}

// Sprint 38: long tasks submit a job (202) and the client polls its state.
export type JobStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "interrupted";

export interface JobCreated {
  job_id: string;
  status: JobStatus;
}

export interface JobRead {
  id: string;
  project_id: string;
  job_type: string;
  status: JobStatus;
  progress: number;
  message: string | null;
  error: string | null;
  result: WorkflowRun | GatedWorkflowRun | { generated: Array<{ id: string; doc_type: string; title: string; verification_status: string }> } | null;
  created_at: string | null;
  updated_at: string | null;
}

// A11: persistent gated (step-by-step) pipeline run
export interface GatedWorkflowRun {
  id: string;
  project_id: string;
  mode: string;
  // P0-Q5: "blocked" = the review gate stopped this run; the user fixes the
  // finding and confirms again (advancing from a blocked run stays allowed).
  status: "running" | "awaiting_confirm" | "completed" | "partial" | "failed" | "blocked";
  current_step_index: number;
  steps: string[];
  step_results: Record<string, WorkflowStepResult>;
  created_at: string | null;
  updated_at: string | null;
}

// Sprint 64c: per-workflow-step data readiness — counts of rows each pipeline
// step has produced (0 = 该环节还没有任何数据). Client derives the ready boolean
// per step; `solution` counts as ready when blueprint OR components exist.
export interface DataReadiness {
  project_id: string;
  requirements: number;
  clarifications: number;
  risks: number;
  blueprint: number;
  components: number;
  ai_design: number;
  reviews: number;
  poc: number;
  delivery: number;
  documents: number;
  /** Sprint 66: 待人工处理的工作量——开始工作页待办清单的数据源。 */
  requirements_pending: number;
  clarifications_pending: number;
  risks_pending: number;
  components_pending: number;
  poc_pending: number;
  delivery_pending: number;
}

// RC4-A — project consistency / freshness (GET /projects/{id}/consistency).
export interface ConsistencyImpacted {
  module: string;
  label: string;
  reason: string;
  upstream: string;
  upstreams: string[];
  generated_at: string | null;
  upstream_updated_at: string | null;
}

export interface StaleDocument {
  id: string;
  doc_type: string;
  doc_label: string;
  title: string;
  reason: "source_fingerprint" | "upstream_changed";
  upstream: string | null;
  generated_at: string | null;
  upstream_updated_at: string | null;
}

export interface ConsistencyStatus {
  project_id: string;
  overall: "fresh" | "stale";
  generated_at: Record<string, string | null>;
  changed_upstream: Array<{ module: string; label: string; changed_at: string | null }>;
  impacted: ConsistencyImpacted[];
  stale_documents: StaleDocument[];
  recompute_from: string | null;
  recompute_steps: string[];
  documents_impacted: boolean;
  // RC4-B1 P0-2 (additive, optional): set when the project holds customer
  // material but never established a requirement baseline. `overall` is "stale"
  // in that state too, but the reason is "尚未完成", not "上游数据已变化" — the
  // banner has to say which. Null/absent = pipeline complete enough to judge, or
  // no material to start from.
  incomplete?: {
    blocked_step: string;
    label: string;
    reason: string;
  } | null;
}

// Sprint 34. `available: false` means prices are not configured — the backend
// says so explicitly (with `reason`) rather than reporting a zero that would
// read as "this was free".
export interface UsageCost {
  available: boolean;
  reason?: string | null;
  currency?: string | null;
  input?: number | null;
  output?: number | null;
  total?: number | null;
  price_input_per_mtok?: number | null;
  price_output_per_mtok?: number | null;
}

export interface AgentUsageItem {
  agent_name: string;
  label: string;
  runs: number;
  success: number;
  fallback: number;
  failed: number;
  tokens_in: number;
  tokens_out: number;
  tokens: number;
  avg_latency_ms: number;
  cost: UsageCost;
}

export interface LLMUsage {
  window_days: number;
  total_runs: number;
  success: number;
  fallback: number;
  failed: number;
  success_rate: number;
  tokens_in: number;
  tokens_out: number;
  total_tokens: number;
  avg_latency_ms: number;
  cost: UsageCost;
  /** LEGACY distribution over AgentRun.model — historical rows mixed requested/actual semantics; do not read as "models actually used". */
  models: Record<string, number>;
  /** B2-02: distribution over requested_model (new-semantics rows only). */
  requested_models: Record<string, number>;
  /** B2-02: distribution over provider-returned actual_model (new-semantics rows only). */
  actual_models: Record<string, number>;
  /** B2-02: runs where the provider returned a model different from the requested one. */
  model_mismatch_runs: number;
  by_agent: AgentUsageItem[];
  daily: { date: string; runs: number; tokens: number }[];
}
export interface DashboardOverview {
  stats: {
    total_projects: number;
    active_projects: number;
    confirmed_requirements: number;
    total_requirements: number;
    open_clarifications: number;
    critical_risks: number;
    avg_review_score: number | null;
    total_adrs: number;
    total_agent_runs: number;
    total_documents: number;
  };
  projects: Array<
    Project & {
      confirmed_requirements: number;
      total_requirements: number;
      open_clarifications: number;
      critical_risks: number;
      latest_review_score: number | null;
      components: number;
      adrs: number;
      documents: number;
      agent_runs: number;
      has_poc: boolean;
      has_delivery: boolean;
    }
  >;
}

export type ComponentType =
  | "frontend"
  | "backend"
  | "ai"
  | "data"
  | "integration"
  | "security"
  | "infrastructure"
  | "external_system"
  | "org_delivery";

export interface SolutionComponent {
  capabilities?: string[];
  purpose?: string | null;
  id: string;
  project_id: string;
  name: string;
  type: ComponentType;
  description: string | null;
  responsibility: string | null;
  technology: string | null;
  related_requirement_ids: string[];
  status: "proposed" | "confirmed";
  created_at: string;
  updated_at: string;
}

export const COMPONENT_TYPE_LABELS: Record<ComponentType, string> = {
  frontend: "前端",
  backend: "后端",
  ai: "AI",
  data: "数据",
  integration: "集成",
  security: "安全",
  infrastructure: "基础设施",
  external_system: "外部系统",
  org_delivery: "组织与交付",
};

export interface SolutionBlueprint {
  id: string;
  project_id: string;
  business_goal: string | null;
  design_principles: string[];
  solution_overview: string | null;
  key_integrations: Array<{ name: string; purpose: string; scope?: string; related_requirement_ids?: string[] }>;
  security_approach: string | null;
  deployment_approach: string | null;
  ai_approach: string | null;
  key_assumptions: string[];
  open_decisions: string[];
  human_edited: boolean;
  created_at: string;
  updated_at: string;
}

export interface SolutionData {
  blueprint: SolutionBlueprint | null;
  components: SolutionComponent[];
}

export type AICapability =
  | "llm"
  | "rag"
  | "agent"
  | "workflow"
  | "fine_tuning"
  | "tool"
  | "mcp";

export const AI_CAPABILITY_LABELS: Record<AICapability, string> = {
  llm: "LLM",
  rag: "RAG",
  agent: "Agent",
  workflow: "Workflow",
  fine_tuning: "Fine-tuning",
  tool: "Tool",
  mcp: "MCP",
};

export interface AIDesign {
  id: string;
  project_id: string;
  capabilities: AICapability[];
  model_strategy: string | null;
  rag_strategy: string | null;
  agent_strategy: string | null;
  tool_strategy: string | null;
  evaluation_strategy: string | null;
  safety_strategy: string | null;
  rationale: string[];
  created_at: string;
  updated_at: string;
}

export type FindingSeverity = "high" | "medium" | "low";

export interface ReviewFinding {
  severity: FindingSeverity;
  title: string;
  description: string;
  recommendation: string;
}

export interface Review {
  id: string;
  project_id: string;
  overall_score: number;
  scores: {
    requirement_coverage: number;
    security: number;
    delivery_feasibility: number;
  };
  findings: ReviewFinding[];
  status: "open" | "acknowledged";
  created_at: string;
}

// ---- B2-03 (P1-03): Review Gate UX ----
// The backend is the single source of truth for the gate. `state` is
// no_review / blocked / needs_review / clear; `decisions` carries the
// per-finding gate decision and `blockers` / `grounding_overrides` are derived
// from it. The frontend never re-derives gate semantics.

export type ReviewGateState = "no_review" | "blocked" | "needs_review" | "clear";

export interface ReviewGateGrounding {
  checked: boolean;
  supported: boolean;
  entities: string[];
  unverified_entities: string[];
  evidence: string[];
}

export interface ReviewGateScopeGrounding {
  checked: boolean;
  decision: string;
  entities: string[];
  matched: string[];
  reason: string;
}

export interface ReviewGateDecision {
  finding_index: number;
  severity: string | null;
  title: string | null;
  description: string | null;
  recommendation: string | null;
  /** Blocking category code (scope_conflict, unsupported_customer_fact, …);
   *  null when the finding is not a blocking quality finding. */
  category: string | null;
  /** The reviewer's verdict (or marker backstop). */
  review_blocking: boolean;
  /** What the gate actually acts on, after grounding/scope verification. */
  effective_blocking: boolean;
  reason: string;
  grounding: ReviewGateGrounding;
  scope_grounding: ReviewGateScopeGrounding;
}

export interface ReviewGateStatus {
  state: ReviewGateState;
  blocked: boolean;
  needs_review: boolean;
  review_id: string | null;
  review_score: number | null;
  blockers: ReviewGateDecision[];
  grounding_overrides: ReviewGateDecision[];
  decisions: ReviewGateDecision[];
  next_actions: string[];
}

export interface PoC {
  id: string;
  project_id: string;
  objective: string | null;
  scope: string[];
  out_of_scope: string[];
  environment: string | null;
  data: string[];
  users: string[];
  integrations: Array<{ name: string; purpose: string; scope: string }>;
  status: "proposed" | "confirmed";
  created_at: string;
  updated_at: string;
}

export type TestCaseStatus = "pending" | "executed" | "passed" | "failed";

export interface PoCTestCase {
  id: string;
  poc_id: string;
  project_id: string;
  code: string;
  scenario: string | null;
  description: string | null;
  metric: string | null;
  target: string | null;
  test_method: string | null;
  status: TestCaseStatus;
  created_at: string;
  updated_at: string;
}

export interface PoCData {
  poc: PoC | null;
  test_cases: PoCTestCase[];
}

export interface ScheduleBasis {
  customer_constraints: Array<{
    period: string;
    basis: string;
    source_id?: string;
    source_title?: string;
    source_quote: string;
  }>;
  primary_period?: string | null;
  has_customer_constraint: boolean;
  planning_estimates: Array<{
    kind: string;
    name?: string;
    duration?: string;
    due_week?: string;
    basis: string;
  }>;
  pending: Array<{ topic: string; basis: string; note?: string }>;
  notice: string;
}

export interface MigrationBasis {
  present: boolean;
  customer_constraints: Array<{
    topic: string;
    basis: string;
    source_id?: string;
    source_title?: string;
    source_quote: string;
  }>;
  recommendations: Array<{ topic: string; basis: string; note?: string }>;
  unknowns: Array<{ topic: string; basis: string }>;
}

export interface EnvironmentBasis {
  present: boolean;
  coverage_scope: Array<{
    basis: string;
    source_id?: string;
    source_title?: string;
    source_quote: string;
  }>;
  confirmed_common: Array<{
    basis: string;
    source_id?: string;
    source_title?: string;
    source_quote: string;
  }>;
  pending_differences: Array<{ topic: string; basis: string }>;
  disclaimer: string;
}

export interface DeliveryPlan {
  id: string;
  project_id: string;
  phases: Array<{
    name: string;
    order?: number;
    duration: string;
    description?: string;
    deliverables?: string[];
    /** Legacy rows store the phase summary under this key. */
    objective?: string;
    /** B2-05: provenance of this duration (customer_constraint | planning_estimate). */
    duration_basis?: string;
  }>;
  milestones: Array<{
    name: string;
    due_week?: string;
    due?: string;
    criteria: string;
    /** B2-05: provenance of this due week. */
    due_basis?: string;
  }>;
  wbs: Array<{
    code: string;
    task: string;
    phase: number;
    owner: string;
    duration_days: number;
    depends_on: string[];
    /** B2-05: provenance of this person-day estimate. */
    duration_basis?: string;
  }>;
  dependencies: Array<{ from_wbs: string; to_wbs: string; type: string; note: string }>;
  resources: Array<{ role: string; count: number; allocation: string; focus: string }>;
  risks: Array<{ name: string; impact: string; mitigation: string }>;
  assumptions: string[];
  status: "proposed" | "confirmed";
  created_at: string;
  updated_at: string;
  /** B2-05: deterministic provenance envelope (computed at read time). */
  schedule_basis?: ScheduleBasis | null;
  migration_basis?: MigrationBasis | null;
  environment_basis?: EnvironmentBasis | null;
}

export interface DeliveryData {
  plan: DeliveryPlan | null;
}

export interface CostRoleItem {
  role: string;
  days: number;
  rate: number;
  cost: number;
  pct: number;
}

export interface CostEstimate {
  currency: string;
  total_effort_days: number;
  roles: CostRoleItem[];
  cost: { low: number; mid: number; high: number };
  basis: string;
  assumptions: string[];
}

export interface DeliveryBoard {
  phases: DeliveryPlan["phases"];
  milestones: DeliveryPlan["milestones"];
  wbs_by_phase: Record<string, DeliveryPlan["wbs"]>;
  critical_path: string[];
  stats: { tasks: number; total_days: number; critical_days: number };
}

export interface HealthDimension {
  key: string;
  label: string;
  score: number;
  weight: number;
  detail: string;
  status: "ok" | "warn" | "danger";
  blocking: boolean;
}

export interface ProjectHealth {
  score: number;
  level: "健康" | "良好" | "待改进" | "风险";
  gate: { passed: boolean; blocked_by: string[] };
  dimensions: HealthDimension[];
}

export type DocumentType =
  | "requirement_analysis"
  | "clarification_list"
  | "solution_proposal"
  | "technical_proposal"
  | "poc_proposal"
  | "implementation_plan"
  | "risk_register"
  | "executive_summary";

export const DOCUMENT_TYPE_LABELS: Record<DocumentType, string> = {
  technical_proposal: "技术解决方案（架构与选型）",
  solution_proposal: "整体解决方案（业务与总体）",
  poc_proposal: "PoC 验证方案",
  implementation_plan: "项目实施与交付计划",
  requirement_analysis: "需求分析报告",
  clarification_list: "澄清问题清单",
  risk_register: "项目风险登记册",
  executive_summary: "项目执行摘要",
};

/** 简短中文类型名：用于文档列表与徽章。 */
export const DOCUMENT_TYPE_LABELS_CN: Record<DocumentType, string> = {
  technical_proposal: "技术解决方案",
  solution_proposal: "整体解决方案",
  poc_proposal: "PoC 验证方案",
  implementation_plan: "实施与交付计划",
  requirement_analysis: "需求分析报告",
  clarification_list: "澄清问题清单",
  risk_register: "风险登记册",
  executive_summary: "项目执行摘要",
};

export interface ArchitectureDecision {
  id: string;
  project_id: string;
  code: string;
  title: string;
  context: string | null;
  decision: string | null;
  alternatives: string[];
  reason: string | null;
  impact: string[];
  status: "proposed" | "accepted" | "superseded";
  related_component_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface TraceabilityNode {
  id: string;
  code: string;
  title: string;
  status: string;
  related: string[];
}

export interface TraceabilityResponse {
  requirements: TraceabilityNode[];
  components: TraceabilityNode[];
  adrs: TraceabilityNode[];
  poc_test_cases: TraceabilityNode[];
  wbs: TraceabilityNode[];
}

export interface AgentEvaluation {
  fixture: string | null;
  isolated?: boolean;
  gold_counts: { requirements: number; clarifications: number; risks: number };
  metrics: {
    schema_validity: number;
    requirement_recall: number;
    duplicate_rate: number;
    hallucination_rate: number;
    clarification_relevance: number;
    reviewer_finding_quality: number;
  };
  detail: {
    requirements: { title: string; in_gold: boolean; has_evidence: boolean }[];
    clarifications: { title: string; question: string; relevant: boolean }[];
    review_findings: { severity: string; title: string; hit_gold_risk: boolean }[];
  };
  runs: { agent: string; status: string }[];
}

/** 2026-09-16: data-confirmation snapshot of a project's documents.
 * Independent of `verification_status`: a doc can be "verified" (faithful to
 * its data) yet still a draft (the data itself is not customer-confirmed). */
export interface Confirmation {
  draft: boolean;
  status: "草案" | "已确认";
  detail: string;
  reasons: string[];
}

export interface ProjectDocument {
  source_hash?: string | null;
  id: string;
  project_id: string;
  doc_type: DocumentType;
  title: string;
  content: string;
  source_type: "llm" | "template" | "manual";
  verification_status: string;
  missing_facts: string[];
  missing_targets?: (string | null)[];
  version: string;
  stale: boolean;
  confirmation?: Confirmation;
  created_at: string;
}

export type AgentRunStatus = "success" | "fallback" | "failed" | "running" | "aborted";

export interface AgentRun {
  id: string;
  project_id: string;
  agent_name: string;
  task: string;
  input_context: string;
  output: string;
  /** Legacy compatibility field — mirrors requested_model for new runs; historical rows mixed semantics. */
  model: string;
  /** B2-02: model this product requested from the provider (null on fallback / historical rows). */
  requested_model: string | null;
  /** B2-02: model the provider actually returned (null when unavailable / fallback / historical rows). */
  actual_model: string | null;
  prompt_version: string;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  status: AgentRunStatus;
  created_at: string;
}


// ---- Sprint 21: user system ----

export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
  is_superuser: boolean;
}

export interface OrgBrief {
  id: string;
  name: string;
  role: string;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface MeResponse {
  user: AuthUser;
  organization: OrgBrief | null;
}

export interface RegisterPayload {
  email: string;
  password: string;
  display_name?: string;
  organization_name?: string;
}

// ---- Sprint 29: user & organization management ----

export interface UserOrgBrief {
  id: string;
  name: string;
  role: string;
}

export interface UserAdminRead {
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
  is_superuser: boolean;
  created_at: string;
  organizations: UserOrgBrief[];
}

export interface UserPage {
  items: UserAdminRead[];
  total: number;
  page: number;
  page_size: number;
}

export interface OrgAdminRead {
  id: string;
  name: string;
  created_at: string;
  member_count: number;
}

export interface OrgPage {
  items: OrgAdminRead[];
  total: number;
  page: number;
  page_size: number;
}

export interface OrgMemberRead {
  user_id: string;
  email: string;
  display_name: string;
  role: "admin" | "member";
  joined_at: string;
}

