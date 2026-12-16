"use client";
import { Suspense, useEffect, useState } from "react";
import { ProductStateFixture } from "./product-state-fixture";
import { CreateProjectDialog } from "../src/components/project/create-project-dialog";
import { ProjectTable } from "../src/components/project/project-table";
import { TemplateSection } from "../src/components/project/template-section";
import { ProjectsDirectory } from "../src/components/project/projects-directory";
import { Button } from "../src/components/ui/button";
import { api } from "../src/lib/api";
import type { ProjectRow } from "../src/lib/project-list";

const original = { ...api };
const fixtureProject: ProjectRow = {
  id: "ui-s2-test-only", name: "只读测试项目：" + "长名称布局验证".repeat(12), customer: "客户名称".repeat(12), industry: "测试行业",
  background: null, goals: null, stage: "discovery", status: "active", source_template_id: null, brand_color: null,
  created_at: "2026-09-14T00:00:00Z", updated_at: "2026-09-14T00:00:00Z", my_role: "viewer",
  confirmed_requirements: 0, total_requirements: 0, open_clarifications: 0, critical_risks: 0, latest_review_score: null,
  components: 0, adrs: 0, documents: 0, agent_runs: 0, has_poc: false, has_delivery: false,
};
function installFixtureResponses(onCreate: () => void) {
    Object.assign(api, original);
    api.createProject = async () => { onCreate(); await new Promise(resolve => setTimeout(resolve, 1800)); throw new Error("测试响应：创建失败，输入应当保留"); };
    api.updateProject = async () => { throw new Error("测试宿主禁止写入"); };
    api.deleteProject = async () => { throw new Error("测试宿主禁止写入"); };
    api.deleteTemplate = async () => { throw new Error("测试宿主禁止写入"); };
    api.instantiateTemplate = async () => { throw new Error("测试宿主禁止写入"); };
    api.listTemplates = async () => { throw new Error("测试响应：模板加载失败"); };
    api.getDashboard = async () => { throw new Error("测试响应：工作台加载失败"); };
    api.listProjects = async () => [];
    return () => { Object.assign(api, original); };
}

/** 仅在临时开发宿主挂载。所有写入均替换为拒绝，不接触业务库。 */
export default function UiS2Fixture() {
  const [mode, setMode] = useState("states");
  const [revision, setRevision] = useState(0);
  const [calls, setCalls] = useState(0);
  useEffect(() => installFixtureResponses(() => setCalls(v => v + 1)), [revision]);
  function prepare(next: string) {
    setCalls(0); setMode(next); setRevision(v => v + 1);
  }
  return <div><div className="border-b bg-card p-4"><h1>隔离验收宿主（模拟响应，不是业务数据）</h1><div className="my-3 flex flex-wrap gap-2">{[["states","公共状态"],["form","创建失败"],["readonly","只读长文本"],["templates","模板错误"],["directory","目录错误"]].map(([key,label]) => <Button key={key} variant="outline" onClick={() => prepare(key)}>{label}</Button>)}</div><p role="status">创建请求次数 {calls}</p></div>
    <div key={revision} className="p-4">{mode === "states" ? <ProductStateFixture /> : mode === "form" ? <CreateProjectDialog onCreated={() => {}} /> : mode === "readonly" ? <ProjectTable projects={[fixtureProject]} onChanged={() => {}} /> : mode === "templates" ? <TemplateSection onCreated={() => {}} /> : <Suspense><ProjectsDirectory /></Suspense>}</div>
  </div>;
}
