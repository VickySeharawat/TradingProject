import { expect, test } from "@playwright/test";

async function assertNoScroll(page) {
  const audit = await page.evaluate(() => {
    const structural = [".ws-main", ".nse-tab-body", ".decision-body", ".positions-body"];
    const overflow = structural.flatMap((selector) => [...document.querySelectorAll(selector)].flatMap((element) => {
      const vertical = element.scrollHeight - element.clientHeight;
      const horizontal = element.scrollWidth - element.clientWidth;
      return vertical > 2 || horizontal > 2 ? [{ selector, vertical, horizontal }] : [];
    }));
    const clipped = [...document.querySelectorAll("button, input, select, textarea, [role='tab']")].filter((element) => {
      const style = getComputedStyle(element);
      if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return false;
      const rect = element.getBoundingClientRect();
      return Boolean(rect.width && rect.height) && (rect.left < -1 || rect.right > innerWidth + 1 || rect.top < -1 || rect.bottom > innerHeight + 1);
    }).map((element) => element.getAttribute("aria-label") || element.textContent?.trim().slice(0, 50));
    return {
      height: document.documentElement.scrollHeight,
      clientHeight: document.documentElement.clientHeight,
      width: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      overflow,
      clipped,
    };
  });
  expect(audit.height).toBe(audit.clientHeight);
  expect(audit.width).toBe(audit.clientWidth);
  expect(audit.overflow).toEqual([]);
  expect(audit.clipped).toEqual([]);
}

async function clickTabs(page, label, names) {
  for (const name of names) {
    const tab = page.getByLabel(label).getByRole("tab", { name, exact: true });
    await tab.click();
    await expect(tab).toHaveAttribute("aria-selected", "true");
    await assertNoScroll(page);
  }
}

test("NSE workstation is tab-driven and no-scroll on desktop", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Selected market" })).toContainText("NSE");
  await expect(page.getByRole("banner").getByText("Paper only", { exact: true })).toBeVisible();

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await clickTabs(page, "NSE strategy sections", ["Profile", "Rules", "Risk"]);
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Test Lab", exact: true }).click();
  await clickTabs(page, "NSE Test Lab sections", ["Research", "P&L", "Artifacts"]);
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Paper Trading", exact: true }).click();
  await clickTabs(page, "NSE paper trading sections", ["Summary", "Risk", "Activity"]);
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Decisions", exact: true }).click();
  await clickTabs(page, "Decision sections", ["Summary", "Timeline", "Evidence", "Drift"]);
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Positions", exact: true }).click();
  await clickTabs(page, "Position sections", ["Open", "History", "P&L"]);
});

test("NSE workstation remains no-scroll on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 430, height: 900 });
  await page.goto("/");
  for (const name of ["Overview", "Strategies", "Test Lab", "Paper Trading", "Decisions", "Positions"]) {
    await page.getByLabel("Primary workspace").getByRole("tab", { name, exact: true }).click();
    await assertNoScroll(page);
  }
});
