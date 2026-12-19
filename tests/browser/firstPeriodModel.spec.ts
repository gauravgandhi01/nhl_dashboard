import { test, expect } from "@playwright/test";

test("first-period model shows evidence and supports local goalie scenarios", async ({ page }) => {
  const calls: string[] = [];
  const date = "2026-12-19";
  const score = { mean: 1.9, mae: 1.035, rmse: 1.335, p_over: 0.56, brier: 0.241 };
  const model = {
    games: 550,
    warmup: 160,
    shots: 1100,
    team_xg: 1080,
    goalie_xg: true,
    league_mean: 1.85,
    backtest: {
      games: 390,
      start: "2026-10-22",
      end: "2026-12-18",
      actual: 1.87,
      known: 390,
      hit_rate: 0.59,
      empirical_brier: 0.244,
      models: { league: score, teams: score, rotation: score, starters: score },
    },
  };
  const windows = { last5: { games: 0 }, last10: { games: 0 }, season: { games: 0 } };
  const side = (id: number, abbrev: string) => ({
    team: { id, abbrev, logo: "" },
    windows,
    starter: { status: "Confirmed", name: "First", player_id: 1 },
    goalies: [
      { id: 1, name: "First", windows },
      { id: 2, name: "Second", windows },
    ],
    selected_goalie: 1,
  });
  const away = side(1, "BOS"),
    home = side(2, "TOR");
  const net = { allowed: 1, rotation: 0.95, confirmed: 1, choices: { "1": 1, "2": 0.85 } };
  const match = {
    game: { id: 123, away: away.team, home: home.team, start: date + "T23:00:00Z" },
    away,
    home,
    projection: { away: net, home: net, total: 2, over: 1 - 3 * Math.exp(-2) },
    h2h: { recent: [], summary: { games: 0 } },
  };
  const data = {
    date,
    build: { status: "ready" },
    model,
    league_goalies: windows,
    matchups: [match],
    coverage: {},
    rankings: [],
    goalie_rankings: [],
  };
  await page.route("**/api/**", (route) => {
    calls.push(route.request().method() + " " + route.request().url());
    return route.fulfill({
      json: route.request().url().includes("/odds?")
        ? { prices: { 123: { name: "DraftKings", total: 1.5, over: -130, under: 110 } }, status: "available" }
        : data,
    });
  });
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 920 });
    await page.goto("/first-period?date=" + date);
    await expect(page.locator(".fp-prediction")).toContainText("59.4%");
    await expect(page.locator(".fp-price")).toContainText("DraftKings");
    await page.locator(".fp-evidence summary").click();
    await expect(page.locator(".fp-evidence")).toContainText("390 games backtested");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.locator(".fp-card").click();
    await expect(page.locator(".fp-mean")).toContainText("2.00");
    await expect(page.locator(".fp-price")).toContainText("DraftKings");
    const before = calls.length;
    await page.getByLabel("BOS projection goalie").selectOption("2");
    await expect(page.locator(".fp-mean")).toContainText("1.85");
    await expect(page.locator(".fp-scenario")).toContainText("TOR 0.85");
    await page.getByRole("button", { name: "Reset to 2.00 goals" }).click();
    await expect(page.locator(".fp-mean")).toContainText("2.00");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(calls.length).toBe(before);
  }
  expect(calls.every((c) => c.startsWith("GET "))).toBe(true);
});
