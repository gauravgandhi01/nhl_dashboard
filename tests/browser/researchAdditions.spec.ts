import { expect, test, type Page, type Route } from "@playwright/test";
import { countWindow, formatCount, gameLogRows } from "../../src/lineCounts";

const date = "2026-10-04";
const source = { source: "NHL", url: "https://example.test", retrieved_at: null, status: "available" };
const shots = [3, 2, 2, 1, 0, 4, 2, 1, 5, 2];

test("line counts drop missing values and separate integer pushes", () => {
  expect(formatCount(countWindow(shots, 1.5, 5)!)).toBe("3/5");
  expect(formatCount(countWindow(shots, 1.5, 10)!)).toBe("7/10");
  expect(formatCount(countWindow(shots, 2, 5)!)).toBe("1/5 · 2 pushes");
  expect(countWindow([2, null, 1], 1.5, 5)).toEqual({ games: 2, over: 1, under: 1, push: 0 });
  expect(countWindow([], 0.5, null)?.games).toBe(0);
});

test("a hover log lists the stat beside the opponent", () => {
  const logged = gameLogRows({
    goals: [1], assists: [0], points: [2, 1, null], shots: [3],
    opponents: ["BOS", "MTL", null],
    home: [false, true, false],
  }, "points", 0.5);
  expect(logged && !logged.empty && logged).toMatchObject({
    label: "PTS",
    earlier: 0,
    rows: [
      { where: "@", opponent: "BOS", value: 2 },
      { where: "vs", opponent: "MTL", value: 1 },
      { where: "", opponent: null, value: null },
    ],
  });
  const long = gameLogRows({
    goals: [], assists: [], points: Array.from({ length: 12 }, (_, i) => i), shots: [],
  }, "points", 0.5);
  expect(long && !long.empty && long.rows).toHaveLength(10);
  expect(long && !long.empty && long.earlier).toBe(2);
  expect(gameLogRows({ goals: [], assists: [], points: [], shots: [] }, "shots", 1.5)?.empty).toBe(true);
  expect(gameLogRows(null, "points", 0.5)).toBeNull();
});

function quote(point: number | null, side = point == null ? "yes" : "over", price = 120) {
  return {
    side, price, bookmaker: "fanduel", book: "FanDuel",
    market: "player_shots_on_goal", updated_at: "2026-10-04T12:00:00Z",
  };
}
function propLine(point: number | null, market = "player_shots_on_goal", price = 120) {
  return {
    id: `${market}:${point}`, market, point, alternate: false,
    quotes: [quote(point, point == null ? "yes" : "over", price), ...(point == null ? [] : [{ ...quote(point, "under"), price: -140 }])],
  };
}

function skater(id: number, name: string, points = 10) {
  const stats = {
    games: 10, goals: 1, assists: 1, points, points_pg: points / 10, shots_pg: 2,
    toi_pg: 900, powerPlayPoints: 0, point_games_pct: 40, attempts_pg: 2,
    shots60: 8, points60: 2, ixg60: 0.4, hd60: 0.2,
  };
  return {
    id, name, position: "C", team: "TOR", logo: "", game_id: 1, opponent: "BOS",
    home: false, season_label: "2026-27",
    windows: { last5: stats, last10: stats, season: stats },
    log: id === 7 ? { goals: [1, 0, 1, 0, 0], assists: [0, 1, 0, 0, 1], points: [1, 1, 1, 0, 1], shots } : { goals: [], assists: [], points: [], shots: [] },
    stats_source: source, advanced_source: source, roster_source: source,
  };
}

const players = {
  date, as_of: date, players: [skater(7, "Alex Skater", 0), ...Array.from({ length: 24 }, (_, i) => skater(100 + i, `Other Skater ${i}`, 20 - i))],
  games: [{ id: 1 }], periods: [], sources: [], error: null,
};
const props = {
  date, configured: true, manual_refresh_enabled: false, error: null, max_credits_per_game: 10,
  games: {
    "1": {
      game_id: 1, eligible: true, status: "fresh", retrieved_at: "2026-10-04T12:00:00Z",
      error: null, unmatched_names: [],
      players: {
        "7": {
          id: 7, name: "Alex Skater", team: "TOR",
          markets: {
            shots: [propLine(1.5, "player_shots_on_goal", -150), propLine(2)],
            points: [propLine(0.5, "player_points", 180)],
            assists: [], anytime: [], goals: [],
            first_goal: [propLine(null, "player_goal_scorer_first")],
          },
        },
      },
    },
  },
};

