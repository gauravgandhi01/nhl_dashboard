import { readOdds, useOddsVersions } from "./useOddsVersions";
import { PriceTag, sideQuote, type Limits } from "./PriceTag";
import { Sportsbook } from "./Sportsbook";
import { formatTimestamp } from "./dates";
import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshButton } from "./RefreshButton";
import { fair } from "./marketScenarios";
import type { Game } from "./types";

type Price = Limits<"away" | "home"> & {
  bookmaker: string;
  name: string;
  away?: number;
  home?: number;
  updated_at: string | null;
  away_bookmaker?: string;
  away_name?: string;
  away_updated_at?: string | null;
  home_bookmaker?: string;
  home_name?: string;
  home_updated_at?: string | null;
};
type Markets = {
  prices: Record<string, Price[]>;
  totals?: Record<string, Limits<"over" | "under"> & {
    total: number; over?: number; under?: number;
    over_bookmaker?: string; over_name?: string; over_updated_at?: string | null; over_effective?: number;
    under_bookmaker?: string; under_name?: string; under_updated_at?: string | null; under_effective?: number;
    fair_over: number; paired_books: number;
  }>;
};
type Odds = Markets & {
  date: string;
  configured: boolean;
  status: string;
  error: string | null;
  retrieved_at: string | null;
  manual_refresh_enabled?: boolean;
  pregame?: Markets;
  pinnacle_openers?: Record<string, { source: "open" | "first"; away: number; home: number }>;
  totals_loaded?: boolean;
  usage?: { remaining: string | null } | null;
};
const stamp = (value: string | null) => formatTimestamp(value, "Unknown");
const american = (n: number) => (n > 0 ? `+${n}` : String(n));
const oddsNotConfigured =
  "Odds not configured: add api_keys to the workspace keys.json file.";

function moneylineFavorite({ away, home }: Price) {
  if (away == null || home == null || away === home) return null;
  return away < home ? "away" : "home";
}

function gameMarkets(game: Game, data: Odds | null) {
  const id = String(game.id);
  const saved = ["FUT", "PRE"].includes(game.state) ? undefined : data?.pregame;
  return {
    prices: saved?.prices?.[id] ?? data?.prices?.[id] ?? [],
    total: saved?.totals?.[id] ?? data?.totals?.[id],
  };
}

export function useMoneylines(date: string, startedIds: string | null) {
  const [data, setData] = useState<Odds | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  useOddsVersions(date, "moneylines", true, async (_, signal) => {
    const result = await readOdds<Odds>("/api/odds/moneyline?date=" + date, signal);
    if (!signal.aborted && !controller.current) setData(result);
  });
  const previousStart = useRef<{ date: string; ids: string | null } | null>(null);
  const request = useCallback(async (post: boolean) => {
    if (!post && controller.current && !controller.current.signal.aborted) return;
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(
        `/api/odds/moneyline${post ? "/refresh" : ""}?date=${date}`,
        { method: post ? "POST" : "GET", signal: current.signal },
      );
      if (!r.ok) throw new Error();
      const result = await r.json();
      if (!current.signal.aborted) setData(result);
    } catch {
      if (!current.signal.aborted) setError("Game odds unavailable");
    } finally {
      if (!current.signal.aborted) {
        controller.current = null;
        setBusy(false);
      }
    }
  }, [date]);
  useEffect(() => {
    setData(null);
    void request(false);
    return () => controller.current?.abort();
  }, [request]);
  useEffect(() => {
    const previous = previousStart.current;
    previousStart.current = { date, ids: startedIds };
    if (previous?.date === date && previous.ids != null && startedIds != null && previous.ids !== startedIds) {
      void request(false);
    }
  }, [date, startedIds, request]);
  return {
    data: data?.date === date ? data : null,
    busy,
    error,
    load: () => void request(true),
  };
}

export function MoneylineControls({
  odds,
}: {
  odds: ReturnType<typeof useMoneylines>;
}) {
  const { data, busy, error } = odds;
  const details = [
    error || data?.error,
    data?.retrieved_at ? `Retrieved ${stamp(data.retrieved_at)}` : null,
    data?.usage?.remaining != null
      ? `${data.usage.remaining} credits at retrieval`
      : null,
  ]
    .filter(Boolean)
    .join(" / ");
  if (!data?.manual_refresh_enabled) return null;
  return (
    <RefreshButton
      label="Moneylines + totals" detail="Uses credits"
      description={`Fetch latest moneylines and game totals for all games on this date. Uses odds API credits for two markets.${details ? ` ${details}` : ""}`}
      busy={busy}
      onClick={odds.load}
    />
  );
}

