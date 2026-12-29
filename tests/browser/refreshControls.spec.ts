import { test, expect } from "@playwright/test";

test("refresh actions share one compact toolbar and keep stats and odds scopes separate", async ({ page, request }) => {
  const date = "2026-09-26";
  const players = await (await request.get(`/api/players?date=${date}`)).json();
  const gameId = players.players[0].game_id;
  const posts: string[] = [];
  await page.route(/\/api\/(player-props|odds\/moneyline|first-period\/odds)/, async route => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST") posts.push(url.pathname + url.search);
    await route.fulfill({ json: {
      date, configured: true, manual_refresh_enabled: true,
      games: {}, prices: {}, error: null, status: "available", retrieved_at: null,
    } });
  });
  const goalieChecks: string[] = [];
  await page.route("**/api/starting-goalies/refresh?*", async route => {
    const req = route.request();
    goalieChecks.push(req.method() + " " + new URL(req.url()).search);
    await route.fulfill({ json: { date, mode: "direct", status: "available" } });
  });
  const views = [
    { name: "slate", path: `/?date=${date}`, stats: "Refresh games", endpoint: "/api/slate", odds: "Refresh moneylines + totals", post: "/api/odds/moneyline/refresh" },
    { name: "players", path: `/players?date=${date}`, stats: "Refresh players", endpoint: "/api/players", odds: "Refresh slate player odds", post: "/api/player-props/refresh" },
    { name: "lines", path: `/matchups/${gameId}?date=${date}&tab=lineups`, stats: "Refresh matchup", endpoint: `/api/matchups/${gameId}`, odds: "Refresh game player odds", post: "/api/player-props/refresh" },
    { name: "first-period", path: `/first-period?date=${date}`, stats: "Refresh first-period statistics", endpoint: "/api/first-period", odds: "Refresh first-period odds", post: "/api/first-period/odds/refresh" },
    { name: "streaks", path: `/streaks?date=${date}&scope=tonight`, stats: "Refresh streaks", endpoint: "/api/streaks", odds: "Refresh slate player odds", post: "/api/player-props/refresh" },
  ];
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 950 });
    for (const view of views) {
      await page.goto(view.path);
      const actions = page.getByRole("group", { name: "Refresh data", exact: true });
      await expect(actions).toHaveCount(1);
      const trigger = actions.getByRole("button", { name: "Refresh", exact: true });
      await expect(actions.getByRole("button")).toHaveCount(1);
      await trigger.click();
      const hasGoalies = ["slate", "lines", "first-period"].includes(view.name);
      const starters = actions.getByRole("button", { name: /starting goalies from Daily Faceoff/ });
      await expect(starters).toHaveCount(hasGoalies ? 1 : 0);
      await expect(actions.locator(".refresh-options button")).toHaveCount(hasGoalies ? 3 : 2);
      const box = (await actions.locator(".refresh-options").boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(width);
      const stats = actions.getByRole("button", { name: view.stats, exact: true });
      const odds = actions.getByRole("button", { name: view.odds, exact: true });
      await expect(stats).toHaveText("Stats");
      await expect(stats).toBeEnabled();
      await expect(stats).toHaveAttribute("title", /Cached/);
      await expect(odds).toHaveAttribute("title", /Fetch latest/);
      await expect(page.locator(".props-controls button, .fp-odds-meta button")).toHaveCount(0);
      const count = posts.length;
      const response = page.waitForResponse(r => new URL(r.url()).pathname === view.endpoint && r.request().method() === "GET");
      await stats.click();
      await response;
      await expect(trigger).toHaveAttribute("aria-expanded", "false");
      await trigger.click();
      await expect(stats).toBeEnabled();
      expect(posts.length).toBe(count);
      if (hasGoalies) {
        const previous = goalieChecks.length;
        const reload = page.waitForResponse(r => new URL(r.url()).pathname === view.endpoint && r.request().method() === "GET");
        await starters.click();
        await reload;
        expect(goalieChecks.slice(previous)).toEqual([`POST ?date=${date}`]);
        expect(posts.length).toBe(count);
        await expect(trigger).toHaveAttribute("aria-expanded", "false");
        await trigger.click();
      }
      const refreshed = page.waitForResponse(r => new URL(r.url()).pathname === view.post && r.request().method() === "POST");
      await odds.click();
      await refreshed;
      expect(posts.length).toBe(count + 1);
      const url = new URL(posts.at(-1)!, "http://localhost");
      expect(url.searchParams.get("date")).toBe(date);
      expect(url.searchParams.get("game_id")).toBe(view.name === "lines" ? String(gameId) : null);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await expect(trigger).toHaveAttribute("aria-expanded", "false");
      expect((await trigger.boundingBox())!.height).toBe(28);
      await trigger.click();
      await page.screenshot({ path: `test-results/refresh-${view.name}-${width}.png` });
    }
  }
});
