import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChartNoAxesCombined, CircleHelp, LockKeyhole } from "lucide-react";
import { formatDate, formatGameTime, formatTimestamp, todayEt } from "./dates";
import { american, type Quote } from "./PlayerProps";
import { PriceTag } from "./PriceTag";
import { Sportsbook } from "./Sportsbook";
import { TeamLogo } from "./TeamLogo";
import { minimumWin } from "./propLiquidity";
import { implied, maxPairMarginPct, projectionFactors, type BoardGame, type PropContext } from "./propBoard";
import "./suggestedProps.css";

const labels = { shots: "Shots", points: "Points", goals: "Goals", assists: "Assists" };
type Pick = {
  context?: PropContext;
  day: string;
  game_id: number;
  away: string;
  home: string;
  start: string;
  team: string;
  name: string;
  player_id: number;
  opponent: string;
  market: keyof typeof labels;
  side: "over" | "under";
  point: number;
  quote: Quote;
  current?: Quote | null;
  qualifies?: boolean;
  saved_at: string;
  rank: number;
  teams: number;
  hits: number;
  games: number;
  last10: number;
  recent: number[];
  toi: number;
  prior: number;
  books: number;
  fair: number;
  threshold: number;
  estimate: number;
  edge: number;
  result: "win" | "loss" | "void" | null;
  actual: number | null;
  units: number | null;
};
export type Suggestions = {
  picks: Pick[];
  scanned: number;
  priced: number;
  ranks_ready: boolean;
  reason: "history" | "future" | "schedule" | null;
};
const pct = (n: number) => (100 * n).toFixed(1) + "%";
const signed = (n: number) => (n > 0 ? "+" : "") + n.toFixed(2) + "u";
const duration = (seconds: number) => Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
const line = (p: Pick) =>
  (p.side === "over" ? "Over " : "Under ") + p.point + " " + labels[p.market].toLowerCase();
const tone = (n: number) => (n > 0 ? "sp-positive" : n < 0 ? "sp-negative" : "");

function Price({ quote }: { quote: Quote }) {
  const net = american(Math.round(quote.effective_price ?? quote.price));
  return (
    <PriceTag
      className="sp-price"
      quote={quote}
      title={quote.book + " " + net + " after fees · Raw " + american(quote.price)}
    >
      <Sportsbook id={quote.bookmaker} name={quote.book} /> {net}
    </PriceTag>
  );
}

function Outcome({ pick }: { pick: Pick }) {
  return (
    <span className={"sp-outcome " + tone(pick.units || 0)}>
      {pick.result || "Open"}
      {pick.actual != null && " · " + pick.actual}
      {pick.units != null && pick.result !== "void" && <b>{signed(pick.units)}</b>}
    </span>
  );
}

