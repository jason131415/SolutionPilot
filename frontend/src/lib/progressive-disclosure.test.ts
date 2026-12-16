import { describe, expect, it } from "vitest";
import {
  ADVANCED_MODULES,
  PRIMARY_MODULES,
  WORKSPACE_MODULES,
  parseWorkspaceLocation,
  workspaceHref,
} from "./workspace-navigation";

describe("RC4-C 渐进披露（Beta 默认导航）", () => {
  it("不删除任何专业模块：17 个模块全部保留，key/label 唯一", () => {
    expect(WORKSPACE_MODULES).toHaveLength(17);
    expect(new Set(WORKSPACE_MODULES.map(m => m.key)).size).toBe(17);
    expect(new Set(WORKSPACE_MODULES.map(m => m.label)).size).toBe(17);
  });

  it("默认优先暴露 12 个售前全流程主路径模块", () => {
    expect(PRIMARY_MODULES.map(m => m.key)).toEqual([
      "start",
      "overview",
      "inputs",
      "requirements",
      "clarification",
      "solution",
      "architecture",
      "ai-design",
      "review",
      "poc",
      "delivery",
      "documents",
    ]);
  });

  it("其余 5 个治理与审计模块收进更多工具，一个不少", () => {
    expect(ADVANCED_MODULES.map(m => m.key).sort()).toEqual(
      [
        "health",
        "changes",
        "risks",
        "adrs",
        "agents",
      ].sort(),
    );
  });

  it("deep link 不破坏：直达 Advanced 模块仍解析到该模块", () => {
    for (const key of ADVANCED_MODULES.map(m => m.key)) {
      const { tab } = parseWorkspaceLocation(new URLSearchParams({ tab: key }));
      expect(tab).toBe(key);
    }
  });

  it("主路径 deep link 行为不变", () => {
    for (const key of PRIMARY_MODULES.map(m => m.key)) {
      const { tab } = parseWorkspaceLocation(new URLSearchParams({ tab: key }));
      expect(tab).toBe(key);
    }
  });

  it("workflow 深链（开始工作·运行与审核）保持可用", () => {
    const { tab, step } = parseWorkspaceLocation(
      new URLSearchParams({ tab: "start", step: "workflow" }),
    );
    expect(tab).toBe("start");
    expect(step).toBe("workflow");
    expect(workspaceHref("p1", "start", "workflow")).toContain("step=workflow");
  });

  it("未知 tab 仍回退到开始工作", () => {
    const { tab } = parseWorkspaceLocation(new URLSearchParams({ tab: "nope" }));
    expect(tab).toBe("start");
  });
});
