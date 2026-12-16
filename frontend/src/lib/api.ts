import { parseApiError } from "@/lib/api-error";
import type {
  ArchitectureGraph,
  ChangeRequest,
  Clarification,
  CustomerInput,
  DashboardOverview,
  InputSource,
  LLMUsage,
  MeResponse,
  OrgMemberRead,
  OrgPage,
  Project,
  ProjectCreatePayload,
  ProjectTemplate,
  ProjectUpdatePayload,
  RegisterPayload,
  Requirement,
  RequirementCategory,
  RequirementPriority,
  RequirementStatus,
  RequirementVersion,
  ReviewTrend,
  Risk,
  TemplateDiff,
  RiskSeverity,
  RiskStatus,
  AICapability,
  AIDesign,
  AgentRun,
  AgentEvaluation,
  ArchitectureDecision,
  DeliveryData,
  CostEstimate,
  ConsistencyStatus,
  DataReadiness,
  DeliveryBoard,
  ProjectHealth,
  DocumentType,
  PoCData,
  ProjectDocument,
  Review,
  ReviewGateStatus,
  TokenPair,
  TraceabilityResponse,
  SolutionBlueprint,
  SolutionComponent,
  SolutionData,
  UserAdminRead,
  UserPage,
  JobCreated,
  JobRead,
} from "@/lib/types";
import {
  clearTokens,
  getAccessToken,
  redirectToLogin,
  refreshTokens,
} from "@/lib/auth";

const BASE = "/api/v1";

function buildHeaders(init?: RequestInit, isFormData = false): HeadersInit {
  const token = getAccessToken();
  return {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...init?.headers,
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  } as HeadersInit;
}

export interface StreamRunResult {
  status: string;
  created: string[];
  run_id?: string;
  detail?: string;
}

/** Parse an SSE `text/event-stream` body (event:/data: frames) and dispatch to
 *  the given handlers. Resolves when the stream ends; rejects on read errors. */
async function readSSE(
  res: Response,
  handlers: {
    onStage?: (stage: string, detail?: string) => void;
    onDelta?: (delta: string) => void;
    onResult?: (result: StreamRunResult) => void;
    onError?: (message: string) => void;
  },
): Promise<void> {
  if (!res.body) throw new Error("响应无内容");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let eventName = "";
  let dataLines: string[] = [];

  const dispatch = () => {
    if (!eventName || dataLines.length === 0) return;
    try {
      const data = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
      switch (eventName) {
        case "stage":
          handlers.onStage?.(String(data.stage ?? ""), data.detail ? String(data.detail) : undefined);
          break;
        case "delta":
          handlers.onDelta?.(String(data.delta ?? ""));
          break;
        case "result":
          handlers.onResult?.(data as unknown as StreamRunResult);
          break;
        case "error":
          handlers.onError?.(String(data.message ?? "生成失败"));
          break;
      }
    } catch {
      // ignore a malformed frame; the next frame may still be valid
    }
    eventName = "";
    dataLines = [];
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      for (const line of frame.split("\n")) {
        if (line.startsWith("event: ")) eventName = line.slice("event: ".length);
        else if (line.startsWith("data: ")) dataLines.push(line.slice("data: ".length));
      }
      dispatch();
    }
  }
}

