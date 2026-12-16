import { defineConfig, devices } from "@playwright/test";

import { GP_STATE_PATH } from "./e2e/gp-fixtures";

/**
 * UI 回归网（P2-25）+ RC2 Golden Path。
 *
 * 运行：
 *   cd frontend && npx playwright test            # 全部（setup + smoke + golden-path）
 *   npx playwright test --project=golden-path     # RC2 Golden Path（CI 用）
 *
 * 环境变量（RC2）：
 *   E2E_BASE_URL   默认 http://localhost:3101（docker-compose live 栈）；CI / 本地
 *                  E2E 栈在 :3000 时覆盖为 http://localhost:3000。
 *   E2E_CHANNEL    默认不设 = Playwright 自带 Chromium（RC2 要求）；本机有 Edge 的
 *                  开发者可设 msedge 复用系统浏览器。
 *
 * 浏览器：默认 bundled Chromium。每个 headless 测试在独立 context 中运行；
 * golden-path 复用 setup 项目登录一次保存的 storageState。
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3101";
const channel = process.env.E2E_CHANNEL; // unset => bundled Chromium

const desktop = {
  ...devices["Desktop Chrome"],
  viewport: { width: 1440, height: 1000 },
};

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["html", { open: "never" }],
  ],
  use: {
    baseURL,
    headless: true,
    viewport: { width: 1440, height: 1000 },
    ignoreHTTPSErrors: true,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    video: "off",
    ...(channel ? { channel } : {}),
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/, use: desktop },
    { name: "smoke", testMatch: /smoke\.spec\.ts/, use: desktop },
    {
      name: "golden-path",
      testMatch: /golden-path\.spec\.ts/,
      use: { ...desktop, storageState: GP_STATE_PATH },
      dependencies: ["setup"],
    },
  ],
  outputDir: "test-results/",
});