export function MoneylineRows({
  game,
  odds,
}: {
  game: Game;
  odds: ReturnType<typeof useMoneylines>;
}) {
  const { data } = odds;
  const { prices } = gameMarkets(game, data);
  const snapshot =
    !["FUT", "PRE"].includes(game.state) ||
    new Date(game.start).getTime() <= Date.now();
  const postponed = ["PPD", "CNCL"].includes(game.schedule_state);
  return (
    <section className="moneyline-card" aria-label="Moneylines">
      <div className="moneyline-heading">
        <span>Moneyline / best available</span>
        <span className="muted">
          {postponed
            ? "Postponed / canceled"
            : snapshot
              ? "Pregame snapshot"
              : "American"}
        </span>
      </div>
      {!postponed && prices.length ? (
        prices.map((p) => {
          const favorite = moneylineFavorite(p);
          return (
            <div
              className="moneyline-row"
              key={p.bookmaker}
              title={[
                p.away != null && `${game.away.abbrev} best at ${p.away_name || p.name}.`,
                p.home != null && `${game.home.abbrev} best at ${p.home_name || p.name}.`,
                "Lower price identifies the market favorite. Check bookmaker settlement rules.",
              ].filter(Boolean).join(" ")}
            >
              <PriceTag as="strong" quote={sideQuote(p, "away")} className={favorite === "away" ? "ml-favorite" : ""}>
                {p.away == null ? "--" : american(p.away)}
                {p.away != null && <small>
                  <Sportsbook id={p.away_bookmaker} name={p.away_name || p.name} />
                </small>}
              </PriceTag>
              <span>
                {p.name}
              </span>
              <PriceTag as="strong" quote={sideQuote(p, "home")} className={favorite === "home" ? "ml-favorite" : ""}>
                {p.home == null ? "--" : american(p.home)}
                {p.home != null && <small>
                  <Sportsbook id={p.home_bookmaker} name={p.home_name || p.name} />
                </small>}
              </PriceTag>
            </div>
          );
        })
      ) : (
        <div className="moneyline-empty">
          {data?.status === "not_configured"
            ? oddsNotConfigured
            : data?.status === "not_loaded"
              ? "Odds not loaded"
              : "Moneylines unavailable"}
        </div>
      )}
    </section>
  );
}

export function TeamMoneyline({
  game,
  odds,
  side,
  compact = false,
}: {
  game: Game;
  odds: ReturnType<typeof useMoneylines>;
  side: "away" | "home";
  compact?: boolean;
}) {
  const price = gameMarkets(game, odds.data).prices[0];
  const postponed = ["PPD", "CNCL"].includes(game.schedule_state);
  if (!price || postponed) return null;
  const favorite = moneylineFavorite(price);
  const book = side === "away" ? price.away_name : price.home_name;
  const value = side === "away" ? price.away : price.home;
  if (value == null) return null;
  const bookKey = (side === "away" ? price.away_bookmaker : price.home_bookmaker) || price.bookmaker;
  return (
    <PriceTag quote={sideQuote(price, side)}
      className={`team-moneyline ${favorite === side ? "ml-favorite" : ""}`}
      title={compact ? `${game[side].abbrev} pregame moneyline` : `${game[side].abbrev} best moneyline at ${book || price.name}`}
    >
      <span>{american(value)}</span>
      {!compact && <small title={book || price.name} aria-label={book || price.name}><Sportsbook compact id={bookKey} name={book || price.name} /></small>}
    </PriceTag>
  );
}

const moveThresholdPoints = 2;

export function moneylineMove(game: Game, { data, error }: ReturnType<typeof useMoneylines>) {
  if (!data || data.status !== "available" || data.error || error ||
      !["FUT", "PRE"].includes(game.state) || Date.parse(game.start) <= Date.now()) return null;
  const opening = data.pinnacle_openers?.[game.id];
  const best = data.prices?.[game.id]?.[0];
  if (!opening || best?.away == null || best.home == null) return null;
  if (![opening.away, opening.home, best.away, best.home].every(n => Number.isFinite(n) && Math.abs(n) >= 100)) return null;

  // Normalize each two-sided market separately, since the best quotes can come from different books.
  const awayChange = 100 * (fair(best.away, best.home) - fair(opening.away, opening.home));
  const gain = Math.abs(awayChange);
  if (gain < moveThresholdPoints) return null;
  const side = awayChange > 0 ? "away" : "home";
  const latest = side === "away" ? best.away : best.home;
  // A change in the opposing quote alone must not trigger the flag. +100 and -100 pay the same.
  const payout = (price: number) => price > 0 ? price / 100 : -100 / price;
  if (payout(latest) >= payout(opening[side])) return null;

  const baseline = opening.source === "open" ? "Pinnacle open" : "Pinnacle first seen";
  const book = (side === "away" ? best.away_name : best.home_name) || best.name;
  return {
    id: "moneyline_move",
    team: game[side].abbrev,
    label: "Moneyline shortened",
    detail: `${baseline} ${american(opening[side])} → best available ${american(latest)} at ${book}. ` +
      `No-vig win probability rose ${gain.toFixed(1)} percentage points (flag at +${moveThresholdPoints}).`,
  };
}

