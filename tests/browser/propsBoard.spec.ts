import { expect, test } from "@playwright/test";
import { buildRows, implied, type BoardData } from "../../src/propBoard";

const date = "2099-12-19";
function fixture(): BoardData {
  const frames = [110, 100, -120].map((price, i) => ({
    at: 1797690000 + i * 3600,
    prices: {
      "18": {
        shots: [
          [
            "player_shots_on_goal",
            2.5,
            [
              ["novig", "over", price, price, false, 2500],
              ["novig", "under", -110, -110, false, 2500],
              ["fd", "over", 120, 120, true],
            ],
          ],
          ["player_shots_on_goal_alternate", 3.5, [["novig", "over", 200, 200, false, 2500]]],
        ],
        anytime: [["player_goal_scorer_anytime", null, [["fd", "yes", 135, 135, false]]]],
        goals: [
          [
            "player_goals",
            0.5,
            [
              ["novig", "over", 150, 150, false, 2500],
              ["novig", "under", -200, -200, false, 2500],
            ],
          ],
        ],
        points: [
          [
            "player_points",
            1,
            [
              ["novig", "over", 150, 150, false, 2500],
              ["fd", "under", -200, -200, false],
            ],
          ],
        ],
      },
    },
  }));
  return {
    date,
    cutoff: date,
    error: null,
    configured: true,
    manual_refresh_enabled: true,
    max_credits_per_game: 7,
    movement_books: ["novig"],
    books: { fd: "FanDuel", novig: "Novig" },
    ranks: {},
    players: {
      "18": {
        id: 18,
        team: "BOS",
        name: "Álex Player",
        position: "C",
        log_at: null,
        needs_log: false,
        log: { shots: [4, 2, 0, 3, 3, null], shot_attempts: [9, 3, 0, null, 8, 4],
          points: [1, 0, 2, 1, null], goals: [1, 0, 0], assists: [] },
      },
    },
    games: {
      "123": {
        game_id: 123,
        home: "BOS",
        away: "TOR",
        home_id: 1,
        away_id: 2,
        state: "FUT",
        eligible: true,
        start: date + "T23:00:00Z",
        ids: ["18"],
        error: null,
        status: "available",
        retrieved_at: date + "T12:00:00Z",
        frames,
      },
    },
  } as BoardData;
}

