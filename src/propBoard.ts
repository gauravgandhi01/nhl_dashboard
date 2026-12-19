import { bestQuote, propLines, type PropLine, type Quote } from "./PlayerProps";
import { countWindow, type AppearanceLog, statLine } from "./lineCounts";

export const markets = { shots: "Shots on goal", points: "Points", scorer: "Goals", assists: "Assists" };
export type Market = keyof typeof markets;
export type Side = "over" | "under";
type Price = [book: string, side: string, price: number, effective: number, stale: boolean];
type Lines = Record<string, [market: string, point: number | null, quotes: Price[]][]>;
type Frame = { at: number; prices: Record<string, Lines> };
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
  ranks: Record<string, Record<"shots" | "goals", { rank: number | null; eligible: number }>>;
};

export const implied = (price: number) =>
  price > 0 ? 10000 / (100 + price) : (-100 * price) / (100 - price);
export const threshold = (line: PropLine) => line.point ?? 0.5;
const quoteFor = (line: PropLine, side: Side) =>
  bestQuote(line, line.point == null ? (side === "over" ? "yes" : "no") : side);

// Reconstruct only the selected market. Share grouping and best-price rules with Players.
function linesAt(frame: Frame, player: Skater, market: Market, books: BoardData["books"], book: string) {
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
          .map(([bookmaker, side, price, effective_price, stale_at_capture]) => ({
            bookmaker,
            book: books[bookmaker] || bookmaker,
            side,
            price,
            effective_price,
            stale_at_capture,
            market,
            updated_at: null,
          }))
          .filter((q) => !book || q.bookmaker === book),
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
          return {
            value: (100 * (side === "over" ? a : b)) / (a + b),
            stale: over.stale_at_capture || under.stale_at_capture,
            alternate: market?.endsWith("_alternate"),
          };
        })
        .filter((p) => p != null)
        .sort((a, b) => Number(a.stale) - Number(b.stale) || Number(a.alternate) - Number(b.alternate));
      return { book, over: quoteFor(one, "over"), under: quoteFor(one, "under"), pair: pairs[0] };
    })
    .sort((a, b) => (b[side]?.effective_price ?? -Infinity) - (a[side]?.effective_price ?? -Infinity));
}

function consensus(offers: ReturnType<typeof comparison>) {
  const pairs = offers.map((o) => o.pair).filter(Boolean);
  const fresh = pairs.filter((p) => !p.stale);
  const values = (fresh.length ? fresh : pairs).map((p) => p.value).sort((a, b) => a - b);
  const n = values.length;
  return { value: n ? (values[Math.floor(n / 2)] + values[Math.floor((n - 1) / 2)]) / 2 : null, n };
}

function hitRate(values: (number | null)[] | undefined, point: number, side: Side, limit: number | null) {
  const c = countWindow(values, point, limit);
  const n = c ? c.over + c.under : 0;
  return { hits: c?.[side] || 0, n, push: c?.push || 0, rate: c && n ? (c[side] * 100) / n : null };
}

export function buildRows(data: BoardData, market: Market, side: Side, book: string) {
  return Object.values(data.games).flatMap((game) =>
    game.ids.flatMap((pid) => {
      const player = data.players[pid];
      const series = game.frames.map((frame) => {
        const lines = linesAt(frame, player, market, data.books, book);
        const available = lines.filter((l) => quoteFor(l, side));
        const main = available.find((l) => !l.alternate) || available[0];
        return { at: frame.at, lines, main };
      });
      const current = series.at(-1);
      if (!current?.main) return [];
      const firstMain = series.find((f) => f.main)?.main;
      const home = game.home === player.team;
      const opponent = home ? game.away : game.home;
      const defense =
        data.ranks[home ? game.away_id : game.home_id]?.[market === "shots" ? "shots" : "goals"];
      const allLines = book ? linesAt(game.frames.at(-1)!, player, market, data.books, "") : current.lines;
      return current.lines
        .filter((l) => quoteFor(l, side))
        .map((line) => {
          const point = threshold(line);
          const spec = statLine(market, point)!;
          const values = player.log?.[spec.key];
          const observations: { at: number; quote: Quote }[] = [];
          for (const frame of series) {
            const match = frame.lines.find((l) => threshold(l) === point);
            const quote = match && quoteFor(match, side);
            if (quote) observations.push({ at: frame.at, quote });
          }
          const quote = observations.at(-1)!.quote;
          const price = implied(quote.price);
          const change = observations.length > 1 ? price - implied(observations[0].quote.price) : null;
          const offers = comparison(
            allLines.find((l) => threshold(l) === point)!,
            side,
          );
          return {
            id: [game.game_id, pid, market, point].join("-"),
            game,
            player,
            market,
            side,
            point,
            main: line === current.main,
            firstPoint: firstMain && threshold(firstMain),
            home,
            opponent,
            defense,
            observations,
            quote,
            change,
            offers,
            fair: consensus(offers),
            over: quoteFor(line, "over"),
            under: quoteFor(line, "under"),
            implied: price,
            last5: hitRate(values, point, side, 5),
            last10: hitRate(values, point, side, 10),
            season: hitRate(values, point, side, null),
          };
        });
    }),
  );
}

export type BoardRow = ReturnType<typeof buildRows>[number];
