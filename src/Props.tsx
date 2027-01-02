import { eligibleSize, minimumWin } from "./propLiquidity";
import { readOdds, useOddsVersions } from "./useOddsVersions";
import { PriceTag } from "./PriceTag";
import { Sportsbook } from "./Sportsbook";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Crosshair, Search, Star, Table2 } from "lucide-react";
import { SuggestedProps, type Suggestions } from "./SuggestedProps";
import { et, formatTimestamp, todayEt } from "./dates";
import { american, propPrice, type Quote } from "./PlayerProps";
import { RefreshButton, RefreshMenu } from "./RefreshButton";
import { TeamLogo } from "./TeamLogo";
import { gameLogRows } from "./lineCounts";
import {
  buildRows,
  highConfidenceMarginPct,
  implied,
  markets,
  maxPairMarginPct,
  minimumOdds,
  type BoardData,
  type BoardGame,
  type BoardRow,
  type Market,
  type Side,
} from "./propBoard";
import "./props.css";
import { Deployment } from "./PuckMarkets";

const pct = (n?: number | null) => (n == null ? "—" : n.toFixed(1) + "%");
const shift = (n: number) => (n > 0 ? "+" : "") + n.toFixed(1) + " pp";
const stamp = (n: number) => formatTimestamp(new Date(n * 1000).toISOString());
const normalized = (s: string) =>
  s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
const time = new Intl.DateTimeFormat("en-US", { timeZone: et, hour: "numeric", minute: "2-digit" });
const gameLabel = (g: BoardGame) =>
  ["OFF", "OVER", "FINAL"].includes(g.state)
    ? "🔒 Final"
    : ["LIVE", "CRIT"].includes(g.state)
      ? "🔒 Live"
      : !g.eligible
        ? "🔒 Locked"
        : time.format(new Date(g.start));
const columns = {
  player: "Player",
  game: "Opp.",
  defense: "Opp. rank",
  point: "Line",
  over: "Over",
  under: "Under",
  implied: "Implied",
  fair: "No-vig",
  change: "Move",
  last5: "L5",
  last10: "L10",
  season: "Season",
  score: "Score",
};
type Sort = keyof typeof columns;
const tableColumns = (Object.keys(columns) as Sort[]).filter((key) => key !== "fair");
function value(row: BoardRow, sort: Sort) {
  switch (sort) {
    case "player":
      return row.player.name;
    case "game":
      return row.opponent;
    case "over":
    case "under":
      return row[sort]?.effective_price;
    case "last5":
    case "last10":
    case "season":
      return row[sort].rate;
    case "defense":
      return row.defense?.rank;
    case "fair":
      return row.fair.value;
    case "score":
      return row.score?.value;
    default:
      return row[sort];
  }
}
function compare(a: BoardRow, b: BoardRow, sort: Sort, asc: boolean) {
  const x = value(a, sort),
    y = value(b, sort);
  if (x == null || y == null) return Number(x == null) - Number(y == null);
  const diff = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
  return (
    (asc ? diff : -diff) ||
    Number(b.game.eligible) - Number(a.game.eligible) ||
    b.season.n - a.season.n ||
    a.player.name.localeCompare(b.player.name)
  );
}
function Price({ quote }: { quote?: Quote }) {
  if (!quote) return <>—</>;
  const effective = Math.round(quote.effective_price ?? quote.price);
  return (
    <PriceTag quote={quote}
      title={
        quote.book +
        " · " +
        american(propPrice(quote)) +
        (effective !== propPrice(quote) ? " · After fees " + american(effective) : "") +
        (quote.stale_at_capture ? " · Older quote" : "")
      }
    >
      <strong>{american(propPrice(quote))}</strong>
      <small><Sportsbook id={quote.bookmaker} name={quote.book} /></small>
    </PriceTag>
  );
}
function OpponentRank({ row }: { row: BoardRow }) {
  const { rank, eligible } = row.defense ?? {};
  const shots = row.market === "shots";
  const metric = shots ? "shots" : "goals";
  const available = rank != null && eligible != null && rank > 0 && rank <= eligible;
  // Center each rank in its share of the league so both ends get equal weight.
  const fraction = available ? (rank - 0.5) / eligible : 0.5;
  const band = fraction < 0.2 ? "rank-bad" : fraction < 0.4 ? "rank-poor"
    : fraction <= 0.6 ? "neutral" : fraction <= 0.8 ? "rank-good" : "rank-elite";
  const outlook = band === "neutral" ? "Middle of the league" : fraction < 0.5 ? "Weak defense" : "Strong defense";
  const title = available
    ? `${row.opponent} ranks #${rank} of ${eligible} in ${metric} allowed per game, most first. ${outlook} on this measure.`
    : `${row.opponent} · No rank available for ${metric} allowed per game.`;
  return (
    <td className="pb-rank" title={title} aria-label={title}>
      <strong className={`pb-rank-badge ${band}`}>{available ? "#" + rank : "—"}</strong>
      <small>{shots ? "SA/G" : "GA/G"}</small>
    </td>
  );
}
function Hits({ hit }: { hit: BoardRow["last5"] }) {
  return (
    <span className="pb-hit" title={hit.hits + " hits in " + hit.n + " decisions · " + hit.push + " pushes"}>
      <strong>{hit.rate == null ? "—" : Math.round(hit.rate) + "%"}</strong>
      <small>
        {hit.n ? hit.hits + "/" + hit.n : "–"}
        {hit.push ? " · " + hit.push + "P" : ""}
      </small>
      {hit.rate != null && (
        <i>
          <b style={{ width: hit.rate + "%" }} />
        </i>
      )}
    </span>
  );
}
function Trend({ row, compact = false }: { row: BoardRow; compact?: boolean }) {
  const values = row.observations.map((o) => implied(propPrice(o.quote)));
  const low = Math.min(...values),
    span = Math.max(...values) - low;
  const points = values.map((v, i) => [
    4 + (212 * i) / (values.length - 1),
    span ? 42 - (36 * (v - low)) / span : 24,
  ]);
  return (
    <svg
      className={compact ? "pb-spark" : "pb-chart"}
      viewBox="0 0 220 48"
      role="img"
      aria-label="Implied probability by saved observation"
    >
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth={compact ? 6 : 1.6}
        points={points.map((p) => p.join(",")).join(" ")}
      />
      {!compact &&
        points.map(([x, y], i) => {
          const { quote, at } = row.observations[i];
          return (
            <circle key={i} cx={x} cy={y} r={3} fill="currentColor">
              <title>
                {stamp(at)} · {quote.book} {american(propPrice(quote))} · {pct(values[i])}
              </title>
            </circle>
          );
        })}
    </svg>
  );
}
function ScoreBadge({ row }: { row: BoardRow }) {
  const { score } = row;
  if (!eligibleSize(row.quote)) return <span className="warning" title={"Insufficient or unknown size to win $" + minimumWin + " net"}>Size</span>;
  if (!score) return <span title="No paired price or prior decisions">—</span>;
  const { value, limits } = score;
  const band = value >= 65 ? "high" : value >= 55 ? "positive" : value <= 35 ? "low" : value <= 45 ? "negative" : "neutral";
  const label = [`${row.side} ${row.point} · ${value}/100`, "50 is break-even", ...limits, "Expand for breakdown"];
  return (
    <span className={"pb-score " + band} title={label.join(" · ")}>
      {value}{limits.length > 0 && <sup>*</sup>}
    </span>
  );
}

