import { describe, it, expect } from "vitest";
import { WORKSPACE_MODULES } from "./workspace-navigation";

const GROUP_ORDER = ["总览", "需求分析", "方案设计", "验证交付", "执行记录"];

describe("WORKSPACE_MODULES 注册表", () => {
  it("17 个模块，key 与 label 均唯一", () => {
    expect(WORKSPACE_MODULES).toHaveLength(17);
    expect(new Set(WORKSPACE_MODULES.map((m) => m.key)).size).toBe(17);
    expect(new Set(WORKSPACE_MODULES.map((m) => m.label)).size).toBe(17);
  });

  it("分组固定为 5 组，且顺序即侧栏展示顺序", () => {
    const groups = [...new Set(WORKSPACE_MODULES.map((m) => m.group))];
    expect(groups).toEqual(GROUP_ORDER);
  });

  it("组名与其下模块名不重名（一级/二级不得同名，否则层级读不出来）", () => {
    for (const group of new Set(WORKSPACE_MODULES.map((m) => m.group))) {
      const labels = WORKSPACE_MODULES.filter((m) => m.group === group).map((m) => m.label);
      expect(labels).not.toContain(group);
    }
  });

  it("每个分组下至少 1 个模块，无空组", () => {
    for (const group of new Set(WORKSPACE_MODULES.map((m) => m.group))) {
      expect(WORKSPACE_MODULES.filter((m) => m.group === group).length).toBeGreaterThan(0);
    }
  });
});
