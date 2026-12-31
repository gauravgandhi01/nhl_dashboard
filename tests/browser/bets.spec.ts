import { test, expect } from "@playwright/test";

const stats = {
  tickets: 2,
  selections: 1,
  paid: 1,
  samples: 1,
  wins: 1,
  losses: 0,
  pushes: 0,
  cashouts: 0,
  hit: 1,
  profit: 10000,
  risk: 11000,
  roi: 100 / 110,
  flat: 100 / 110,
  net: 10000,
  free: 0,
  opened: 1,
  exposure: 11000,
  possible: 10000,
};
const date = "2026-12-20";
const game = { id: 1, home: "MIN", away: "SJS", date };
const ticket = {
  id: "abc",
  kind: "Player Prop",
  pick: "Smith o2.5 SOG",
  date,
  selection: "a",
  risk: 11000,
  win: 10000,
  result: "",
  net: null,
  odds: -110,
  book: "Test",
  dims: { Market: ["Shots"], Line: ["Shots O2.5"] },
  legs: [
    {
      id: "abc-0",
      name: "Smith",
      market: "Shots",
      label: "Shots O2.5",
      game,
      teams: [],
      player: "Alex Smith",
      pid: 1,
    },
  ],
};
const pending = {
  ...ticket,
  id: "def",
  result: "W",
  net: 10000,
  legs: [
    {
      ...ticket.legs[0],
      id: "def-0",
      game: undefined,
      issue: "Multiple players",
      suggestions: [1],
    },
  ],
};
const ledger = {
  totals: stats,
  source: "Fixture",
  updated: "2026-12-20T19:00:00Z",
  tickets: [ticket, pending],
  players: { [date]: [{ id: 1, team: "MIN", name: "Alex Smith", game: 1 }] },
  games: { [date]: [game] },
  groups: {
    Market: [{ label: "Shots", ...stats }],
    Month: [{ label: "2026-12", ...stats }],
    Line: [{ label: "Shots O2.5", ...stats }],
    Player: [],
    Model: [],
    Day: [{ label: date, ...stats }],
  },
};

for (const width of [1440, 375]) {
  test(
    "My Bets navigation, live legs, drill-down and review at " + width,
    async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.route("**/api/bets", (r) => r.fulfill({ json: ledger }));
      await page.route("**/api/bets/live", (r) =>
        r.fulfill({
          json: {
            games: {
              1: {
                ...game,
                home: { abbrev: "MIN", score: 2 },
                away: { abbrev: "SJS", score: 1 },
                state: "LIVE",
                period: 2,
                clock: { timeRemaining: "08:42" },
              },
            },
            updates: { "abc-0": "2 / 3 · Needs 1" },
            seconds: 20,
            stale: false,
          },
        }),
      );
      let mapping;
      await page.route("**/api/bets/mappings", (r) => {
        mapping = r.request().postDataJSON();
        return r.fulfill({ json: { ...ledger, tickets: [ticket] } });
      });
      await page.goto("/bets");
      await expect(page.locator(".b-metrics")).toContainText("90.91%");
      await expect(page.locator(".b-leg")).toContainText("Needs 1");
      await page.getByRole("button", { name: /Most played/ }).click();
      await expect(page.locator(".b-pick")).toHaveCount(2);
      await page.getByRole("checkbox", { name: "Group picks" }).check();
      await expect(page.locator(".b-pick")).toHaveCount(1);
      await page.locator(".b-pick button").click();
      await expect(page.locator(".b-expanded")).toContainText("Alex Smith");
      await page.getByRole("button", { name: /^Review/ }).click();
      await page.locator(".b-review input").check();
      await page.getByLabel("Assign selection").selectOption("1");
      await page.getByRole("button", { name: "Save mapping" }).click();
      await expect(page.locator(".b-review")).toHaveCount(0);
      expect(mapping).toEqual({ ids: ["def-0"], player: 1 });
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
    },
  );
}

test("Review can void a parlay leg, accept a standalone ticket and undo both", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 900 });
  const decisions = new Map<string, string>();
  const snapshot = () => {
    const tickets = ["Parlay", "Game Prop"].map((kind, i) => {
      const id = String(i);
      const resolution = decisions.get(id);
      const leg = {
        id,
        teams: [],
        name: i ? null : "Missing",
        label: i ? "Other" : "Anytime goal",
        market: i ? "Other" : "Anytime goal",
        manual: !!resolution,
        resolution,
        issue: resolution
          ? undefined
          : i
            ? "Unsupported market"
            : "Check player",
      };
      return {
        ...pending,
        id,
        kind,
        pick: i ? "Unusual shots prop" : "Missing & Smith ATG",
        legs: i ? [leg] : [leg, ticket.legs[0]],
      };
    });
    return { ...ledger, tickets };
  };
  await page.route("**/api/bets", (r) => r.fulfill({ json: snapshot() }));
  await page.route("**/api/bets/mappings**", (r) => {
    if (r.request().method() === "DELETE")
      decisions.delete(r.request().url().split("/").pop()!);
    else {
      const { ids, resolution } = r.request().postDataJSON();
      decisions.set(ids[0], resolution);
    }
    return r.fulfill({ json: snapshot() });
  });
  await page.goto("/bets?view=review");
  await page.getByRole("button", { name: "Void leg" }).click();
  await page.getByRole("button", { name: "Mark as standalone" }).click();
  await expect(page.getByText("All tickets reviewed.")).toBeVisible();
  expect([...decisions]).toEqual([
    ["0", "void"],
    ["1", "standalone"],
  ]);
  await page.getByRole("button", { name: /Saved · 2/ }).click();
  await expect(page.getByText("Voided", { exact: true })).toBeVisible();
  await expect(page.getByText("Standalone", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).first().click();
  await expect(page.locator(".b-review")).toHaveCount(1);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(
    page.getByRole("button", { name: /Needs review · 2/ }),
  ).toBeVisible();
});

