import { expect, test } from "@playwright/test";

const logo = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";

const moneyline = (away: number, home: number) => [{
  name: "Best available", bookmaker: "best", away, home,
  away_name: "FanDuel", home_name: "DraftKings",
}];
const gameTotal = (total: number) => ({
  total, under: -110, over: 105,
  under_name: "FanDuel", over_name: "DraftKings",
});

test("home scores update in place, keep the last score on failure, and stop when official", async ({page}) => {
  const date = "2026-12-19";
  const team = (abbrev: string) => ({ name: abbrev, abbrev, score: 0, logo: `${logo}#${abbrev}`, record: "1-0-0" });
  const scheduled = { id: 1, state: "PRE", date, schedule_state: "OK", start: "2026-12-19T18:00:00Z",
    away: team("BOS"), home: team("BUF"), period: 1, clock: { timeRemaining: "19:30" }, goals: [] };
  const live = { ...scheduled, state: "LIVE" };
  const scored = { ...live, away: { ...live.away, score: 1 }, clock: { timeRemaining: "00:00", inIntermission: true }, goals: [
    { team: "BOS", scorer: "A. Forward", scorer_id: 10,
      assists: ["B. Center", "C. Defense"], assist_ids: [11, 12] },
  ] };
  const final = { ...scored, state: "OFF", period_type: "OT", period: 4,
    away: { ...scored.away, score: 2 }, home: { ...scored.home, score: 1 }, goals: [...scored.goals,
      { team: "BUF", scorer: "E. Center", assists: [] },
      { team: "BOS", scorer: "A. Forward", scorer_id: 10,
        assists: ["B. Center", "C. Defense"], assist_ids: [11, 13] },
    ] };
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
    const first = calls.filter(path => path === "/api/odds/moneyline").length === 1;
    return route.fulfill({ json: first
      ? { date, prices: { 1: moneyline(120, -135) }, totals: { 1: gameTotal(6.5) } }
      : { date, prices: {}, totals: {}, pregame: { prices: { 1: moneyline(135, -145) }, totals: { 1: gameTotal(6) } } },
    });
  });
  await page.goto("/?date=" + date);
  const card = page.locator(".game-card");
  await expect(card).toBeVisible();
  await expect(card.locator(".puck-drop")).toHaveText("1:00 PM ET");
  await expect(card.locator(".score-line")).toHaveCount(0);
  await page.clock.fastForward(61000);
  await expect(card.locator(".status")).toContainText("Live · P1 · 19:30");
  await expect(card.locator(".puck-drop")).toHaveCount(0);
  await expect(card.locator(".goal-list")).toHaveText("No goals yet");
  const pregame = card.getByRole("group", { name: "Pregame odds" });
  await expect(pregame.locator(".team-moneyline > span")).toHaveText(["+135", "-145"]);
  await expect(pregame.locator(".total-line")).toHaveText("6");
  await expect(pregame.locator(".total-price")).toHaveText(["-110", "+105"]);
  await expect(pregame.locator("small")).toHaveCount(0);
  await page.clock.fastForward(21000);
  await expect(card.locator(".score-line b")).toHaveText(["1", "0"]);
  await expect(card.locator(".score-line")).toHaveText("1–0");
  await expect(card.locator(".game-time .status")).toHaveCount(0);
  await expect(card.locator(".status")).toHaveText("Live · P1 · Intermission");
  await expect(card.locator(".goal-list")).toContainText("A. Forward (B. Center, C. Defense)");
  await page.clock.fastForward(21000);
  await expect(page.locator(".score-warning")).toBeVisible();
  await expect(card.locator(".score-line b")).toHaveText(["1", "0"]);
  const started = page.getByRole("button", { name: /^Started/ });
  await started.click();
  await page.clock.fastForward(21000);
  await expect(page.getByRole("heading", { name: "No live games" })).toBeVisible();
  await expect(started).toHaveAttribute("aria-pressed", "true");
  await expect(started.locator(".count")).toHaveText("0");
  await expect(card).toHaveCount(0);
  await page.getByRole("button", { name: /^Final/ }).click();
  await expect(card.locator(".status")).toHaveText("Final/OT");
  const goalLogos = card.locator(".goal-list img.logo");
  await expect(goalLogos).toHaveCount(3);
  await expect(goalLogos.nth(0)).toHaveAttribute("src", `${logo}#BOS`);
  await expect(goalLogos.nth(1)).toHaveAttribute("src", `${logo}#BUF`);
  await expect(goalLogos.nth(2)).toHaveAttribute("src", `${logo}#BOS`);
  await expect(card.locator(".goal-list li > span:last-child")).toHaveText([
    "A. Forward (B. Center, C. Defense)",
    "E. Center (unassisted)",
    "A. Forward (2) (B. Center (2), C. Defense)",
  ]);
  await expect(page.locator(".score-warning")).toHaveCount(0);
  await page.clock.fastForward(120000);
  expect(calls.filter(p => p === "/api/scores")).toHaveLength(4);
  expect(calls.filter(p => p === "/api/slate")).toHaveLength(1);
  expect(calls.filter(p => p.includes("odds"))).toHaveLength(2);
});

