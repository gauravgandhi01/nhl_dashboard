import { test, expect } from "@playwright/test";

function modelFixture() {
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
  return data;
}

test("Novig first-period sides show individual amounts on keyboard focus", async ({ page }) => {
  const data = modelFixture();
  const price = { bookmaker: "novig", name: "Novig", total: 1.5, over: -130, under: 110,
    over_bet_limit: 98, under_bet_limit: 42 };
  await page.route("**/api/**", route =>
    route.fulfill({json: route.request().url().includes("/odds?")
      ? {prices: {123: price}, status: "available"} : data}));
  await page.goto("/first-period?date=" + data.date);
  const sides = page.locator(".fp-price [data-novig]");
  await sides.first().focus();
  await expect(page.getByRole("tooltip")).toContainText("$98.00");
  await sides.last().focus();
  await expect(page.getByRole("tooltip")).toContainText("$42.00");
});

test("cards require two confirmed or likely goalies for projections but always retain odds", async ({ page }) => {
  const data = modelFixture();
  const cases = [
    ["Confirmed", "Confirmed", true],
    ["Confirmed", "Likely", true],
    ["Likely", "Confirmed", true],
    ["Likely", "Likely", true],
    ["Unconfirmed", "Confirmed", false],
    ["Likely", "Unconfirmed", false],
    ["Unconfirmed", "Unconfirmed", false],
    ["Unknown", "Likely", false],
    ["Confirmed", "Unknown", false],
  ] as const;
  const prices: Record<number, object> = {};
  data.matchups = cases.map(([away, home], i) => {
    const match = structuredClone(data.matchups[0]);
    match.game.id += i;
    match.away.starter.status = away;
    match.home.starter.status = home;
    if (away === "Unknown") match.away.starter.name = "";
    if (home === "Unknown") match.home.starter.name = "";
    prices[match.game.id] = { bookmaker: "fanduel", name: "FanDuel", total: 1.5, over: -130, under: 110 };
    return match;
  });
  await page.route("**/api/**", (route) =>
    route.fulfill({ json: route.request().url().includes("/odds?") ? { prices, status: "available" } : data }),
  );
  await page.goto("/first-period?date=" + data.date);
  for (const [i, [, , visible]] of cases.entries()) {
    const card = page.locator(`.fp-card[href*="/matchups/${data.matchups[i].game.id}?"]`);
    await expect(card.locator(".fp-price")).toContainText("FD");
    await expect(card.locator(".fp-prediction")).toHaveCount(visible ? 1 : 0);
  }
});

test("first-period model shows evidence and supports local goalie scenarios", async ({ page }) => {
  const calls: string[] = [];
  const data = modelFixture();
  const { date } = data;
  Object.assign(data.matchups[0].game, { state: "OFF" });
  let price = { bookmaker: "fanduel", name: "FanDuel", total: 1.5, over: -130, under: 110 };
  await page.route("**/api/**", (route) => {
    calls.push(route.request().method() + " " + route.request().url());
    return route.fulfill({
      json: route.request().url().includes("/odds?")
        ? { prices: { 123: price }, status: "available" }
        : data,
    });
  });
  for (const [width, home, outcome, color] of [
    [1440, 2, "over", "rgb(147, 203, 177)"],
    [375, 0, "under", "rgb(216, 170, 164)"],
  ] as const) {
    Object.assign(data.matchups[0], { result: { away: 1, home } });
    await page.setViewportSize({ width, height: 920 });
    await page.goto("/first-period?date=" + date);
    const result = page.getByRole("group", { name: `First-period result, BOS 1, TOR ${home}, ${outcome} 1.5` });
    await expect(result).toHaveText(`1–${home}`);
    await expect(result.locator("strong")).toHaveCSS("color", color);
    const scoreBox = await result.boundingBox();
    const matchupBox = await page.locator(".fp-card .card-matchup").boundingBox();
    expect(scoreBox!.x + scoreBox!.width / 2).toBeCloseTo(matchupBox!.x + matchupBox!.width / 2, 0);
    const projection = page.getByRole("group", { name: "Projected first-period goals 2.00, fair American odds for over 1.5 -146" });
    const priceRow = page.locator(".fp-card-footer .fp-price");
    await expect(projection.locator("span")).toHaveText(["2.00", "-146"]);
    await expect(priceRow).toContainText("FD 1P");
    await expect(priceRow.getByRole("img", { name: "FanDuel" })).toBeVisible();
    // Keep the two measurements on the same font metrics.
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    const oddsBox = await priceRow.boundingBox();
    const projectionBox = await projection.boundingBox();
    expect(Math.abs(projectionBox!.y - oddsBox!.y)).toBeLessThanOrEqual(3);
    expect(projectionBox!.x - (oddsBox!.x + oddsBox!.width)).toBeCloseTo(8, 0);
    const card = await page.locator(".fp-card").boundingBox();
    const bar = await page.locator(".fp-card-footer").boundingBox();
    expect(card!.width - bar!.width).toBeLessThan(24);
    await page.locator(".fp-evidence summary").click();
    await expect(page.locator(".fp-evidence")).toContainText("390 games backtested");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.locator(".fp-card").click();
    await expect(page.locator(".fp-mean")).toContainText("2.00");
    await expect(page.locator(".fp-price")).toContainText("FD 1P");
    await expect(result).toHaveText(`1–${home}`);
    const before = calls.length;
    await page.getByLabel("BOS projection goalie").selectOption("2");
    await expect(page.locator(".fp-mean")).toContainText("1.85");
    await expect(page.locator(".fp-scenario")).toContainText("TOR 0.85");
    await page.getByRole("button", { name: "Reset to 2.00 goals" }).click();
    await expect(page.locator(".fp-mean")).toContainText("2.00");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(calls.length).toBe(before);
  }
  for (const [bookmaker, name] of [["draftkings", "DraftKings"], ["ballybet", "Bally Bet"]]) {
    price = { ...price, bookmaker, name };
    await page.goto("/first-period?date=" + date);
    await expect(page.locator(".fp-price")).toContainText("Unavailable");
    await expect(page.locator(".fp-price")).not.toContainText(/DK|BB/);
  }
  expect(calls.every((c) => c.startsWith("GET "))).toBe(true);
});