async function stubPlayers(page: Page) {
  await page.route("**/api/players?*", (route) => route.fulfill({ json: players }));
  await page.route("**/api/player-props**", (route) => route.fulfill({ json: props }));
}

test("a player link expands that skater and shows appearance counts", async ({ page }) => {
  await stubPlayers(page);
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 700 });
    await page.goto(`/players?date=${date}&player=7`);
    const row = page.locator("tr", { has: page.getByRole("button", { name: "Alex Skater" }) });
    await expect(row).toBeVisible();
    const box = await row.boundingBox();
    expect(box && box.y >= 0 && box.y < 700).toBeTruthy();
    const shotsGroup = page.getByRole("group", { name: "Shots on goal" });
    await expect(shotsGroup).toContainText("3/5");
    await shotsGroup.getByRole("button", { name: "Next Shots on goal line" }).click();
    await expect(shotsGroup).toContainText("1/5 · 2 pushes");
    await expect(page.getByRole("group", { name: "First goalscorer" })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
  await page.goto(`/players?date=${date}&player=404`);
  await expect(page.getByText("This player is not on the skater list.")).toBeVisible();
});

function team(abbrev: string) {
  return { id: 1, abbrev, name: abbrev, logo: "", record: "1-0-0", score: null, starter: { name: null, status: "Unknown", updated_at: null } };
}
function slateGame(id: number, away: string, home: string, schedule = "OK") {
  return {
    id, date, season: 20262027, start: "2026-10-04T23:00:00Z", state: "FUT",
    schedule_state: schedule, game_type: 2, venue: "Arena", period: null, clock: null,
    away: team(away), home: team(home),
  };
}
function cardSide(basis: string, signals: { id: string; label: string; detail: string }[] = []) {
  return { signals, summary: {}, advanced: {}, form: [], goalie: { name: "Goalie", basis, stats: {}, advanced_games: 0 } };
}

