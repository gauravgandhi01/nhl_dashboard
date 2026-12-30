import { expect, test } from "@playwright/test";

const teams = Array.from({ length: 11 }, (_, i) => ({
  abbrev: "T" + i, name: "Team " + i, logo: null, games_played: i === 10 ? 0 : 20,
  wins: i, losses: 20 - i, ot_losses: 0, points: 2 * Math.max(i, 1),
  gf_per_game: 2 + i / 10, ga_per_game: 2 + i / 10,
  sf_per_game: 20 + i, sa_per_game: 20 + i,
  power_play_pct: i * 3, penalty_kill_pct: 70 + i, xgf_pct: i === 9 ? null : 48,
  odds: "+500", odds_price: 500,
}));

for (const width of [1280, 375]) {
  test("Teams ranks, sorting and footer at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 820 });
    await page.route("**/api/stanley-cup", route => route.fulfill({ json: { teams } }));
    await page.goto("/stanley-cup");
    const row = (i: number) => page.locator(".cup-table tr").filter({
      has: page.getByText("Team " + i, { exact: true }),
    });
    const best = row(9).locator("td");
    await expect(best.nth(3)).toHaveClass("form-up form-strong");
    await expect(best.nth(4)).toHaveAttribute("title", /#1 of 10 teams · Higher is better/);
    await expect(best.nth(5)).toHaveClass("form-down form-strong");
    await expect(best.nth(6)).toHaveClass("form-up form-strong");
    await expect(best.nth(7)).toHaveAttribute("title", /#10 of 10 teams · Lower is better/);
    await expect(best.nth(8)).toHaveClass("form-up form-strong");
    await expect(best.nth(9)).toHaveClass("form-up form-strong");
    await expect(best.nth(10)).toHaveText("--");
    for (const i of [0, 1, 2, 10, 11]) await expect(best.nth(i)).not.toHaveAttribute("title");
    await expect(row(10).locator("td[title]")).toHaveCount(0);
    await expect(row(0).locator("td").nth(3)).toHaveAttribute("title", /Tied #9/);
    await expect(row(1).locator("td").nth(3)).toHaveAttribute("title", /Tied #9/);
    await expect(row(0).locator("td").nth(10)).toHaveClass("");
    await page.getByRole("button", { name: "GA/G" }).click();
    await expect(page.locator(".cup-table tbody tr").first()).toContainText("Team 0");
    await expect(row(0).locator("td").nth(5)).toHaveClass("form-up form-strong");
    await expect(best.nth(5)).toHaveClass("form-down form-strong");
    if (width === 375) {
      await page.locator(".cup-scroll").evaluate(el => { el.scrollLeft = el.scrollWidth; });
      const team = await best.first().boundingBox();
      expect(team!.x).toBeGreaterThanOrEqual(0);
    }
    await expect(page.locator("footer")).toContainText("Built by Gaurav Gandhi");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
