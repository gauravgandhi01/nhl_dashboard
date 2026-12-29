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

test("compact flags expand without navigation, save between slates and reset", async ({ page, request }) => {
  const fp = await (await request.get("/api/first-period?date=2026-09-26")).json();
  const side = { summary: {}, advanced: {}, form: [], goalie: { stats: {}, basis: "Unknown" } };
  const context = history();
  const away = { ...side, flag_context: context };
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
  await expect(card.locator(".signal-icon")).toHaveCount(3);
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).toBeVisible();
  // Web font loading must not shift the card by a toolbar row underneath a tap.
  const tops = await page.locator(".slate-toolbar .toolbar-right > div").evaluateAll(els => els.map(e => e.offsetTop));
  expect(tops[0]).toBe(tops[1]);
  await expect(card.locator(".signal-more")).toHaveText("+6");
  const heights = await page.locator(".game-time").evaluateAll((els) => els.map((e) => e.clientHeight));
  expect(heights[0]).toBe(heights[1]);
  const dialog = page.getByRole("dialog");
  const more = card.locator(".signal-more");
  const preview = page.getByRole("tooltip");
  await more.hover();
  await expect(preview.locator(".flag-list > div")).toHaveCount(8);
  await expect(preview).toContainText("BOS @ TOR");
  await expect(preview).toContainText("6.0% over the last 10 games vs. 2.0% in the previous 10");
  await expect(dialog).toHaveCount(0);
  const bounds = (await preview.boundingBox())!;
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(375);
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(700);
  await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + 80, { steps: 16 });
  await page.mouse.wheel(0, 600);
  await expect(preview.locator(".flag-list > div").last()).toBeInViewport();
  await preview.locator(".flag-list > div").last().click();
  await expect(page).toHaveURL(/\/?\?date=2026-12-29$/);
  await page.mouse.move(1, 1);
  await expect(preview).toHaveCount(0);
  await more.focus();
  await expect(preview).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(preview).toHaveCount(0);
  await card.getByRole("button", { name: /Show all 8 flags/ }).press("Enter");
  await expect(dialog.locator(".flag-list > div")).toHaveCount(8);
  await expect(dialog).toContainText("6.0% over the last 10 games vs. 2.0% in the previous 10");
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(page).toHaveURL(/\/?\?date=2026-12-29$/);
  const settings = page.getByRole("button", { name: "Flag settings" });
  await settings.click();
  await dialog.getByLabel("Shooting gap (pp)").fill("6");
  await dialog.getByLabel("Results vs. expected goals").uncheck();
  await dialog.getByRole("button", { name: "Apply flags" }).click();
  await expect(card.locator(".signal-more")).toHaveText("+4");
  await page.goto("/first-period?date=2026-09-26");
  await expect(card.locator(".signal-more")).toHaveText("+4");
  await more.hover();
  await expect(preview.locator(".flag-list > div")).toHaveCount(6);
  await expect(preview).not.toContainText("Hot shooting");
  await page.keyboard.press("Escape");
  await expect(preview).toHaveCount(0);
  await settings.click();
  await expect(dialog.getByLabel("Shooting gap (pp)")).toHaveValue("6");
  await dialog.getByRole("button", { name: "Reset defaults" }).click();
  await dialog.getByRole("button", { name: "Apply flags" }).click();
  await expect(card.locator(".signal-more")).toHaveText("+6");
  await card.locator(".signal-more").click();
  await expect(dialog).toContainText("Hot shooting");
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  expect(posts).toEqual([]);
});