function ScoreDetail({ row }: { row: BoardRow }) {
  const { score, player, season, last10 } = row;
  if (!eligibleSize(row.quote)) return <p className="pb-no-score">Comparison only · Novig needs enough verified liquidity to win ${minimumWin} after fees.</p>;
  if (!score) return <p className="pb-no-score">Score unavailable without a paired price or prior decisions.</p>;
  const clock = (seconds: number) =>
    Math.floor(Math.round(seconds) / 60) + ":" + String(Math.round(seconds) % 60).padStart(2, "0");
  const ice = player.ice_time;
  const factors: [string, number | null, string][] = [
    ["Price", row.fair.n ? score.price : null, pct(score.breakEven) + " to break even"],
    ["Earlier games", season.n > last10.n ? score.earlier : null,
      (season.hits - last10.hits) + "/" + (season.n - last10.n) + " hits"],
    ["Last 10", last10.n ? score.form : null, last10.hits + "/" + last10.n + " hits"],
    ["Matchup", score.matchup, row.opponent + (row.defense?.rank ? " #" + row.defense.rank : "")],
    ["Ice time", score.usage, ice ? clock(ice.recent) + " vs " + clock(ice.baseline) : "L5 vs prior 15"],
    ...score.factors,
  ];
  if (row.market === "shots" && !player.context?.attempts)
    factors.push(["Attempts/60", null, "Insufficient coverage"]);
  if (row.market !== "shots" && row.game.eligible) {
    if (!player.context?.team) factors.push(["Team goals", null, "No fresh game total"]);
    if (!player.context?.goalie) factors.push(["Goalie", null, "No eligible starter data"]);
  }
  return (
    <div className="pb-score-detail">
      <div>
        <strong>Score · {score.value}/100</strong>
        <small>{row.side} {row.point} · 50 base</small>
      </div>
      {factors.map(([name, value, detail]) => {
        const points = value == null ? null : Math.round(value * score.weight * 50) / 10;
        return (
          <div key={name}>
            {name} <b className={!points ? "" : points > 0 ? "positive" : "negative"}>
              {points == null ? "—" : (points > 0 ? "+" : "") + points.toFixed(1)}
            </b>
            <small>{detail}</small>
          </div>
        );
      })}
      {score.limits.length > 0 && (
        <small>* Adjustments at {Math.round(score.weight * 100)}% strength · {score.limits.join(" · ")}</small>
      )}
    </div>
  );
}