test("Open tickets group matching props and keep full wager details accessible", async ({
  page,
}) => {
  const duplicate = {
    ...ticket,
    id: "second",
    book: "Second book",
    odds: 115,
    legs: [{ ...ticket.legs[0], id: "second-0" }],
  };
  const higher = {
    ...ticket,
    id: "third",
    legs: [{ ...ticket.legs[0], id: "third-0", label: "Shots O3.5" }],
  };
  await page.route("**/api/bets", (r) =>
    r.fulfill({
      json: {
        ...ledger,
        totals: { ...stats, opened: 3, exposure: 33000 },
        tickets: [ticket, duplicate, higher],
      },
    }),
  );
  await page.route("**/api/bets/live", (r) =>
    r.fulfill({
      json: {
        games: {
          1: {
            ...game,
            home: { abbrev: "MIN", score: 2 },
            away: { abbrev: "SJS", score: 1 },
            state: "FINAL",
          },
        },
        updates: {
          "abc-0": "3 / 3 · Reached",
          "second-0": "3 / 3 · Reached",
          "third-0": "3 / 4 · Short",
        },
        stale: false,
        seconds: 60,
      },
    }),
  );
  await page.goto("/bets?view=live");
  const legs = page.locator(".b-leg");
  await expect(legs).toHaveCount(2);
  await expect(page.locator(".b-stakes")).toContainText("$330.00");
  await expect(legs.first().locator(".b-progress.b-positive")).toContainText(
    "Reached",
  );
  await expect(legs.last().locator(".b-progress.b-negative")).toContainText(
    "Short",
  );
  await expect(legs.first().locator(".b-slips")).toBeHidden();
  await legs.first().locator("summary").press("Enter");
  await expect(legs.first().locator(".b-slips")).toBeVisible();
  await expect(legs.first().locator(".b-slips")).toContainText(
    "Second book · +115",
  );
  await page.getByRole("button", { name: "How live tracking works" }).click();
  await expect(page.getByText(/Live stats are provisional/)).toBeVisible();
  for (const width of [1440, 375, 320]) {
    await page.setViewportSize({ width, height: 850 });
    expect(
      await page
        .locator(".b-live")
        .evaluate((e) => e.scrollWidth <= e.clientWidth),
    ).toBe(true);
  }
});

test("Sportsbook logos fit the existing book label and fall back to sheet text", async ({
  page,
}) => {
  const books = [
    "Bally's",
    "BetMGM",
    "BOL",
    "BM",
    "Caesars",
    "DraftKings",
    "Fanatics",
    "FanDuel",
    "Kalshi",
    "Novig",
    "Pinnacle",
    "PIN",
    "ProphetX",
    "Rivers",
  ];
  const tickets = [...books, "Unlisted book"].map((book, i) => ({
    ...ticket,
    id: String(i),
    book,
  }));
  await page.route("**/api/bets", (r) =>
    r.fulfill({ json: { ...ledger, tickets } }),
  );
  await page.route("**/api/bets/live", (r) =>
    r.fulfill({ json: { games: {}, updates: {}, seconds: 60 } }),
  );
  await page.goto("/bets?view=history");
  const marks = page.locator("td .sportsbook");
  await expect(marks).toHaveCount(books.length);
  await expect(page.getByText("Unlisted book")).toBeVisible();
  await expect
    .poll(() =>
      marks
        .locator("img")
        .evaluateAll((images) =>
          images.every((el) => (el as HTMLImageElement).naturalWidth > 0),
        ),
    )
    .toBe(true);
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await marks.evaluateAll((icons) =>
        icons.every((icon) => {
          const plain = document.createElement("span");
          plain.textContent = icon.textContent;
          icon.after(plain);
          const fits =
            icon.getBoundingClientRect().width <=
              plain.getBoundingClientRect().width + 0.5 &&
            icon.getBoundingClientRect().height <=
              plain.getBoundingClientRect().height + 0.5;
          plain.remove();
          return fits;
        }),
      ),
    ).toBe(true);
  }
  await page.route("**/assets/fanduel*.png", (r) => r.abort());
  await page.reload();
  await expect(
    page.locator("td").getByText("FanDuel", { exact: true }),
  ).toBeVisible();
  await expect(marks).toHaveCount(books.length - 1);
});

