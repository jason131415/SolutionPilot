/**
 * RC2 Golden Path setup: log in ONCE through the real login UI and save the
 * authenticated session for reuse by the Golden Path tests (storageState).
 *
 * This keeps GP-02..GP-06 from repeating the login dance while GP-01 still
 * exercises the login page end to end.
 */
import { test as setup, expect } from "@playwright/test";

import {
  GP_STATE_PATH,
  GP_USER_EMAIL,
  GP_USER_PASSWORD,
  ensureGpUser,
} from "./gp-fixtures";

setup("authenticate golden-path fixture user", async ({ page, request }) => {
  await ensureGpUser(request);

  await page.goto("/login");
  await page.getByLabel("邮箱", { exact: true }).fill(GP_USER_EMAIL);
  await page.getByLabel("密码", { exact: true }).fill(GP_USER_PASSWORD);
  await page.getByRole("button", { name: "登录工作空间" }).click();

  // Successful login lands on the dashboard (工作台).
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "工作台", level: 1 })).toBeVisible();

  await page.context().storageState({ path: GP_STATE_PATH });
});
