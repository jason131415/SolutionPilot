import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import ts from "typescript";
async function load(name) {
  const source = fs.readFileSync(new URL(`../src/lib/${name}.ts`, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } });
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);
}
const nav = await load("workspace-navigation");
const { ApiError, parseApiError, apiErrorCategory } = await load("api-error");
const { ProjectJobObserver } = await load("project-job-observer");
const { authErrorMessage } = await load("auth-error-message");
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const job = (id, status = "running", type = "workflow_run", project = "p") => ({ id, project_id: project, job_type: type, status, progress: 20, message: null, error: null, result: null, created_at: "2026-09-14", updated_at: null });
const storage = () => { const values = new Map(); return { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }; };

test("17 个独立入口，非法参数归一且历史定位可往返", () => {
  assert.equal(new Set(nav.WORKSPACE_MODULES.map(m => m.key)).size, 17);
  const normalized = nav.normalizeWorkspaceQuery(new URLSearchParams("tab=bogus&step=bad&focus=x&kind=requirement&custom=1"));
  assert.equal(normalized.toString(), "tab=start&step=inputs&custom=1");
  const url = new URL(nav.workspaceHref("p", "requirements", undefined, "requirement", "r-1"), "http://local");
  assert.deepEqual(nav.parseWorkspaceLocation(url.searchParams), { tab: "requirements", step: "inputs", kind: "requirement", focus: "r-1" });
  assert.equal(nav.normalizeWorkspaceQuery(url.searchParams).toString(), url.searchParams.toString());
  assert.equal(nav.parseWorkspaceLocation(new URLSearchParams("tab=start&step=documents")).step, "documents");
});
test("错误保留原 message 和结构化状态、Retry-After 及422明细", async () => {
  for (const [status, category] of [[403,"forbidden"],[404,"not-found"],[429,"rate-limit"],[503,"server"]]) {
    const error = await parseApiError(new Response(JSON.stringify({ detail: "original" }), { status, headers: { "Retry-After": "5" } }));
    assert.ok(error instanceof Error); assert.ok(error instanceof ApiError); assert.equal(error.message, "original"); assert.equal(apiErrorCategory(error), category); assert.equal(error.retryAfter, "5");
  }
  const detail = [{ loc: ["body", "email"], msg: "unsupported email", type: "value_error" }];
  const error = await parseApiError(new Response(JSON.stringify({ detail }), { status: 422 }));
  assert.deepEqual(error.detail, detail); assert.equal(error.message, JSON.stringify(detail));
  assert.equal((await parseApiError(new Response("bad gateway", { status: 502 }))).message, "HTTP 502");
  assert.equal(authErrorMessage(error), "邮箱格式不受支持，请检查邮箱地址。");
  assert.equal(authErrorMessage(new ApiError("arbitrary",503)),"服务暂时不可用，请稍后重试。");
});
test("先恢复作用域内已知ID，再查列表；拒绝串项目和其他任务类型", async () => {
  const saved = storage(); saved.setItem("scope", JSON.stringify(["known"]));
  const calls = [];
  const observer = new ProjectJobObserver("p", "scope", { getJob: async (_,id) => { calls.push(id); return job(id,"completed"); }, listJobs: async () => { calls.push("list"); return [job("foreign","running","workflow_run","other"),job("other-type","running","other"),job("gated","running","workflow_gated")]; } });
  observer.start(saved); await tick();
  assert.deepEqual(calls, ["known","list"]); assert.equal(observer.getSnapshot().ready,true);
  assert.deepEqual(observer.getSnapshot().jobs.map(j=>j.id).sort(),["gated","known"]);
  assert.deepEqual(JSON.parse(saved.getItem("scope")),["gated"]); observer.stop();
});
test("首次恢复期间拒绝启动，飞行中的启动及活跃工作流互斥", async () => {
  let finish; let writes=0;
  const observer = new ProjectJobObserver("p","scope",{ listJobs: async()=>[], getJob: async(_,id)=>job(id) });
  const start=()=>{writes++; return new Promise(resolve=>{finish=resolve;});};
  observer.start(storage()); await assert.rejects(observer.execute("workflow_run",start)); await tick();
  const first=observer.execute("workflow_run",start);
  await assert.rejects(observer.execute("workflow_gated",start)); assert.equal(writes,1);
  finish({job_id:"new",status:"pending"}); await first;
  await assert.rejects(observer.execute("workflow_run",start)); assert.equal(writes,1); observer.stop();
});
test("连续三次同步失败暂停，手动恢复不会重发启动请求", async () => {
  let broken=true; let reads=0;
  const observer=new ProjectJobObserver("p","scope",{listJobs:async()=>{reads++;if(broken)throw Error("offline");return [];},getJob:async()=>job("j")});
  observer.start(storage()); await tick(); await observer.refresh(true); await observer.refresh(true);
  assert.match(observer.getSnapshot().error,/已暂停/); assert.equal(reads,3);
  broken=false; observer.retry(); await tick(); assert.equal(observer.getSnapshot().ready,true); assert.equal(observer.getSnapshot().error,null); observer.stop();
});
test("离开后不发布旧响应；飞行中POST返回只保存作用域引用", async () => {
  let finish; const saved=storage();
  const observer=new ProjectJobObserver("p","scope",{listJobs:async()=>[],getJob:async(_,id)=>job(id)});
  observer.start(saved); await tick();
  const pending=observer.execute("documents_generate",()=>new Promise(resolve=>{finish=resolve;}));
  observer.stop(); finish({job_id:"late",status:"pending"}); await pending;
  assert.deepEqual(JSON.parse(saved.getItem("scope")),["late"]); assert.equal(observer.getSnapshot().jobs.length,0);
});
test("advance completed空ID分支不查询空jobs路径，404已知引用安全移除", async () => {
  const saved=storage();saved.setItem("scope",JSON.stringify(["gone"]));let queries=0;
  const observer=new ProjectJobObserver("p","scope",{listJobs:async()=>[],getJob:async()=>{queries++;throw Object.assign(Error("not found"),{status:404});}});
  observer.start(saved);await tick();assert.deepEqual(JSON.parse(saved.getItem("scope")),[]);
  await observer.execute("workflow_gated",async()=>({job_id:"",status:"completed"})); assert.equal(queries,1);observer.stop();
});
test("退出登录后，迟到的启动响应不能重新写入任务引用", async () => {
  let finish; const saved=storage();
  const observer=new ProjectJobObserver("p","scope",{listJobs:async()=>[],getJob:async(_,id)=>job(id)});
  observer.start(saved); await tick();
  const pending=observer.execute("workflow_run",()=>new Promise(resolve=>{finish=resolve;}));
  observer.forget(); finish({job_id:"late",status:"pending"}); await pending;
  assert.equal(saved.getItem("scope"),null);
});