function PickCard({ pick: p, game }: { pick: Pick; game?: BoardGame }) {
  const [now, setNow] = useState(Date.now);
  const expires = Date.parse(p.current?.updated_at || "") + 3600000;
  useEffect(() => {
    if (!(expires > Date.now())) return;
    const timer = setTimeout(() => setNow(Date.now()), expires - Date.now() + 50);
    return () => clearTimeout(timer);
  }, [expires]);
  const locked = Date.parse(p.start) <= now || (game && !game.eligible);
  const latest = !locked && !p.result && expires > now ? p.current : null;
  const threshold = latest ? implied(latest.effective_price ?? latest.price) / 100 : p.threshold;
  const edge = p.estimate - threshold;
  const stat = p.market === "shots" ? "shots" : "goals";
  return (
    <article className="sp-card">
      <div className="sp-main">
        <div className="sp-identity">
          <TeamLogo team={p.team} />
          <div>
            <Link className="player-link" to={"/players?date=" + p.day + "&player=" + p.player_id}>
              {p.name}
            </Link>
            <small>
              {p.away} @ {p.home} · {formatGameTime(p.start)} ET
            </small>
          </div>
        </div>
        <div className="sp-line">
          <b>{line(p)}</b>
          <small>
            <LockKeyhole size={11} /> Saved {formatGameTime(p.saved_at)} ET · <Price quote={p.quote} />
          </small>
        </div>
        <div className="sp-odds">
          {latest ? (
            <>
              <Price quote={latest} />
              <small>Net · {formatGameTime(latest.updated_at!)} ET</small>
            </>
          ) : p.result ? (
            <Outcome pick={p} />
          ) : (
            <small className="warning">{locked ? "Awaiting final stats" : "No fresh price"}</small>
          )}
        </div>
        <div className="sp-edge">
          <b className={latest && p.qualifies === false ? "warning" : ""}>
            {edge > 0 ? "+" : ""}
            {(edge * 100).toFixed(1)} pp
          </b>
          <small>
            {!latest
              ? "Est. edge at save"
              : p.qualifies === false
                ? "Outside filters"
                : "Est. edge at latest"}
          </small>
        </div>
      </div>
      <div className="sp-facts">
        <div>
          <small>Last 10 · {p.last10} hits</small>
          <div className="pb-log" title="Most recent first">
            {p.recent.map((n, i) => {
              const hit = p.side === "over" ? n > p.point : n < p.point;
              return (
                <b key={i} className={hit ? "hit" : "miss"}>
                  {n}
                </b>
              );
            })}
          </div>
        </div>
        <div>
          <small>Season hits</small>
          <strong>
            {p.hits}/{p.games}
          </strong>{" "}
          · {Math.round((p.hits / p.games) * 100)}%
        </div>
        <div title={"Most " + stat + " allowed per game ranks first"}>
          <small>{stat === "shots" ? "Shots" : "Goals"} allowed</small>
          <strong>
            {p.opponent} #{p.rank}
          </strong>{" "}
          of {p.teams}
        </div>
        <div>
          <small>Ice time · L5 vs prior 15</small>
          <strong>{duration(p.toi)}</strong> vs {duration(p.prior)}
        </div>
        <div>
          <small>No-vig · {p.books} books</small>
          <strong>{pct(p.fair)}</strong>
        </div>
        <div>
          <small>Estimate vs break-even</small>
          <strong>{pct(p.estimate)}</strong> vs {pct(threshold)}
        </div>
      </div>
      {projectionFactors(p.context, p.market === "shots", p.side).map(([name, delta, detail]) => (
        <p key={name}>{name} · {detail} · {delta > 0 ? "+" : ""}{delta.toFixed(2)} pp</p>
      ))}
    </article>
  );
}

function Trend({ picks }: { picks: Pick[] }) {
  const days = new Map<string, number>();
  for (const pick of [...picks].reverse()) {
    if (pick.units != null && pick.result !== "void")
      days.set(pick.day, (days.get(pick.day) || 0) + pick.units);
  }
  if (days.size < 2) return null;
  const values = [0];
  for (const delta of days.values()) values.push(values.at(-1)! + delta);
  const min = Math.min(...values),
    max = Math.max(...values);
  const y = (n: number) => 42 - ((n - min) / (max - min || 1)) * 38;
  return (
    <div className="sp-trend">
      <svg
        viewBox="0 0 220 46"
        preserveAspectRatio="none"
        role="img"
        aria-label="Cumulative units by game date"
      >
        <line x1={0} y1={y(0)} x2={220} y2={y(0)} stroke="#52575f" strokeDasharray="3 3" />
        <polyline
          points={values.map((n, i) => (220 * i) / days.size + "," + y(n)).join(" ")}
          stroke="currentColor"
          fill="none"
          strokeWidth={2}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <small>
        {formatDate([...days.keys()][0])} – {formatDate([...days.keys()].at(-1)!)}
      </small>
    </div>
  );
}

