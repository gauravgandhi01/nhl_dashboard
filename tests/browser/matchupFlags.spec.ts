import { expect, test } from "@playwright/test";
import { flagSettings, matchupFlags, type FlagContext } from "../../src/matchupFlags";
import type { Game } from "../../src/types";

const date = "2026-12-29";
const team = (abbrev: string) => ({ id: 1, abbrev, name: abbrev, logo: "", record: "10-10-0" });
const game = {
  id: 123,
  away: team("BOS"),
  home: team("TOR"),
  state: "FUT",
  date,
  start: "2099-12-30T00:00:00Z",
} as Game;
const history = (): FlagContext => ({
  nights: [1, 3, 5],
  road: 3,
  overtime: "SO",
  results: Array.from({ length: 20 }, (_, i) => ({
    win: Number(i < 4),
    xgf: i < 10 ? 55 : 48,
    xga: i < 10 ? 45 : 52,
    gf: i < 10 ? 3 : 1,
    shots: 50,
  })),
});
const opponent: FlagContext = { nights: [3, 6, 9], road: 4, overtime: null, results: [] };
const sides = (ctx: FlagContext) => ({ away: { flag_context: ctx }, home: { flag_context: opponent } });

test("schedule thresholds count the selected game, merge fatigue flags and compare both teams", () => {
  const p = flagSettings();
  const ctx = history();
  ctx.results = [];
  const flags = () => matchupFlags(game, sides(ctx), p);
  expect(flags().map((f) => [f.team, f.id])).toEqual([
    ["BOS", "overtime"],
    ["BOS", "busy"],
    ["BOS", "trip"],
    ["TOR", "rest"],
    ["TOR", "returning"],
  ]);
  expect(flags().find((f) => f.id === "busy")?.label).toBe("3 in 4 · 4 in 6");
  Object.assign(p, { rest: 3, three: 3, four: 5, trip: 5, returning: 5 });
  p.enabled.overtime = false;
  expect(flags()).toEqual([]);
  expect(
    matchupFlags(game, { away: {}, home: { flag_context: opponent } }, flagSettings()).map((s) => s.id),
  ).toEqual(["returning"]);
});

test("regression rules compare disjoint samples, require complete data and handle both directions", () => {
  const ctx = history();
  const p = flagSettings();
  const ids = () => matchupFlags(game, sides(ctx), p).map((f) => f.id);
  expect(ids()).toEqual(expect.arrayContaining(["lagging", "hot", "improving"]));
  ctx.results.forEach((r) => {
    r.win = 1 - r.win!;
    [r.xgf, r.xga] = [r.xga, r.xgf];
    r.gf = 4 - r.gf!;
  });
  expect(ids()).toEqual(expect.arrayContaining(["leading", "cold", "declining"]));
  ctx.results[0].xga = null;
  expect(ids()).toContain("cold");
  expect(ids()).not.toContain("leading");
  expect(ids()).not.toContain("declining");
  ctx.results[1].shots = null;
  expect(ids()).not.toContain("cold");
  ctx.results = history().results.slice(0, 19);
  expect(ids()).toContain("lagging");
  expect(ids()).not.toContain("improving");
  expect(ids()).not.toContain("hot");
  p.window = 20;
  expect(ids()).not.toContain("lagging");
  expect(flagSettings({ window: -2, shooting: 200 })).toEqual(flagSettings());
});