function Confidence({ fair }: { fair: BoardRow["fair"] }) {
  const { confidence, n, margin, stale } = fair;
  const label = [
    confidence + " market confidence",
    n + (n === 1 ? " qualifying book" : " qualifying books"),
    margin != null && pct(margin) + " median margin",
    stale && "Older pregame snapshot",
  ].filter(Boolean).join(" · ");
  return (
    <b className="pb-confidence" data-level={confidence} title={label} aria-label={label}>
      {confidence} · {n}
    </b>
  );
}

function Detail({ row, date }: { row: BoardRow; date: string }) {
  const log = gameLogRows(row.player.log, row.market, row.point);
  const obs = [...row.observations].reverse();
  return (
    <div className="pb-detail">
      <section>
        <h3>
          {markets[row.market]} · {row.side} {row.point}
        </h3>
        {log?.rows.length ? (
          <>
            <p>
              Last {log.rows.length}{row.market !== "shots" && " appearances"} · newest first
              {row.market === "shots" && <span title="MoneyPuck individual shot attempts at all strengths, including missed and blocked shots"> · Attempts below SOG</span>}
            </p>
            <div className="pb-log">
              {log.rows.map(({ value, where, opponent }, i) => {
                const hit = value != null && (row.side === "over" ? value > row.point : value < row.point);
                const attempts = row.player.log?.shot_attempts?.[i];
                return (
                  <div key={i}>
                    <b className={hit ? "hit" : value === row.point || value == null ? "" : "miss"}>
                      {value ?? "–"}
                    </b>
                    {row.market === "shots" && (
                      <small className="pb-attempts" title={attempts == null ? "Shot attempts unavailable" : `${attempts} shot attempts`}>
                        {attempts ?? "–"}
                      </small>
                    )}
                    <small className="pb-opponent">
                      {where}
                      {opponent ? <TeamLogo team={opponent} /> : "–"}
                    </small>
                  </div>
                );
              })}
            </div>
            <p>Game log saved {formatTimestamp(row.player.log_at)}</p>
          </>
        ) : (
          <p>
            {log
              ? "No earlier appearances this season."
              : "No saved appearances. Update NHL logs to check coverage."}
          </p>
        )}
        <Link to={`/players?date=${date}&player=${row.player.id}`}>Player stats ↗</Link>
        <Link to={`/matchups/${row.game.game_id}?date=${date}`}>Matchup ↗</Link>
        <Deployment key={row.player.team+date} team={row.player.team} date={date} player={row.player.id} />
      </section>
      <section>
        <h3>
          Price history · {row.movementBook ? <Sportsbook name={row.movementBook} /> : "Sharp books"} · {row.side} {row.point}
        </h3>
        {obs.length > 1 ? (
          <Trend row={row} />
        ) : obs.length ? (
          <p>One observation saved. Movement appears after the next matching quote.</p>
        ) : (
          <p>No matching sharp-book price for this selection.</p>
        )}
        {obs.map(({ at, quote }, i) => (
          <div key={at} className="pb-observation">
            <span>
              {i === 0
                ? "Latest"
                : i === obs.length - 1
                  ? "First seen"
                  : i === 1
                    ? "Previous"
                    : ""}
            </span>
            <time>{stamp(at)}</time>
            <span><Sportsbook id={quote.bookmaker} name={quote.book} /></span>
            <PriceTag as="b" quote={quote}>{american(propPrice(quote))}</PriceTag>
          </div>
        ))}
        {row.main && row.firstPoint !== row.point && (
          <p>
            Main line moved from {row.firstPoint} to {row.point}.
          </p>
        )}
      </section>
      <section>
        <h3>All books · {row.point}</h3>
        <p>
          {row.fair.confidence} market confidence · {row.fair.n} qualifying {row.fair.n === 1 ? "book" : "books"}
          {row.fair.margin != null && " · " + pct(row.fair.margin) + " median margin"}
          {row.fair.stale && " · Older pregame snapshot"}
        </p>
        <div className="pb-offer">
          <span>Book</span>
          <span>Over</span>
          <span>Under</span>
          <span>Margin</span>
          <span>No-vig</span>
        </div>
        {row.offers.map((o) => (
          <div className="pb-offer" key={o.book}>
            <span><Sportsbook id={o.book} name={(o.over || o.under)?.book || o.book} /></span>
            {(["over", "under"] as const).map((s) => {
              const q = o[s];
              return (
                <PriceTag quote={q}
                  key={s}
                  className={q && !eligibleSize(q) ? "warning" : q && row[s]?.bookmaker === o.book ? "positive" : ""}
                  title={q ? "After fees " + american(Math.round(q.effective_price ?? q.price)) : ""}
                >
                  {q ? american(propPrice(q)) : "—"}
                </PriceTag>
              );
            })}
            <span title={o.pair && `Raw pair · Over ${american(o.pair.over.price)} / Under ${american(o.pair.under.price)}`}>
              {pct(o.pair?.margin)}
            </span>
            <span className={o.pair?.excluded ? "warning" : ""}>
              {o.pair?.excluded ?? pct(o.pair?.value)}
            </span>
          </div>
        ))}
        <p>{row.fair.n
          ? `No-vig for the ${row.side} is the median of qualifying pairs. Margin uses raw prices from one market, even when the best prices differ.`
          : "No qualifying two-sided market for this line."}</p>
        {row.offers.some(o => o.pair?.excluded === "Wide") && (
          <p>Wide · Margin above {maxPairMarginPct}%. The prices remain available, but the pair is excluded from consensus.</p>
        )}
        {row.offers.some(o => o.pair?.excluded === "Older") && (
          <p>Older · At least one side was an hour old or missing its timestamp at capture. Pair excluded.</p>
        )}
        {row.offers.some(o => [o.over, o.under].some(q => q && !eligibleSize(q))) && (
          <p>Amber · Novig size below ${minimumWin} net win or unknown. Comparison only.</p>
        )}
      </section>
    </div>
  );
}

