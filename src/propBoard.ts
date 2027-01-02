import { bestQuote, propLines, propPrice, type PropLine, type Quote } from "./PlayerProps";
import { countWindow, type AppearanceLog, statLine } from "./lineCounts";
import model from "../config/prop_model.json" with { type: "json" };
import { eligibleSize } from "./propLiquidity";

export const { minimumOdds, maxPairMarginPct, highConfidenceMarginPct } = model;
export const markets = { shots: "Shots on goal", points: "Points", scorer: "Goals", assists: "Assists" };
export type Market = keyof typeof markets;
export type Side = "over" | "under";
type Price = [book: string, side: string, price: number, effective: number, stale: boolean,
  betLimit?: number | null, updatedAt?: string | null];
type Lines = Record<string, [market: string, point: number | null, quotes: Price[]][]>;
type Frame = { at: number; prices: Record<string, Lines> };
export type PropContext = {
  attempts?: { recent: number; baseline: number; delta: number } | null;
  team?: { total: number; win: number | null; goals: number; delta: number } | null;
  goalie?: { name: string; status: string; gsax60: number; delta: number } | null;
};
export function projectionFactors(context: PropContext | undefined, shots: boolean, side: Side) {
  const { attempts, team, goalie } = context ?? {};
  const sign = side === "over" ? 1 : -1;
  const factors: [string, number, string][] = [];
  if (shots && attempts) factors.push(["Attempts/60", sign * attempts.delta,
    attempts.recent.toFixed(1) + " vs " + attempts.baseline.toFixed(1)]);
  if (!shots && team) factors.push(["Team goals", sign * team.delta,
    team.goals.toFixed(2) + " est. · " + team.total + " total" + (team.win == null ? " · even split" : "")]);
  if (!shots && goalie) factors.push(["Goalie", sign * goalie.delta,
    goalie.name + " · " + goalie.status + " · " + goalie.gsax60.toFixed(2) + " GSAx/60"]);
  return factors;
}
export type BoardGame = {
  game_id: number;
  away: string;
  home: string;
  away_id: number;
  home_id: number;
  eligible: boolean;
  state: string;
  start: string;
  retrieved_at: string | null;
  status: string;
  error: string | null;
  ids: string[];
  frames: Frame[];
};
type Skater = {
  id: number;
  team: string;
  name: string;
  position?: string;
  log?: AppearanceLog;
  ice_time?: { recent: number; baseline: number } | null;
  context?: PropContext;
  log_at: string | null;
  needs_log: boolean;
};
export type BoardData = {
  date: string;
  cutoff: string;
  error: string | null;
  configured: boolean;
  manual_refresh_enabled: boolean;
  max_credits_per_game: number;
  games: Record<string, BoardGame>;
  players: Record<string, Skater>;
  books: Record<string, string>;
  movement_books?: string[];
  ranks: Record<string, Record<"shots" | "goals", { rank: number | null; eligible: number }>>;
};

export const implied = (price: number) =>
  price > 0 ? 10000 / (100 + price) : (-100 * price) / (100 - price);
export const threshold = (line: PropLine) => line.point ?? 0.5;
const quoteFor = (line: PropLine, side: Side) =>
  bestQuote(line, line.point == null ? (side === "over" ? "yes" : "no") : side);

// Reconstruct only the selected market. Share grouping and best-price rules with Players.
function linesAt(frame: Frame, player: Skater, market: Market, books: BoardData["books"], book: string, liquidOnly = false) {
  const raw = frame.prices[player.id];
  const groups: Record<string, PropLine[]> = {};
  for (const key of market === "scorer" ? ["anytime", "goals"] : [market]) {
    groups[key] = (raw?.[key] || [])
      .map(([market, point, prices]) => ({
        id: market + ":" + point,
        market,
        point,
        alternate: market.endsWith("_alternate"),
        quotes: prices
          .filter(([key, , price, effective]) =>
            (!book || key === book) && price >= minimumOdds && (effective ?? price) >= minimumOdds)
          .map(([bookmaker, side, price, effective_price, stale_at_capture, bet_limit, updated_at]) => ({
            bookmaker,
            book: books[bookmaker] || bookmaker,
            side,
            price,
            effective_price,
            stale_at_capture,
            market,
            bet_limit: bet_limit ?? undefined,
            updated_at: updated_at ?? null,
            captured_at: frame.at,
          }))
          .filter(q => !liquidOnly || eligibleSize(q)),
      }))
      .filter((l) => l.quotes.length);
  }
  return propLines({ ...player, markets: groups }, market);
}