test("V2 evidence, saved pairs and goalie scenarios stay local on desktop and mobile", async ({ page }) => {
  const data = modelFixture();
  const match = data.matchups[0];
  const metric = { n: 401, predicted: 0.52, observed: 0.58, brier: 0.2443, log_loss: 0.68, auc: 0.59 };
  const evaluation = {
    rotation: metric,
    starters: metric,
    v1: metric,
    league: metric,
    verified_pairs: 401,
    intervals: { v1: [-0.002, 0.003], league: [-0.002, 0.003] },
    calibration: [{ lower: 50, n: 401, predicted: 0.52, observed: 0.58 }],
  };
  Object.assign(data.model, {
    research: {
      params: { family: "poisson" },
      trained: 1797725851,
      seasons: [20232024, 20242025, 20252026, 20262027],
      live_games: 566,
      issues: {},
      current: evaluation,
      holdout: { ...evaluation, rotation: { ...metric, n: 1147 } },
      prospective: { n: 2, predicted: 0.5, observed: 0.5, brier: 0.25, market_brier: 0.26 },
    },
  });
  const first = { over: -110, under: -110, at: 1797720000, forecast: { over: 0.52 } };
  const latest = { over: -120, under: 100, at: 1797725000, forecast: { over: 0.55 } };
  const history = { actual: 2, pairs: [
    { book: "fanduel", name: "FanDuel", total: 1.5, first, latest },
    { book: "draftkings", name: "DraftKings", total: 1.5, first, latest },
    { book: "ballybet", name: "Bally Bet", total: 1.5, first, latest },
  ] };
  const scenario = { away_goals: 1, home_goals: 1, total: 2, over: 0.55, goals: [0.15, 0.3, 0.25, 0.3] };
  const profile = { games: 19, xgf: 1.1, xga: 0.7, nets: { "0": { sample: 0 } } };
  Object.assign(match, {
    v1: match.projection,
    projection: {
      ...match.projection,
      over: 0.55,
      profiles: { away: profile, home: profile },
      scenarios: {
        "1/1": scenario,
        "2/1": { ...scenario, home_goals: 0.75, over: 0.45, goals: [0.2, 0.35, 0.25, 0.2] },
      },
    },
  });
  const calls: string[] = [];
  let total = 1.5;
  const best = {
    over: -110, over_bookmaker: "fanduel", over_name: "FanDuel",
    under: 116, under_bookmaker: "prophetx", under_name: "ProphetX", under_effective: 113.68,
    fair_over: 0.5, paired_books: 3,
  };
  await page.route("**/api/**", (route) => {
    const url = route.request().url();
    calls.push(route.request().method() + " " + url);
    return route.fulfill({
      json: url.includes("/history/")
        ? history
        : url.includes("/odds?")
          ? { prices: { 123: { ...best, total } }, status: "available" }
          : data,
    });
  });
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/first-period?date=" + data.date);
    const price = page.locator(".fp-card-footer .fp-price");
    await expect(price).toContainText("O -110 FD");
    await expect(price).toContainText("U +116 PX");
    await expect(price.locator('[aria-label="Under 1.5 +116 at ProphetX"]')).toHaveAttribute("title", /after fees \+114/);
    await expect(page.locator(".fp-card-footer .fp-gap")).toHaveCount(0);
    await expect(page.locator(".fp-card-footer .fp-prediction > span")).toHaveText(["2.00", "-122"]);
    await page.locator(".fp-v2 summary").click();
    await expect(page.locator(".fp-v2")).toContainText("No clear advantage");
    await expect(page.locator(".fp-v2")).toContainText("Market Brier 0.2600");
    await page.getByRole("button", { name: /holdout/ }).click();
    await expect(page.locator(".fp-results")).toContainText("1147 games");
    await page.locator(".fp-card").click();
    await expect(page.locator(".fp-price")).toContainText("U +116 PX");
    await expect(page.locator(".fp-gap")).toContainText("Consensus no-vig O1.5");
    await expect(page.locator(".fp-book-history")).toContainText("Final first period · 2 goals");
    await expect(page.locator(".fp-book-history tbody tr")).toHaveCount(1);
    await expect(page.locator(".fp-book-history tbody")).toContainText("FD");
    await expect(page.locator(".fp-book-history tbody")).toContainText("55.0%");
    await expect(page.locator(".fp-gap")).toContainText("+5.0 pp");
    const count = calls.length;
    await page.getByLabel("BOS projection goalie").selectOption("2");
    await expect(page.locator(".fp-mean")).toContainText("1.75");
    await expect(page.locator(".fp-gap")).toContainText("-5.0 pp");
    await page.getByRole("button", { name: /Reset to/ }).click();
    await expect(page.locator(".fp-gap")).toContainText("+5.0 pp");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(calls.length).toBe(count);
  }
  total = 2.5;
  await page.goto("/first-period?date=" + data.date);
  await expect(page.locator(".fp-price")).toContainText("2.5");
  await expect(page.locator(".fp-gap")).toHaveCount(0);
  expect(calls.every((c) => c.startsWith("GET "))).toBe(true);
});

