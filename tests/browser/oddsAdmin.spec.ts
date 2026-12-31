import { test, expect } from "@playwright/test";

test("hidden odds trigger authenticates, reports budget, and forgets its token", async ({ page }) => {
  const calls: string[] = [];
  await page.route("**/api/admin/odds/**", async route => {
    expect(route.request().headers()["authorization"]).toBe("Bearer TEST_ADMIN_TOKEN");
    const url = new URL(route.request().url());
    calls.push(url.pathname);
    const budget = { key_count: 54, known_keys: 54, remaining: 26000, spent_today: 100, daily_budget: 1160,
      provider_used: 1000, feeds: { props: 200 }, buckets: { routine: 910, manual: 90 },
      plan: { mode: "adaptive", capacity: 27000, projected: 22275, next: {}, scheduled_today: 950,
        ceilings: { routine: 22275, news: 2025, manual: 2700 } },
      memory: { state: "limited", current_mb: 403, peak_mb: 419, limit_mb: 512, deferred: 3, recoveries: 0 } };
    if (url.pathname.endsWith("refresh")) {
      expect(route.request().method()).toBe("POST");
      expect(url.searchParams.get("date")).toBe("2026-10-30");
      expect(url.searchParams.get("feed")).toBe("props");
      await route.fulfill({ json: { props: { games: {} }, budget } });
    } else await route.fulfill({ json: budget });
  });
  await page.goto("/not-a-page?date=2026-10-30");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(calls).toHaveLength(0);
  await page.keyboard.press("Alt+Shift+KeyO");
  const dialog = page.getByRole("dialog", { name: "Odds refresh" });
  await expect(dialog).toBeVisible();
  expect(calls).toHaveLength(0);
  await dialog.getByLabel("Admin token").fill("TEST_ADMIN_TOKEN");
  await dialog.getByRole("button", { name: "Check budget" }).click();
  await expect(dialog).toContainText("54/54 keys checked");
  await expect(dialog).toContainText("Projected 22275");
  await expect(dialog).toContainText("Peak 419 / 512 MB");
  await expect(dialog).toContainText("limited · 3 deferrals");
  await dialog.getByLabel("Feed", { exact: true }).selectOption("props");
  await dialog.getByRole("button", { name: "Refresh odds", exact: true }).click();
  await expect(dialog.getByRole("status")).toContainText("Refresh checked");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.keyboard.press("Alt+Shift+KeyO");
  await expect(page.getByLabel("Admin token")).toHaveValue("");
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).not.toContain("TEST_ADMIN_TOKEN");
});
