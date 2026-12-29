import type { Game } from "./types";

type Result = {
  win: number | null;
  gf: number | null;
  shots: number | null;
  xgf: number | null;
  xga: number | null;
};
export type FlagContext = {
  nights: number[];
  road: number;
  overtime: "OT" | "SO" | null;
  results: Result[];
};
export type Signal = { id: string; label: string; detail: string };
export type TeamSignal = Signal & { team: string };
export type FlagSide = { signals?: Signal[]; flag_context?: FlagContext | null };

export const parameters = {
  window: ["Recent games", 10, 5, 20],
  baseline: ["Minimum earlier games", 10, 5, 30],
  xg: ["High xGF%", 55, 51, 70],
  wins: ["Low win %", 40, 10, 49],
  shooting: ["Shooting gap (pp)", 4, 1, 15],
  change: ["xGF% gap (pp)", 7, 1, 25],
  rest: ["Extra rest days", 2, 1, 7],
  three: ["Nights for 3 games", 4, 3, 6],
  four: ["Nights for 4 games", 6, 4, 8],
  trip: ["Away games in a row", 4, 2, 10],
  returning: ["Away games before return", 4, 2, 10],
} as const;
export type Parameter = keyof typeof parameters;
export const rules = {
  mismatch: "Results vs. expected goals",
  shooting: "Hot or cold shooting",
  change: "Improving or declining xGF%",
  rest: "Rest advantage",
  three: "Three-game stretch",
  four: "Four-game stretch",
  trip: "Extended road trip",
  returning: "First game back home",
  overtime: "Overtime last night",
};
export type Rule = keyof typeof rules;
export type FlagSettings = Record<Parameter, number> & { enabled: Record<Rule, boolean> };

export function flagSettings(saved?: Partial<FlagSettings>): FlagSettings {
  const values = {} as Record<Parameter, number>;
  for (const key of Object.keys(parameters) as Parameter[]) {
    const [, initial, min, max] = parameters[key];
    const n = saved?.[key];
    values[key] = n != null && Number.isInteger(n) && n >= min && n <= max ? n : initial;
  }
  const enabled = {} as Record<Rule, boolean>;
  for (const key of Object.keys(rules) as Rule[]) enabled[key] = saved?.enabled?.[key] !== false;
  return { ...values, enabled };
}

// Use ratios of sums so a low-volume game doesn't have the same weight as a high-volume game.
function rate(rows: Result[], metric: "xg" | "shooting") {
  let made = 0,
    attempts = 0;
  for (const r of rows) {
    const a = metric === "xg" ? r.xgf : r.gf;
    const b = metric === "xg" ? r.xga : r.shots;
    if (a == null || b == null || a < 0 || b < 0 || (metric === "shooting" && (b === 0 || a > b)))
      return null;
    made += a;
    attempts += metric === "xg" ? a + b : b;
  }
  return attempts ? (100 * made) / attempts : null;
}

function performance(results: Result[], p: FlagSettings): Signal[] {
  if (results.length < p.window) return [];
  const recent = results.slice(0, p.window);
  const prior = results.slice(p.window);
  const signals: Signal[] = [];
  const xg = rate(recent, "xg");
  if (p.enabled.mismatch && xg != null && recent.every((r) => r.win != null)) {
    const wins = recent.reduce((total, r) => total + r.win!, 0);
    const winPct = (100 * wins) / p.window;
    const lagging = xg + 1e-9 >= p.xg && winPct <= p.wins;
    const leading = xg <= 100 - p.xg + 1e-9 && winPct >= 100 - p.wins;
    if (lagging || leading)
      signals.push({
        id: lagging ? "lagging" : "leading",
        label: lagging ? "Results lag play" : "Results outpace play",
        detail: `Won ${wins} of the last ${p.window} games with ${xg.toFixed(1)}% of 5v5 expected goals.`,
      });
  }
  if (prior.length < p.baseline) return signals;
  for (const key of ["shooting", "change"] as const) {
    if (!p.enabled[key]) continue;
    const shooting = key === "shooting";
    const metric = shooting ? "shooting" : "xg";
    const now = shooting ? rate(recent, metric) : xg;
    const before = rate(prior, metric);
    if (now == null || before == null) continue;
    const delta = now - before;
    if (Math.abs(delta) + 1e-9 < p[key]) continue;
    const up = delta > 0;
    signals.push({
      id: shooting ? (up ? "hot" : "cold") : up ? "improving" : "declining",
      label: shooting ? (up ? "Hot shooting" : "Cold shooting") : up ? "Improving xGF%" : "Declining xGF%",
      detail: `${shooting ? "Shooting" : "5v5 xGF%"} ${now.toFixed(1)}% over the last ${p.window} games vs. ${before.toFixed(1)}% in the previous ${prior.length} (${up ? "+" : ""}${delta.toFixed(1)} pp).`,
    });
  }
  return signals;
}

function schedule(c: FlagContext, other: FlagContext | null | undefined, home: boolean, p: FlagSettings) {
  const signals: Signal[] = [];
  const gap = other ? c.nights[0] - other.nights[0] : 0;
  if (p.enabled.rest && other && gap >= p.rest)
    signals.push({
      id: "rest",
      label: "Rest advantage",
      detail: `${c.nights[0] - 1} full days off vs. ${other.nights[0] - 1} for the opponent (+${gap}).`,
    });
  if (p.enabled.overtime && c.overtime)
    signals.push({
      id: "overtime",
      label: "Extra time last night",
      detail: `Yesterday’s game ended in ${c.overtime === "SO" ? "a shootout" : "overtime"}.`,
    });
  const stretches = [];
  if (p.enabled.three && c.nights[1] < p.three) stretches.push(`3 in ${p.three}`);
  if (p.enabled.four && c.nights[2] < p.four) stretches.push(`4 in ${p.four}`);
  if (stretches.length)
    signals.push({
      id: "busy",
      label: stretches.join(" · "),
      detail: `Including this game, ${stretches.join(" and ")} nights on the schedule.`,
    });
  if (!home && p.enabled.trip && c.road + 1 >= p.trip)
    signals.push({
      id: "trip",
      label: "Extended road trip",
      detail: `Game ${c.road + 1} in a row on the road.`,
    });
  if (home && p.enabled.returning && c.road >= p.returning)
    signals.push({
      id: "returning",
      label: "Back home",
      detail: `First home game after ${c.road} straight away games.`,
    });
  return signals;
}

export function matchupFlags(
  game: Game,
  sides: { away: FlagSide; home: FlagSide } | undefined,
  settings: FlagSettings,
  move?: TeamSignal | null,
) {
  const signals: TeamSignal[] = move ? [move] : [];
  for (const side of ["away", "home"] as const) {
    const data = sides?.[side];
    const context = data?.flag_context;
    const opponent = sides?.[side === "away" ? "home" : "away"]?.flag_context;
    const flags = [...(data?.signals ?? [])];
    if (context) {
      flags.push(...performance(context.results, settings));
      flags.push(...schedule(context, opponent, side === "home", settings));
    }
    signals.push(...flags.map((flag) => ({ ...flag, team: game[side].abbrev })));
  }
  // Keep the market flag and strongest regression candidates in view when space is tight.
  const priority = (s: TeamSignal) =>
    s.id === "moneyline_move"
      ? 0
      : ["lagging", "leading"].includes(s.id)
        ? 1
        : ["hot", "cold"].includes(s.id)
          ? 2
          : s.id === "back_to_back"
            ? 3
            : 4;
  return signals.sort((a, b) => priority(a) - priority(b));
}
