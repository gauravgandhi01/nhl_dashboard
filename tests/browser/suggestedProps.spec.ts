import { expect, test } from "@playwright/test";
import { todayEt } from "../../src/dates";

const date = todayEt();
const stamp = new Date().toISOString();
const quote = {
  bookmaker: "novig",
  book: "Novig",
  price: 120,
  effective_price: 120,
  updated_at: stamp,
  bet_limit: 43,
};
const pick = {
  player_id: 1,
  name: "Test Skater",
  team: "TOR",
  opponent: "BOS",
  day: date,
  game_id: 11,
  away: "TOR",
  home: "BOS",
  start: new Date(Date.now() + 7200000).toISOString(),
  saved_at: stamp,
  market: "shots",
  side: "over",
  point: 2.5,
  quote,
  qualifies: false,
  current: { ...quote, price: 170, effective_price: 164.994547, bet_limit: 24 },
  hits: 20,
  games: 32,
  last10: 7,
  recent: [1, 2, 3, 4, 3, 4, 0, 4, 5, 3],
  toi: 1040,
  prior: 940,
  rank: 5,
  teams: 32,
  estimate: 0.3922,
  edge: 0.045,
  threshold: 0.455,
  fair: 0.46,
  books: 4,
  result: null,
  units: null,
};
const picks = [
  pick,
  { ...pick, game_id: 12, day: "2025-11-12", result: "win", units: 1.2, actual: 4 },
  {
    ...pick,
    game_id: 13,
    day: "2025-11-11",
    result: "loss",
    units: -1,
    side: "under",
    market: "points",
    actual: 3,
  },
  { ...pick, game_id: 14, day: "2025-11-10", result: "void", units: 0 },
];

for (const width of [390, 1280]) {
  test("Suggested paper record, prices and navigation at " + width, async ({ page }) => {
    const requests: string[] = [];
    await page.route("**/api/**", (route) => {
      const url = new URL(route.request().url());
      const day = url.searchParams.get("date");
      requests.push(route.request().method() + " " + url.pathname);
      return route.fulfill({
        json: {
          games: {},
          players: {},
          books: {},
          ranks: {},
          cutoff: day,
          date: day,
          configured: true,
          suggestions: url.pathname.endsWith("suggested")
            ? {
                picks,
                scanned: 90,
                priced: 4,
                ranks_ready: true,
                limit: 3,
                reason: day === date ? null : "history",
              }
            : undefined,
        },
      });
    });
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/props?date=" + date);
    await page.getByRole("button", { name: "Points", exact: true }).click();
    await page.getByRole("button", { name: "Suggested" }).click();
    await expect(page).toHaveURL(/view=suggested/);
    const card = page.locator(".sp-card");
    await expect(card).toContainText("Over 2.5 shots");
    await expect(card.locator(".sp-odds")).toContainText("Novig +165");
    await expect(card.locator(".sp-edge")).toContainText("+1.5 pp");
    await expect(card.locator(".sp-line")).toContainText("Novig +120");
    await card.locator(".sp-odds [data-novig]").hover();
    await expect(page.getByRole("tooltip")).toContainText("Raw +170");
    await expect(page.getByRole("tooltip")).toContainText("$24.00");
    await expect(card).toContainText("Outside filters");
    await expect(card.locator(".pb-log .hit")).toHaveCount(7);
    await expect(card).toContainText("17:20 vs 15:40");
    await card.locator("[data-novig]").first().hover();
    await expect(page.getByRole("tooltip")).toContainText("$43.00");
    await page.getByText("How it works").click();
    await expect(page.getByText(/These estimates are uncalibrated/)).toBeVisible();
    const record = page.locator(".sp-record");
    await expect(record).toContainText("1 – 1");
    await expect(record).toContainText("+0.20u");
    await expect(record).toContainText("10.0%");
    await expect(record).toContainText("1 open · 1 void");
    await expect(record.locator("polyline")).toHaveCount(1);
    await page.getByText("Pick history (4)").click();
    expect(await page.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByLabel("Record market").selectOption("shots");
    await expect(record).toContainText("120.0%");
    await page.getByLabel("Record side").selectOption("under");
    await expect(record).toContainText("0 – 0");
    await page.getByLabel("Record market").selectOption("");
    await expect(record).toContainText("-100.0%");
    await page.getByRole("button", { name: "Board", exact: true }).click();
    await expect(page.getByRole("button", { name: "Points", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.getByRole("button", { name: "Suggested" }).click();
    await page.getByText("Pick history (4)").click();
    await page.getByRole("link", { name: "2025-11-12" }).click();
    await expect(card).toContainText("win · 4");
    await expect(card).toContainText("+1.20u");
    await page.getByRole("button", { name: "Next day" }).click();
    await expect(page.locator(".sp-empty")).toContainText("before puck drop");
    expect(requests).toContain("POST /api/props/suggested");
    expect(requests.every((r) => ["POST /api/props/suggested", "GET /api/props"].includes(r))).toBeTruthy();
  });
}