test("all flags remain visible, show individual details and respect settings across slates", async ({ page, request }) => {
  const fp = await (await request.get("/api/first-period?date=2026-09-26")).json();
  const side = { summary: {}, advanced: {}, form: [], goalie: { stats: {}, basis: "Unknown" } };
  const context = history();
  const away = {
    ...side,
    flag_context: context,
    signals: [{ id: "back_to_back", label: "B2B", detail: "Second night." }],
  };
  const home = { ...side, flag_context: opponent };
  fp.matchups = [fp.matchups[0]];
  fp.matchups[0].away.flag_context = context;
  fp.matchups[0].home.flag_context = opponent;
  const posts: string[] = [];
  await page.route("**/fonts.gstatic.com/**", (route) => route.abort());
  await page.route("**/api/**", (route) => {
    const req = route.request();
    if (req.method() === "POST") posts.push(req.url());
    const path = new URL(req.url()).pathname;
    const json =
      path === "/api/slate"
        ? {
            date,
            games: [game, { ...game, id: 124 }],
            comparisons: { 123: { away, home } },
          }
        : path === "/api/first-period"
          ? fp
          : { date, manual_refresh_enabled: true, prices: {} };
    return route.fulfill({ json });
  });
  await page.setViewportSize({ width: 375, height: 700 });
  await page.goto("/?date=" + date);
  const card = page.locator(".game-card").first();
  await expect(page.locator(".game-card .puck-drop")).toHaveText(["7:00 PM ET", "7:00 PM ET"]);
  await expect(card.locator(".signal-icon")).toHaveCount(9);
  await expect(card.locator(".signal-more")).toHaveCount(0);
  await expect(card.locator('.away-flags [aria-label^="BOS · "]')).toHaveCount(7);
  await expect(card.locator('.home-flags [aria-label^="TOR · "]')).toHaveCount(2);
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).toBeVisible();
  // Web font loading must not shift the card by a toolbar row underneath a tap.
  const tops = await page.locator(".slate-toolbar .toolbar-right > div").evaluateAll(els => els.map(e => e.offsetTop));
  expect(tops[0]).toBe(tops[1]);
  for (const width of [320, 375, 1440]) {
    await page.setViewportSize({ width, height: 700 });
    const bar = (await card.locator(".game-time").boundingBox())!;
    const time = (await card.locator(".puck-drop").boundingBox())!;
    const middle = bar.x + bar.width / 2;
    expect(Math.abs(time.x + time.width / 2 - middle)).toBeLessThan(1);
    for (const side of ["away", "home"]) {
      for (const icon of await card.locator(`.${side}-flags .signal-icon`).all()) {
        await expect(icon).toBeVisible();
        const box = (await icon.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(side === "away" ? bar.x : time.x + time.width);
        expect(box.x + box.width).toBeLessThanOrEqual(side === "away" ? time.x : bar.x + bar.width);
        expect(box.y + box.height).toBeLessThanOrEqual(bar.y + bar.height);
      }
    }
  }
  const dialog = page.getByRole("dialog");
  const hot = card.locator(".signal-hot .signal-icon");
  await hot.hover();
  await expect(card.getByRole("tooltip")).toContainText("6.0% over the last 10 games vs. 2.0% in the previous 10");
  await page.mouse.move(1, 1);
  await card.locator(".signal-trip .signal-icon").click();
  await expect(card.getByRole("tooltip")).toContainText("Extended road trip");
  await expect(page).toHaveURL(/\/?\?date=2026-12-29$/);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  const settings = page.getByRole("button", { name: "Flag settings" });
  await settings.click();
  await dialog.getByLabel("Shooting gap (pp)").fill("6");
  await dialog.getByLabel("Results vs. expected goals").uncheck();
  await dialog.getByRole("button", { name: "Apply flags" }).click();
  await expect(card.locator(".signal-icon")).toHaveCount(7);
  await expect(hot).toHaveCount(0);
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto("/first-period?date=2026-09-26");
  await expect(card.locator(".signal-icon")).toHaveCount(6);
  await expect(hot).toHaveCount(0);
  await settings.click();
  await expect(dialog.getByLabel("Shooting gap (pp)")).toHaveValue("6");
  await dialog.getByRole("button", { name: "Reset defaults" }).click();
  await dialog.getByRole("button", { name: "Apply flags" }).click();
  await expect(card.locator(".signal-icon")).toHaveCount(8);
  await expect(card.locator(".signal-more")).toHaveCount(0);
  await hot.focus();
  await expect(card.getByRole("tooltip")).toContainText("Hot shooting");
  expect(await card.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy();
  expect(posts).toEqual([]);
});
