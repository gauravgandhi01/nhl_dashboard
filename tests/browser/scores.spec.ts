import { expect, test } from "@playwright/test";

test("home scores update in place, keep the last score on failure, and stop when official", async ({page}) => {
  const date = "2026-12-19";
  const team = (abbrev: string) => ({ name: abbrev, abbrev, score: 0, logo: "", record: "1-0-0" });
  const scheduled = { id: 1, state: "PRE", date, schedule_state: "OK", start: "2026-12-19T18:00:00Z",
    away: team("BOS"), home: team("BUF"), period: 1, clock: { timeRemaining: "19:30" }, goals: [] };
  const live = { ...scheduled, state: "LIVE" };
  const scored = { ...live, away: { ...live.away, score: 1 }, goals: [
    { team: "BOS", scorer: "A. Forward", assists: ["B. Center", "C. Defense"] },
  ] };
  const final = { ...scored, state: "OFF", period_type: "OT", period: 4 };
  const calls: string[] = [];
  await page.clock.install();
  await page.route("**/api/**", route => {
    const request = route.request();
    const {pathname, searchParams} = new URL(request.url());
    expect(request.method()).toBe("GET");
    calls.push(pathname);
    if (pathname === "/api/slate") return route.fulfill({ json: {date, games: [scheduled], score_refresh_seconds: 60} });
    if (pathname === "/api/scores") {
      expect(searchParams.get("date")).toBe(date);
      const n = calls.filter(s => s === pathname).length;
      if (n === 3) return route.fulfill({status: 503});
      return route.fulfill({ json: {date, games: [n === 1 ? live : n === 2 ? scored : final],
        score_refresh_seconds: n < 4 ? 20 : null} });
    }
    return route.fulfill({ json: {date, prices: {}} });
  });
  await page.goto("/?date=" + date);
  const card = page.locator(".game-card");
  await expect(card).toBeVisible();
  await expect(card.locator(".score-line")).toHaveCount(0);
  await page.clock.fastForward(61000);
  await expect(card.locator(".status")).toContainText("Live · P1 · 19:30");
  await expect(card.locator(".goal-list")).toHaveText("No goals yet");
  await page.clock.fastForward(21000);
  await expect(card.locator(".score-line b")).toHaveText(["1", "0"]);
  await expect(card.locator(".goal-list")).toContainText("A. Forward (B. Center, C. Defense)");
  await page.clock.fastForward(21000);
  await expect(page.locator(".score-warning")).toBeVisible();
  await expect(card.locator(".score-line b")).toHaveText(["1", "0"]);
  await page.clock.fastForward(21000);
  await expect(card.locator(".status")).toHaveText("Final/OT");
  await expect(page.locator(".score-warning")).toHaveCount(0);
  await page.clock.fastForward(120000);
  expect(calls.filter(p => p === "/api/scores")).toHaveLength(4);
  expect(calls.filter(p => p === "/api/slate")).toHaveLength(1);
  expect(calls.filter(p => p.includes("odds"))).toHaveLength(1);
});

test("mixed slates expose scoring from Upcoming, Started and Final on mobile", async ({ page }) => {
  const date = "2026-12-19";
  const game = { id: 1, state: "FUT", schedule_state: "OK", start: "2026-12-19T23:00:00Z",
    away: { abbrev: "NYR", name: "Rangers", logo: "", score: 1 },
    home: { abbrev: "BOS", name: "Bruins", logo: "", score: 0 } };
  const finished = { ...game, id: 2, state: "OFF", goals: [{ team: "NYR", scorer: "A. Player", assists: [] }] };
  await page.route("**/api/**", r => r.fulfill({ json: { date, games: [game, finished], prices: {} } }));
  await page.setViewportSize({width: 375, height: 850});
  await page.goto("/?date=" + date);
  const tile = page.locator(".score-tile");
  await tile.locator("summary").click();
  await expect(tile.locator(".goal-list")).toContainText("A. Player (unassisted)");
  for (const name of [/^Started/, /^Final/]) {
    await page.getByRole("button", { name }).click();
    await expect(page.locator(".game-card .goal-list")).toContainText("A. Player (unassisted)");
    await expect(tile).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});