test("slate filters and the next-game button", async ({ page }) => {
  const games = [slateGame(1, "TOR", "BOS"), slateGame(2, "NYR", "MTL"), slateGame(3, "BUF", "PIT", "PPD")];
  const slate = {
    date, games, error: null, sources: [], next_date: null,
    comparisons: {
      1: { season_label: "2026-27", previous_season: false, away: cardSide("Likely", [{ id: "back_to_back", label: "B2B", detail: "Played last night" }]), home: cardSide("Unconfirmed") },
      2: { season_label: "2026-27", previous_season: false, away: cardSide("Confirmed"), home: cardSide("Likely") },
      3: { season_label: "2026-27", previous_season: false, away: cardSide("Unknown"), home: cardSide("Unknown") },
    },
  };
  await page.route("**/api/slate?*", (route) => route.fulfill({ json: slate }));
  await page.route("**/api/odds/**", (route) => route.fulfill({ json: { date, configured: false, prices: {}, totals: {}, error: null } }));
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/?date=${date}`);
    await expect(page.locator(".game-card")).toHaveCount(2);
    await expect(page.getByRole("button", { name: /Postponed/ })).toHaveCount(0);
    await expect(page.getByLabel("Slate team")).toHaveCount(0);
    const toggles = page.locator(".toolbar-right .slate-filter-toggles");
    const refresh = page.locator(".toolbar-right .refresh-actions");
    const toggleBox = await toggles.boundingBox();
    const refreshBox = await refresh.boundingBox();
    const toolbarBox = await page.locator(".toolbar").boundingBox();
    const cardBox = await page.locator(".game-card").first().boundingBox();
    expect(toggleBox && refreshBox && toolbarBox && cardBox).toBeTruthy();
    expect(Math.abs(toggleBox!.y - refreshBox!.y)).toBeLessThan(4);
    expect(refreshBox!.x - (toggleBox!.x + toggleBox!.width)).toBeLessThan(16);
    expect(cardBox!.y).toBeLessThan(toolbarBox!.y + toolbarBox!.height + 24);
    await page.getByRole("button", { name: "Back-to-back" }).click();
    await expect(page.locator(".game-card")).toHaveCount(1);
    await page.getByRole("button", { name: "Confirmed starter" }).click();
    await expect(page.getByRole("heading", { name: "No matching games" })).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page.locator(".game-card")).toHaveCount(2);
    await page.getByRole("button", { name: "Confirmed starter" }).click();
    await expect(page.locator(".game-card")).toHaveCount(1);
    await expect(page.locator(".game-card")).toContainText("NYR");
    await page.getByRole("button", { name: "Confirmed starter" }).click();
    await expect(page.locator(".game-card")).toHaveCount(2);
    await expect(page.locator(".game-card", { hasText: "BUF" })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
});

test("an empty slate offers the next date with a game", async ({ page }) => {
  await page.route("**/api/slate?*", (route: Route) => {
    const requested = new URL(route.request().url()).searchParams.get("date");
    return route.fulfill({
      json: {
        date: requested, games: requested === "2026-10-07" ? [slateGame(9, "TOR", "BOS")] : [],
        comparisons: {}, sources: [], error: null,
        next_date: requested === date ? "2026-10-07" : null,
      },
    });
  });
  await page.route("**/api/odds/**", (route) => route.fulfill({ json: { date, configured: false, prices: {}, error: null } }));
  await page.goto(`/?date=${date}`);
  await expect(page.getByRole("heading", { name: "No games scheduled" })).toBeVisible();
  await page.getByRole("button", { name: /Next games/ }).click();
  await expect(page).toHaveURL(/date=2026-10-07/);
  await expect(page.locator(".game-card")).toHaveCount(1);
});

function side(abbrev: string, withPlayer: boolean) {
  return {
    team: team(abbrev), summary: {}, advanced: {}, recent: [],
    rest: { days: 2, back_to_back: false },
    starter: { name: null, status: "Unknown", updated_at: null },
    goalies: [], roster: withPlayer ? [{ id: 7, name: "Alex Skater", position: "C", stats: { goals: 3, assists: 2, points: 5 } }] : [],
    roster_source: source,
    lineup: withPlayer ? { sections: { "Forward Line 1": ["Alex Skater", "Hurt Player"] }, updated_at: null } : null,
    lineup_usage: {},
    lineup_logs: withPlayer ? {
      "7": {
        goals: [1, 0, 0, 1, 0], assists: [1, 1, 1, 0, 0], points: [2, 1, 1, 0, 1],
        shots: [3, 2, null, 1, 0],
        opponents: ["BOS", "MTL", "DET", "BUF", "PIT"],
        home: [false, true, false, true, null],
      },
    } : {},
    lineup_player_ids: withPlayer ? { "Alex Skater": 7, "Hurt Player": null } : {},
    lineup_source: source,
    injuries: withPlayer ? [{ name: "Alex Skater", player_id: 7, status: "Day-To-Day", note: "Lower body", updated_at: "2026-10-04T00:00:00Z" }] : [],
    injury_source: source, stats_source: source,
  };
}

test("line, injury, and streak names open the player", async ({ page }) => {
  await stubPlayers(page);
  await page.route("**/api/matchups/**", (route) => route.fulfill({
    json: {
      game: { ...slateGame(1, "TOR", "BOS"), away: team("TOR"), home: team("BOS") },
      season: 20262027, season_label: "2026-27", previous_season: false, window: "season", as_of: date,
      away: side("TOR", true), home: side("BOS", false), sources: [],
    },
  }));
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`/matchups/1?date=${date}&tab=lineups`);
    await page.evaluate(() => document.fonts.ready);
    const player = page.locator(".line-player").first();
    const pts = player.locator(".has-count-tip", { hasText: "PTS" });
    const odds = player.locator(".compact-props");
    const ptsBox = await pts.boundingBox();
    const ptsLabel = await pts.locator(".compact-prop-label").boundingBox();
    const cardBox = await player.boundingBox();
    expect(await odds.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(ptsBox && ptsLabel && ptsLabel.x <= ptsBox.x + 2).toBeTruthy();
    if ((cardBox?.width || 0) > 180) expect(ptsBox!.height).toBeLessThan(20);
    const ptsPrice = pts.locator(".prop-quote b");
    const sogPrice = player.locator(".has-count-tip", { hasText: "SOG" }).locator(".prop-quote b");
    await expect(ptsPrice).toHaveClass(/odds-lean-long/);
    await expect(ptsPrice).toHaveCSS("color", "rgb(215, 192, 154)");
    await expect(sogPrice).toHaveClass(/odds-lean-short/);
    await expect(sogPrice).toHaveCSS("color", "rgb(142, 195, 222)");
    expect(await pts.locator(".compact-prop-label").evaluate((el) => getComputedStyle(el).color)).not.toBe("rgb(215, 192, 154)");
    const ptsLog = pts.locator(".line-log");
    await page.mouse.move(0, 0);
    await expect(ptsLog).toHaveCSS("opacity", "0");
    await pts.hover();
    await expect(ptsLog).toHaveCSS("opacity", "1");
    const ptsRows = ptsLog.locator(".line-log-row");
    await expect(ptsRows).toHaveCount(5);
    await expect(ptsRows.nth(0)).toContainText("@ BOS");
    await expect(ptsRows.nth(0)).toContainText("2");
    await expect(ptsRows.nth(1)).toContainText("vs MTL");
    await expect(ptsRows.nth(1)).toContainText("1");
    await expect(ptsLog).not.toContainText("L5");
    await expect(ptsLog).not.toContainText("3/5");
    const sog = player.locator(".has-count-tip", { hasText: "SOG" });
    await sog.hover();
    const sogRows = sog.locator(".line-log-row");
    await expect(sog.locator(".line-log")).toHaveCSS("opacity", "1");
    await expect(ptsLog).toHaveCSS("opacity", "0");
    await expect(sogRows.nth(0)).toContainText("@ BOS");
    await expect(sogRows.nth(0)).toContainText("3");
    await expect(sogRows.nth(2)).toContainText("—");
    await expect(sogRows.nth(4)).toContainText("PIT");
    await expect(sogRows.nth(4)).not.toContainText("@");
    await expect(sogRows.nth(4)).not.toContainText("vs");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
  await page.setViewportSize({ width: 1440, height: 800 });
  await page.goto(`/matchups/1?date=${date}&tab=lineups`);
  await expect(page.locator(".line-player-heading", { hasText: "H. Player" }).locator("a")).toHaveCount(0);
  await page.getByRole("link", { name: "A. Skater" }).click();
  await expect(page).toHaveURL(new RegExp(`/players\\?date=${date}&player=7`));
  await expect(page.locator(".player-name[aria-expanded='true']")).toContainText("Alex Skater");
  await expect(page.locator(".player-expanded strong")).toHaveCount(0);
  await page.goBack();
  await page.getByRole("link", { name: "Alex Skater" }).click();
  await expect(page).toHaveURL(new RegExp(`/players\\?date=${date}&player=7`));

  await page.route("**/api/streaks?*", (route) => route.fulfill({
    json: {
      date, scope: "tonight", toi_window: "last10", season_label: "2026-27", as_of: date,
      retrieved_at: null, ready: true, stale: false, error: null,
      build: { status: "ready", done: 1, total: 1 },
      schedule_available: true, schedule_stale: false,
      coverage: { partial: false, eligible_players: 1, skipped_players: 0, ambiguous_players: 0, roster_coverage: 32, roster_total: 32 },
      sources: [],
      boards: [{
        id: "points10", title: "Points", period: "Last 10 appearances", kind: "skater", unit: "count",
        entries: [{
          id: 7, name: "Alex Skater", team: "TOR", position: "C", logo: "", rank: 1, value: 8,
          sample_size: 10, lower_bound: false, latest_game: "2026-10-01", start_date: "2026-09-01",
          end_date: "2026-10-01", seasons: ["2026-27"], stale: false, recent: [],
          matchups: [{ game_id: 1, opponent: "BOS", home: false }],
          log: { goals: [1], assists: [1], points: [2, 1, 1, 0, 1], shots },
        }],
      }, {
        id: "win_streak", title: "Active win streak", period: "Consecutive decisions", kind: "goalie", unit: "count",
        entries: [{
          id: 8, name: "Goalie Name", team: "TOR", position: "G", logo: "", rank: 1, value: 3,
          sample_size: 3, lower_bound: false, latest_game: "2026-10-01", start_date: "2026-09-01",
          end_date: "2026-10-01", seasons: ["2026-27"], stale: false, recent: [],
          matchups: [{ game_id: 1, opponent: "BOS", home: true }],
        }],
      }],
    },
  }));
  await page.goto(`/streaks?date=${date}`);
  await expect(page.getByRole("link", { name: "Alex Skater" })).toBeVisible();
  await page.getByRole("button", { name: "Goaltenders" }).click();
  await expect(page.getByText("Goalie Name")).toBeVisible();
  await expect(page.getByRole("link", { name: "Goalie Name" })).toHaveCount(0);
  await page.getByRole("button", { name: "Skaters" }).click();
  await page.getByRole("link", { name: "Alex Skater" }).click();
  await expect(page).toHaveURL(new RegExp(`/players\\?date=${date}&player=7`));
  await expect(page.locator(".player-expanded")).toContainText("4/5");
});

test("slate keeps best sportsbook prices separate from sharp-book movement", async ({page})=>{
  const game=slateGame(1,"TOR","BOS");
  const calls:string[]=[];
  await page.route("**/api/slate?*",route=>route.fulfill({json:{
    date,games:[game],comparisons:{1:{away:cardSide("Likely"),home:cardSide("Likely")}}
  }}));
  await page.route("**/api/odds/**", route => {
    const refreshed = route.request().method() === "POST";
    return route.fulfill({json:{
      date, manual_refresh_enabled:true, status:refreshed?"available":"not_loaded",
      prices:refreshed?{1:[{
        name:"Best available",bookmaker:"best",away:155,home:-145,
        away_bookmaker:"novig",away_name:"Novig",home_bookmaker:"fanduel",home_name:"FanDuel",
        away_bet_limit:1234.5,away_updated_at:"2026-12-30T20:00:00Z"
      }]}:{},
      pinnacle_openers:refreshed?{1:{source:"first",away:130,home:-150}}:{},
      totals:refreshed?{1:{total:6,over:110,under:-115,over_name:"Novig",over_bet_limit:25,under_name:"FanDuel"}}:{}
    }});
  });
  await page.route("**/api/odds/moneyline/history/1",route=>{
    calls.push(route.request().method());
    const obs = (hour:string, away:number, home:number, total:number) => ({
      at:date+"T"+hour+":00:00Z",last_at:date+"T"+hour+":00:00Z",away,home,total,over:105,under:-115
    });
    return route.fulfill({json:[
      {key:"pinnacle",name:"Pinnacle",can_load_opener:true,observations:[obs("13",130,-150,6),obs("14",140,-160,6.5)]},
      {key:"novig",name:"Novig",observations:[obs("14",155,-165,6)]},
    ]});
  });
  await page.route("**/api/matchups/**",route=>route.fulfill({json:{
    game,season_label:"2026-27",as_of:date,away:side("TOR",true),home:side("BOS",false),sources:[]
  }}));
  await page.goto("/?date="+date);
  const card = page.locator(".game-card");
  await expect(card).toBeVisible();
  await expect(card.locator(".team-moneyline")).toHaveCount(0);
  const openers = card.locator(".card-moneylines .sharp-moneylines");
  await expect(openers).toHaveCount(0);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await page.getByRole("button", {name:"Refresh moneylines + totals"}).click();
  await expect(card.locator(".team-moneyline")).toHaveText(["+155NV","-145FD"]);
  const tip = page.locator(".novig-tooltip");
  await card.locator(".team-moneyline").first().hover();
  await expect(tip).toContainText("$1,234.50 available at this price");
  await expect(tip).toContainText("+155");
  await expect(tip).toContainText("3:00 PM ET");
  await card.locator(".team-moneyline").last().hover();
  await expect(tip).toHaveCount(0);
  await card.locator(".total-price").last().hover();
  await expect(tip).toContainText("$25.00");
  await page.keyboard.press("Escape");
  await expect(tip).toHaveCount(0);
  await expect(card.getByLabel("Game total 6", {exact:true})).toBeVisible();
  await expect(openers.locator("span")).toHaveText(["+130", "open", "-150"]);
  await expect(openers).toHaveAttribute("title", /First saved Pinnacle/);
  for (const width of [320, 375, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    const layout = await card.locator(".card-moneylines").evaluate(el => {
      const positions = (selector: string) => Array.from(el.querySelectorAll(selector), item => {
        const { x, width, top, bottom } = item.getBoundingClientRect();
        return { center: x + width / 2, top, bottom, size: parseFloat(getComputedStyle(item).fontSize) };
      });
      return {
        open: positions(".sharp-moneylines > span"),
        current: positions(".team-moneyline, .eyebrow"),
      };
    });
    for (const [i, opening] of layout.open.entries()) {
      expect(opening.bottom).toBeLessThan(layout.current[i].top);
      expect(Math.abs(opening.center - layout.current[i].center)).toBeLessThan(1);
      if (i !== 1) expect(opening.size).toBeLessThan(layout.current[i].size);
    }
  }
  await expect(card.locator(".puck-drop")).toHaveText("7:00 PM ET");
  await expect(card.locator(".card-stats")).not.toContainText(/median|AM ET|PM ET/i);
  await expect(card.locator('[title*="Updated"],[title*="Retrieved"]')).toHaveCount(0);
  expect(calls).toEqual([]);
  await card.click();
  await page.getByText(/Pregame movement/).click();
  await expect(page.locator(".movement-row")).toContainText("+130 → +140");
  await expect(page.locator(".puck-panel tbody tr")).toHaveCount(2);
  await expect(page.getByRole("img",{name:/win probability over time/})).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  const prices = page.locator(".movement-prices");
  expect(await prices.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy();
  await page.getByLabel("Sportsbook",{exact:true}).selectOption("novig");
  await expect(page.locator(".movement-row")).toContainText("+155");
  await expect(page.locator(".puck-panel tbody tr")).toHaveCount(1);
  await expect(page.getByRole("img",{name:/win probability over time/})).toHaveCount(0);
  expect(calls).toEqual(["GET"]);
  await page.route("**/api/odds/moneyline/openers/1",route=>{
    calls.push(route.request().method());
    return route.fulfill({json:[{
      key:"pinnacle",name:"Pinnacle",
      opener:{at:date+"T10:00:00Z",away:125,home:-145},
      observations:[{at:date+"T14:00:00Z",last_at:date+"T14:00:00Z",away:140,home:-160,total:6.5,over:100,under:-110}]
    }]});
  });
  await page.getByLabel("Sportsbook",{exact:true}).selectOption("pinnacle");
  await page.getByRole("button",{name:/Load game openers/}).click();
  await expect(page.locator(".movement-row")).toContainText("+125 → +140");
  await expect(page.locator(".movement-row")).toContainText("Open → Latest");
  await expect(page.getByRole("button",{name:/Load game openers/})).toHaveCount(0);
  expect(calls).toEqual(["GET","POST"]);
});

test("moneyline flag identifies only the shortening side and updates with the best odds", async ({ page }) => {
  const game = { ...slateGame(1, "EDM", "WSH"), start: "2099-12-29T00:00:00Z" };
  const b2b = { id: "back_to_back", label: "B2B", detail: "Played last night" };
  await page.route("**/api/slate?*", route => route.fulfill({ json: {
    date, games: [game], comparisons: { 1: { away: cardSide("Likely", [b2b]), home: cardSide("Likely") } },
  } }));
  const markets = [
    { away: 153, home: -160, source: "open" },  // WSH +2.2 pp
    { away: 112, home: -122, source: "first" }, // EDM shortens as an underdog
    { away: 140, home: -153, source: "open" },  // small movement
    { away: 200, home: -151, source: "open" },  // only opponent lengthened
    { away: 153, home: -160, source: "open", status: "stale" },
    { away: 153, home: null, source: "open" },
    { away: 153, home: -160, source: null },
  ];
  let index = 0;
  await page.route("**/api/odds/moneyline**", route => {
    if (route.request().method() === "POST") index++;
    const { away, home, source, status } = markets[index];
    return route.fulfill({ json: {
      date, status: status || "available", manual_refresh_enabled: true,
      prices: { 1: [{ bookmaker: "best", name: "Best available", away, home, away_name: "FanDuel", home_name: "Novig" }] },
      pinnacle_openers: source ? { 1: { away: 136, home: -151, source } } : {},
    } });
  });
  await page.goto("/?date=" + date);
  const card = page.locator(".game-card");
  const flag = card.locator(".signal-moneyline_move");
  const refresh = page.getByRole("button", { name: "Refresh moneylines + totals" });
  await expect(card.getByRole("img", { name: "EDM · B2B" })).toBeVisible();
  await expect(flag).toHaveCount(1);
  await expect(card.locator(".sharp-moneylines > span")).toHaveText(["+136", "open", "-151"]);
  await expect(card.locator(".sharp-moneylines")).toHaveAttribute("title", /First posted Pinnacle/);
  await card.getByRole("img", { name: "WSH · Moneyline shortened" }).hover();
  await expect(flag.getByRole("tooltip")).toContainText("Pinnacle open -151 → best available -160 at Novig");
  await expect(flag.getByRole("tooltip")).toContainText("2.2 percentage points");
  await page.setViewportSize({ width: 375, height: 860 });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await refresh.click();
  await card.getByRole("img", { name: "EDM · Moneyline shortened" }).click();
  await expect(flag.getByRole("tooltip")).toContainText("Pinnacle first seen +136 → best available +112 at FanDuel");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  for (const _ of markets.slice(2)) {
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await refresh.click();
    await expect(page.locator(".refresh-options [aria-busy=true]")).toHaveCount(0);
    await expect(flag).toHaveCount(0);
    await expect(card.getByRole("img", { name: "EDM · B2B" })).toBeVisible();
  }
  expect(index).toBe(markets.length - 1);
});

test("Daily Faceoff refresh checks just the selected date and updates the filtered slate", async ({ page }) => {
  const posts: string[] = [];
  let reads = 0;
  await page.route("**/api/**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST") {
      posts.push(url.pathname + url.search);
      return route.fulfill({ json: { date, mode: "direct", status: posts.length === 1 ? "available" : "stale" } });
    }
    if (url.pathname !== "/api/slate") {
      return route.fulfill({ json: { date, manual_refresh_enabled: false, prices: {} } });
    }
    reads++;
    const away = cardSide(posts.length ? "Confirmed" : "Likely");
    away.goalie.name = posts.length ? "New Starter" : "Earlier Report";
    return route.fulfill({ json: {
      date, games: [slateGame(1, "TOR", "BOS")], sources: [],
      comparisons: { 1: { season_label: "2026-27", away, home: cardSide("Unknown") } },
    } });
  });
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("/?date=" + date);
  await expect(page.getByTitle("Earlier Report")).toBeVisible();
  await page.getByRole("button", { name: "Confirmed starter" }).click();
  await expect(page.locator(".game-card")).toHaveCount(0);
  const trigger = page.getByRole("button", { name: "Refresh", exact: true });
  const goalies = page.getByRole("button", { name: /starting goalies from Daily Faceoff/ });
  await trigger.press("Enter");
  await expect(goalies).toBeVisible();
  await expect(page.getByRole("button", { name: /Refresh moneylines/ })).toHaveCount(0);
  await goalies.press("Escape");
  await expect(trigger).toBeFocused();
  await expect(goalies).toBeHidden();
  await trigger.click();
  await page.locator("main").click({ position: { x: 4, y: 4 } });
  await expect(goalies).toBeHidden();
  expect(posts).toEqual([]);
  await trigger.click();
  await goalies.click();
  await expect(page.getByTitle("New Starter")).toBeVisible();
  await expect(page.getByText("Starting goalies checked with Daily Faceoff.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirmed starter" })).toHaveAttribute("aria-pressed", "true");
  await trigger.click();
  await goalies.click();
  await expect(page.getByText(/Keeping the last goalie report/)).toBeVisible();
  await expect(page.getByTitle("New Starter")).toBeVisible();
  expect(posts).toEqual(Array(2).fill("/api/starting-goalies/refresh?date=" + date));
  expect(reads).toBe(2);
});
