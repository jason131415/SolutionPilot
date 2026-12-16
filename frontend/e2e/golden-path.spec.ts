/**
 * RC2 Golden Path — the single most valuable user value chain, end to end:
 *
 *   Login → Dashboard → Create Project → Upload Customer Input →
 *   AI Requirement Analysis → Solution Design → Document Generation → Verify
 *
 * Design rules (RC2 spec 三/七):
 * - Split into small, individually diagnosable tests (GP-01..GP-06), not one
 *   long brittle script; serial mode keeps the shared project state in order.
 * - No fixed sleeps / waitForTimeout; wait on explicit states (rows, codes,
 *   document entries) with Playwright auto-waiting.
 * - Deterministic locators: getByRole / getByLabel / getByText — no reliance
 *   on DOM index, random content or AI long-text.
 * - Backend runs with LLM_PROVIDER=fake (deterministic fake LLM), so every
 *   AI step is reproducible and network-free.
 */
import { expect, test } from "@playwright/test";
import path from "node:path";

import {
  cleanupGpFixture,
  GP_DISPLAY_NAME,
  GP_USER_EMAIL,
  GP_USER_PASSWORD,
  gpProjectName,
} from "./gp-fixtures";

const STAMP = Date.now().toString(36);
const PROJECT_NAME = gpProjectName(STAMP);
const INPUT_FILE = path.join(__dirname, "fixtures", "customer-input.md");

test.describe.configure({ mode: "serial" });

test.describe("Golden Path", () => {
  let projectId = "";

  test.afterAll(() => {
    // Zero residue: remove the project and the fixture account from the
    // isolated test database.
    cleanupGpFixture(STAMP);
  });

  test("GP-01 Authentication: real UI login reaches the dashboard and shows the user", async ({
    page,
  }) => {
    await page.goto("/login");
    await page.getByLabel("邮箱", { exact: true }).fill(GP_USER_EMAIL);
    await page.getByLabel("密码", { exact: true }).fill(GP_USER_PASSWORD);
    await page.getByRole("button", { name: "登录工作空间" }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: "工作台", level: 1 })).toBeVisible();
    // The current user is visible in the sidebar account area.
    await expect(page.getByText(GP_DISPLAY_NAME, { exact: true })).toBeVisible();
  });

  test("GP-02 Project Creation: create, list and open the project", async ({ page }) => {
    await page.goto("/projects");
    await page.getByRole("button", { name: "新建项目" }).click();

    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("名称 *").fill(PROJECT_NAME);
    await dialog.getByRole("button", { name: "创建项目" }).click();

    // Creating a project automatically navigates into its workspace.
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]{36}/);
    await expect(page.getByRole("heading", { name: PROJECT_NAME, level: 1 })).toBeVisible();
    const match = page.url().match(/\/projects\/([0-9a-f-]{36})/);
    if (!match) throw new Error(`could not parse project id from ${page.url()}`);
    projectId = match[1];
  });

  test("GP-03 Customer Input: upload a deterministic fixture file", async ({ page }) => {
    expect(projectId, "GP-02 must run first").not.toBe("");
    await page.goto(`/projects/${projectId}?tab=inputs`);

    // The matrix importer also has a file input. Follow the customer's upload
    // button so this document cannot be submitted to the matrix endpoint.
    const fileChooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "上传文件" }).click();
    await (await fileChooser).setFiles(INPUT_FILE);

    // Uploaded input appears in the material list. Exact match is required:
    // after upload the page also shows the success toast
    // "已上传并解析 customer-input.md", and the card title is the stem
    // ("customer-input"); only the file-name span renders exactly
    // "customer-input.md", so exact: true is the unique, stable selector.
    await expect(page.getByText("customer-input.md", { exact: true })).toBeVisible();
  });

  test("GP-04 Requirement Analysis: extract requirements from the customer input", async ({
    page,
  }) => {
    expect(projectId, "GP-02 must run first").not.toBe("");
    await page.goto(`/projects/${projectId}?tab=requirements`);

    await page.getByRole("button", { name: "从材料提取需求" }).click();

    // The review panel renders code and title in separate spans inside the row summary.
    await expect(page.getByText("RQ-001", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("多仓库库存管理", { exact: false }).first()).toBeVisible();
  });

  test("GP-05 Solution Design: generate the blueprint from the requirements", async ({
    page,
  }) => {
    expect(projectId, "GP-02 must run first").not.toBe("");
    await page.goto(`/projects/${projectId}?tab=solution`);

    await page.getByRole("button", { name: "生成方案蓝图" }).click();

    // Blueprint auto-refreshes once the background job completes and displays
    // the deterministic fake solution's business goal and first component.
    await expect(page.getByText("提供轻量级、可扩展的库存管理系统", { exact: false })).toBeVisible({ timeout: 30000 });
    await expect(page.getByText("库存服务", { exact: false }).first()).toBeVisible();
  });

  test("GP-06 Document Generation: generate and view a core document", async ({ page }) => {
    expect(projectId, "GP-02 must run first").not.toBe("");
    await page.goto(`/projects/${projectId}?tab=documents`);

    await page.getByRole("button", { name: "生成文档" }).click();
    await page.getByRole("menuitem", { name: "需求分析报告" }).click();

    // A draft-state confirmation dialog appears only when data is unconfirmed;
    // a brand-new project skips it. Handle both without a fixed sleep.
    const continueButton = page.getByRole("button", { name: "继续", exact: true });
    await continueButton.waitFor({ state: "visible", timeout: 5000 }).catch(() => {});
    if (await continueButton.isVisible()) {
      await continueButton.click();
    }

    // The generated document appears in the center list and its preview opens
    // with the title (list row + preview header + markdown body may all match).
    await expect(
      page.getByText("库存管理系统需求分析报告", { exact: false }).first(),
    ).toBeVisible();
  });
});
