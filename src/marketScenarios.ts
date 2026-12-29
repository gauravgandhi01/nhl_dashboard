export type ClosingGame = {
  id: string;
  date: string;
  away: string;
  home: string;
  away_ml: number | null;
  home_ml: number | null;
  away_score: number;
  home_score: number;
  ended_in: string | null;
};

export type ClosingLinesData = {
  season_label: string;
  season?: number;
  seasons?: number[];
  teams: Record<string, string>;
  games: ClosingGame[];
};

const implied = (ml: number) => (ml > 0 ? 100 / (100 + ml) : -ml / (100 - ml));
export function fair(ml: number, opponent: number) {
  return implied(ml) / (implied(ml) + implied(opponent));
}

// Enumerate both perspectives before filtering. Every condition must match the same side.
export function perspectives(games: ClosingGame[]) {
  const dates = new Set(
    games.flatMap((g) => [g.away + g.date, g.home + g.date]),
  );
  const played = new Map<string, number>();
  return games.flatMap((game) => {
    const yesterday = new Date(Date.parse(game.date) - 86400000)
      .toISOString()
      .slice(0, 10);
    return (["away", "home"] as const).map((side) => {
      const team = game[side];
      const opponent = game[side === "home" ? "away" : "home"];
      const ml = side === "home" ? game.home_ml : game.away_ml;
      const other = side === "home" ? game.away_ml : game.home_ml;
      const p = ml && other ? fair(ml, other) : null;
      const index = (played.get(team) ?? 0) + 1;
      played.set(team, index);
      return {
        game,
        side,
        team,
        opponent,
        ml,
        p,
        index,
        won:
          side === "home"
            ? game.home_score > game.away_score
            : game.away_score > game.home_score,
        role:
          p === null
            ? "missing"
            : p === 0.5
              ? "even"
              : p > 0.5
                ? "favorite"
                : "underdog",
        b2b: dates.has(team + yesterday),
        opponentB2b: dates.has(opponent + yesterday),
      };
    });
  });
}

export type Perspective = ReturnType<typeof perspectives>[number];
export const fields = [
  "team",
  "opponent",
  "venue",
  "role",
  "rest",
  "last",
  "min",
  "max",
  "strict",
  "stage",
] as const;

export function scenario(params: URLSearchParams) {
  const get = (key: string) => params.get(key) || "";
  const parse = (key: string) => {
    const raw = get(key).trim().replace("−", "-");
    return !raw ? null : /^[+-]?\d+(\.\d+)?$/.test(raw) ? Number(raw) : NaN;
  };
  const low = parse("min"),
    high = parse("max");
  const invalid = [low, high].some(
    (n) => n !== null && (!Number.isFinite(n) || Math.abs(n) < 100),
  );
  const error = invalid
    ? "Enter American odds of −100 or lower, or +100 or higher."
    : low !== null &&
        high !== null &&
        (low > high || (low === high && get("strict")))
      ? "Check the minimum and maximum prices."
      : "";
  function matches(row: Perspective) {
    if (error) return false;
    for (const key of ["team", "opponent", "role"] as const)
      if (get(key) && row[key] !== get(key)) return false;
    if (get("venue") && get("venue") !== row.side) return false;
    if (get("last") && row.index > Number(get("last"))) return false;
    if (get("stage") && row.game.id.slice(4, 6) !== get("stage")) return false;
    if (
      low !== null &&
      (row.ml === null || (get("strict") ? row.ml <= low : row.ml < low))
    )
      return false;
    if (high !== null && (row.ml === null || row.ml > high)) return false;
    switch (get("rest")) {
      case "b2b":
        return row.b2b;
      case "rested":
        return !row.b2b;
      case "disadvantage":
        return row.b2b && !row.opponentB2b;
      case "advantage":
        return !row.b2b && row.opponentB2b;
      case "both":
        return row.b2b && row.opponentB2b;
      default:
        return true;
    }
  }
  return { matches, error };
}

export function summary(rows: Perspective[]) {
  let wins = 0,
    expected = 0,
    n = 0;
  for (const r of rows)
    if (r.p !== null) {
      n++;
      wins += Number(r.won);
      expected += r.p;
    }
  return {
    n,
    wins,
    expected,
    diff: wins - expected,
    rate: n ? wins / n : 0,
    market: n ? expected / n : 0,
  };
}
