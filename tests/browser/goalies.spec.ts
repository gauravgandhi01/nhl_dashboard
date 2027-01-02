import { test, expect } from "@playwright/test";

const source = { source: "NHL", url: "", retrieved_at: null, status: "available" as const };

function goalie(id: number, name: string, team: string, sv: number, gaa: number, gameId: number | null, games = 10, status: string | null = id === 1 ? "Confirmed" : null) {
  const stats = {
    games, starts: games ? 8 : 0, wins: 6, losses: 3, ot_losses: 1, sv, gaa, shutouts: 1,
    gsax: Number(((sv - 0.9) * 20).toFixed(2)), shots_against: 300, saves: Math.round(sv * 300),
    advanced_games: 10,
  };
  return {
    id, name, team, logo: "", game_id: gameId, opponent: gameId ? "NYR" : null,
    opponent_logo: null, home: true, starter_status: status,
    season_label: "2026-27", windows: { last5: stats, last10: stats, season: stats },
    stats_source: source, advanced_source: source, roster_source: source,
  };
}

test("goalies default to every roster goalie and sort save percentage and goals-against average", async ({ page }) => {
  const goalies = [
    goalie(1, "Ukko-Pekka Luukkonen", "ANA", 0.94, 2.4, 2026010001),
    goalie(2, "Second Goalie", "BOS", 0.925, 2.6, 2026010002),
    goalie(3, "Third Goalie", "CAR", 0.91, 2.8, null),
    goalie(4, "Fourth Goalie", "DET", 0.895, 3.0, null),
    goalie(5, "Fifth Goalie", "EDM", 0.88, 3.2, null),
    goalie(6, "Idle Goalie", "FLA", 0.85, 1.9, null),
    goalie(7, "Zero Games", "NYI", 0, 0, 2026010001, 0),
    goalie(8, "Backup Goalie", "ANA", 0.905, 2.7, 2026010001, 10, null),
  ];
  await page.route("**/api/goalies?*", (route) => route.fulfill({
    json: {
      date: "2026-10-06", goalies, games: [{ id: 2026010001 }, { id: 2026010002 }],
      error: null, schedule_available: true, partial: false, periods: [], sources: [],
    },
  }));
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/goalies?date=2026-10-06");
    await expect(page.getByRole("button", { name: "All goalies", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("button", { name: "Idle Goalie" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Backup Goalie" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Zero Games" })).toHaveCount(0);
    const nameLines = await page.locator(".player-name span").first().evaluate((el) => el.getClientRects().length);
    expect(nameLines).toBe(1);
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(page.getByRole("button", { name: /odds/i })).toHaveCount(0);
    await expect(page.getByLabel("Refresh goalies")).toBeVisible();
    await expect(page.getByRole("button", { name: /starting goalies from Daily Faceoff/ })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("columnheader", { name: "SV%", exact: true })).toHaveAttribute("aria-sort", "descending");
    await expect(page.locator("tbody tr").first()).toContainText("Ukko-Pekka Luukkonen (6-3-1)");
    await expect(page.getByRole("columnheader", { name: "GS", exact: true })).toHaveCount(0);
    await expect(page.getByRole("columnheader", { name: "W", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "GAA", exact: true }).click();
    await expect(page.getByRole("columnheader", { name: "GAA", exact: true })).toHaveAttribute("aria-sort", "ascending");
    await expect(page.locator("tbody tr").first()).toContainText("Idle Goalie");
    await page.locator(".player-name").first().click();
    await expect(page.locator(".player-expanded strong")).toHaveCount(0);
    await expect(page.locator(".player-name[aria-expanded='true']")).toContainText("Idle Goalie");
    await expect(page.locator(".player-expanded")).toContainText("Last 5");
    await expect(page.getByRole("region", { name: "Player props" })).toHaveCount(0);
    await page.getByRole("button", { name: "On slate", exact: true }).click();
    await expect(page.getByRole("button", { name: "Idle Goalie" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Backup Goalie" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Second Goalie" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Ukko-Pekka Luukkonen" })).toBeVisible();
    await expect(page.getByTitle("Reported starter status: Confirmed")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
});

test("goalie ranks stay league-wide, small samples sort last and workload stays fixed", async ({ page }) => {
  const starter = goalie(1, "Test Starter", "ANA", .915, 2.5, 2026010001);
  const rookie = goalie(2, "Short Sample", "BOS", .990, .8, 2026010002, 1);
  const season = { ...starter.windows.season, gsax: -4, gsax60: -.4, adjusted_gsax60: -.2,
    trend_5: .3, starts_7d: 2, shots_7d: 61, rest_days: 0, advanced_minutes: 600 };
  const last5 = { ...season, games: 5, advanced_games: 5, advanced_minutes: 300,
    gsax: -.5, gsax60: -.1, adjusted_gsax60: -.033, rest_days: 10 };
  const rank = { rank: 21, eligible: 71 };
  const goalies = [
    { ...rookie, ranks: { sv: {rank:null, eligible:71} } },
    { ...starter, windows: {season, last5, last10: season}, ranks: { sv:rank, gsax60:rank, adjusted_gsax60:rank } },
  ];
  await page.route("**/api/goalies?*", route => route.fulfill({json: {
    date:"2026-10-06", as_of:"2026-10-06", goalies, games:[{id:2026010001}], schedule_available:true,
  }}));
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height:900 });
    await page.goto("/goalies?date=2026-10-06");
    const row = page.locator(".goalies-table > tbody > tr").first();
    await expect(row).toContainText("Test Starter");
    await expect(row.getByTitle(/League rank 21 of 71/).first()).toContainText("#21");
    await page.getByLabel("Qualified only").check();
    await expect(page.getByRole("button", { name: "Short Sample" })).toHaveCount(0);
    await page.getByRole("button", {name:"On slate"}).click();
    await expect(row.locator(".goalie-rank").first()).toHaveText("#21");
    await page.getByRole("button", {name:"Last 5", exact:true}).click();
    await expect(row.getByText("-0.10", {exact:true})).toHaveClass(/form-up/);
    await expect(row.getByText("+0.30", {exact:true})).toBeVisible();
    await expect(row.getByTitle(/Full days off/)).toHaveText("0");
    await expect(row.getByTitle(/Shots faced/)).toHaveText("61");
    await page.getByRole("button", { name: "Adj/60", exact: true }).click();
    await row.locator(".player-name").click();
    const comparison = page.getByRole("table", {name:/form comparison/});
    await expect(comparison).toContainText("MP min");
    await expect(comparison.getByText("MP min")).toBeInViewport();
    await expect(comparison.getByText("Season", {exact:true})).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
});