test("Upcoming shows compact scores and Started and Final show the details", async ({ page }) => {
  const date = "2026-12-19";
  const game = { id: 1, state: "FUT", schedule_state: "OK", start: "2026-12-19T23:00:00Z",
    away: { abbrev: "NYR", name: "Rangers", logo, score: 2 },
    home: { abbrev: "BOS", name: "Bruins", logo, score: 0 } };
  const goal = { team: "NYR", scorer: "A. Player", assists: [] };
  const finished = { ...game, id: 2, state: "OFF", goals: [goal, goal] };
  const live = { ...game, id: 3, state: "LIVE", period: 2, clock: { timeRemaining: "14:08" },
    away: { abbrev: "PHI", name: "Flyers", logo, score: 1 },
    home: { abbrev: "BUF", name: "Sabres", logo, score: 3 } };
  const intermission = { ...live, id: 4, period: 1, clock: { timeRemaining: "00:00", inIntermission: true } };
  const partial = [{ name: "Best available", bookmaker: "best", away: 150,
    away_name: "Pinnacle", away_bookmaker: "pinnacle" }];
  const total = { total: 5.5, over: 105, over_bookmaker: "pinnacle", over_name: "Pinnacle" };
  const otherFinals = Array.from({ length: 13 }, (_, i) => ({ ...finished, id: 10 + i }));
  await page.route("**/api/**", r => r.fulfill({
    json: {
      date, games: [game, ...otherFinals, finished, live, intermission],
      prices: { 2: partial, 3: partial }, totals: { 2: total, 3: total },
    },
  }));
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 850 });
    await page.goto("/?date=" + date);
    const scoreboard = page.getByRole("region", { name: "Live and final scores" });
    const tiles = scoreboard.locator(".score-tile");
    await expect(tiles).toHaveCount(16);
    const rows = await tiles.evaluateAll(elements => elements.map(tile => tile.getBoundingClientRect().top));
    expect(new Set(rows).size).toBe(1);
    const liveTile = tiles.first();
    await expect(liveTile.locator("img.logo")).toHaveCount(2);
    await expect(liveTile.locator("img.logo").first()).toHaveCSS("width", "22px");
    await expect(liveTile.getByRole("img", { name: "Flyers" })).toBeVisible();
    await expect(liveTile.getByRole("img", { name: "Sabres" })).toBeVisible();
    await expect(liveTile.locator(".score-line")).toHaveText("1–3");
    await expect(liveTile.locator(".status")).toHaveText("P2 · 14:08");
    const breakStatus = tiles.nth(1).locator(".status");
    await expect(breakStatus).toHaveText("P1 · INT");
    await expect(breakStatus.locator("abbr")).toHaveAttribute("title", "Intermission");
    await expect(breakStatus.locator("abbr")).toHaveCSS("font-size", "8px");
    await expect(tiles.last().locator(".score-line")).toHaveText("2–0");
    await expect(tiles.last().locator(".status")).toHaveText("Final");
    await expect(tiles.locator("summary, .goal-list, .pregame-odds, svg")).toHaveCount(0);
    const overflows = await scoreboard.evaluate(row => row.scrollWidth > row.clientWidth);
    expect(overflows).toBe(width === 375);
    if (overflows) {
      await tiles.last().scrollIntoViewIfNeeded();
      expect(await scoreboard.evaluate(row => row.scrollLeft)).toBeGreaterThan(0);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const finishedCard = page.locator('.game-card[href*="/matchups/2?"]');
    await page.getByRole("button", { name: /^Started/ }).click();
    await expect(page.locator(".game-card .status")).toHaveText(["Live · P2 · 14:08", "Live · P1 · Intermission"]);
    const liveOdds = page.locator('.game-card[href*="/matchups/3?"] .card-stats > .pregame-odds:last-child');
    await expect(liveOdds.locator(".team-moneyline")).toHaveText("+150");
    await expect(liveOdds.locator(".total-line")).toHaveText("5.5");
    for (const market of [".team-moneyline", ".total-line strong", ".total-price"]) {
      await expect(liveOdds.locator(market)).toHaveCSS("color", "rgb(146, 150, 158)");
    }
    await expect(finishedCard).toHaveCount(0);
    await expect(tiles).toHaveCount(0);

    await page.getByRole("button", { name: /^Final/ }).click();
    const pregame = finishedCard.getByRole("group", { name: "Pregame odds" });
    await expect(finishedCard.locator(".card-center-market > .pregame-odds")).toBeVisible();
    await expect(pregame.locator(".team-moneyline > span")).toHaveText(["+150"]);
    await expect(pregame.locator(".pregame-moneylines")).toHaveText("+150");
    await expect(pregame.locator(".total-line")).toHaveText("5.5");
    await expect(pregame.locator(".total-price > span")).toHaveText(["+105"]);
    await expect(pregame.locator(".total-price")).toHaveAttribute("title", "Over 5.5: +105");
    await expect(pregame.locator("small")).toHaveCount(0);
    await expect(page.locator('.game-card[href*="/matchups/10?"] .pregame-odds')).toHaveCount(0);
    await expect(page.getByText(/last pregame odds|pregame odds unavailable/i)).toHaveCount(0);
    await expect(finishedCard.locator(".goal-list strong")).toHaveText(["A. Player", "A. Player (2)"]);
    await expect(finishedCard.locator(".goal-assists")).toHaveText(["(unassisted)", "(unassisted)"]);
    await expect(tiles).toHaveCount(0);
  }
});