test("V3 reports the correct replay seasons and updates the V2 comparison with the goalie", async ({page}) => {
  const data=modelFixture();
  const match=data.matchups[0];
  const metric={n:419,predicted:.55,observed:.59,brier:.2416,log_loss:.676,auc:.577};
  const evaluation={
    rotation:metric,starters:metric,league:metric,v1:metric,v2:{...metric,brier:.2444},
    counts:{observed:[.16,.25,.31,.28],v2:[.17,.30,.27,.26],v3:[.16,.29,.29,.26]},
    intervals:{v1:[-.003,-.001],v2:[-.005,-.0002],league:[-.006,.003]},calibration:[],verified_pairs:419
  };
  Object.assign(data.model,{research:{
    params:{family:"adaptive_poisson"},trained:1797725851,live_games:584,issues:{},
    adjustment:{n:584,over:.025},seasons:[20212022,20222023,20232024,20242025,20252026,20262027],
    current:evaluation,holdout:{...evaluation,rotation:{...metric,n:1147}},prospective:{n:0}
  }});
  const scenario={away_goals:.9,home_goals:.95,total:1.85,over:.55,goals:[.16,.29,.29,.26],
                  v2:{total:1.76,over:.52}};
  Object.assign(match.projection,scenario,{scenarios:{
    "1/1":scenario,"2/1":{...scenario,home_goals:.8,total:1.7,v2:{total:1.61,over:.49}}
  }});
  await page.route("**/api/**",route=>{
    const url=route.request().url();
    return route.fulfill({json:url.includes("/history/")?{pairs:[]}:url.includes("/odds?")?
      {prices:{},status:"unavailable"}:data});
  });
  for(const width of [1440,375]){
    await page.setViewportSize({width,height:900});
    await page.goto("/first-period?date="+data.date);
    await page.locator(".fp-v2 summary").click();
    await expect(page.locator(".fp-v2")).toContainText("V3 · Over 1.5");
    await expect(page.locator(".fp-v2")).toContainText("+2.5 pp");
    await expect(page.locator(".fp-v2")).toContainText("2026–27 current test");
    await expect(page.locator(".fp-v2")).toContainText("V3 rotation minus V2");
    await page.getByRole("button",{name:"2025–26 replay"}).click();
    await expect(page.locator(".fp-results")).toContainText("1147 games");
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.locator(".fp-card").click();
    await expect(page.locator(".fp-v2-comparison")).toContainText("52.0%");
    await page.getByLabel("BOS projection goalie").selectOption("2");
    await expect(page.locator(".fp-v2-comparison")).toContainText("49.0%");
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  }
});