test("Novig liquidity follows the displayed prop side without another odds request", async ({page}) => {
  const data = fixture();
  const [main, alt] = data.games["123"].frames.at(-1)!.prices["18"].shots;
  main[2][0][5] = 74.25;
  main[2][0][6] = "2026-12-30T20:05:00Z";
  main[2][1][5] = 0;
  alt[2][0][5] = null;
  alt[2][0][6] = "2026-12-30T20:06:00Z";
  let requests = 0;
  await page.route("**/api/**", route => {
    requests++;
    return route.fulfill({json:data});
  });
  await page.goto("/props?date=" + date);
  await page.getByLabel("Sportsbook").selectOption("novig");
  await page.getByLabel("Line", {exact:true}).selectOption("all");
  const tip = page.getByRole("tooltip");
  for (const width of [1440, 375]) {
    await page.setViewportSize({width, height:900});
    const mainRow = page.locator(".pb-row").filter({hasText:"-120"});
    const prices = mainRow.locator(".pb-price [data-novig]");
    await prices.first().hover();
    await expect(tip).toContainText("$74.25");
    await expect(tip).toContainText("Est. max net win $61.88");
    await expect(mainRow.locator('[data-label="Score"]')).toHaveText("Size");
    await expect(tip).toContainText("3:05 PM ET");
    const box = (await tip.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    await prices.last().hover();
    await expect(tip).toContainText("$0.00");
    await expect(tip).toContainText("Saved ");
    await page.locator(".pb-row").filter({hasText:String(alt[1])}).locator("[data-novig]").first().hover();
    await expect(tip).toContainText("Liquidity unavailable");
    await expect(tip).toContainText("Quoted 12/30, 3:06 PM ET");
  }
  expect(requests).toBe(1);
});

function scoredBoard() {
  const data = fixture();
  data.players[18].log!.shots = [3,3,3,3,3,3,3,1,1,1, 3,3,3,3,3,3,1,1,1,1];
  data.players[18].ice_time = { recent: 1100, baseline: 1000 };
  data.ranks[2] = { shots: {rank: 1, eligible: 32}, goals: {rank: 32, eligible: 32} };
  data.games[123].frames.at(-1)!.prices[18].shots[0][2] = [
    ["fd", "over", -110, -110, false], ["fd", "under", -110, -110, false],
    ["a", "over", -110, -110, false], ["a", "under", -110, -110, false],
    ["b", "over", -110, -110, false], ["b", "under", -110, -110, false],
    ["novig", "over", 125, 110, false, 2500],
  ];
  return data;
}

test("wide pairs cannot anchor either side, even when they are the only prices", () => {
  const data = scoredBoard();
  const lines = data.games[123].frames.at(-1)!.prices[18].shots;
  const quotes = lines[0][2] = [
    ["fd", "over", -390, -398, false], ["fd", "under", -335, -342, false],
  ];
  for (const side of ["over", "under"] as const) {
    const [row] = buildRows(data, "shots", side, "");
    expect(row.fair).toMatchObject({ value: null, n: 0, confidence: "Low" });
    expect(row.score).toMatchObject({ price: 0, weight: 0.4 });
    expect(row.quote.price).toBe(side === "over" ? -390 : -335);
    expect(row.offers[0].pair?.excluded).toBe("Wide");
  }
  const row = () => buildRows(data, "shots", "over", "")[0];
  quotes[0][2] = quotes[1][2] = -150;
  expect(row().fair).toMatchObject({ n: 1, margin: 20, value: 50 });
  quotes[0][2] = -151;
  expect(row().fair.n).toBe(0);
  lines.push(["player_shots_on_goal_alternate", 2.5, [
    ["fd", "over", -110, -110, false], ["fd", "under", -110, -110, false],
  ]]);
  expect(row().fair).toMatchObject({ n: 1, value: 50 });
});

test("confidence measures usable pairs, freshness and median margin independently of the displayed book", () => {
  const data = scoredBoard();
  const game = data.games[123];
  const quotes = game.frames.at(-1)!.prices[18].shots[0][2];
  const fair = () => buildRows(data, "shots", "over", "novig")[0].fair;
  expect(fair()).toMatchObject({ n: 3, confidence: "High" });
  game.status = "stale";
  expect(fair().confidence).toBe("Low");
  game.eligible = false;
  expect(fair().confidence).toBe("High");
  for (const q of quotes.slice(0, 4)) q[2] = -140;
  expect(fair()).toMatchObject({ n: 3, confidence: "Medium" });
  quotes[0][4] = true;
  expect(fair()).toMatchObject({ n: 2, confidence: "Medium" });
  quotes[2][4] = quotes[4][4] = true;
  expect(fair()).toMatchObject({ n: 0, confidence: "Low", value: null });
});

test("market quality labels, margin explanation and filter stay local", async ({ page }) => {
  const data = scoredBoard();
  const lines = data.games[123].frames.at(-1)!.prices[18].shots;
  lines[1][2] = [["fd", "over", -390, -398, false], ["fd", "under", -335, -342, false]];
  let requests = 0;
  await page.route("**/api/**", route => {
    requests++;
    return route.fulfill({ json: data });
  });
  await page.goto("/props?date=" + date);
  for (const width of [1440, 375]) {
    await page.setViewportSize({width, height: 900});
    await page.getByLabel("Line", { exact: true }).selectOption("all");
    const low = page.locator(".pb-row").filter({ hasText: "-390" });
    await expect(low.locator(".pb-confidence")).toHaveText("Low · 0");
    await low.click();
    await expect(page.locator(".pb-offer").last()).toContainText("56.6%Wide");
    await expect(page.locator(".pb-detail")).toContainText("Margin above 20%");
    await page.getByLabel("Hide low confidence").check();
    await expect(low).toHaveCount(0);
    await expect(page.locator(".pb-confidence")).toHaveText("High · 3");
    await page.getByRole("button", {name: "Reset filters"}).click();
    await expect(page.getByLabel("Hide low confidence")).not.toBeChecked();
  }
  expect(requests).toBe(1);
});

test("the confidence filter ages a pregame snapshot without an odds refresh", async ({page}) => {
  const data = scoredBoard();
  await page.clock.install({time: new Date(date + "T12:59:50Z")});
  await page.route("**/api/**", route => route.fulfill({json: data}));
  await page.goto("/props?date=" + date);
  await expect(page.locator(".pb-confidence")).toHaveText("High · 3");
  await page.getByLabel("Hide low confidence").check();
  await page.clock.fastForward(12000);
  await expect(page.locator(".pb-row")).toHaveCount(0);
  await page.getByLabel("Hide low confidence").uncheck();
  await expect(page.locator(".pb-confidence")).toHaveText("Low · 3");
});

test("score uses net selected price, independent consensus, disjoint samples and side-aware usage", () => {
  const data = scoredBoard();
  const [best, alternate] = buildRows(data, "shots", "over", "");
  expect(best.score).toMatchObject({ value: 84, weight: 1, limits: [] });
  expect(best.score!.breakEven).toBeCloseTo(implied(110));
  expect(best.score!.form).toBeCloseTo(1.2);
  expect(best.score!.earlier).toBeCloseTo(0.8);
  expect(best.score!.usage).toBeCloseTo(1);
  expect(best.score!.matchup).toBeCloseTo(1.453125);
  const [book] = buildRows(data, "shots", "over", "fd");
  expect(book.fair).toEqual(best.fair);
  expect(book.score!.value).toBe(60);
  const [under] = buildRows(data, "shots", "under", "fd");
  expect(under.score!.value).toBe(16);
  expect(under.score!.usage).toBeCloseTo(-1);
  expect(under.score!.matchup).toBeCloseTo(-best.score!.matchup!);
  expect(alternate.score).toMatchObject({price: 0, weight: 0.4});
  expect(buildRows(data, "scorer", "over", "")[0].score!.matchup).toBeLessThan(0);
  data.games[123].status = "stale";
  expect(buildRows(data, "shots", "over", "")[0].score!.weight).toBe(0.5);
  delete data.players[18].log;
  delete data.players[18].ice_time;
  const [thin, empty] = buildRows(data, "shots", "over", "");
  expect(thin.score!.form).toBe(0);
  expect(thin.score!.usage).toBeNull();
  expect(empty.score).toBeNull();
});

test("Novig size uses the net win on each side and thin offers stay comparison-only", () => {
  const data = scoredBoard();
  const offers = data.games[123].frames.at(-1)!.prices[18].shots[0][2];
  const q = offers.at(-1)!;
  q[2] = 210;
  q[3] = 200;
  offers.push(["novig", "under", -190, -200, false, 300]);
  const row = (book = "") => buildRows(data, "shots", "over", book)[0];
  for (const size of [undefined, 0, 74.99]) {
    q[5] = size;
    expect(row().quote.bookmaker).not.toBe("novig");
    expect(row().fair.n).toBe(3);
    expect(row("novig").score).toBeNull();
    expect(row().offers.find(o => o.book === "novig")!.over!.price).toBe(210);
  }
  q[5] = 75;
  expect(row().quote.bookmaker).toBe("novig");
  expect(row().fair.n).toBe(4);
  offers.at(-1)![5] = 299.99;
  expect(row().fair.n).toBe(3);
  expect(row().under?.bookmaker).not.toBe("novig");
});

test("attempts affect shots only and scoring factors reverse for unders", () => {
  const data = scoredBoard();
  const points = () => buildRows(data, "points", "under", "fd")[0].score!;
  const shots = () => buildRows(data, "shots", "over", "")[0].score!;
  const before = shots().value;
  data.players[18].context = {
    attempts: {recent: 20, baseline: 16, delta: 1},
    team: {total: 6, goals: 3.5, win: 0.65, delta: 0.45},
    goalie: {name: "Test Goalie", status: "Likely", gsax60: .3, delta: -.1},
  };
  expect(shots().value).toBe(before + 5);
  expect(shots().factors.map(f => f[0])).toEqual(["Attempts/60"]);
  expect(points().factors.map(f => f[1])).toEqual([-.45, .1]);
});

test("score controls stay local and keep the score in the hit-rate row on mobile", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/api/**", route => {
    requests.push(route.request().method() + " " + new URL(route.request().url()).pathname);
    return route.fulfill({json: scoredBoard()});
  });
  await page.goto("/props?date=" + date);
  await page.getByLabel("Line", {exact: true}).selectOption("all");
  const score = page.getByRole("button", {name: "Score", exact: true});
  await score.click();
  const cells = page.locator(".pb-row .pb-score");
  await expect(cells.first()).toHaveText("84");
  await score.click();
  await expect(cells.first()).toHaveAttribute("title", /No paired books/);
  await page.getByLabel("Minimum score").selectOption("70");
  await expect(cells).toHaveCount(1);
  await cells.click();
  await expect(page.locator(".pb-score-detail")).toContainText("18:20 vs 16:40");
  await page.getByLabel("Sportsbook").selectOption("fd");
  await expect(cells).toHaveCount(0);
  await page.getByRole("button", {name: "Reset filters"}).click();
  await expect(cells).toHaveCount(1);
  await expect(page.getByLabel("Minimum score")).toHaveValue("");
  await page.setViewportSize({width: 375, height: 850});
  await page.getByLabel("Sort props").selectOption("score");
  const top = (label: string) => page.locator(`.pb-row [data-label="${label}"]`).evaluate(el => el.getBoundingClientRect().top);
  expect(await top("Score")).toBe(await top("Season"));
  expect(requests).toEqual(["GET /api/props"]);
});

test("starting-goalie refresh reloads scoring detail without requesting odds", async ({page}) => {
  const calls: string[] = [];
  let checked = false;
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    calls.push(route.request().method() + " " + path);
    if (path === "/api/starting-goalies/refresh") {
      checked = true;
      return route.fulfill({json: {status: "available"}});
    }
    const data = scoredBoard();
    if (checked) data.players[18].context = {
      team: {total: 6.5, win: .6, goals: 3.56, delta: .51},
      goalie: {name: "Confirmed Starter", status: "Confirmed", gsax60: .4, delta: -.2},
    };
    return route.fulfill({json: data});
  });
  await page.goto("/props?date=" + date);
  await page.getByRole("button",{name:"Points", exact:true}).click();
  await page.locator(".pb-row").first().click();
  await expect(page.locator(".pb-score-detail")).toContainText("No fresh game total");
  await expect(page.locator(".pb-score-detail")).toContainText("No eligible starter data");
  await page.getByRole("button",{name:"Refresh",exact:true}).click();
  await page.getByRole("button",{name:"Refresh starting goalies from Daily Faceoff"}).click();
  const detail = page.locator(".pb-score-detail");
  await expect(detail).toContainText("Confirmed Starter");
  await expect(detail).toContainText("3.56 est. · 6.5 total");
  expect(calls).toEqual(["GET /api/props", "POST /api/starting-goalies/refresh", "GET /api/props"]);
});

test("movement stays on the same side, line and selected book", () => {
  const data = fixture();
  const [shots, alt] = buildRows(data, "shots", "over", "");
  expect(shots.quote.price).toBe(-120);
  expect(shots.change).toBeCloseTo(implied(-120) - implied(110));
  expect(shots.last10).toMatchObject({ hits: 3, n: 5, rate: 60 });
  expect(alt.change).toBe(0);
  expect(alt.fair.value).toBeNull();
  expect(buildRows(data, "shots", "over", "fd")[0].change).toBeNull();
  expect(buildRows(data, "shots", "under", "fd")).toHaveLength(0);
  const goals = buildRows(data, "scorer", "over", "");
  expect(goals).toHaveLength(1);
  expect(goals[0].quote.price).toBe(150);
  expect(goals[0].fair.value).toBeCloseTo(37.5);
  const [points] = buildRows(data, "points", "under", "");
  expect(points.fair.value).toBeNull();
  expect(points.last5).toMatchObject({ hits: 1, n: 2, push: 2, rate: 50 });
  const frames = data.games["123"].frames;
  frames.at(-1)!.prices["18"].shots[0][2][2][4] = false;
  const [retailBest] = buildRows(data, "shots", "over", "");
  expect(retailBest.quote.book).toBe("FanDuel");
  expect(retailBest.movementBook).toBe("Novig");
  expect(retailBest.change).toBeCloseTo(shots.change!);
  for (const frame of frames.slice(0, 2)) frame.prices["18"].shots[0][1] = 1.5;
  const [moved] = buildRows(data, "shots", "over", "");
  expect(moved.firstPoint).toBe(1.5);
  expect(moved.change).toBeNull();
});

test("the minimum applies to either side, every book, alternates and historical prices", () => {
  const data = fixture();
  const game = data.games["123"];
  game.eligible = false;
  const frames = game.frames;
  frames[0].prices["18"].shots[0][2][0] = ["novig", "over", -1600, -1600, false, 2500];
  const latest = frames.at(-1)!.prices["18"];
  latest.shots[0][2] = [
    ["novig", "over", -1500, -1500, false, 2500],
    ["novig", "under", -1501, -1501, false, 2500],
    ["fd", "over", -1450, -1510, false],
  ];
  latest.shots[1][2] = [["novig", "over", -2000, -2000, false, 2500]];
  const rows = buildRows(data, "shots", "over", "");
  expect(rows).toHaveLength(1);
  expect(rows[0].quote.price).toBe(-1500);
  expect(rows[0].under).toBeFalsy();
  expect(rows[0].fair.n).toBe(0);
  expect(rows[0].offers.map((offer) => offer.book)).toEqual(["novig"]);
  expect(rows[0].observations.map((o) => o.quote.price)).toEqual([100, -1500]);
  expect(buildRows(data, "shots", "over", "fd")).toHaveLength(0);
  expect(buildRows(data, "shots", "under", "")).toHaveLength(0);
  latest.goals[0][2] = [["novig", "over", -1700, -1700, false, 2500]];
  latest.anytime[0][2] = [["fd", "yes", 1600, 1600, true]];
  expect(buildRows(data, "scorer", "over", "")[0].quote.price).toBe(1600);
});

for (const width of [1440, 375]) {
  test("props board filters locally and refreshes only on request at " + width, async ({ page }) => {
    const requests: string[] = [];
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/api/**", (route) => {
      const url = new URL(route.request().url());
      requests.push(route.request().method() + " " + url.pathname + url.search);
      return route.fulfill({ json: fixture() });
    });
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/props?date=" + date);
    await expect(page.getByRole("link", { name: "Props", exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const row = page.locator(".pb-row").first();
    await expect(row).toContainText("+6.9 pp");
    await expect(row.locator("td")).toHaveCount(12);
    const probabilities = row.locator(".pb-probabilities");
    await expect(probabilities.locator("span")).toHaveText("54.5%");
    await expect(probabilities.locator("small")).toHaveText("51.0%");
    await expect(probabilities.locator("small")).toHaveAttribute("title", /1 paired book/);
    if (width === 1440) {
      const header = page.locator("th.pb-probabilities");
      for (const name of ["Implied", "No-vig"]) {
        await header.getByRole("button", { name, exact: true }).click();
        await expect(header).toHaveAttribute("aria-sort", "descending");
        await expect(header.locator(".pb-sorted")).toHaveText(name);
      }
    } else {
      await page.getByLabel("Sort props").selectOption("implied");
      await page.getByLabel("Sort props").selectOption("fair");
      await expect(probabilities).toHaveAttribute("data-label", "Implied / No-vig");
    }
    await row.click();
    await expect(page.locator(".pb-open td")).toHaveAttribute("colspan", "12");
    const log = page.locator(".pb-log");
    await expect(log.locator("b")).toHaveText(["4", "2", "0", "3", "3", "–"]);
    await expect(log.locator("b + .pb-attempts")).toHaveText(["9", "3", "0", "–", "8", "4"]);
    await expect(log.locator("b").nth(1)).toHaveClass("miss");
    const sog = (await log.locator("b").first().boundingBox())!;
    const attempts = (await log.locator(".pb-attempts").first().boundingBox())!;
    expect(attempts.y).toBeGreaterThanOrEqual(sog.y + sog.height);
    expect(attempts.x).toBe(sog.x);
    const history = page.locator(".pb-observation");
    await expect(history.locator(":scope > span:first-child")).toHaveText(["Latest", "Previous", "First seen"]);
    await expect(history.locator("b")).toHaveText(["-120", "+100", "+110"]);
    await expect(page.locator(".pb-chart")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.getByRole("button", { name: "Save Álex Player" }).click();
    await page.getByLabel("Search player, team or opponent").fill("alex");
    await page.getByLabel("Line", { exact: true }).selectOption("all");
    await expect(page.locator(".pb-row")).toHaveCount(2);
    await expect(page.locator(".pb-row").last().locator(".pb-probabilities small")).toHaveText("—");
    await page.getByRole("button", { name: "Under", exact: true }).first().click();
    await expect(row).toContainText("40%");
    await page.getByLabel("Sportsbook", { exact: true }).selectOption("fd");
    await expect(page.getByText("No props match these filters")).toBeVisible();
    await page.getByRole("button", { name: "Reset filters" }).click();
    await page.getByRole("button", { name: "Goals", exact: true }).click();
    await expect(row).toContainText("-200");
    await row.click();
    await expect(log).toBeVisible();
    await expect(log.locator(".pb-attempts")).toHaveCount(0);
    await page.getByLabel("Game", { exact: true }).selectOption("123");
    expect(requests).toEqual(["GET /api/props?date=" + date]);
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await page.getByRole("button", { name: "Refresh game odds · ≤7 credits" }).click();
    await expect.poll(() => requests.length).toBe(3);
    expect(requests[1]).toBe("POST /api/player-props/refresh?date=" + date + "&game_id=123");
    await page.reload();
    await expect(page.getByRole("button", { name: "Save Álex Player" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(errors).toEqual([]);
  });
}

test("actual deployment loads on demand and displays the selected skater",async({page})=>{
  const methods:string[]=[];
  await page.route("**/api/props?*",route=>route.fulfill({json:fixture()}));
  await page.route("**/api/deployment/BOS?*",route=>{
    methods.push(route.request().method());
    const report = {
      games:[{game_date:"2099-12-17",opponent:"TOR"}],
      players:[{player_id:18,name:"Álex Player",games:1,toi_per_game_seconds:1130,power_play_share_pct:62.5,shorthanded_share_pct:7}],
      forward_lines:[{players:[{name:"Álex Player",player_id:18},{name:"Linemate",player_id:20}],games:1,seconds:401,share_pct:20,xgf:1,xga:0,xgf_pct:100}]
    };
    return route.fulfill({json:{enabled:true,cutoff:date,remaining:11,report:methods.includes("POST")?report:null}});
  });
  await page.setViewportSize({width:375,height:800});
  await page.goto("/props?date="+date);
  await page.locator(".pb-row").first().click();
  await page.getByText("BOS deployment",{exact:false}).click();
  const load = page.getByRole("button",{name:/Load BOS/});
  await expect(load).toContainText("10 credits");
  expect(methods).toEqual(["GET"]);
  await load.click();
  const panel=page.locator(".puck-panel");
  await expect(panel).toContainText("62.5%");
  await panel.getByLabel("Usage").selectOption("forward_lines");
  await expect(panel).toContainText("Linemate");
  expect(methods).toEqual(["GET","POST"]);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("opponent rank beside the logo grades defense consistently for both prop sides", async ({ page }) => {
  const data = fixture();
  const teams = ["TOR", "NYR", "MTL", "DET", "PIT", "OTT"];
  const ranks = [1, 7, 16, 26, 32, null];
  const bands = ["rank-bad", "rank-poor", "neutral", "rank-good", "rank-elite", "neutral"];
  const template = data.games[123];
  ranks.forEach((rank, i) => {
    const game_id = 123 + i;
    data.games[game_id] = {
      ...template, game_id,
      ...(i % 2 ? { home: teams[i], home_id: 2 + i, away: "BOS", away_id: 1 }
        : { away: teams[i], away_id: 2 + i }),
    };
    if (rank) data.ranks[2 + i] = { shots: { rank, eligible: 32 }, goals: { rank: 33 - rank, eligible: 32 } };
  });
  data.players[18].log!.opponents = ["NYR"];
  await page.route("**/api/props?*", route => route.fulfill({ json: data }));
  await page.route("https://assets.nhle.com/**", route => route.request().url().includes("OTT_")
    ? route.abort()
    : route.fulfill({ contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg"/>' }));
  await page.goto("/props?date=" + date);
  const rows = page.locator(".pb-row");
  const first = rows.first();
  const rank = first.locator(".pb-game + .pb-rank");
  await expect(page.locator(".pb-table th").nth(1)).toHaveText("Opp.");
  await expect(page.locator(".pb-table th").nth(2)).toHaveText("Opp. rank");
  await expect(first.locator(".pb-name img")).toHaveAttribute("alt", "BOS");
  await expect(first.locator(".pb-game img")).toHaveAttribute("alt", "TOR");
  await expect(rows.nth(1).locator(".pb-game")).toContainText("@");
  await expect(rows.last().locator(".pb-game .fallback")).toHaveText("OTT");
  await expect(rank).toHaveText("#1SA/G");
  await expect(rank).toHaveAttribute("title", /#1 of 32 in shots allowed.*Weak defense/);
  await expect(rows.last().locator(".pb-rank-badge")).toHaveText("—");
  const colors = () => rows.locator(".pb-rank-badge").evaluateAll(nodes => nodes.map(n => getComputedStyle(n).backgroundColor));
  for (const [i, band] of bands.entries()) {
    await expect(rows.nth(i).locator(".pb-rank-badge")).toHaveClass("pb-rank-badge " + band);
  }
  const over = await colors();
  expect(new Set(over).size).toBe(5);
  expect(over[0]).toBe("rgb(74, 43, 43)");
  expect(over[4]).toBe("rgb(36, 68, 56)");
  await page.getByRole("button", { name: "Under", exact: true }).first().click();
  await expect(rank).toHaveText("#1SA/G");
  await expect(rank).toHaveAttribute("title", /Weak defense/);
  expect(await colors()).toEqual(over);
  await page.getByRole("button", { name: "Points", exact: true }).click();
  await expect(rank).toHaveText("#32GA/G");
  await expect(rank).toHaveAttribute("title", /Strong defense/);
  expect(await colors()).toEqual([over[4], over[3], over[2], over[1], over[0], over[5]]);
  await page.getByRole("button", { name: "Opp. rank", exact: true }).click();
  await expect(rank).toHaveText("#1GA/G");
  await expect(rows.last().locator(".pb-rank-badge")).toHaveText("—");
  await page.getByLabel("Search player, team or opponent").fill("TOR");
  await expect(rows).toHaveCount(1);
  await page.setViewportSize({ width: 320, height: 800 });
  const oppBox = (await first.locator(".pb-game").boundingBox())!;
  const rankBox = (await rank.boundingBox())!;
  expect(rankBox.x).toBeGreaterThan(oppBox.x);
  expect(rankBox.y).toBe(oppBox.y);
  await first.locator(".pb-name button[aria-expanded]").click();
  await expect(page.locator(".pb-log img").first()).toHaveAttribute("alt", "NYR");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("visible board reads only changed games and keeps filters without spending", async ({ page }) => {
  const day = "2027-01-02";
  await page.clock.install({ time: new Date(day + "T16:00:00Z") });
  const calls: string[] = [];
  let version = 1;
  await page.route("**/api/**", route => {
    const url = new URL(route.request().url());
    calls.push(route.request().method() + " " + url.pathname + (url.searchParams.get("game_id") || ""));
    if (url.pathname.endsWith("versions"))
      return route.fulfill({json: { props: { "123": { fetched: version }, "456": { fetched: 1 } } }});
    const data = fixture();
    data.date = day;
    data.games["123"].frames.at(-1)!.prices["18"].shots[0][2][0][2] = -120 - version;
    data.games["123"].frames.at(-1)!.prices["18"].shots[0][2][0][3] = -120 - version;
    return route.fulfill({ json: data });
  });
  await page.goto("/props?date=" + day);
  await page.getByLabel("Line", { exact: true }).selectOption("all");
  await expect(page.locator(".pb-row").filter({hasText:"-121"})).toBeVisible();
  await page.clock.fastForward(61000);
  await expect.poll(() => calls.filter(c => c.endsWith("versions")).length).toBeGreaterThanOrEqual(2);
  expect(calls.filter(c => c.includes("/api/props"))).toEqual(["GET /api/props"]);
  await page.evaluate(() => Object.defineProperty(document, "hidden", { value: true, configurable: true }));
  version++;
  const n = calls.length;
  await page.clock.fastForward(61000);
  expect(calls).toHaveLength(n);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(page.locator(".pb-row").filter({hasText:"-122"})).toBeVisible();
  await expect(page.getByLabel("Line", { exact: true })).toHaveValue("all");
  expect(calls.filter(c => !c.endsWith("versions"))).toEqual(["GET /api/props", "GET /api/props123"]);
});