export function comparison(line: PropLine, side: Side) {
  return [...new Set(line.quotes.map((q) => q.bookmaker))]
    .map((book) => {
      const one = { ...line, quotes: line.quotes.filter((q) => q.bookmaker === book) };
      // A pair must come from one source market, even when equivalent lines merge.
      const pairs = [...new Set(one.quotes.map((q) => q.market))]
        .map((market) => {
          const source = { ...one, quotes: one.quotes.filter((q) => q.market === market) };
          const over = quoteFor(source, "over"),
            under = quoteFor(source, "under");
          if (!over || !under) return null;
          const a = implied(over.price),
            b = implied(under.price);
          const margin = a + b - 100;
          const excluded = !eligibleSize(over) || !eligibleSize(under) ? "Size"
            : margin > maxPairMarginPct + 1e-9 ? "Wide"
            : over.stale_at_capture || under.stale_at_capture ? "Older" : null;
          return {
            margin, excluded, over, under,
            value: excluded ? null : (100 * (side === "over" ? a : b)) / (a + b),
            alternate: market?.endsWith("_alternate"),
          };
        })
        .filter((p) => p != null)
        .sort((a, b) => Number(!!a.excluded) - Number(!!b.excluded) || Number(a.alternate) - Number(b.alternate));
      return { book, over: quoteFor(one, "over"), under: quoteFor(one, "under"), pair: pairs[0] };
    })
    .sort((a, b) => (b[side]?.effective_price ?? -Infinity) - (a[side]?.effective_price ?? -Infinity));
}

function median(values: number[]) {
  const n = values.length;
  if (!n) return null;
  values.sort((a, b) => a - b);
  return (values[Math.floor(n / 2)] + values[Math.floor((n - 1) / 2)]) / 2;
}

function consensus(offers: ReturnType<typeof comparison>, game: BoardGame) {
  const pairs = offers.flatMap(({ pair }) => pair?.value == null ? [] : [{ value: pair.value, margin: pair.margin }]);
  const n = pairs.length;
  const margin = median(pairs.map(p => p.margin));
  // Locked games describe the saved market at capture, not its age today.
  const stale = game.eligible && game.status === "stale";
  const confidence = stale || n < 2 ? "Low"
    : n >= 3 && margin != null && margin <= highConfidenceMarginPct + 1e-9 ? "High" : "Medium";
  return { value: median(pairs.map(p => p.value)), n, margin, stale, confidence };
}

function hitRate(values: (number | null)[] | undefined, point: number, side: Side, limit: number | null) {
  const c = countWindow(values, point, limit);
  const n = c ? c.over + c.under : 0;
  return { hits: c?.[side] || 0, n, push: c?.push || 0, rate: c && n ? (c[side] * 100) / n : null };
}

// All contributions are percentage points. Use the same market prior and disjoint
// windows as Suggested, but keep partial evidence instead of screening rows out.
function scoreLine(
  player: Skater, game: BoardGame, market: Market, side: Side, quote: Quote,
  defense: BoardData["ranks"][string]["shots"] | undefined,
  fair: ReturnType<typeof consensus>, last10: ReturnType<typeof hitRate>, season: ReturnType<typeof hitRate>,
) {
  if (!eligibleSize(quote) || (!season.n && fair.value == null)) return null;
  const breakEven = implied(quote.effective_price ?? quote.price);
  const anchor = fair.value ?? breakEven;
  const price = anchor - breakEven;
  const adjustment = (hits: number, n: number, weight: number) =>
    weight * (100 * hits - n * anchor) / (n + model.priorGames);
  const earlier = adjustment(season.hits - last10.hits, season.n - last10.n, model.earlierWeight);
  const form = adjustment(last10.hits, last10.n, model.recentWeight);
  const direction = side === "over" ? 1 : -1;
  const matchup = defense?.rank && defense.eligible >= 30
    ? 100 * model.matchupWeight * direction * (1 - 2 * (defense.rank - 0.5) / defense.eligible)
    : null;
  const ice = player.ice_time;
  const usage = ice && ice.baseline > 0
    ? 100 * model.usageWeight * direction *
      Math.max(-model.usageCap, Math.min(model.usageCap, ice.recent / ice.baseline - 1))
    : null;

  // Thin markets, short logs and stale prices get less influence in either direction.
  const limits: string[] = [];
  let weight = 1;
  function limit(reason: string, cap: number) {
    limits.push(reason);
    weight = Math.min(weight, cap);
  }
  if (fair.n < 3) limit(fair.n ? "Few paired books" : "No paired books", 0.4 + 0.2 * fair.n);
  if (season.n < 20) limit("Under 20 decisions", 0.5 + season.n / 40);
  if (matchup == null) limit("Rank unavailable", 0.8);
  if (usage == null) limit("Ice time unavailable", 0.8);
  if (game.eligible && player.needs_log) limit("Check log", 0.6);
  if (quote.stale_at_capture || fair.stale)
    limit("Older odds", 0.5);
  if (quote.bet_limit === 0) limit("No liquidity", 0.4);
  if (price > 7) limit("Outlying price", 0.5);
  const factors = projectionFactors(player.context, market === "shots", side);
  const extra = factors.reduce((sum, [, delta]) => sum + delta, 0);
  const edge = price + earlier + form + (matchup ?? 0) + (usage ?? 0) + extra;
  const value = Math.round(Math.max(0, Math.min(100, 50 + 5 * weight * edge)));
  return { value, price, earlier, form, matchup, usage, weight, limits, breakEven, factors };
}

