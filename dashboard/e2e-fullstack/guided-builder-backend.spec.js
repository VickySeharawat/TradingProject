import { expect, test } from "@playwright/test";

test("strategy studio loads real backend state and remains fail-closed", async ({ page, request }) => {
  const healthResponse = await request.get("http://127.0.0.1:8766/health");
  expect(healthResponse.ok()).toBeTruthy();

  const builderResponse = await request.get("http://127.0.0.1:8766/strategy-builder");
  expect(builderResponse.ok()).toBeTruthy();
  const builder = await builderResponse.json();
  expect(builder.name).toBeTruthy();

  const liveGuardResponse = await request.get("http://127.0.0.1:8766/live-guard");
  expect(liveGuardResponse.ok()).toBeTruthy();
  const liveGuard = await liveGuardResponse.json();
  expect(liveGuard.live_available).toBe(false);
  expect(liveGuard.global_live_switch).toBe(false);

  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/");
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();

  await expect(page.getByLabel("Strategy name")).toHaveValue(builder.name);
  await expect(page.getByText("Paper only", { exact: true }).first()).toBeVisible();
  await expect(page.getByLabel("Builder steps").getByRole("tab", { name: /Basics$/ })).toBeVisible();
  await page.getByLabel("Builder steps").getByRole("tab", { name: /Review$/ }).click();
  await expect(page.getByText("Strategy checks", { exact: true })).toBeVisible();
  await expect(page.getByText("LOCKED", { exact: true })).toBeVisible();

  const previewRequest = page.waitForResponse((response) =>
    response.url().endsWith("/strategy-builder/preview")
      && response.request().method() === "POST"
      && response.ok()
  );
  await page.getByRole("button", { name: "1. Preview market", exact: true }).click();
  await previewRequest;
  await expect(page.getByText("LOCKED", { exact: true })).toBeVisible();

  const dimensions = await page.evaluate(() => ({
    h: document.documentElement.scrollHeight,
    ch: document.documentElement.clientHeight,
    w: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }));
  expect(dimensions.h).toBe(dimensions.ch);
  expect(dimensions.w).toBe(dimensions.cw);

  await page.screenshot({ path: "../test-artifacts/screenshots/strategy-studio-real-backend.png" });
});