export function PinnacleOpener({ game, odds }: {
  game: Game;
  odds: ReturnType<typeof useMoneylines>;
}) {
  const row = odds.data?.pinnacle_openers?.[game.id];
  if (!row || !["FUT", "PRE"].includes(game.state) || ["PPD", "CNCL"].includes(game.schedule_state)) return null;
  const verified = row.source === "open";
  const label = verified ? "Pinnacle · Open" : "Pinnacle · First seen";
  return (
    <span className="sharp-moneylines" role="group" aria-label={label}
      title={verified ? "First posted Pinnacle moneylines from PuckAPI"
        : "First saved Pinnacle moneylines. These may be later than market open."}>
      <span>{american(row.away)}</span>
      <span>open</span>
      <span>{american(row.home)}</span>
    </span>
  );
}

export function GameTotal({ game, odds, pregame = false }: {
  game: Game;
  odds: ReturnType<typeof useMoneylines>;
  pregame?: boolean;
}) {
  const { data, error, busy } = odds;
  if (["PPD", "CNCL"].includes(game.schedule_state)) return null;
  const price = gameMarkets(game, data).total;
  const snapshot = !["FUT", "PRE"].includes(game.state) || new Date(game.start).getTime() <= Date.now();
  const stale = data?.status === "stale" || !!error;
  if (!price) return <span className="card-total card-total-empty" aria-label="Game total">
    {busy ? "Loading total…" : data?.status === "not_configured" ? "Total unavailable · odds not configured"
      : data?.totals_loaded === false || !data?.totals ? "Total not loaded" : "Total unavailable"}
  </span>;
  const partial = price.over == null || price.under == null;
  const outcome = (side: "over" | "under") => {
    const value = price[side];
    if (value == null) return null;
    const label = `${side === "over" ? "Over" : "Under"} ${price.total}: ${american(value)}`;
    if (pregame) return (
      <PriceTag quote={sideQuote(price, side)} className={`total-price pregame-total-${side}`} aria-label={label} title={label}>
        <span>{american(value)}</span>
      </PriceTag>
    );
    const book = price[`${side}_name`] || price[`${side}_bookmaker`] || "Unknown";
    const effective = price[`${side}_effective`];
    return <PriceTag quote={sideQuote(price, side)} className="total-price" aria-label={`${label} at ${book}`} title={`${side === "over" ? "Over" : "Under"} ${price.total} at ${book}.${effective != null && Math.abs(effective - value) > .5 ? ` Estimated odds after fees: ${american(Math.round(effective))}.` : ""}`}>
      <span>{partial && (side === "over" ? "O " : "U ")}{american(value)}</span>
      <small title={book}><Sportsbook compact id={price[`${side}_bookmaker`]} name={book} /></small>
    </PriceTag>;
  };
  return <span className={`card-total${stale ? " total-stale" : ""}`} aria-label={`Game total ${price.total}`}>
    <span className="total-line" title={pregame ? "Pregame game total" : `Offered game-total line closest to a 50/50 split across paired books after removing margin. Best prices shown at this exact line; books may differ. Integer totals can push.`}><strong>{price.total}</strong></span>
    <span className="total-prices">{outcome("under")}{outcome("over")}</span>
    {!pregame && (stale || snapshot) && <small className="total-status">{[stale && "Stale", snapshot && "Pregame snapshot"].filter(Boolean).join(" · ")}</small>}
  </span>;
}

export function PregameOdds({ game, odds }: { game: Game; odds: ReturnType<typeof useMoneylines> }) {
  const { prices, total } = gameMarkets(game, odds.data);
  if (!prices.length && !total) return null;
  return (
    <span className="pregame-odds" role="group" aria-label="Pregame odds">
      {prices.length > 0 && (
        <span className="pregame-moneylines" role="group" aria-label="Moneyline">
          {(["away", "home"] as const).map(side => (
            <span className="card-ml-slot" key={side}>
              <TeamMoneyline game={game} odds={odds} side={side} compact />
            </span>
          ))}
        </span>
      )}
      {total && <GameTotal game={game} odds={odds} pregame />}
    </span>
  );
}