function useBoard(date: string, suggested: boolean) {
  const [snapshot, setData] = useState<BoardData & { suggestions?: Suggestions }>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useOddsVersions(date, "props", true, async (ids, signal) => {
    const initial = controller.current;
    if (suggested) {
      const body = await readOdds<BoardData & { suggestions: Suggestions }>("/api/props/suggested?date=" + date, signal);
      if (!signal.aborted && initial === controller.current) setData(body);
    } else {
      for (const id of ids) {
        const body = await readOdds<BoardData>(`/api/props?date=${date}&game_id=${id}`, signal);
        if (signal.aborted || initial !== controller.current) return;
        setData(prev => !prev ? prev : {
          ...prev, games: { ...prev.games, ...body.games }, players: { ...prev.players, ...body.players },
          books: { ...prev.books, ...body.books }, ranks: { ...prev.ranks, ...body.ranks },
        });
      }
    }
    if (!signal.aborted) setNow(Date.now());
  });
  async function load(action = "read", game = "") {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    const signal = current.signal;
    setBusy(action);
    setError("");
    const params = new URLSearchParams({ date });
    if (game) params.set("game_id", game);
    try {
      let warning = "";
      if (action === "odds") {
        const res = await fetch("/api/player-props/refresh?" + params, { method: "POST", signal });
        if (!res.ok) throw new Error("Couldn’t refresh player odds.");
        warning = (await res.json()).error || "";
      }
      if (suggested && action === "logs") params.set("update_logs", "true");
      const res = await (suggested
        ? fetch("/api/props/suggested?" + params, { method: "POST", signal })
        : action === "logs"
        ? fetch("/api/props/stats?" + params, { method: "POST", signal })
        : fetch("/api/props?date=" + date, { signal }));
      if (suggested && [404, 405].includes(res.status))
        throw new Error("Restart this dashboard server to enable Suggested props.");
      if (!res.ok) throw new Error("Couldn’t load the props board.");
      const body: BoardData & { suggestions?: Suggestions } = await res.json();
      if (suggested && !body.suggestions) throw new Error("Suggested props unavailable.");
      if (!signal.aborted) {
        setNow(Date.now());
        setData(body);
        setError(warning || body.error || "");
      }
    } catch (e) {
      if (!signal.aborted) setError(e instanceof Error ? e.message : "Props unavailable.");
    } finally {
      if (!signal.aborted) setBusy("");
    }
  }
  useEffect(() => {
    void load();
    return () => controller.current?.abort();
  }, [date, suggested]);
  // Age the saved snapshot and lock at scheduled start without fetching odds.
  const [now, setNow] = useState(Date.now);
  const data = useMemo(() => {
    if (!snapshot || !!snapshot.suggestions !== suggested) return undefined;
    const games = Object.fromEntries(
      Object.entries(snapshot.games).map(([id, game]) => {
        if (game.eligible && Date.parse(game.start) <= now) return [id, { ...game, eligible: false }];
        if (game.eligible && game.status === "available" && game.retrieved_at &&
            Date.parse(game.retrieved_at) + 3600000 <= now) return [id, { ...game, status: "stale" }];
        return [id, game];
      }),
    );
    return { ...snapshot, games };
  }, [snapshot, now, suggested]);
  useEffect(() => {
    const next = Math.min(
      ...Object.values(data?.games || {})
        .filter((g) => g.eligible)
        .flatMap((g) => [
          Date.parse(g.start),
          g.status === "available" && g.retrieved_at ? Date.parse(g.retrieved_at) + 3600000 : Infinity,
        ]).filter(Number.isFinite),
    );
    if (!Number.isFinite(next)) return;
    const timer = setTimeout(
      () => setNow(Date.now()),
      Math.min(2147483647, Math.max(0, next - Date.now()) + 100),
    );
    return () => clearTimeout(timer);
  }, [data]);
  return { data, busy, error, load };
}

