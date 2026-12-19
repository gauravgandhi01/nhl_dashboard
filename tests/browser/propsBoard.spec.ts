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
              ["dk", "over", price, price, false],
              ["dk", "under", -110, -110, false],
              ["fd", "over", 120, 120, true],
            ],
          ],
          ["player_shots_on_goal_alternate", 3.5, [["dk", "over", 200, 200, false]]],
        ],
        anytime: [["player_goal_scorer_anytime", null, [["fd", "yes", 135, 135, false]]]],
        goals: [
          [
            "player_goals",
            0.5,
            [
              ["dk", "over", 150, 150, false],
              ["dk", "under", -200, -200, false],
            ],
          ],
        ],
        points: [
          [
            "player_points",
            1,
            [
              ["dk", "over", 150, 150, false],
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
    max_credits_per_game: 9,
    books: { fd: "FanDuel", dk: "DraftKings" },
    ranks: {},
    players: {
      "18": {
        id: 18,
        team: "BOS",
        name: "Álex Player",
        position: "C",
        log_at: null,
        needs_log: false,
        log: { shots: [4, 2, 0, 3, 3, null], points: [1, 0, 2, 1, null], goals: [1, 0, 0], assists: [] },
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

test("movement stays on the same side, line and selected book", () => {
  const data = fixture();
  const [shots, alt] = buildRows(data, "shots", "over", "");
  expect(shots.quote.price).toBe(-120);
  expect(shots.change).toBeCloseTo(implied(-120) - implied(110));
  expect(shots.last10).toMatchObject({ hits: 3, n: 5, rate: 60 });
  expect(alt.change).toBe(0);
  expect(alt.fair.value).toBeNull();
  expect(buildRows(data, "shots", "over", "fd")[0].change).toBe(0);
  expect(buildRows(data, "shots", "under", "fd")).toHaveLength(0);
  const goals = buildRows(data, "scorer", "over", "");
  expect(goals).toHaveLength(1);
  expect(goals[0].quote.price).toBe(150);
  expect(goals[0].fair.value).toBeCloseTo(37.5);
  const [points] = buildRows(data, "points", "under", "");
  expect(points.fair.value).toBeNull();
  expect(points.last5).toMatchObject({ hits: 1, n: 2, push: 2, rate: 50 });
  const frames = data.games["123"].frames;
  for (const frame of frames.slice(0, 2)) frame.prices["18"].shots[0][1] = 1.5;
  const [moved] = buildRows(data, "shots", "over", "");
  expect(moved.firstPoint).toBe(1.5);
  expect(moved.change).toBeNull();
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
    await row.click();
    await expect(page.locator(".pb-observation")).toHaveCount(3);
    await expect(page.locator(".pb-chart")).toBeVisible();
    await expect(page.locator(".pb-detail")).toContainText("Previous");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.getByRole("button", { name: "Save Álex Player" }).click();
    await page.getByLabel("Search player, team or opponent").fill("alex");
    await page.getByLabel("Line", { exact: true }).selectOption("all");
    await expect(page.locator(".pb-row")).toHaveCount(2);
    await page.getByRole("button", { name: "Under", exact: true }).first().click();
    await expect(row).toContainText("40%");
    await page.getByLabel("Sportsbook", { exact: true }).selectOption("fd");
    await expect(page.getByText("No props match these filters")).toBeVisible();
    await page.getByRole("button", { name: "Reset filters" }).click();
    await page.getByRole("button", { name: "Goals", exact: true }).click();
    await expect(row).toContainText("-200");
    await page.getByLabel("Game", { exact: true }).selectOption("123");
    expect(requests).toEqual(["GET /api/props?date=" + date]);
    await page.locator(".pb-actions button").last().click();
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
