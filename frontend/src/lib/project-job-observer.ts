import type { JobCreated, JobRead } from "./types";
export const PROJECT_JOB_TYPES = ["workflow_run", "workflow_gated", "documents_generate", "solution_generate"] as const;
export type ProjectJobType = typeof PROJECT_JOB_TYPES[number];
export const jobIsActive = (job: JobRead) => job.status === "pending" || job.status === "running";
type Transport = { listJobs(id: string): Promise<JobRead[]>; getJob(project: string, id: string): Promise<JobRead> };
type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;
export interface JobSnapshot { jobs: JobRead[]; ready: boolean; error: string | null; submitting: ProjectJobType[]; revision: number }

/** 项目作用域的只读观察器。写操作仅由 execute 的显式调用启动，不自动重试。 */
export class ProjectJobObserver {
  private snapshot: JobSnapshot = { jobs: [], ready: false, error: null, submitting: [], revision: 0 };
  private listeners = new Set<() => void>();
  private references = new Set<string>();
  private locks = new Set<ProjectJobType>();
  private generation = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private inFlight = false;
  private failures = 0;
  private alive = false;
  private storage?: Storage;
  constructor(readonly projectId: string, readonly scope: string, private api: Transport, private hidden: () => boolean = () => false) {}
  getSnapshot = () => this.snapshot;
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  private publish(update: Partial<JobSnapshot>) { this.snapshot = { ...this.snapshot, ...update }; this.listeners.forEach(fn => fn()); }
  private accept(job: JobRead) { return job.project_id === this.projectId && PROJECT_JOB_TYPES.some(type => type === job.job_type); }
  private persist() {
    try { this.storage?.setItem(this.scope, JSON.stringify([...this.references].slice(-30))); } catch { /* 浏览器拒绝存储时仍可观察服务端 */ }
  }
  start(storage?: Storage) {
    this.alive = true; this.generation++; this.inFlight = false; this.storage = storage;
    try {
      const ids: unknown = JSON.parse(storage?.getItem(this.scope) ?? "[]");
      if (Array.isArray(ids)) ids.filter((id): id is string => typeof id === "string" && /^[a-z0-9-]{1,128}$/i.test(id)).slice(-30).forEach(id => this.references.add(id));
    } catch { /* 无效引用不作为业务状态 */ }
    void this.refresh(true);
  }
  stop() { this.alive = false; this.generation++; clearTimeout(this.timer); }
  forget() { this.stop(); this.references.clear(); try { this.storage?.removeItem(this.scope); } catch { /* 已清理或不可用 */ } this.storage = undefined; }
  retry = () => { this.failures = 0; void this.refresh(true); };
  private schedule() {
    clearTimeout(this.timer);
    if (this.alive && this.failures < 3 && (!this.snapshot.ready || this.references.size || this.snapshot.jobs.some(jobIsActive))) {
      this.timer = setTimeout(() => void this.refresh(!this.snapshot.ready), this.hidden() ? 10_000 : 2_000);
    }
  }
  async refresh(discover = false) {
    if (!this.alive || this.inFlight) return;
    this.inFlight = true;
    clearTimeout(this.timer);
    const generation = this.generation;
    try {
      const byId = new Map(this.snapshot.jobs.map(job => [job.id, job]));
      const ids = new Set([...this.references, ...this.snapshot.jobs.filter(jobIsActive).map(job => job.id)]);
      // 已知 ID 优先，避免近期列表截断导致遗失任务；查询串行，不重叠。
      for (const id of ids) {
        try {
          const job = await this.api.getJob(this.projectId, id);
          if (this.accept(job)) byId.set(job.id, job); else { this.references.delete(id); byId.delete(id); }
        } catch (error) {
          if (error && typeof error === "object" && "status" in error && error.status === 404) { this.references.delete(id); byId.delete(id); }
          else throw error;
        }
      }
      if (discover) for (const job of await this.api.listJobs(this.projectId)) if (this.accept(job)) byId.set(job.id, job);
      if (!this.alive || generation !== this.generation) return;
      const jobs = [...byId.values()].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? "") || b.id.localeCompare(a.id));
      let revision = this.snapshot.revision;
      for (const job of jobs) {
        if (jobIsActive(job)) this.references.add(job.id);
        else {
          if (this.references.has(job.id) || this.snapshot.jobs.some(old => old.id === job.id && jobIsActive(old))) revision++;
          this.references.delete(job.id);
        }
      }
      this.persist(); this.failures = 0;
      this.publish({ jobs, ready: true, error: null, revision });
    } catch (error) {
      if (!this.alive || generation !== this.generation) return;
      this.failures++;
      this.publish({ error: `${this.failures >= 3 ? "暂时无法同步，自动检查已暂停" : "正在恢复任务同步"}：${error instanceof Error ? error.message : "请求失败"}` });
    } finally {
      if (generation === this.generation) { this.inFlight = false; this.schedule(); }
    }
  }
  async execute(type: ProjectJobType, start: () => Promise<JobCreated>) {
    const workflow = type !== "documents_generate";
    const conflicts = (other: string) => workflow ? other === "workflow_run" || other === "workflow_gated" : other === type;
    if (!this.alive || !this.snapshot.ready || this.snapshot.error) throw new Error("请先恢复任务状态，再启动新的任务");
    if ([...this.locks].some(conflicts) || this.snapshot.jobs.some(job => conflicts(job.job_type) && jobIsActive(job))) throw new Error("同类任务仍在运行，请等待完成");
    this.locks.add(type); this.publish({ submitting: [...this.locks] });
    const generation = this.generation;
    try {
      const created = await start();
      // 请求飞行中离开项目仍保存最小引用，返回时按 ID 恢复。
      if (created.job_id) { this.references.add(created.job_id); this.persist(); }
      if (this.alive && generation === this.generation) {
        if (created.job_id) this.publish({ jobs: [{ id: created.job_id, project_id: this.projectId, job_type: type, status: created.status, progress: 0, message: "任务已提交", error: null, result: null, created_at: new Date().toISOString(), updated_at: null }, ...this.snapshot.jobs.filter(job => job.id !== created.job_id)] });
        await this.refresh(true); this.schedule();
      }
      return created;
    } finally { this.locks.delete(type); if (this.alive && generation === this.generation) this.publish({ submitting: [...this.locks] }); }
  }
}