const pinKey = "nhl.props.players";
function readPins(): number[] {
  try {
    const ids = JSON.parse(localStorage.getItem(pinKey) || "[]");
    return Array.isArray(ids) ? ids.filter(Number.isInteger) : [];
  } catch {
    return [];
  }
}
export function Props() {
  const [params] = useSearchParams();
  const date = params.get("date") || todayEt();
  return <Board key={date} date={date} />;
}
function Board({ date }: { date: string }) {
  const [params, setParams] = useSearchParams();
  const suggested = params.get("view") === "suggested";
  const { data, busy, error, load } = useBoard(date, suggested);
  function switchView(next: boolean) {
    const query = new URLSearchParams(params);
    if (next) query.set("view", "suggested");
    else query.delete("view");
    setParams(query);
  }
  const [market, setMarket] = useState<Market>("shots");
  const [side, setSide] = useState<Side>("over");
  const [book, setBook] = useState("");
  const [game, setGame] = useState("");
  const [search, setSearch] = useState("");
  const [line, setLine] = useState("main");
  const [position, setPosition] = useState("");
  const [rate, setRate] = useState("");
  const [minScore, setMinScore] = useState("");
  const [price, setPrice] = useState("");
  const [scope, setScope] = useState("");
  const [sort, setSort] = useState<Sort>("last10");
  const [asc, setAsc] = useState(false);
  const [expanded, setExpanded] = useState("");
  const [pins, setPins] = useState(readPins);
  const [saved, setSaved] = useState(false);
  const [hideLow, setHideLow] = useState(false);
  const [moreFilters, setMoreFilters] = useState(false);
  function reset() {
    setSearch("");
    setBook("");
    setGame("");
    setLine("main");
    setPosition("");
    setRate("");
    setMinScore("");
    setPrice("");
    setScope("");
    setSaved(false);
    setHideLow(false);
    setExpanded("");
    setSort("last10");
    setAsc(false);
  }
  function pin(id: number) {
    const next = pins.includes(id) ? pins.filter((p) => p !== id) : [...pins, id];
    setPins(next);
    try {
      localStorage.setItem(pinKey, JSON.stringify(next));
    } catch {
      /* Session only */
    }
  }
  function order(key: Sort) {
    setSort(key);
    setAsc(sort === key ? !asc : ["player", "game", "point", "defense"].includes(key));
  }
  function sortButton(key: Sort) {
    return (
      <button onClick={() => order(key)} className={sort === key ? "pb-sorted" : undefined}>
        {columns[key]}
        {sort === key && (asc ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
      </button>
    );
  }
  const sortedColumn = sort === "fair" ? "implied" : sort;
  const all = useMemo(() => (data && !suggested ? buildRows(data, market, side, book) : []), [data, market, side, book, suggested]);
  const games = Object.values(data?.games || {});
  const selected = games.filter((g) => suggested || !game || String(g.game_id) === game);
  const refreshGame = suggested ? "" : game;
  const refreshable = suggested ? selected.filter((g) => date === todayEt() && g.eligible) : selected;
  const eligible = refreshable.filter((g) => g.eligible).length;
  const toUpdate = refreshable.flatMap((g) => g.ids).filter((pid) => data?.players[pid]?.needs_log).length;
  const thresholds = [...new Set(all.map((r) => r.point))].sort((a, b) => a - b);
  const query = normalized(search.trim());
  const filtered = all
    .filter(
      (r) =>
        (!game || String(r.game.game_id) === game) &&
        (line === "main" ? r.main : line === "all" || r.point === Number(line)) &&
        (!saved || pins.includes(r.player.id)) &&
        (!hideLow || r.fair.confidence !== "Low") &&
        (!position || r.player.position === position) &&
        (!scope ||
          (scope === "upcoming"
            ? r.game.eligible
            : scope === "locked"
              ? !r.game.eligible
              : !!r.change || (r.main && r.point !== r.firstPoint))) &&
        (!rate || (r.last10.rate ?? -1) >= Number(rate)) &&
        (!minScore || (r.score?.value ?? -1) >= Number(minScore)) &&
        (!price || propPrice(r.quote) >= Number(price)) &&
        (!query || normalized([r.player.name, r.player.team, r.opponent].join(" ")).includes(query)),
    )
    .sort((a, b) => compare(a, b, sort, asc));
  const [limit, setLimit] = useState(60);
  useEffect(
    () => setLimit(60),
    [market, side, book, line, game, search, position, rate, minScore, price, scope, saved, hideLow, sort, asc],
  );
  const latest = selected
    .map((g) => g.retrieved_at)
    .filter((s): s is string => !!s)
    .sort()
    .at(-1);
  const status = error || selected.find((g) => g.error)?.error;
  const credits = eligible * (data?.max_credits_per_game || 0);
  return (
    <div className="pb">
      <header className="pb-head">
        <div>
          <h1>Player props</h1>
          <p>
            {data ? (
              <>
                {selected.filter((g) => g.ids.length).length} of {selected.length} games priced
                {latest && (
                  <>
                    {" "}
                    · Saved <span className="pb-stamp">{formatTimestamp(latest)}</span>
                  </>
                )}
              </>
            ) : (
              "Odds, movement and hit rates"
            )}
          </p>
        </div>
        <RefreshMenu
          key={suggested ? "suggested" : "board"}
          className="pb-actions"
          staleOdds={selected.some(g => g.eligible && g.status === "stale" && !g.error)
            ? "Some pregame odds are over an hour old." : undefined}
          goalieDate={eligible ? date : undefined}
          stats={{
            label: "Read cache",
            ariaLabel: "Read cache",
            description: "Reload saved odds and stats without spending odds credits",
            busy: !!busy,
            onClick: () => void load(),
          }}
        >
          {(!!toUpdate || (suggested && !!data?.suggestions?.priced && !data.suggestions.ranks_ready)) && (
            <RefreshButton
              label={suggested ? "NHL stats" : `NHL logs (${toUpdate})`}
              description={suggested ? "Update NHL logs and opponent ranks. No odds credits." : "Update only missing or expired NHL logs for priced players in the selected games. No odds credits."}
              busy={busy === "logs"}
              disabled={!!busy}
              onClick={() => void load("logs", refreshGame)}
            />
          )}
          {data?.manual_refresh_enabled && data.configured && !!credits && (
            <RefreshButton
              label={refreshGame ? "Game odds" : "Slate odds"}
              detail={`≤${credits} credits`}
              ariaLabel={`Refresh ${refreshGame ? "game" : "slate"} odds · ≤${credits} credits`}
              description={`Request new prices for ${eligible} eligible games. Uses odds API credits.`}
              busy={busy === "odds"}
              disabled={!!busy}
              onClick={() => void load("odds", refreshGame)}
            />
          )}
        </RefreshMenu>
      </header>
      <div className="pb-views" role="group" aria-label="Props view">
        <button aria-pressed={!suggested} onClick={() => switchView(false)}><Table2 size={14} /> Board</button>
        <button aria-pressed={suggested} onClick={() => switchView(true)}><Crosshair size={14} /> Suggested</button>
      </div>
      {status && (
        <p className="warning" role="alert">
          {status}
        </p>
      )}
      {data && !data.configured && <p>Odds updates are unconfigured. Any saved prices remain available.</p>}
      {suggested ? (
        data?.suggestions
          ? <SuggestedProps report={data.suggestions} date={date} games={games} toUpdate={toUpdate} />
          : !error && <p role="status">Checking prices and results…</p>
      ) : <>
      <div className="pb-tools">
        <div className="pb-markets">
          <div className="pb-segment">
            {(Object.keys(markets) as Market[]).map((m) => (
              <button
                key={m}
                aria-pressed={market === m}
                onClick={() => {
                  setMarket(m);
                  setLine("main");
                  setExpanded("");
                }}
              >
                {markets[m]}
              </button>
            ))}
          </div>
          <div className="pb-segment">
            {(["over", "under"] as const).map((s) => (
              <button
                key={s}
                aria-pressed={side === s}
                onClick={() => {
                  setSide(s);
                  setLine("main");
                }}
              >
                {s === "over" ? "Over" : "Under"}
              </button>
            ))}
          </div>
          <button className="pb-saved" aria-pressed={saved} onClick={() => setSaved(!saved)}>
            <Star size={13} fill={saved ? "currentColor" : "none"} /> Saved {pins.length || ""}
          </button>
          <label className="pb-hide-low">
            <input type="checkbox" checked={hideLow} onChange={e => setHideLow(e.target.checked)} />
            Hide low confidence
          </label>
          <button className="pb-reset" onClick={reset}>
            Reset filters
          </button>
        </div>
        <div className={"pb-filters" + (moreFilters ? " expanded" : "")}>
          <label>
            <Search size={14} />
            <input
              aria-label="Search player, team or opponent"
              placeholder="Player, team or opponent"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <select aria-label="Game" value={game} onChange={(e) => setGame(e.target.value)}>
            <option value="">All games</option>
            {games.map((g) => (
              <option key={g.game_id} value={g.game_id}>
                {g.away} @ {g.home} · {gameLabel(g)}
              </option>
            ))}
          </select>
          <select
            aria-label="Sportsbook"
            value={book}
            onChange={(e) => {
              setBook(e.target.value);
              setLine("main");
            }}
          >
            <option value="">Best odds</option>
            {Object.entries(data?.books || {})
              .sort((a, b) => a[1].localeCompare(b[1]))
              .map(([id, title]) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
          </select>
          <select aria-label="Line" value={line} onChange={(e) => setLine(e.target.value)}>
            <option value="main">Main lines</option>
            <option value="all">All lines</option>
            {thresholds.map((n) => (
              <option key={n} value={n}>
                {side} {n}
              </option>
            ))}
          </select>
          <button
            className="pb-more-filters"
            aria-expanded={moreFilters}
            onClick={() => setMoreFilters(!moreFilters)}
          >
            {moreFilters ? "Fewer filters" : "More filters"}
            {[rate, minScore, price, position, scope].some(Boolean)
              ? " · " + [rate, minScore, price, position, scope].filter(Boolean).length
              : ""}{" "}
            <ChevronDown size={12} />
          </button>
          <select aria-label="Position" value={position} onChange={(e) => setPosition(e.target.value)}>
            <option value="">All positions</option>
            {["C", "L", "R", "D"].map((pos) => (
              <option key={pos}>{pos}</option>
            ))}
          </select>
          <select aria-label="Minimum L10 hit rate" value={rate} onChange={(e) => setRate(e.target.value)}>
            <option value="">L10 hit rate</option>
            {[50, 60, 70, 80, 90, 100].map((n) => (
              <option key={n} value={n}>
                L10 ≥ {n}%
              </option>
            ))}
          </select>
          <select aria-label="Minimum odds" value={price} onChange={(e) => setPrice(e.target.value)}>
            <option value="">≥ {american(minimumOdds)}</option>
            {[-250, -200, -150, -125, 100, 125, 150, 200, 300].map((n) => (
              <option key={n} value={n}>
                ≥ {american(n)}
              </option>
            ))}
          </select>
          <select aria-label="Status" value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="">All statuses</option>
            <option value="upcoming">Pregame</option>
            <option value="locked">Locked</option>
            <option value="moved">Movers</option>
          </select>
          <select aria-label="Minimum score" value={minScore} onChange={(e) => setMinScore(e.target.value)}>
            <option value="">All scores</option>
            {[50, 55, 60, 65, 70, 75, 80, 90].map((n) => (
              <option key={n} value={n}>Score ≥ {n}</option>
            ))}
          </select>
        </div>
      </div>
      <div className="pb-summary">
        <span aria-live="polite">
          {busy ? "Loading…" : filtered.length + " props"} · {side} {markets[market].toLowerCase()}
        </span>
        <details>
          <summary>How to read this board</summary>
          <p>
            Score ranks the selected side and price from 0 to 100. A 50 means break-even after fees.
            Each percentage point of estimated edge adds five points. Expand a row for the price,
            form, opponent and ice-time contributions. An asterisk marks reduced weight for limited
            or older data. With no paired books, the price sets the baseline and earns no points.
            Scores are a ranking aid. Suggested applies additional checks before saving a pick.
          </p>
          <p>
            Shots include attempts per 60 minutes over the last five games versus the prior 15.
            Goals, assists and points use estimated team goals from the game total and moneylines,
            plus goals saved above expected per 60 for confirmed or likely opposing starters.
            Reports expire after 20 minutes and game totals after one hour. Missing factors are skipped.
          </p>
          <p>
            Hit rates count regular-season appearances before {data?.cutoff || date}. Pushes and missing
            values are excluded. Small samples keep their actual size. These are historical results, not
            forecasts.
          </p>
          <p>
            Prices shorter than {american(minimumOdds)} before or after fees are excluded.
            Novig prices include the pregame taker fee. Best odds and scores require enough liquidity
            to win ${minimumWin} net. Both sides must qualify for Novig to influence no-vig. Hover to see size.
            Best odds favor fresh quotes, then the highest payout after fees. Implied
            uses the displayed American price. No-vig is the median across books after removing the margin
            from each qualifying pair.
          </p>
          <p>
            Market confidence describes the no-vig estimate. The number beside it counts qualifying books.
            A pair needs two fresh prices from the same market at capture. Margin is the sum of both raw
            implied probabilities minus 100%. Pairs above {maxPairMarginPct}% are excluded from consensus.
            High requires at least three books and a median margin of {highConfidenceMarginPct}% or less.
            Fewer than two books or an older pregame snapshot means Low. All other markets are Medium.
            Locked games show confidence at capture. The sportsbook filter changes the displayed price while
            consensus uses all qualifying books.
          </p>
          <p>
            Move compares the same side and line at one sharp book, in percentage points since first seen.
            Choose a sportsbook to isolate it. A lock marks a saved
            price after puck drop.
          </p>
          <p>
            Main lines favor standard markets and the most widely offered standard shot line. Expand a
            player for more detail.
          </p>
          <p>
            Opponent rank #1 allows the most shots per game (SA/G) for shots, or goals per game (GA/G)
            for points, goals and assists. Red means the opponent allows more, green means it allows
            fewer, and gray marks the middle. Colors stay the same for Over and Under.
          </p>
        </details>
      </div>
      <div className="pb-mobile-sort">
        <select aria-label="Sort props" value={sort} onChange={(e) => order(e.target.value as Sort)}>
          {Object.entries(columns).map(([id, label]) => (
            <option key={id} value={id}>
              Sort by {label}
            </option>
          ))}
        </select>
        <button aria-label="Reverse order" onClick={() => setAsc(!asc)}>
          {asc ? <ArrowUp size={14} /> : <ArrowDown size={14} />}
        </button>
      </div>
      {!!filtered.length && (
        <table className="pb-table">
          <thead>
            <tr>
              {tableColumns.map((key) => (
                <th
                  key={key}
                  aria-sort={sortedColumn === key ? (asc ? "ascending" : "descending") : undefined}
                  className={key === "implied" ? "pb-probabilities" : key === side ? "pb-selected" : ""}
                >
                  {sortButton(key)}
                  {key === "implied" && sortButton("fair")}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, limit).map((row) => {
              const open = expanded === row.id;
              const pinned = pins.includes(row.player.id);
              const move = row.main && row.firstPoint !== row.point;
              const toggle = () => setExpanded(open ? "" : row.id);
              return (
                <Fragment key={row.id}>
                  <tr
                    className={"pb-row" + (open ? " is-open" : "") + (row.game.eligible ? "" : " locked")}
                    onClick={toggle}
                  >
                    <td className="pb-name">
                      <div>
                        <button
                          aria-label={"Save " + row.player.name}
                          aria-pressed={pinned}
                          onClick={(e) => {
                            e.stopPropagation();
                            pin(row.player.id);
                          }}
                        >
                          <Star size={14} fill={pinned ? "currentColor" : "none"} />
                        </button>
                        <button
                          aria-expanded={open}
                          onClick={(e) => {
                            e.stopPropagation();
                            toggle();
                          }}
                        >
                          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                          <TeamLogo team={row.player.team} />
                          <span>
                            {row.player.name}
                            <small>
                              {row.player.position || "–"}
                              {row.player.needs_log && " · Check log"}
                            </small>
                          </span>
                        </button>
                      </div>
                    </td>
                    <td className="pb-game" title={"Odds saved " + formatTimestamp(row.game.retrieved_at)}>
                      <span className="pb-opponent">
                        {row.home ? "vs" : "@"} <TeamLogo team={row.opponent} />
                      </span>
                      <small>{gameLabel(row.game)}</small>
                    </td>
                    <OpponentRank row={row} />
                    <td className="pb-line" data-label="Line">
                      <strong>{row.point}</strong>
                      {move && <small>from {row.firstPoint}</small>}
                    </td>
                    {(["over", "under"] as const).map((s) => (
                      <td
                        data-label={columns[s]}
                        className={"pb-price " + (s === side ? "pb-selected" : "")}
                        key={s}
                      >
                        <Price quote={row[s]} />
                      </td>
                    ))}
                    <td className="pb-probabilities" data-label="Implied / No-vig">
                      <span title="Implied probability">{pct(row.implied)}</span>
                      <small title={`No-vig · ${row.fair.n} paired ${row.fair.n === 1 ? "book" : "books"}`}>
                        {pct(row.fair.value)}
                      </small>
                      <Confidence fair={row.fair} />
                    </td>
                    <td
                      data-label="Move"
                      className="pb-move"
                      title={
                        row.observations.length > 1
                          ? row.observations
                              .map((o) => stamp(o.at) + " · " + o.quote.book + " " + american(propPrice(o.quote)))
                              .join("\n")
                          : row.movementBook ? "One observation saved" : "No matching sharp-book price"
                      }
                    >
                      {(move || row.change != null) && <small>{row.movementBook}</small>}
                      {row.change == null ? (
                        "—"
                      ) : (
                        <span className={row.change > 0 ? "up" : row.change < 0 ? "down" : ""}>
                          {shift(row.change)}
                          <Trend row={row} compact />
                        </span>
                      )}
                    </td>
                    {(["last5", "last10", "season"] as const).map((k) => (
                      <td data-label={columns[k]} key={k}>
                        <Hits hit={row[k]} />
                      </td>
                    ))}
                    <td data-label="Score"><ScoreBadge row={row} /></td>
                  </tr>
                  {open && (
                    <tr className="pb-open">
                      <td colSpan={tableColumns.length}>
                        <ScoreDetail row={row} />
                        <Detail row={row} date={date} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}
      {!busy && !filtered.length && !error && (
        <div className="pb-empty">
          <h2>
            {!games.length
              ? "No games scheduled"
              : !selected.some((g) => g.ids.length)
                ? "No saved odds for these games"
                : "No props match these filters"}
          </h2>
          <p>
            {!games.length
              ? "Select another date above."
              : !selected.some((g) => g.ids.length)
                ? credits && data?.manual_refresh_enabled && data.configured
                  ? "Select a game to limit the cost, then refresh odds."
                  : "Prices appear when a pregame snapshot is available."
                : "Try another market or reset the filters."}
          </p>
        </div>
      )}
      {filtered.length > limit && (
        <button className="pb-more" onClick={() => setLimit(limit + 60)}>
          Show more · {filtered.length - limit} remaining
        </button>
      )}
      </>}
    </div>
  );
}
