import { expect, test } from "@playwright/test";

test("On slate locks the latest cached odds at puck drop and grades only final stats", async ({ page }) => {
  const date = "2026-12-19";
  const requests: string[] = [];
  let status: "live" | "final" | undefined;
  let price = 120;
  await page.clock.install();
  await page.route("**/api/**", route => {
    const url = new URL(route.request().url());
    requests.push(route.request().method() + " " + url.pathname);
    if (url.pathname === "/api/player-props") {
      return route.fulfill({ json: { date, configured: true, games: {
        "42": { game_id: 42, eligible: !status, retrieved_at: "2026-12-19T16:30:00Z",
          players: { "1": { markets: { shots: [{ id: "shots", market: "player_shots_on_goal",
            point: 3.5, alternate: false, quotes: [
              { side: "over", price, bookmaker: "fanduel", book: "FanDuel" },
              { side: "under", price: -160, bookmaker: "fanduel", book: "FanDuel" },
            ] }] } } } },
      } } });
    }
    const scope = url.searchParams.get("scope");
    const matchup = { game_id: 42, opponent: "BOS", home: true,
      status: scope === "tonight" ? status : undefined,
      result: scope === "tonight" && status === "final" ? { hit: true, label: "1 SOG" } : undefined };
    const entry = { id: 1, name: "Test Player", logo: "", team: "CAR", rank: 1, value: 30,
      sample_size: 10, start_date: "2026-12-01", end_date: "2026-12-18", seasons: ["2026-27"],
      recent: [], matchups: [matchup] };
    return route.fulfill({ json: { date, scope, ready: true, build: { status: "ready" },
      refresh_seconds: scope === "tonight" && status !== "final" ? 60 : null,
      schedule_available: true, coverage: {}, boards: [
        { id: "shots10", title: "Shots on goal", period: "Last 10 appearances", kind: "skater", entries: [entry] },
      ] } });
  });
  await page.goto(`/streaks?date=${date}`);
  const row = page.locator(".streak-row");
  const prices = row.locator(".prop-quote b");
  const gray = "rgb(153, 153, 153)";
  await expect(row).toContainText("+120");
  await expect(prices.first()).not.toHaveCSS("color", gray);
  await expect(prices.last()).not.toHaveCSS("color", gray);
  await expect(row.locator(".streak-status")).toHaveCount(0);
  price = 145;
  status = "live";
  await page.clock.fastForward(61000);
  await expect(row.locator(".streak-status")).toContainText("🔒Live");
  await expect(row).toContainText("+145");
  await expect(row).not.toContainText("Pregame snapshot");
  await expect(prices).toHaveText(["+145", "-160"]);
  await expect(prices.first()).toHaveCSS("color", gray);
  await expect(prices.last()).toHaveCSS("color", gray);
  await expect(row.locator(".streak-result")).toHaveCount(0);
  status = "final";
  await page.clock.fastForward(61000);
  await expect(row.locator(".streak-status")).toContainText("🔒Final");
  await expect(row.locator(".streak-result")).toHaveText("1 SOG");
  await expect(row.locator(".streak-result")).toHaveAttribute("aria-label", "1 SOG");
  await expect(row.locator(".streak-result.streak-hit, .streak-result.streak-miss")).toHaveCount(0);
  await expect(row).not.toContainText("Pregame snapshot");
  await expect(prices.first()).toHaveCSS("color", gray);
  await expect(prices.last()).toHaveCSS("color", gray);
  await expect(row).toContainText("+145");
  await expect(row.locator(".streak-value strong")).toHaveText("30");
  await page.getByRole("button", { name: "League-wide" }).click();
  await expect(row).toBeVisible();
  await expect(row.locator(".streak-status, .streak-result, .compact-props")).toHaveCount(0);
  expect(requests.filter(r => r.includes("player-props"))).toHaveLength(2);
  expect(requests.every(r => r.startsWith("GET "))).toBeTruthy();
});
