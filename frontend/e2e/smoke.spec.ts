/**
 * UI 回归网（P2-25）——把历轮 CDP 手工验收的高频断言固化为 Playwright E2E。
 * 依赖 live 栈（127.0.0.1:3101）；自建夹具、结束时零残留清理。
 */
import { expect, test } from "@playwright/test";
import { makeFixture, removeFixture, type Ctx } from "./helpers";

let ctx: Ctx;

test.beforeAll(async ({ request }) => {
  ctx = await makeFixture(request);
});

test.afterAll(async () => {
  if (ctx) removeFixture(ctx.stamp);
});

async function loginAs(page: import("@playwright/test").Page, email: string, password: string) {
  await page.goto("/login");
  const inputs = page.locator("input");
  await inputs.nth(0).fill(email);
  await inputs.nth(1).fill(password);
  await page.locator('button[type="submit"], button:has-text("登录")').first().click();
  await page.waitForLoadState("networkidle");
}

test.describe("认证（F01，源自 S52/S57 验收）", () => {
  test("失败登录：中文反馈 + 输入保留", async ({ page }) => {
    await page.goto("/login");
    const inputs = page.locator("input");
    await inputs.nth(0).fill(ctx.owner.email);
    await inputs.nth(1).fill("definitely-wrong-pass");
    await page.locator('button[type="submit"], button:has-text("登录")').first().click();
    await expect(page.getByText("邮箱或密码不正确")).toBeVisible();
    await expect(inputs.nth(0)).not.toHaveValue("");
  });

  test("成功登录进入工作台，账户菜单可登出", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await expect(page.locator("nav").first()).toBeVisible();
    await page.locator(`button:has-text("${ctx.owner.email}")`).first().click();
    await page.locator('[role="menuitem"]:has-text("退出"), [role="menuitem"]:has-text("登出")').first().click();
    await expect(page).toHaveURL(/\/login|\/$/);
  });
});

test.describe("导航与生命周期（F12，源自 S54/S57）", () => {
  test.beforeEach(async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}`);
  });

  test("统一导航 17 模块且无重复", async ({ page }) => {
    const links = page.locator('nav[aria-label="工作区"] a[href*="tab="]');
    await expect(links).toHaveCount(17);
    const hrefs = await links.evaluateAll((els) =>
      els.map((e) => (e as HTMLAnchorElement).href.match(/tab=([a-z-]+)/)?.[1]),
    );
    expect(new Set(hrefs).size).toBe(17);
  });

  test("深链直开 + 刷新保持", async ({ page }) => {
    await page.goto(`/projects/${ctx.projectId}?tab=documents`);
    await expect(page).toHaveURL(new RegExp(`tab=documents`));
    await expect(page.getByRole("button", { name: "生成文档", exact: true })).toBeVisible();
    await page.reload();
    await expect(page).toHaveURL(new RegExp(`tab=documents`));
  });
});

test.describe("编辑保护（S3 冻结契约，源自 S54/S55）", () => {
  test("答复有修改时切页签 → 未保存保护弹窗，放弃后放行", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}?tab=clarification`);
    await expect(page.getByText("待答复")).toBeVisible();
    await page.locator('button:has-text("答复")').first().click();
    const ta = page.locator('[role="dialog"] textarea');
    await expect(ta).toBeVisible();
    await ta.fill("跨店通兑需要，二期上线。");
    // guard 会在点击瞬间弹遮罩并 preventDefault——物理 click 会因遮罩截获重试卡死，用程序化 click
    await page.locator('nav[aria-label="工作区"] a[href*="tab=risks"]').dispatchEvent("click");
    const guard = page.locator('[role="alertdialog"]:has-text("离开当前内容")');
    await expect(guard).toBeVisible();
    await guard.locator('button:has-text("放弃修改并离开")').click();
    await expect(page).toHaveURL(new RegExp(`tab=risks`));
  });
});

test.describe("材料筛选（S4 FilterBar，源自 S55）", () => {
  test("搜索过滤计数与空态", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}?tab=inputs`);
    await expect(page.getByLabel(/搜索/)).toBeVisible();
    await page.getByLabel(/搜索/).fill("售前记录");
    await expect(page.getByText("1 / 2 条")).toBeVisible();
    await page.getByLabel(/搜索/).fill("zzz-no-match");
    await expect(page.getByText("没有匹配的结果")).toBeVisible();
    await page.locator('button:has-text("清除")').first().click();
    await expect(page.getByText("2 / 2 条")).toBeVisible();
  });
});

test.describe("权限（S6-03，源自 S57）", () => {
  test("viewer：生成文档禁用 + title 权限提示；导出禁用", async ({ page }) => {
    await loginAs(page, ctx.viewer.email, ctx.viewer.password);
    await page.goto(`/projects/${ctx.projectId}?tab=documents`);
    const genBtn = page.locator('button:has-text("生成文档")').first();
    await expect(genBtn).toBeDisabled();
    await expect(genBtn).toHaveAttribute("title", "需要项目编辑权限");
    const zip = page.locator('button:has-text("打包全部交付")');
    await expect(zip).toBeDisabled();
  });

  test("owner：生成菜单含 8 类并可展开", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}?tab=documents`);
    await page.locator('button:has-text("生成文档")').first().click();
    await expect(page.locator('[role="menuitem"]')).toHaveCount(8);
  });
});

test.describe("文档导出（F11，源自 S56）", () => {
  test("owner 导出 md 触发真实下载且非空", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}?tab=documents`);
    // 选中目录第一项，预览出现后导出
    await page.locator('li [class*="cursor-pointer"]').first().click();
    await expect(page.locator("pre").first()).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.locator('button:has-text(".md")').first().click(),
    ]);
    const path = await download.path();
    expect(path).toBeTruthy();
    const fs = await import("node:fs");
    const size = fs.statSync(path!).size;
    expect(size).toBeGreaterThan(100);
  });
});

test.describe("概览布局（源自用户反馈：两列底部不对齐）", () => {
  test("左右两列底部对齐，右列末卡不悬空", async ({ page }) => {
    await loginAs(page, ctx.owner.email, ctx.owner.password);
    await page.goto(`/projects/${ctx.projectId}?tab=overview`);
    const grid = page
      .locator("section")
      .filter({ hasText: "项目信息" })
      .filter({ hasText: "最近动态" })
      .first();
    const left = await grid.locator("> *").nth(0).boundingBox();
    const lastCard = await grid
      .locator("> *")
      .nth(1)
      .locator("> *")
      .last()
      .locator("> *")
      .first()
      .boundingBox();
    expect(left).toBeTruthy();
    expect(lastCard).toBeTruthy();
    const leftBottom = left!.y + left!.height;
    const cardBottom = lastCard!.y + lastCard!.height;
    expect(Math.abs(leftBottom - cardBottom)).toBeLessThanOrEqual(2);
  });
});
