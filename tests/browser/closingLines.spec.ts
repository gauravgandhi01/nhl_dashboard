import { expect, test } from "@playwright/test";

test("closing lines filter either side locally and keep missing prices visible", async ({
  page,
}) => {
  let requests = 0;
  await page.route("**/api/closing-lines", (route) => {
    requests++;
    return route.fulfill({
      json: {
        season_label: "2026-27",
        teams: {
          BOS: "Boston Bruins",
          SJS: "San Jose Sharks",
          SEA: "Seattle Kraken",
        },
        games: [
          {
            id: "1",
            date: "2026-10-13",
            away: "BOS",
            home: "SJS",
            away_ml: -125.5,
            home_ml: 105.5,
            away_score: 6,
            home_score: 3,
          },
          {
            id: "2",
            date: "2026-10-10",
            away: "SEA",
            home: "BOS",
            away_ml: null,
            home_ml: null,
            away_score: 2,
            home_score: 1,
            ended_in: "OT",
          },
          {
            id: "3",
            date: "2026-10-08",
            away: "SJS",
            home: "SEA",
            away_ml: 150,
            home_ml: -170,
            away_score: 2,
            home_score: 5,
          },
        ],
      },
    });
  });
  await page.goto("/closing-lines?date=2026-12-27");
  await expect(
    page.getByRole("link", { name: "Closing Lines" }),
  ).toHaveAttribute("aria-current", "page");
  await expect(page.getByLabel("Game date")).toHaveCount(0);
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(3);
  const filter = page.getByRole("combobox", { name: "Team" });
  await filter.selectOption("BOS");
  await expect(rows).toHaveCount(2);
  await expect(rows.first().locator(".closing-price")).toHaveText([
    "-125.5",
    "+105.5",
  ]);
  await expect(rows.last().locator(".closing-price")).toHaveText(["—", "—"]);
  await expect(rows.last()).toContainText("2–1 OT");
  await page.setViewportSize({ width: 375, height: 750 });
  await expect(rows.first().getByText("BOS", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(375);
  await filter.selectOption("");
  await expect(rows).toHaveCount(3);
  expect(requests).toBe(1);
});

test("scenario applies the price, venue, rest and role to the selected team", async ({
  page,
}) => {
  const games = [
    ["2026-12-22", "BOS", "EDM", -190, 165],
    ["2026-12-21", "SEA", "EDM", -175, 150],
    ["2026-12-18", "EDM", "SEA", -210, 185],
    ["2026-12-17", "BOS", "SEA", -140, 115],
  ].map(([date, away, home, away_ml, home_ml], i) => ({
    id: String(2026020004 - i),
    date,
    away,
    home,
    away_ml,
    home_ml,
    home_score: 4,
    away_score: 3,
  }));
  await page.route("**/api/closing-lines*", (route) =>
    route.fulfill({
      json: {
        games,
        teams: {
          BOS: "Boston Bruins",
          EDM: "Edmonton Oilers",
          SEA: "Seattle Kraken",
        },
        season_label: "2026-27",
        season: 20262027,
        seasons: [20262027],
      },
    }),
  );
  await page.goto("/closing-lines");
  const select = (name: string, value: string) =>
    page.getByRole("combobox", { name, exact: true }).selectOption(value);
  await select("Team", "EDM");
  await select("Venue", "home");
  await select("Market role", "underdog");
  await page.getByLabel("Minimum moneyline").fill("+150");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await select("Minimum ML", "1");
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText("+165");
  await select("Schedule", "disadvantage");
  await expect(rows).toHaveCount(1);
  await expect(page.getByRole("status")).toContainText("100.0% wins");
  await page.setViewportSize({ width: 375, height: 750 });
  expect(
    (await page.getByLabel("Minimum moneyline").boundingBox())!.width,
  ).toBeGreaterThan(60);
  await page.getByRole("link", { name: /Teams vs/ }).click();
  await expect(page.locator(".market-ranking tbody tr")).toHaveCount(2);
  await page.getByRole("link", { name: /Edmonton/ }).click();
  await expect(rows).toHaveCount(1);
  await page.getByLabel("Maximum moneyline").fill("140");
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByText("Reset filters").click();
  await expect(rows).toHaveCount(4);
});