function RecordPanel({ picks }: { picks: Pick[] }) {
  const [market, setMarket] = useState("");
  const [side, setSide] = useState("");
  const [limit, setLimit] = useState(10);
  const filtered = picks.filter((p) => (!market || p.market === market) && (!side || p.side === side));
  const wins = filtered.filter((p) => p.result === "win").length;
  const losses = filtered.filter((p) => p.result === "loss").length;
  const open = filtered.filter((p) => !p.result).length;
  const settled = wins + losses;
  const units = filtered.reduce((s, p) => s + (p.units ?? 0), 0);
  return (
    <section className="sp-record">
      <div className="sp-heading">
        <h2>
          <ChartNoAxesCombined size={17} /> Paper record
        </h2>
        <select aria-label="Record market" value={market} onChange={(e) => setMarket(e.target.value)}>
          <option value="">All markets</option>
          {Object.entries(labels).map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
        <select aria-label="Record side" value={side} onChange={(e) => setSide(e.target.value)}>
          <option value="">Both sides</option>
          <option value="over">Overs</option>
          <option value="under">Unders</option>
        </select>
      </div>
      <div className="sp-metrics">
        <div>
          <small>Wins – losses</small>
          {wins} – {losses}
        </div>
        <div>
          <small>Hit rate</small>
          {settled ? pct(wins / settled) : "—"}
        </div>
        <div className={tone(units)}>
          <small>Net units</small>
          {settled ? signed(units) : "—"}
        </div>
        <div className={tone(units)}>
          <small>ROI</small>
          {settled ? pct(units / settled) : "—"}
        </div>
        <Trend picks={filtered} />
      </div>
      <p>
        All dates · {open} open · {filtered.length - settled - open} void · 1u per pick at the saved price
        after fees. Final NHL stats update on each visit.
      </p>
      {filtered.length > 0 && (
        <details className="sp-history">
          <summary>Pick history ({filtered.length})</summary>
          {filtered.slice(0, limit).map((p) => (
            <div key={p.game_id}>
              <Link to={"/props?view=suggested&date=" + p.day} title={"Saved " + formatTimestamp(p.saved_at)}>
                {p.day}
              </Link>
              <span>{p.name}</span>
              <span>{line(p)}</span>
              <Price quote={p.quote} />
              <Outcome pick={p} />
            </div>
          ))}
          {limit < filtered.length && (
            <button className="pb-more" onClick={() => setLimit(limit + 20)}>
              Show more
            </button>
          )}
        </details>
      )}
    </section>
  );
}

function emptyText(report: Suggestions, games: BoardGame[], toUpdate: number) {
  if (report.reason === "history") return "Only picks recorded before puck drop appear here.";
  if (report.reason === "future") return "Screening opens on game day in Eastern time.";
  if (report.reason === "schedule") return "NHL schedule unavailable or stale. Try Read cache again later.";
  if (!games.some((g) => g.eligible)) return "No upcoming games on this slate.";
  if (!report.priced) return "No fresh pregame odds. Check the slate odds in Refresh.";
  if (!report.ranks_ready || (!report.scanned && toUpdate))
    return "Use Refresh → NHL stats to update player logs and team ranks.";
  return "No lines cleared every filter. Check again when prices change.";
}

export function SuggestedProps({
  report,
  games,
  date,
  toUpdate,
}: {
  report: Suggestions;
  games: BoardGame[];
  date: string;
  toUpdate: number;
}) {
  const day = report.picks.filter((p) => p.day === date).sort((a, b) => b.edge - a.edge);
  return (
    <div className="sp">
      <div className="sp-heading">
        <h2>
          {date === todayEt() ? "Today" : formatDate(date)} · {day.length}{" "}
          {day.length === 1 ? "pick" : "picks"}
        </h2>
        {report.scanned > 0 && <span>{report.scanned} skaters screened</span>}
        <details>
          <summary>
            <CircleHelp size={13} /> How it works
          </summary>
          <p>
            Opening or refreshing Suggested saves qualifying pregame picks, one per game and player.
            There’s no daily minimum or maximum.
            Prices must be under an hour old with at least three two-sided books on the same half line.
            Only pairs with combined implied probabilities up to {100 + maxPairMarginPct}% count toward
            consensus. The best individual price is selected separately. Screening uses no odds credits.
          </p>
          <p>
            The model weights the median no-vig probability at 65%, earlier games at 20% and the last 10 at
            15%. Both hit rates are pulled toward the market. At least 20 games, 12 minutes of recent ice time
            and a favorable matchup are required. Rank #1 allows the most per game. Rank and ice time can each
            add up to 1.5 percentage points.
          </p>
          <p>
            Shots also use attempts per 60 minutes. Scoring markets use team goals estimated from game
            totals and moneylines, and opposing goalie performance for confirmed or likely starters.
            Missing inputs are skipped.
          </p>
          <p>
            The estimate must beat the after-fee break-even rate by at least 3 percentage points. These
            estimates are uncalibrated. The latest edge uses the original estimate and latest saved net odds.
            Novig requires liquidity to win ${minimumWin} after the pregame taker fee. The paper record keeps the original line and price, excludes
            voids and never adds past picks.
          </p>
        </details>
      </div>
      {day.length ? (
        day.map((p) => (
          <PickCard key={p.game_id} pick={p} game={games.find((g) => g.game_id === p.game_id)} />
        ))
      ) : (
        <div className="sp-empty">{emptyText(report, games, toUpdate)}</div>
      )}
      {!!report.scanned && !!toUpdate && <p>{toUpdate} outdated or missing logs · Refresh → NHL stats</p>}
      <RecordPanel picks={report.picks} />
    </div>
  );
}