const parseError = parseApiError;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData =
    typeof FormData !== "undefined" && init?.body instanceof FormData;
  const isAuthRoute = path.startsWith("/auth/");
  // `...init` must come BEFORE `headers`: init carries a `headers` key on some
  // call paths, and spreading it last would clobber the built headers — i.e.
  // silently drop the Authorization bearer.
  let res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: buildHeaders(init, isFormData),
  });
  if (res.status === 401 && !isAuthRoute) {
    const refreshed = await refreshTokens();
    if (refreshed) {
      res = await fetch(`${BASE}${path}`, {
        ...init,
        headers: buildHeaders(init, isFormData),
      });
    } else {
      clearTokens();
      redirectToLogin();
    }
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Same auth + 401-refresh contract as `request()`, but returns the raw body as
 *  a Blob instead of parsing JSON — for binary downloads.
 *
 *  Sprint 30: `exportDocument` and `downloadPackage` previously used a bare
 *  `fetch()` with no Authorization header. Both backend endpoints are gated by
 *  `Depends(require_project_editor)` (api/routes/documents.py:79, :135), so
 *  every document export and every deliverables download had been returning 401
 *  since authentication landed in Sprint 21 — surfaced to the user only as a
 *  「导出失败」toast. Acceptance never caught it because each sprint verified
 *  only its own new features; see CLAUDE.md §6 旧功能回归清单. */
async function requestBlob(path: string, init?: RequestInit): Promise<Blob> {
  const send = () =>
    fetch(`${BASE}${path}`, { ...init, headers: buildHeaders(init) });
  let res = await send();
  if (res.status === 401) {
    const refreshed = await refreshTokens();
    if (refreshed) {
      res = await send();
    } else {
      clearTokens();
      redirectToLogin();
    }
  }
  if (!res.ok) throw await parseError(res);
  return res.blob();
}

export const api = {
  // Sprint 21: authentication
  register: (payload: RegisterPayload) =>
    request<TokenPair>("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: { email: string; password: string }) =>
    request<TokenPair>("/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  logout: (refreshToken: string) =>
    request<void>("/auth/logout", {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),
  me: () => request<MeResponse>("/auth/me"),
  // Sprint 24: password change + forgot-password reset
  changePassword: (oldPassword: string, newPassword: string) =>
    request<void>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    }),
  requestPasswordReset: (email: string) =>
    request<{ detail: string }>("/auth/reset-password/request", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  confirmPasswordReset: (token: string, newPassword: string) =>
    request<void>("/auth/reset-password/confirm", {
      method: "POST",
      body: JSON.stringify({ token, new_password: newPassword }),
    }),

  // Sprint 29: user & organization management (superuser / org admin)
  listAdminUsers: (params: { q?: string; page?: number; page_size?: number } = {}) => {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    sp.set("page", String(params.page ?? 1));
    sp.set("page_size", String(params.page_size ?? 20));
    return request<UserPage>(`/admin/users?${sp.toString()}`);
  },
  patchAdminUser: (
    userId: string,
    payload: { display_name?: string; is_active?: boolean; is_superuser?: boolean },
  ) =>
    request<UserAdminRead>(`/admin/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  listAdminOrgs: (params: { q?: string; page?: number; page_size?: number } = {}) => {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    sp.set("page", String(params.page ?? 1));
    sp.set("page_size", String(params.page_size ?? 50));
    return request<OrgPage>(`/admin/organizations?${sp.toString()}`);
  },
  listOrgMembers: (orgId: string) =>
    request<OrgMemberRead[]>(`/admin/organizations/${orgId}/members`),
  addOrgMember: (orgId: string, payload: { email: string; role: "admin" | "member" }) =>
    request<OrgMemberRead>(`/admin/organizations/${orgId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  setOrgMemberRole: (orgId: string, userId: string, role: "admin" | "member") =>
    request<OrgMemberRead>(`/admin/organizations/${orgId}/members/${userId}`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  removeOrgMember: (orgId: string, userId: string) =>
    request<void>(`/admin/organizations/${orgId}/members/${userId}`, {
      method: "DELETE",
    }),

  listProjects: () => request<Project[]>("/projects"),

  getProject: (id: string) => request<Project>(`/projects/${id}`),
  getProjectHealth: (id: string) => request<ProjectHealth>(`/projects/${id}/health`),
  getDataReadiness: (id: string) => request<DataReadiness>(`/projects/${id}/data-readiness`),

  // RC4-A: project consistency / freshness
  getConsistency: (id: string) =>
    request<ConsistencyStatus>(`/projects/${id}/consistency`),
  recomputeConsistency: (id: string) =>
    request<JobCreated>(`/projects/${id}/consistency/recompute`, { method: "POST" }),

  getTemplateDiff: (projectId: string) =>
    request<TemplateDiff>(`/projects/${projectId}/template-diff`),

  createProject: (payload: ProjectCreatePayload) =>
    request<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateProject: (id: string, payload: ProjectUpdatePayload) =>
    request<Project>(`/projects/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  deleteProject: (id: string) =>
    request<void>(`/projects/${id}`, { method: "DELETE" }),

  // Sprint 18 A: project templates (经验复用)
  listTemplates: () => request<ProjectTemplate[]>("/templates"),
  listTemplateVersions: (templateId: string) =>
    request<ProjectTemplate[]>(`/templates/${templateId}/versions`),
  createTemplate: (payload: {
    name: string;
    description?: string | null;
    industry?: string | null;
    project_id: string;
  }) =>
    request<ProjectTemplate>("/templates", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteTemplate: (id: string) =>
    request<void>(`/templates/${id}`, { method: "DELETE" }),
  instantiateTemplate: (
    templateId: string,
    payload: {
      name: string;
      customer?: string | null;
      industry?: string | null;
      background?: string | null;
      goals?: string | null;
    },
  ) =>
    request<Project>(`/templates/${templateId}/instantiate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Sprint 18 B: 需求变更管理
  listChanges: (projectId: string) =>
    request<ChangeRequest[]>(`/projects/${projectId}/changes`),
  createChange: (
    projectId: string,
    payload: {
      title: string;
      change_type: ChangeRequest["change_type"];
      description?: string | null;
      rationale?: string | null;
      requested_by?: string | null;
      target_requirement_id?: string | null;
      changes?: Array<{ field: string; new_value: string | null }>;
    },
  ) =>
    request<ChangeRequest>(`/projects/${projectId}/changes`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  recomputeImpact: (projectId: string, crId: string) =>
    request<ChangeRequest["impact"]>(
      `/projects/${projectId}/changes/${crId}/impact`,
      { method: "POST" },
    ),
  approveChange: (projectId: string, crId: string) =>
    request<ChangeRequest>(`/projects/${projectId}/changes/${crId}/approve`, {
      method: "POST",
    }),
  rejectChange: (projectId: string, crId: string) =>
    request<ChangeRequest>(`/projects/${projectId}/changes/${crId}/reject`, {
      method: "POST",
    }),
  deleteChange: (projectId: string, crId: string) =>
    request<void>(`/projects/${projectId}/changes/${crId}`, {
      method: "DELETE",
    }),
  listRequirementVersions: (projectId: string, requirementId: string) =>
    request<RequirementVersion[]>(
      `/projects/${projectId}/requirements/${requirementId}/versions`,
    ),
  listRecentVersions: (projectId: string) =>
    request<RequirementVersion[]>(`/projects/${projectId}/changes/versions/recent`),

  // Sprint 18 C: 架构可视化
  getArchitectureGraph: (projectId: string) =>
    request<ArchitectureGraph>(`/projects/${projectId}/architecture-graph`),
  getReviewTrend: (projectId: string) =>
    request<ReviewTrend>(`/projects/${projectId}/review-trend`),

  listInputs: (projectId: string) =>
    request<CustomerInput[]>(`/projects/${projectId}/inputs`),

  createTextInput: (
    projectId: string,
    payload: { title: string; content: string; source: InputSource },
  ) =>
    request<CustomerInput>(`/projects/${projectId}/inputs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  generateSolutionJob: (id: string, rebuild = false) => request<JobCreated>(`/projects/${id}/solution/generate-job`, { method: "POST", body: JSON.stringify({ rebuild }) }),
  solutionVersions: (id:string)=>request<{id:string;created_at:string;label:string;snapshot:unknown}[]>(`/projects/${id}/solution/versions`),
  restoreSolution: (id:string,version:string)=>request(`/projects/${id}/solution/versions/${version}/restore`,{method:"POST"}),
  cancelJob: (id:string,job:string)=>request(`/projects/${id}/jobs/${job}/cancel`,{method:"POST"}),
  matrixUpload: (id: string, file: File, mapping?: Record<string,Record<string,number>>) => {
    const body = new FormData(); body.append("file",file);
    if(mapping) body.append("mapping",JSON.stringify(mapping));
    return request<{sheets?:{name:string;headers:string[];rows:{row:number;values:string[]}[]}[];created?:number;duplicates?:number;message?:string}>(`/projects/${id}/inputs/matrix`,{method:"POST",body});
  },
  uploadFile: (projectId: string, file: File, source: InputSource) => {
    const form = new FormData();
    form.append("file", file);
    form.append("source", source);
    return request<CustomerInput>(`/projects/${projectId}/inputs/files`, {
      method: "POST",
      body: form,
    });
  },

  deleteInput: (projectId: string, inputId: string) =>
    request<void>(`/projects/${projectId}/inputs/${inputId}`, {
      method: "DELETE",
    }),

  getDashboard: () => request<DashboardOverview>("/dashboard/overview"),
  // Sprint 30 阶段 1.2: these used to bypass the Next.js proxy via
  // `directRequest` (hardcoded NEXT_PUBLIC_API_BASE or 127.0.0.1) because the
  // proxy defaulted to a ~30s timeout. The rewrite now carries an explicit
  // proxyTimeout (next.config.ts) so long LLM calls stay on the same-origin
  // proxy — killing the hardcoded-origin bug AND the CORS/CSP coupling.
  // Sprint 38: long tasks are async — /workflow/run returns 202 + job_id,
  // the client polls getJob until it completes.
  runWorkflow: (projectId: string, steps?: string) =>
    request<JobCreated>(
      `/projects/${projectId}/workflow/run${steps ? `?steps=${steps}` : ""}`,
      { method: "POST" },
    ),
  getJob: (projectId: string, jobId: string) =>
    request<JobRead>(`/projects/${projectId}/jobs/${jobId}`),
  listJobs: (projectId: string) =>
    request<JobRead[]>(`/projects/${projectId}/jobs`),
  // Sprint 66: gated（逐步确认）流水线从 UI 退役——Confirm & Next 是零信息动作，
  // 真正的内容确认在专业页（澄清/风险/需求等）。后端 API 保留，前端不再调用。
  getProjectUsage: (projectId: string) =>
    request<LLMUsage>(`/projects/${projectId}/agents/usage`),
  getGlobalUsage: () => request<LLMUsage>("/analytics/llm-usage"),

  importDemoRequirements: (id: string, scene: string) => request<{count: number; fake: boolean}>(`/projects/${id}/requirements/demo-import/${scene}`, {method: "POST"}),
  requirementReviewTimed: (id:string)=>request<{risks:Record<string,{obligation_types?:string[];risk:string;reasons:string[];related:{id:string;code:string;kind:string}[];fingerprint:string;source_title:string;source_content:string|null;source_location:string;machine_validated:boolean;human_confirmed:boolean}>;elapsed_ms:number}>(`/projects/${id}/requirements/review-report?compact=true&timed=true`),
  requirementReview: (id: string) => request<Record<string, {obligation_types?:string[];risk: string; reasons: string[]; related: {id: string; code: string; kind: string}[]; fingerprint: string; source_title: string; source_content: string | null; source_location: string; machine_validated: boolean; human_confirmed: boolean}>>(`/projects/${id}/requirements/review-report?compact=true`),
  requirementReviewHistory: (id: string) => request<{id: string; actor_id: string; action: string; created_at: string; details: {changes: {id: string; code: string; before: string; after: string; previous_fields?: Record<string,unknown>; new_fields?: Record<string,unknown>}[]; succeeded: number; failed: number}}[]>(`/projects/${id}/requirements/review-history`),
  batchReview: (id: string, payload: {group_reviewed?:boolean;request_id: string; requirement_ids: string[]; action: "confirm" | "return" | "clarify"; fingerprints: Record<string, string>}) => request<{succeeded: number; failed: number; changes:{id:string;after:"confirmed"|"proposed"}[]; failures: {id: string; reason: string}[]}>(`/projects/${id}/requirements/batch-review`, {method: "POST", body: JSON.stringify(payload)}),
  solutionRecovery: (id: string) => request<{consistency: {generated_at: Record<string,string|null>; impacted: {module:string}[]; stale_documents: unknown[]}; gate: {solution_integrity: {state: string; reason: string}; solution_semantics: {state: string; ledger_state: string; requirements: {requirement_id: string; code: string; source_quote: string; content: string; obligation_proven: boolean; semantic: {state: string; checks: {issues: string[]}[]}; missing_facts: (string | {token?: string; kind?: string})[]}[]}; state: string; formally_releasable: boolean; review_completed: boolean}; dispositions: {requirement_id: string; disposition: string; source_quote: string; content: string}[]}>(`/projects/${id}/solution/recovery`),
  saveDocument: (projectId: string, docId: string, content: string, source_hash: string) => request<ProjectDocument>(`/projects/${projectId}/documents/${docId}`, {method: "PUT", body: JSON.stringify({content, source_hash})}),
  verifyDocument: (projectId: string, docId: string) => request<ProjectDocument>(`/projects/${projectId}/documents/${docId}/verify`, {method: "POST"}),
  listRequirements: (projectId: string) =>
    request<Requirement[]>(`/projects/${projectId}/requirements`),
  createRequirement: (
    projectId: string,
    payload: {
      title: string;
      category: RequirementCategory;
      priority: RequirementPriority;
      description?: string | null;
      source_id?: string | null;
      source_quote?: string | null;
      assumption?: string | null;
    },
  ) =>
    request<Requirement>(`/projects/${projectId}/requirements`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  analyzeRequirements: (projectId: string) =>
    request<Requirement[]>(`/projects/${projectId}/requirements/analyze`, {
      method: "POST",
    }),
  updateRequirement: (
    projectId: string,
    id: string,
    payload: {
      title?: string;
      category?: RequirementCategory;
      priority?: RequirementPriority;
      status?: RequirementStatus;
      description?: string | null;
      source_id?: string | null;
      source_quote?: string | null;
      assumption?: string | null;
    },
  ) =>
    request<Requirement>(`/projects/${projectId}/requirements/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  confirmRequirement: (projectId: string, id: string) =>
    request<Requirement>(`/projects/${projectId}/requirements/${id}/confirm`, {
      method: "POST",
    }),
  rejectRequirement: (projectId: string, id: string) =>
    request<Requirement>(`/projects/${projectId}/requirements/${id}/reject`, {
      method: "POST",
    }),
  deleteRequirement: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/requirements/${id}`, {
      method: "DELETE",
    }),

  listClarifications: (projectId: string) =>
    request<Clarification[]>(`/projects/${projectId}/clarifications`),
  generateClarifications: (projectId: string) =>
    request<Clarification[]>(`/projects/${projectId}/clarifications/generate`, {
      method: "POST",
    }),
  createClarification: (
    projectId: string,
    payload: {
      question: string;
      why?: string | null;
      priority: Clarification["priority"];
    },
  ) =>
    request<Clarification>(`/projects/${projectId}/clarifications`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  answerClarification: (projectId: string, id: string, answer: string) =>
    request<Clarification>(`/projects/${projectId}/clarifications/${id}/answer`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    }),
  deleteClarification: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/clarifications/${id}`, {
      method: "DELETE",
    }),

  listRisks: (projectId: string) =>
    request<Risk[]>(`/projects/${projectId}/risks`),
  generateRisks: (projectId: string) =>
    request<Risk[]>(`/projects/${projectId}/risks/generate`, {
      method: "POST",
    }),
  createRisk: (
    projectId: string,
    payload: {
      title: string;
      severity: RiskSeverity;
      description?: string | null;
      category?: string | null;
    },
  ) =>
    request<Risk>(`/projects/${projectId}/risks`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateRisk: (
    projectId: string,
    id: string,
    payload: {
      severity?: RiskSeverity;
      status?: RiskStatus;
      description?: string | null;
    },
  ) =>
    request<Risk>(`/projects/${projectId}/risks/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteRisk: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/risks/${id}`, {
      method: "DELETE",
    }),

  getSolution: (projectId: string) =>
    request<SolutionData>(`/projects/${projectId}/solution`),
  generateSolution: (projectId: string, opts?: { rebuild?: boolean }) =>
    request<SolutionData>(`/projects/${projectId}/solution/generate`, {
      method: "POST",
      body: opts?.rebuild ? JSON.stringify({ rebuild: true }) : undefined,
    }),
  updateSolution: (
    projectId: string,
    payload: Partial<
      Pick<
        SolutionBlueprint,
        | "business_goal"
        | "solution_overview"
        | "security_approach"
        | "deployment_approach"
        | "ai_approach"
        | "design_principles"
        | "key_integrations"
        | "key_assumptions"
        | "open_decisions"
      >
    > & {requirement_dispositions?: {requirement_id: string; disposition: string; source_quote: string; content: string}[]},
  ) =>
    request<SolutionBlueprint>(`/projects/${projectId}/solution`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  listComponents: (projectId: string) =>
    request<SolutionComponent[]>(`/projects/${projectId}/components`),
  createComponent: (
    projectId: string,
    payload: {
      name: string;
      type: SolutionComponent["type"];
      description?: string | null;
      responsibility?: string | null;
      technology?: string | null;
      related_requirement_ids?: string[];
    },
  ) =>
    request<SolutionComponent>(`/projects/${projectId}/components`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateComponent: (
    projectId: string,
    id: string,
    payload: {
      name?: string;
      type?: SolutionComponent["type"];
      status?: "proposed" | "confirmed";
      description?: string | null;
      responsibility?: string | null;
      technology?: string | null;
      related_requirement_ids?: string[];
    },
  ) =>
    request<SolutionComponent>(`/projects/${projectId}/components/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteComponent: (projectId: string, id: string) =>
    request<void>(`/projects/${projectId}/components/${id}`, {
      method: "DELETE",
    }),

  getAIDesign: (projectId: string) =>
    request<AIDesign | null>(`/projects/${projectId}/ai-design`),
  generateAIDesign: (projectId: string) =>
    request<AIDesign>(`/projects/${projectId}/ai-design/generate`, {
      method: "POST",
    }),
  updateAIDesign: (
    projectId: string,
    payload: {
      capabilities?: AICapability[];
      model_strategy?: string | null;
      rag_strategy?: string | null;
      agent_strategy?: string | null;
      tool_strategy?: string | null;
      evaluation_strategy?: string | null;
      safety_strategy?: string | null;
    },
  ) =>
    request<AIDesign>(`/projects/${projectId}/ai-design`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  createReview: (projectId: string) =>
    request<Review>(`/projects/${projectId}/review`, { method: "POST" }),
  listReviews: (projectId: string) =>
    request<Review[]>(`/projects/${projectId}/reviews`),
  // B2-03: Review Gate state — the backend computes the gate; the UI only renders it.
  getReviewGate: (projectId: string) =>
    request<ReviewGateStatus>(`/projects/${projectId}/review-gate`),
  acknowledgeReview: (reviewId: string) =>
    request<Review>(`/reviews/${reviewId}/acknowledge`, { method: "POST" }),
  clarifyFinding: (projectId: string, reviewId: string, findingIndex: number) =>
    request<unknown>(`/projects/${projectId}/reviews/${reviewId}/clarify`, {
      method: "POST",
      body: JSON.stringify({ finding_index: findingIndex }),
    }),

  getPoC: (projectId: string) => request<PoCData>(`/projects/${projectId}/poc`),
  generatePoC: (projectId: string) =>
    request<PoCData>(`/projects/${projectId}/poc/generate`, { method: "POST" }),
  updatePoC: (
    projectId: string,
    payload: {
      objective?: string | null;
      environment?: string | null;
      scope?: string[];
      out_of_scope?: string[];
      data?: string[];
      users?: string[];
      integrations?: Array<{ name: string; purpose: string; scope: string }>;
      name?: string;
      type?: SolutionComponent["type"];
      status?: "proposed" | "confirmed";
    },
  ) =>
    request<unknown>(`/projects/${projectId}/poc`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  createTestCase: (
    projectId: string,
    payload: {
      scenario: string;
      description?: string | null;
      metric?: string | null;
      target?: string | null;
      test_method?: string | null;
    },
  ) =>
    request<unknown>(`/projects/${projectId}/poc/test-cases`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateTestCase: (
    projectId: string,
    testCaseId: string,
    payload: {
      status?: string;
      target?: string | null;
      metric?: string | null;
      test_method?: string | null;
    },
  ) =>
    request<unknown>(`/projects/${projectId}/poc/test-cases/${testCaseId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteTestCase: (projectId: string, testCaseId: string) =>
    request<void>(`/projects/${projectId}/poc/test-cases/${testCaseId}`, {
      method: "DELETE",
    }),

  getDelivery: (projectId: string) => request<DeliveryData>(`/projects/${projectId}/delivery`),
  getCostEstimate: (projectId: string) =>
    request<CostEstimate>(`/projects/${projectId}/delivery/cost-estimate`),
  getDeliveryBoard: (projectId: string) =>
    request<DeliveryBoard>(`/projects/${projectId}/delivery/board`),
  generateDelivery: (projectId: string) =>
    request<unknown>(`/projects/${projectId}/delivery/generate`, { method: "POST" }),
  updateDelivery: (
    projectId: string,
    payload: {
      phases?: unknown[];
      milestones?: unknown[];
      wbs?: unknown[];
      dependencies?: unknown[];
      resources?: unknown[];
      risks?: unknown[];
      assumptions?: string[];
      name?: string;
      type?: SolutionComponent["type"];
      status?: "proposed" | "confirmed";
    },
  ) =>
    request<unknown>(`/projects/${projectId}/delivery`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  listDocuments: (projectId: string) =>
    request<
      Array<
        Pick<
          ProjectDocument,
          | "id"
          | "doc_type"
          | "title"
          | "source_type"
          | "verification_status"
          | "missing_facts"
          | "stale"
          | "created_at"
        >
      >
    >(`/projects/${projectId}/documents`),
  generateDocument: (projectId: string, docType: DocumentType) =>
    request<ProjectDocument>(`/projects/${projectId}/documents/generate`, {
      method: "POST",
      body: JSON.stringify({ doc_type: docType }),
    }),
  // Sprint 38: batch document generation runs as a background job.
  generateDocumentsBatch: (projectId: string, docTypes: string[]) =>
    request<JobCreated>(`/projects/${projectId}/documents/generate-batch`, {
      method: "POST",
      body: JSON.stringify({ doc_types: docTypes }),
    }),
  getDocument: (projectId: string, docId: string) =>
    request<ProjectDocument>(`/projects/${projectId}/documents/${docId}`),
  deleteDocument: (projectId: string, docId: string) =>
    request<void>(`/projects/${projectId}/documents/${docId}`, { method: "DELETE" }),
  // Sprint 61: bulk-delete every non-latest version per doc_type.
  purgeOldDocuments: (projectId: string) =>
    request<{ deleted: number; kept: number }>(
      `/projects/${projectId}/documents/purge-old-versions`,
      { method: "POST" },
    ),
  exportDocument: (
    projectId: string,
    docId: string,
    fmt: "md" | "docx" | "pdf" | "pptx",
  ) =>
    requestBlob(
      `/projects/${projectId}/documents/${docId}/export?format=${fmt}`,
    ),

  downloadPackage: (projectId: string) =>
    requestBlob(`/projects/${projectId}/documents/package`),

  listAgentRuns: (projectId: string) =>
    request<AgentRun[]>(`/projects/${projectId}/agent-runs`),
  getAgentRun: (projectId: string, runId: string) =>
    request<AgentRun>(`/projects/${projectId}/agent-runs/${runId}`),
  deleteAgentRun: (projectId: string, runId: string) =>
    request<void>(`/projects/${projectId}/agent-runs/${runId}`, { method: "DELETE" }),
  runRequirementAgent: (projectId: string) =>
    request<unknown[]>(`/projects/${projectId}/agents/requirement/run`, { method: "POST" }),
  /** Sprint 28 A5: streaming requirement agent over SSE.
   *
   *  Sprint 30 阶段 1.2: now same-origin through the /api/* rewrite (proxyTimeout
   *  raised in next.config.ts), and carries the same 401 -> refresh -> retry
   *  contract as every other authenticated call — the previous direct-to-backend
   *  fetch had no refresh path, so an expired access token killed the stream. */
  runRequirementAgentStream: async (
    projectId: string,
    handlers: {
      onStage?: (stage: string, detail?: string) => void;
      onDelta?: (delta: string) => void;
      onResult?: (result: StreamRunResult) => void;
      onError?: (message: string) => void;
    },
    signal?: AbortSignal,
  ): Promise<void> => {
    const path = `/projects/${projectId}/agents/requirement/run/stream`;
    const send = () =>
      fetch(`${BASE}${path}`, { method: "POST", headers: buildHeaders(), signal });

    let res = await send();
    if (res.status === 401) {
      const refreshed = await refreshTokens();
      if (refreshed) {
        res = await send();
      } else {
        clearTokens();
        redirectToLogin();
        throw new Error("登录已过期，请重新登录");
      }
    }
    if (!res.ok) {
      const text = await res.text().catch(() => res.statusText);
      throw new Error(text || `HTTP ${res.status}`);
    }
    if (!res.headers.get("content-type")?.includes("text/event-stream")) {
      throw new Error("服务端未返回流式响应，请重试");
    }
    await readSSE(res, handlers);
  },

  listAdrs: (projectId: string) => request<ArchitectureDecision[]>(`/projects/${projectId}/adrs`),
  generateAdrs: (projectId: string) =>
    request<ArchitectureDecision[]>(`/projects/${projectId}/adrs/generate`, { method: "POST" }),
  getAdr: (projectId: string, adrId: string) =>
    request<ArchitectureDecision>(`/projects/${projectId}/adrs/${adrId}`),
  updateAdr: (projectId: string, adrId: string, patch: Partial<ArchitectureDecision>) =>
    request<ArchitectureDecision>(`/projects/${projectId}/adrs/${adrId}`, {
      method: "PUT",
      body: JSON.stringify(patch),
    }),
  acceptAdr: (projectId: string, adrId: string) =>
    request<ArchitectureDecision>(`/projects/${projectId}/adrs/${adrId}/accept`, { method: "POST" }),
  deleteAdr: (projectId: string, adrId: string) =>
    request<void>(`/projects/${projectId}/adrs/${adrId}`, { method: "DELETE" }),
  getTraceability: (projectId: string) =>
    request<TraceabilityResponse>(`/projects/${projectId}/traceability`),
  listEvaluationFixtures: (projectId: string) =>
    request<string[]>(`/projects/${projectId}/agents/evaluation-fixtures`),
  evaluateAgents: (projectId: string, fixture: string) =>
    request<AgentEvaluation>(`/projects/${projectId}/agents/evaluate`, {
      method: "POST",
      body: JSON.stringify({ fixture }),
    }),
};