for (const width of [1280, 375]) {
  test(
    "Trends separates matching tickets, row groups and sample size at " + width,
    async ({ page }) => {
      const tickets = [
        {
          ...ticket,
          result: "W",
          dims: {
            ...ticket.dims,
            Month: ["2026-12"],
            Team: ["MIN"],
            Player: ["Alex Smith"],
            Rest: ["Rested"],
            Status: ["W"],
          },
        },
        {
          ...pending,
          pick: "Game O6.5",
          dims: {
            Market: ["Game total"],
            Line: ["Game total O6.5"],
            Month: ["2026-12"],
            Team: ["MIN", "SJS"],
            Rest: ["Back-to-back"],
            Status: ["L"],
          },
        },
      ];
      await page.setViewportSize({ width, height: 900 });
      await page.route("**/api/bets", (route) =>
        route.fulfill({
          json: { ...ledger, tickets, totals: { ...stats, opened: 0 } },
        }),
      );
      await page.route("**/api/bets/insights?*", (route) => {
        const params = new URL(route.request().url()).searchParams;
        const filters: Record<string, string> = JSON.parse(
          params.get("filters")!,
        );
        const group = params.get("group")!;
        const selected = tickets
          .map((t) => t.dims as Record<string, string[]>)
          .filter((d) =>
            Object.entries(filters).every(([k, v]) => d[k]?.includes(v)),
          );
        const labels = [...new Set(selected.flatMap((d) => d[group] || []))];
        return route.fulfill({
          json: {
            summary: {
              ...stats,
              tickets: selected.length,
              profit: 10000 * selected.length,
            },
            groups: labels.map((label) => ({ ...stats, label })),
            comparison: {
              teams: {},
              through: date,
              unresolved: 0,
              missing: 0,
              selected: [1, 1],
              passed: [0, 1],
              simulated: { selected: { n: 0 }, passed: { n: 0 } },
            },
          },
        });
      });
      await page.goto("/bets?view=trends");
      const summary = page.getByRole("group", { name: "Matching tickets" });
      const rows = page.locator(".bt-explore tbody tr");
      const sample = page.getByRole("spinbutton");
      const mobileToggle = page.getByRole("button", { name: /Filter tickets/ });
      await expect(summary).toContainText("+$200.00");
      await expect(
        page.getByRole("button", { name: "Show all 2 rows" }),
      ).toBeVisible();
      if (width === 375) await mobileToggle.click();
      await page.getByLabel("Market", { exact: true }).selectOption("Shots");
      await expect(summary).toContainText("+$100.00");
      await expect(rows).toHaveCount(1);
      await expect(sample).toHaveValue("");
      await expect(
        page.getByLabel("Line", { exact: true }).locator("option"),
      ).toHaveText(["All", "Shots O2.5"]);
      await page.getByRole("button", { name: /More filters/ }).click();
      await page.getByLabel("Rest", { exact: true }).selectOption("Rested");
      await expect(
        page.getByLabel("Result", { exact: true }).locator("option"),
      ).toHaveText(["All", "Win"]);
      await page.getByRole("button", { name: /More filters/ }).click();
      await expect(
        page.getByRole("button", { name: "Remove Rest filter" }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Remove Rest filter" }).click();
      await page
        .getByRole("combobox", { name: "Group rows by" })
        .selectOption("Player");
      await expect(rows).toContainText("Alex Smith");
      await sample.fill("5");
      await expect(rows).toHaveCount(0);
      await expect(summary).toContainText("+$100.00");
      await page.getByRole("button", { name: "Show all 1 row" }).click();
      await rows.getByRole("button", { name: /Alex Smith/ }).click();
      await expect(page.locator(".b-pick")).toHaveCount(1);
      await page.getByRole("button", { name: "Trends & Spots" }).click();
      if (width === 375) await mobileToggle.click();
      await expect(page.getByLabel("Market", { exact: true })).toHaveValue(
        "Shots",
      );
      await expect(
        page.getByRole("combobox", { name: "Group rows by" }),
      ).toHaveValue("Player");
      await page.getByRole("button", { name: "Clear all filters" }).click();
      await expect(summary).toContainText("+$200.00");
      await page.getByLabel("Team", { exact: true }).selectOption("MIN");
      await page
        .getByRole("combobox", { name: "Group rows by" })
        .selectOption("Team");
      await expect(rows).toHaveCount(1);
      await expect(rows).toContainText("MIN");
      if (width === 375) {
        await mobileToggle.click();
        await expect(
          page.getByRole("button", { name: "Remove Team filter" }),
        ).toBeVisible();
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
    },
  );
}