export function buildRows(data: BoardData, market: Market, side: Side, book: string) {
  return Object.values(data.games).flatMap((game) =>
    game.ids.flatMap((pid) => {
      const player = data.players[pid];
      const read = (frame: Frame, key: string) => {
        const lines = linesAt(frame, player, market, data.books, key, !key);
        const available = lines.filter((l) => quoteFor(l, side));
        const main = available.find((l) => !l.alternate) || available[0];
        return { at: frame.at, lines, main };
      };
      const latest = game.frames.at(-1);
      if (!latest) return [];
      const current = read(latest, book);
      if (!current.main) return [];
      const tracked = (data.movement_books ?? [])
        .filter((key) => !book || book === key)
        .map((key) => game.frames.map((frame) => read(frame, key)));
      const home = game.home === player.team;
      const opponent = home ? game.away : game.home;
      const defense =
        data.ranks[home ? game.away_id : game.home_id]?.[market === "shots" ? "shots" : "goals"];
      const allLines = linesAt(latest, player, market, data.books, "");
      return current.lines
        .filter((l) => quoteFor(l, side))
        .map((line) => {
          const point = threshold(line);
          const spec = statLine(market, point)!;
          const values = player.log?.[spec.key];
          const quote = quoteFor(line, side)!;
          const price = implied(propPrice(quote));
          // Keep the live shopping quote independent of the same-book comparison.
          let observations: { at: number; quote: Quote }[] = [];
          let firstPoint = point;
          for (const series of tracked) {
            const last = series.at(-1)!;
            const match = last.lines.find((l) => threshold(l) === point);
            const source = match && quoteFor(match, side);
            if (!source) continue;
            const samples = series.flatMap((frame) => {
              const target = frame.lines.find((l) => threshold(l) === point);
              if (!target) return [];
              const quotes = target.quotes.filter((q) => q.market === source.market);
              const sample = quoteFor({ ...target, quotes }, side);
              return sample ? [{ at: frame.at, quote: sample }] : [];
            });
            if (observations.length && samples.length === 1) continue;
            observations = samples;
            const firstMain = series.find((f) => f.main)?.main;
            firstPoint = firstMain && match === last.main && quoteFor(firstMain, side)?.market === source.market
              ? threshold(firstMain) : point;
            if (samples.length > 1) break;
          }
          const change = observations.length > 1
            ? implied(propPrice(observations.at(-1)!.quote)) - implied(propPrice(observations[0].quote))
            : null;
          const offers = comparison(
            allLines.find((l) => threshold(l) === point)!,
            side,
          );
          const fair = consensus(offers, game);
          const last10 = hitRate(values, point, side, 10);
          const season = hitRate(values, point, side, null);
          return {
            id: [game.game_id, pid, market, point].join("-"),
            game,
            player,
            market,
            side,
            point,
            main: line === current.main,
            firstPoint,
            movementBook: observations[0]?.quote.book,
            home,
            opponent,
            defense,
            observations,
            quote,
            change,
            offers,
            fair,
            score: scoreLine(player, game, market, side, quote, defense, fair, last10, season),
            over: quoteFor(line, "over"),
            under: quoteFor(line, "under"),
            implied: price,
            last5: hitRate(values, point, side, 5),
            last10,
            season,
          };
        });
    }),
  );
}

export type BoardRow = ReturnType<typeof buildRows>[number];
