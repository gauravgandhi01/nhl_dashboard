import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Link,
  Route,
  Routes,
  useParams,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import {
  ArrowLeft,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  ExternalLink,
  RefreshCw,
  Clock3,
} from "lucide-react";
import type {
  Game,
  MatchupData,
  Player,
  Side,
  SlateData,
  CardComparison,
  CardSide,
  Stats,
} from "./types";
import "./style.css";
import { CardHeader, useFlagSettings } from "./CardFlags";
import { matchupFlags } from "./matchupFlags";
import { RefreshMenu } from "./RefreshButton";
import { Players } from "./Players";
import { Props } from "./Props";
import { Goalies } from "./Goalies";
import { FirstPeriod } from "./FirstPeriod";
import { Streaks } from "./Streaks";
import { StanleyCup } from "./StanleyCup";
import { BookMovement, Deployment } from "./PuckMarkets";
import { ClosingLines, type ClosingLinesData } from "./ClosingLines";
import { Bets } from "./Bets";
import { OddsAdmin } from "./OddsAdmin";
import { usePlayerProps, PropsControls, PropsRefreshButton, CompactProps, type PropsState } from "./PlayerProps";
import { useMoneylines, moneylineMove, MoneylineControls, TeamMoneyline, PinnacleOpener, GameTotal, PregameOdds } from "./Moneylines";
import { todayEt, formatDate, formatGameTime, formatTimestamp } from "./dates";
import { GoalList, Scoreboard, ScoreLine, ScoreStatus, isFinal, isLive, useScores } from "./SlateScores";
import { TeamLogo } from "./TeamLogo";

const today = todayEt;
const stamp = (value: string | null) => formatTimestamp(value, "Not available");
const shift = (date: string, days: number) => {
  const d = new Date(date + "T12:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};
const fmt = (n: number | null | undefined, digits = 1, suffix = "") =>
  n == null ? "--" : n.toFixed(digits) + suffix;
const record = (s: Stats) =>
  s.wins == null ? "--" : `${s.wins}-${s.losses}-${s.ot_losses}`;
const isUpcoming = (g: Game) => ["FUT", "PRE"].includes(g.state);
const hasStarted = (g: Game) => isLive(g) || isFinal(g);
const keyName = (value: string) =>
  value
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]/g, "");
const clock = (value: number | null | undefined) =>
  value == null
    ? "--"
    : `${Math.floor(Math.round(value) / 60)}:${String(Math.round(value) % 60).padStart(2, "0")}`;
const goalieStatusIcon = (status: string | null | undefined) =>
  status === "Confirmed" ? "✅" : status === "Likely" ? "⚠️" : "⛔️";
const lastName = (name: string | null | undefined) => {
  const parts = (name || "").trim().split(/\s+/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : "--";
};

function useData<T>(url: string) {
  const [state, setState] = useState<{
    data: T | null;
    error: string | null;
    loading: boolean;
    refreshing: boolean;
  }>({ data: null, error: null, loading: true, refreshing: false });
  const [revision, setRevision] = useState(0);
  const lastUrl = React.useRef(url);
  useEffect(() => {
    let active = true;
    let busy = false;
    const controller = new AbortController();
    if (url !== lastUrl.current) {
      lastUrl.current = url;
      setState({ data: null, error: null, loading: true, refreshing: false });
    }
    const load = async () => {
      if (busy) return;
      busy = true;
      setState((s) => ({ ...s, refreshing: true }));
      try {
        const requestUrl = new URL(url, window.location.origin).toString();
        const r = await fetch(requestUrl, { signal: controller.signal });
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail || "Unable to load data.");
        if (active)
          setState({
            data: body,
            error: null,
            loading: false,
            refreshing: false,
          });
      } catch (e) {
        if (active)
          setState((s) => ({
            ...s,
            error: e instanceof Error ? e.message : "Unable to load data.",
            loading: false,
            refreshing: false,
          }));
      } finally {
        busy = false;
      }
    };
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [url, revision]);
  return { ...state, refresh: () => setRevision((r) => r + 1) };
}

function IconButton({
  label,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      {...props}
      className={`icon-button ${props.className || ""}`}
      title={label}
      aria-label={label}
    >
      {children}
    </button>
  );
}

function TopbarDateControls() {
  const { pathname } = useLocation();
  const propsPage = pathname === "/props";
  const now = today();
  const seasonStart = Number(now.slice(0, 4)) - Number(now.slice(5, 7) < "07");
  const minimum = propsPage ? seasonStart + "-07-01" : now;
  const [params, setParams] = useSearchParams();
  if (pathname === "/bets" || pathname === "/closing-lines" || (pathname === "/stanley-cup" && params.get("view") === "market")) return null;
  const date = /^\d{4}-\d{2}-\d{2}$/.test(params.get("date") || "")
    ? params.get("date")!
    : today();
  const changeDate = (value: string) => {
    if (!value) return;
    const next = new URLSearchParams(params);
    next.set("date", value);
    setParams(next);
  };
  return (
    <div className="date-controls compact-date-controls topbar-date-controls">
      <IconButton
        label="Previous day"
        disabled={date <= minimum}
        onClick={() => changeDate(shift(date, -1))}
      >
        <ChevronLeft size={15} />
      </IconButton>
      <label className="date-input compact-date-input">
        <CalendarDays size={13} />
        <span className="date-display" aria-hidden="true">{formatDate(date)}</span>
        <input
          type="date"
          aria-label="Game date"
          min={minimum}
          value={date}
          onClick={(event) => event.currentTarget.showPicker?.()}
          onChange={(e) => changeDate(e.target.value)}
        />
      </label>
      <IconButton label="Next day" onClick={() => changeDate(shift(date, 1))}>
        <ChevronRight size={15} />
      </IconButton>
      <button
        className="text-button compact-text-button"
        onClick={() => changeDate(today())}
      >
        Today
      </button>
    </div>
  );
}

function GameStatus({ game }: { game: Game }) {
  if (game.schedule_state === "PPD")
    return <span className="status warning">Postponed</span>;
  if (isLive(game) || isFinal(game)) return <ScoreStatus game={game} />;
  const start = formatGameTime(game.start);
  if (!start) return <span className="status">TBD</span>;
  return (
    <span className="status">
      {start} <span className="muted">ET</span>
    </span>
  );
}

function StateMessage({
  title,
  detail,
  retry,
  children,
}: {
  title: string;
  detail?: string;
  retry?: () => void;
  children?: React.ReactNode;
}) {
  return (
    <div className="state-message">
      <h2>{title}</h2>
      {detail && <p>{detail}</p>}
      {retry && (
        <button className="text-button" onClick={retry}>
          <RefreshCw size={14} />
          Retry
        </button>
      )}
      {children}
    </div>
  );
}

function Loading({ matchup = false }: { matchup?: boolean }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <div className="loading-label">
        <RefreshCw size={14} className="spin" />
        {matchup ? "Loading matchup and season data..." : "Loading games..."}
      </div>
      {Array.from({ length: 6 }, (_, i) => (
        <div className="skeleton" key={i} />
      ))}
    </div>
  );
}

function CardMetric({
  label,
  away,
  home,
  digits = 2,
  suffix = "",
  lower = false,
  neutral = false,
  ranks,
  description,
  population = "teams",
  populationNote = "all 32 NHL teams considered",
}: {
  label: string;
  away: number | null | undefined;
  home: number | null | undefined;
  digits?: number;
  suffix?: string;
  lower?: boolean;
  neutral?: boolean;
  ranks?: { away?: { rank: number | null; eligible: number }; home?: { rank: number | null; eligible: number } };
  description?: string;
  population?: string;
  populationNote?: string;
}) {
  const ranked = Boolean(ranks);
  const comparable =
    !neutral &&
    !ranked &&
    away != null &&
    home != null &&
    away.toFixed(digits) !== home.toFixed(digits);
  const awayBetter = comparable && (lower ? away < home : away > home);
  const help = `${lower ? "Lower" : "Higher"} is better`;
  const rankClass = (value: number | null | undefined, rank?: { rank: number | null; eligible: number }) => {
    if (value == null || rank?.rank == null || !rank.eligible) {
      return "";
    }
    const percentile = rank.rank / rank.eligible;
    if (percentile <= 0.2) return "rank-elite";
    if (percentile <= 0.4) return "rank-good";
    if (percentile <= 0.6) return "rank-average";
    if (percentile <= 0.8) return "rank-poor";
    return "rank-bad";
  };
  const awayRankClass = rankClass(away, ranks?.away);
  const homeRankClass = rankClass(home, ranks?.home);
  const rankBadge = (value: number | null | undefined, rank?: { rank: number | null; eligible: number }, className = "") => (
    <span className={`league-rank ${className}`} title={rank?.rank != null && value != null
      ? `League rank ${rank.rank} among ${rank.eligible} ${population} with data this season; ${populationNote}. Ties share a rank. ${help}.`
      : "League rank unavailable · " + populationNote}>
      {rank?.rank != null && value != null ? rank.rank : "—"}
    </span>
  );
  return (
    <div className={`card-metric${ranked ? " card-metric-ranked" : ""}`}>
      <strong className={ranked ? awayRankClass : comparable ? (awayBetter ? "better" : "worse") : ""}>
        {fmt(away, digits, suffix)}
      </strong>
      {ranks && rankBadge(away, ranks.away, awayRankClass)}
      <span title={description ?? (neutral ? label : help)}>
        {label}
      </span>
      {ranks && rankBadge(home, ranks.home, homeRankClass)}
      <strong className={ranked ? homeRankClass : comparable ? (awayBetter ? "worse" : "better") : ""}>
        {fmt(home, digits, suffix)}
      </strong>
    </div>
  );
}

function CardForm({ side, placement }: { side?: CardSide; placement: "away" | "home" }) {
  // The API provides oldest-to-newest form; mirror the home strip around the card's center.
  const source = (side?.form ?? []).slice(-5);
  const games = placement === "away" ? source : [...source].reverse();
  return (
    <div className={`card-form ${placement}`} aria-label={`${placement === "away" ? "Away" : "Home"} team last five games, newest nearest the matchup center`}>
      {games.length ? (
        games.map((g, index) => {
          const age = placement === "away" ? games.length - 1 - index : index;
          const recent = age === 0;
          const date = formatDate(g.date);
          const score = g.goals_for != null && g.goals_against != null
            ? `Final: ${g.goals_for}–${g.goals_against}` : "Final score unavailable";
          return (
            <span
              key={g.date + g.opponent}
              className={
                (g.result === "W" ? "win" : g.result === "OTL" ? "overtime" : "loss") +
                (recent ? " form-recent" : "")
              }
              style={{ opacity: 1 - age * 0.12, gridColumn: placement === "away" ? 5 - age : age + 1 }}
              title={`${date} ${g.home ? "vs " : "at "}${g.opponent}: ${g.result}${recent ? ". Most recent" : ""}\n${score}\n${g.starting_goalie ? `Starting goalie: ${g.starting_goalie}` : "Starter unavailable"}`}
            >
              <strong>{g.result === "OTL" ? "OT" : g.result}</strong>
              <small>
                {g.home ? g.opponent : <><b>@</b>{g.opponent}</>}
              </small>
            </span>
          );
        })
      ) : (
        <span className="muted" style={{ gridColumn: placement === "away" ? 5 : 1 }}>--</span>
      )}
    </div>
  );
}

function cardRecord(record: string | null) {
  if (!record) {
    return "--";
  }
  const [wins, , otLosses] = record.split("-").map(Number);
  if (!Number.isFinite(wins) || !Number.isFinite(otLosses)) {
    return record;
  }
  return `${record} (${wins * 2 + otLosses})`;
}

function CardStats({
  game,
  comparison,
  odds,
}: {
  game: Game;
  comparison?: CardComparison;
  odds: ReturnType<typeof useMoneylines>;
}) {
  const a = comparison?.away,
    h = comparison?.home;
  const live = isLive(game);
  const scored = live || isFinal(game);
  return (
    <div className="card-stats">
      <div className="card-matchup">
        <div className="card-team card-away" role="group" aria-label={game.away.name} title={game.away.name}>
          <TeamLogo team={game.away} dark />
          <span className="card-record" title="Team record (W–L–OT) and points">{cardRecord(game.away.record)}</span>
        </div>
        <span className="card-center-market">
          {scored ? (
            <>
              <ScoreStatus game={game} />
              <ScoreLine game={game} />
              {!live && <PregameOdds game={game} odds={odds} />}
            </>
          ) : (
            <>
              <span className="card-moneylines">
                <PinnacleOpener game={game} odds={odds} />
                <span className="card-ml-slot">
                  <TeamMoneyline game={game} odds={odds} side="away" />
                </span>
                <span className="eyebrow">AT</span>
                <span className="card-ml-slot">
                  <TeamMoneyline game={game} odds={odds} side="home" />
                </span>
              </span>
              <GameTotal game={game} odds={odds} />
            </>
          )}
        </span>
        <div className="card-team card-home" role="group" aria-label={game.home.name} title={game.home.name}>
          <TeamLogo team={game.home} dark />
          <span className="card-record" title="Team record (W–L–OT) and points">{cardRecord(game.home.record)}</span>
        </div>
      </div>
      {scored && <GoalList game={game} />}
      <CardMetric
        label="5v5 xG%"
        ranks={{ away: a?.ranks?.xgf_pct, home: h?.ranks?.xgf_pct }}
        away={a?.advanced.xgf_pct}
        home={h?.advanced.xgf_pct}
        digits={1}
        suffix="%"
      />
      <CardMetric
        label="Goals for / G"
        ranks={{ away: a?.ranks?.gf, home: h?.ranks?.gf }}
        away={a?.summary.gf}
        home={h?.summary.gf}
      />
      <CardMetric
        label="Goals against / G"
        ranks={{ away: a?.ranks?.ga, home: h?.ranks?.ga }}
        away={a?.summary.ga}
        home={h?.summary.ga}
        lower
      />
      <CardMetric
        label="Shots / G"
        ranks={{ away: a?.ranks?.sf, home: h?.ranks?.sf }}
        away={a?.summary.sf}
        home={h?.summary.sf}
        digits={1}
      />
      <CardMetric
        label="Power play"
        ranks={{ away: a?.ranks?.pp, home: h?.ranks?.pp }}
        away={a?.summary.pp}
        home={h?.summary.pp}
        digits={1}
        suffix="%"
      />
      <div className="card-metric card-form-row">
        <CardForm side={a} placement="away" />
        <span title="Last five completed regular-season games. Both teams' newest games meet at the center; older games flow toward the outside edges.">
          L5 form
        </span>
        <CardForm side={h} placement="home" />
      </div>
      <div className="card-goalie-names">
        {[a, h].map((side, i) => (
          <div key={i} className={i === 0 ? "away" : "home"}>
            {i === 0 && <strong title={side?.goalie.name || undefined}>{lastName(side?.goalie.name)}</strong>}
            <span
              className="goalie-status-icon"
              title={
                side?.goalie.basis === "Roster leader"
                  ? "Most-used goalie on the current roster during the displayed season. Not a projected starter."
                  : `Reported starter status: ${side?.goalie.basis || "Unknown"}`
              }
              aria-label={side?.goalie.basis || "Unknown"}
            >
              {goalieStatusIcon(side?.goalie.basis)}
            </span>
            {i === 1 && <strong title={side?.goalie.name || undefined}>{lastName(side?.goalie.name)}</strong>}
          </div>
        ))}
      </div>
      <CardMetric
        label="Appearances"
        away={a?.goalie.stats.games}
        home={h?.goalie.stats.games}
        digits={0}
        neutral
      />
      <CardMetric
        label="Save %"
        ranks={{ away: a?.goalie.ranks?.sv, home: h?.goalie.ranks?.sv }}
        population="goalies"
        populationNote="minimum 5 appearances"
        away={a?.goalie.stats.sv}
        home={h?.goalie.stats.sv}
        digits={3}
      />
      <CardMetric
        label="GAA"
        ranks={{ away: a?.goalie.ranks?.gaa, home: h?.goalie.ranks?.gaa }}
        population="goalies"
        populationNote="minimum 5 appearances"
        away={a?.goalie.stats.gaa}
        home={h?.goalie.stats.gaa}
        lower
      />
      <CardMetric
        label="GSAx"
        ranks={{ away: a?.goalie.ranks?.gsax, home: h?.goalie.ranks?.gsax }}
        population="goalies"
        populationNote="minimum 5 matched appearances"
        away={a?.goalie.stats.gsax}
        home={h?.goalie.stats.gsax}
      />
      {a?.goalie.stats.gsax60 !== undefined || h?.goalie.stats.gsax60 !== undefined ? (
        <>
          <CardMetric label="GSAx/60" description="Goals saved above expected per 60 matched minutes"
            population="goalies" populationNote="minimum 5 matched appearances"
            ranks={{ away: a?.goalie.ranks?.gsax60, home: h?.goalie.ranks?.gsax60 }}
            away={a?.goalie.stats.gsax60} home={h?.goalie.stats.gsax60} />
          <CardMetric label="Adj GSAx/60" description="GSAx/60 with 600 neutral minutes added to reduce small-sample swings"
            population="goalies" populationNote="minimum 5 matched appearances"
            ranks={{ away: a?.goalie.ranks?.adjusted_gsax60, home: h?.goalie.ranks?.adjusted_gsax60 }}
            away={a?.goalie.stats.adjusted_gsax60} home={h?.goalie.stats.adjusted_gsax60} />
          <CardMetric label="Rest days" neutral digits={0} description="Full days off since the last appearance, as of the pregame data cutoff"
            away={a?.goalie.stats.rest_days} home={h?.goalie.stats.rest_days} />
        </>
      ) : null}
      {live && <PregameOdds game={game} odds={odds} />}
    </div>
  );
}

const postponedGame = (game: Game) =>
  ["PPD", "CNCL", "CANCELLED", "CANCELED"].includes(game.schedule_state);

const slateTabs = [
  ["upcoming", "Upcoming"],
  ["started", "Started"],
  ["final", "Final"],
] as const;
type SlateTab = (typeof slateTabs)[number][0];

function Slate() {
  const [params, setParams] = useSearchParams();
  const date = /^\d{4}-\d{2}-\d{2}$/.test(params.get("date") || "")
    ? params.get("date")!
    : today();
  const slateUrl = `/api/slate?${new URLSearchParams({ date })}`;
  const { data, error, loading, refreshing, refresh } = useData<SlateData>(
    slateUrl,
  );
  const [selection, setFilter] = useState<SlateTab | null>(null);
  const [b2bOnly, setB2bOnly] = useState(false);
  const [confirmedOnly, setConfirmedOnly] = useState(false);
  const { games, stale } = useScores(data?.date === date ? data : null);
  const startedIds = data?.date === date ? games.filter(hasStarted).map(g => g.id).sort().join(",") : null;
  const odds = useMoneylines(date, startedIds);
  const flags = useFlagSettings();
  useEffect(() => {
    setFilter(null);
    setB2bOnly(false);
    setConfirmedOnly(false);
  }, [date]);
  const playable = games.filter((g) => !postponedGame(g));
  const gamesByTab = {
    upcoming: playable.filter(isUpcoming),
    started: playable.filter(isLive),
    final: playable.filter(isFinal),
  };
  const filter = selection ?? slateTabs.find(([key]) => gamesByTab[key].length)?.[0] ?? "upcoming";
  const card = (game: Game) => data?.comparisons?.[game.id];
  const hasBackToBack = (game: Game) =>
    [card(game)?.away, card(game)?.home].some((side) =>
      side?.signals?.some((signal) => signal.id === "back_to_back"),
    );
  const hasConfirmedStarter = (game: Game) =>
    [card(game)?.away, card(game)?.home].some((side) => side?.goalie.basis === "Confirmed");
  const matchesFilters = (g: Game) => (!b2bOnly || hasBackToBack(g)) && (!confirmedOnly || hasConfirmedStarter(g));
  const filtered = gamesByTab[filter].filter(matchesFilters);
  const extraFilters = b2bOnly || confirmedOnly;
  const clearFilters = () => {
    setB2bOnly(false);
    setConfirmedOnly(false);
  };
  const openDate = (value: string) => {
    const next = new URLSearchParams(params);
    next.set("date", value);
    setParams(next);
  };
  return (
    <>
      <div className="toolbar slate-toolbar">
        <div className="flag-toolbar">
          <div className="segments" aria-label="Game status">
            {slateTabs.map(([key, label]) => (
              <button
                key={key}
                aria-pressed={filter === key}
                className={filter === key ? "selected" : ""}
                onClick={() => setFilter(key)}
              >
                {label}
                <span className="count">{gamesByTab[key].length}</span>
              </button>
            ))}
          </div>
          {flags.controls}
        </div>
        <div className="toolbar-right">
          <div className="slate-filter-toggles" aria-label="Slate filters">
            <button
              type="button"
              className={b2bOnly ? "selected" : ""}
              aria-pressed={b2bOnly}
              title="Show games where either team played the previous night. A missing flag is not a claim that the schedule was checked."
              onClick={() => setB2bOnly((value) => !value)}
            >
              Back-to-back
            </button>
            <button
              type="button"
              className={confirmedOnly ? "selected" : ""}
              aria-pressed={confirmedOnly}
              title="Show games where at least one reported starter is confirmed."
              onClick={() => setConfirmedOnly((value) => !value)}
            >
              Confirmed starter
            </button>
          </div>
          <RefreshMenu key={date} goalieDate={date}
            staleOdds={odds.data?.status === "stale" && odds.data.retrieved_at
              ? "Stale game odds · Saved " + stamp(odds.data.retrieved_at) : undefined}
            stats={{
            ariaLabel: "Refresh games",
            description: "Reload games, scores, team stats and goalie context. Cached sources refresh when due.",
            busy: refreshing || loading, onClick: refresh,
          }}>
            <MoneylineControls odds={odds} />
          </RefreshMenu>
        </div>
      </div>
      {odds.data?.retrieved_at && odds.data.status !== "stale" && <small className="muted">
        Game odds saved {stamp(odds.data.retrieved_at)}
      </small>}
      {stale && <p className="score-warning warning" role="status">Score updates unavailable. Showing the last saved scores.</p>}
      {filter === "upcoming" && <Scoreboard games={[...gamesByTab.started, ...gamesByTab.final].filter(matchesFilters)} />}
      {loading ? (
        <Loading />
      ) : error || data?.error ? (
        <StateMessage
          title="Games unavailable"
          detail={error || data?.error || ""}
          retry={refresh}
        />
      ) : playable.length === 0 ? (
        <StateMessage
          title="No games scheduled"
          detail="Choose another date."
        >
          {data?.next_date && (
            <button className="text-button" onClick={() => openDate(data.next_date!)}>
              Next games, {formatDate(data.next_date)}
            </button>
          )}
        </StateMessage>
      ) : filtered.length === 0 ? (
        <StateMessage title={filter === "started" && !gamesByTab.started.length ? "No live games" : "No matching games"}>
          {extraFilters && (
            <button className="text-button" onClick={clearFilters}>
              Clear filters
            </button>
          )}
        </StateMessage>
      ) : (
        <div className="slate">
          {filtered.map((g) => (
            <Link
              to={`/matchups/${g.id}?date=${date}`}
              className="game-card"
              aria-label={`${g.away.name} at ${g.home.name}`}
              key={g.id}
            >
              <CardHeader alignToLogos game={g} signals={matchupFlags(g, card(g), flags.settings, moneylineMove(g, odds))} />
              <CardStats
                game={g}
                comparison={data?.comparisons?.[g.id]}
                odds={odds}
              />
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

const metrics = [
  {
    key: "gf",
    name: "Goals for / game",
    help: "Goals scored divided by completed games. All strengths; excludes shootout-deciding goals.",
    lower: false,
  },
  {
    key: "ga",
    name: "Goals against / game",
    help: "Goals conceded divided by completed games. All strengths; excludes shootout-deciding goals.",
    lower: true,
  },
  {
    key: "sf",
    name: "Shots for / game",
    help: "Shots on goal per completed game, all strengths.",
    lower: false,
  },
  {
    key: "sa",
    name: "Shots against / game",
    help: "Shots allowed per completed game, all strengths.",
    lower: true,
  },
  {
    key: "pp",
    name: "Power play",
    help: "Total power-play goals divided by total opportunities.",
    lower: false,
    pct: true,
  },
  {
    key: "pk",
    name: "Penalty kill",
    help: "One minus total power-play goals allowed divided by times shorthanded.",
    lower: false,
    pct: true,
  },
];
const advancedMetrics = [
  {
    key: "xgf60",
    name: "Expected goals for / 60",
    help: "MoneyPuck expected goals for per 60 minutes of 5-on-5 ice time.",
    lower: false,
  },
  {
    key: "xga60",
    name: "Expected goals against / 60",
    help: "MoneyPuck expected goals against per 60 minutes of 5-on-5 ice time.",
    lower: true,
  },
  {
    key: "xgf_pct",
    name: "Expected-goal share",
    help: "Expected goals for divided by total expected goals for and against, 5-on-5.",
    lower: false,
    pct: true,
  },
  {
    key: "cf_pct",
    name: "Shot-attempt share",
    help: "Shots, missed shots, and blocked attempts for divided by all attempts for and against, 5-on-5.",
    lower: false,
    pct: true,
  },
];

function Comparison({
  data,
  advanced = false,
}: {
  data: MatchupData;
  advanced?: boolean;
}) {
  const a = advanced ? data.away.advanced : data.away.summary;
  const h = advanced ? data.home.advanced : data.home.summary;
  const rows = advanced ? advancedMetrics : metrics;
  return (
    <section className="comparison">
      <div className="section-heading">
        <h2>{advanced ? "Underlying numbers" : "Team comparison"}</h2>
        <span className="eyebrow">{advanced ? "5-ON-5" : "ALL STRENGTHS"}</span>
      </div>
      <div className="compare-table">
        <div className="compare-row compare-header">
          <span>
            {data.game.away.abbrev} <span className="muted">{a.games} GP</span>
          </span>
          <span>METRIC</span>
          <span>
            {data.game.home.abbrev} <span className="muted">{h.games} GP</span>
          </span>
        </div>
        {!advanced && (
          <div className="compare-row">
            <strong>{record(a)}</strong>
            <span>Record</span>
            <strong>{record(h)}</strong>
          </div>
        )}
        {rows.map((m) => {
          const av = a[m.key],
            hv = h[m.key];
          const comparable = av != null && hv != null && av !== hv;
          const aBetter = comparable && (m.lower ? av < hv : av > hv);
          const hBetter = comparable && !aBetter;
          return (
            <div className="compare-row" key={m.key}>
              <strong className={aBetter ? "advantage" : ""}>
                {fmt(av, m.pct ? 1 : 2, m.pct ? "%" : "")}
              </strong>
              <span className="metric-label">
                {m.name}
                <span className="help" tabIndex={0} aria-label={m.help}>
                  <CircleHelp size={12} />
                  <span role="tooltip">{m.help}</span>
                </span>
              </span>
              <strong className={hBetter ? "advantage" : ""}>
                {fmt(hv, m.pct ? 1 : 2, m.pct ? "%" : "")}
              </strong>
            </div>
          );
        })}
      </div>
      {advanced && (
        <p className="footnote">
          Source:{" "}
          <a
            href="https://moneypuck.com/data.htm"
            target="_blank"
            rel="noreferrer"
          >
            MoneyPuck.com <ExternalLink size={10} />
          </a>{" "}
          <span className="divider">/</span> Matched-game coverage shown above
        </p>
      )}
    </section>
  );
}

function GoaliePanel({ side }: { side: Side }) {
  const [choice, setChoice] = useState("");
  const selected = side.goalies.find(
    (g) =>
      String(g.id) ===
      (choice || String(side.starter.player_id || side.goalies[0]?.id)),
  );
  const stats = selected?.summary;
  const context = selected?.goalie_context;
  return (
    <div className="goalie-panel">
      <div className="section-heading">
        <span className="team-caption">{side.team.abbrev}</span>
        <span className={`confirmation ${side.starter.status.toLowerCase()}`}>
          {side.starter.status}
        </span>
      </div>
      <div className="reported-starter">
        <span className="muted">Reported starter</span>
        <strong>{side.starter.name || "--"}</strong>
      </div>
      {side.starter.updated_at && (
        <p className="footnote">Updated {stamp(side.starter.updated_at)}</p>
      )}
      <label className="goalie-picker">
        <span>Inspect goalie</span>
        <select
          aria-label={`${side.team.abbrev} goalie`}
          value={selected?.id || ""}
          onChange={(e) => setChoice(e.target.value)}
          disabled={!side.goalies.length}
        >
          {!side.goalies.length && <option value="">Roster unavailable</option>}
          {side.goalies.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
            </option>
          ))}
        </select>
      </label>
      <div className="goalie-stats">
        {[
          ["games", "GP", 0],
          ["sv", "SV%", 3],
          ["gaa", "GAA", 2],
          ["gsax", "GSAx", 2],
          ["gsax60", "GSAx/60", 2],
          ["adjusted_gsax60", "Adj GSAx/60", 2],
          ["trend_5", "L5 Δ / 60", 2],
          ["rest_days", "Rest days", 0],
        ].map(([key, label, digits]) => (
          <div key={key}>
            <span
              title={
                key === "gsax"
                  ? "Goals saved above expected: expected goals against minus actual goals, all strengths. Source: MoneyPuck."
                  : key === "adjusted_gsax60" ? "GSAx per 60 with 600 neutral minutes added"
                  : key === "trend_5" ? "Last five GSAx/60 minus season GSAx/60"
                  : key === "rest_days" ? "Full days off since any appearance, including relief" : undefined
              }
            >
              {label}
            </span>
            <strong>
              {key === "trend_5" && (context?.trend_5 ?? 0) >= .005 && "+"}
              {fmt((key === "trend_5" || key === "rest_days" ? context : stats)?.[key], Number(digits))}
            </strong>
          </div>
        ))}
      </div>
      {context && <p className="footnote">
        Prior 7 days · {fmt(context.starts_7d, 0)} {context.starts_7d === 1 ? "start" : "starts"} · {fmt(context.shots_7d, 0)} shots faced
      </p>}
      <p className="footnote">
        GSAx · {fmt(stats?.advanced_games, 0)}/{fmt(stats?.games, 0)} matched appearances · {fmt(stats?.advanced_minutes, 0)} min{" "}
        <span className="divider">/</span>{" "}
        <a
          href="https://moneypuck.com/data.htm"
          target="_blank"
          rel="noreferrer"
        >
          MoneyPuck
        </a>
      </p>
    </div>
  );
}

function RecentGames({ side }: { side: Side }) {
  return (
    <section className="recent-team">
      <div className="section-heading">
        <h3>{side.team.abbrev}</h3>
        <div className="form">
          {side.recent
            .slice(0, 5)
            .reverse()
            .map((g) => (
              <span
                key={g.gameId}
                className={g.result === "W" ? "win" : "loss"}
                title={`${formatDate(g.gameDate)} vs ${g.opponentTeamAbbrev}`}
              >
                {g.result === "OTL" ? "OT" : g.result}
              </span>
            ))}
        </div>
      </div>
      <div className="table-scroll">
        <table className="log-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Opponent</th>
              <th>Score</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {side.recent.map((g) => (
              <tr key={g.gameId}>
                <td>
                  {formatDate(g.gameDate)}
                </td>
                <td>
                  <span className="muted">
                    {g.homeRoad === "H" ? "vs" : "@"}
                  </span>{" "}
                  {g.opponentTeamAbbrev}
                </td>
                <td>
                  {g.scoreFor ?? "--"} - {g.scoreAgainst ?? "--"}
                </td>
                <td className={g.result === "W" ? "positive" : "muted"}>
                  {g.result}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!side.recent.length && (
          <p className="empty-inline">No completed games available.</p>
        )}
      </div>
    </section>
  );
}

function Roster({ side, season }: { side: Side; season: string }) {
  type ProjectedPlayer = {
    key: string;
    name: string;
    position: string;
    player?: Player;
  };
  const rosterByName = new Map(side.roster.map((p) => [keyName(p.name), p]));
  const collect = (kind: "forward" | "defense" | "goalie") => {
    const sections = side.lineup?.sections || {};
    const names: string[] = [];
    for (const [section, players] of Object.entries(sections)) {
      const lower = section.toLowerCase();
      const include =
        kind === "forward"
          ? lower === "forwards" || lower.startsWith("forward line")
          : kind === "defense"
            ? lower === "defensive pairings" || lower.startsWith("defense pair")
            : lower === "goalies" || lower === "goalie";
      if (include) names.push(...players);
    }
    if (kind === "goalie" && !names.length && side.starter.name) {
      names.push(side.starter.name);
    }
    const seen = new Set<string>();
    return names.flatMap((name, i) => {
      const key = keyName(name);
      if (!key || seen.has(key)) return [];
      seen.add(key);
      const player = rosterByName.get(key);
      return [
        {
          key: `${kind}-${key}-${i}`,
          name,
          player,
          position:
            player?.position ||
            (kind === "forward" ? "F" : kind === "defense" ? "D" : "G"),
        },
      ];
    });
  };
  const groups: { label: string; players: ProjectedPlayer[] }[] = [
    { label: "Forwards", players: collect("forward") },
    { label: "Defense", players: collect("defense") },
    { label: "Goalies", players: collect("goalie") },
  ].filter((group) => group.players.length);
  const toi = (p?: Player) =>
    p?.stats.timeOnIcePerGame == null
      ? "--"
      : `${Math.floor(p.stats.timeOnIcePerGame / 60)}:${Math.floor(
          p.stats.timeOnIcePerGame % 60,
        )
          .toString()
          .padStart(2, "0")}`;
  return (
    <section>
      <div className="section-heading">
        <h2>{side.team.name}</h2>
        <span className="eyebrow">DAILY FACEOFF LINEUP</span>
      </div>
      <p className="footnote">
        Projected lineup only <span className="divider">/</span> {season}{" "}
        regular-season totals where matched
      </p>
      <div className="table-scroll">
        <table className="roster-table">
          <thead>
            <tr>
              <th>Player</th>
              <th>Pos</th>
              {[
                ["gamesPlayed", "GP"],
                ["goals", "G"],
                ["assists", "A"],
                ["points", "P"],
                ["shots", "SOG"],
                ["timeOnIcePerGame", "TOI/G"],
              ].map(([key, name]) => (
                <th key={key}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => (
              <React.Fragment key={group.label}>
                <tr className="roster-position-row">
                  <th colSpan={8}>
                    {group.label}
                    <span>{group.players.length}</span>
                  </th>
                </tr>
                {group.players.map((p) => (
                  <tr key={p.key}>
                    <td>
                      {p.name}
                      {!p.player && (
                        <span className="roster-unmatched">DFO</span>
                      )}
                    </td>
                    <td className="muted">{p.position}</td>
                    <td>{fmt(p.player?.stats.gamesPlayed, 0)}</td>
                    <td>{fmt(p.player?.stats.goals, 0)}</td>
                    <td>{fmt(p.player?.stats.assists, 0)}</td>
                    <td className="strong">{fmt(p.player?.stats.points, 0)}</td>
                    <td>{fmt(p.player?.stats.shots, 0)}</td>
                    <td>{toi(p.player)}</td>
                  </tr>
                ))}
              </React.Fragment>
            ))}
          </tbody>
        </table>
        {!groups.length && (
          <p className="empty-inline">Daily Faceoff lineup unavailable.</p>
        )}
      </div>
    </section>
  );
}

function LinePlayerHeading({ name, player, date }: { name: string; player?: Player; date: string }) {
  const label = name.replace(/^(\S+)\s+/, (_, first: string) => first[0] + ". ");
  return (
    <div className="line-player-heading">
      <strong title={name}>
        {player ? (
          <Link className="player-link" to={`/players?date=${date}&player=${player.id}`} title={`${name}. Open on Players`}>
            {label}
          </Link>
        ) : label}
      </strong>
      <div className="line-scoring" role="group" aria-label="Season scoring totals" title="Season totals, all strengths">
        {[["goals", "G", "Goals"], ["assists", "A", "Assists"], ["points", "P", "Points"]].map(([key, label, full]) => (
          <span key={key} aria-label={`${full}: ${player?.stats?.[key] ?? "unavailable"}`}>
            <b>{label}</b>{fmt(player?.stats?.[key], 0)}
          </span>
        ))}
      </div>
    </div>
  );
}

function Lineups({ side, props, gameId, date }: { side: Side; props: PropsState; gameId: number; date: string }) {
  const sections = Object.entries(side.lineup?.sections || {}).filter(
    ([name, players]) => !["Injuries", "Goalies"].includes(name) && players.length > 0,
  );
  const rosterSkaters = side.roster.filter((p) => p.position !== "G");
  const rosterById = new Map(rosterSkaters.map(player => [player.id, player]));
  const [strength, setStrength] = useState<"all" | "5v5">("all");
  const hasFiveOnFive = Object.values(side.lineup_usage || {}).some(
    (usage) =>
      usage.season_5v5 != null || usage.l10_5v5 != null || usage.l5_5v5 != null,
  );
  const usageWindows = ["season", "l10", "l5"] as const;
  type PositionGroup = "forwards" | "defense";
  // Deduplicate players who also appear on special-teams units.
  const positionGroups = new Map<number, PositionGroup>();
  for (const [section, names] of sections) {
    for (const name of names) {
      const id = side.lineup_player_ids?.[name];
      if (id == null) continue;
      const position = rosterById.get(id)?.position;
      const group = position === "D" ? "defense"
        : ["C", "L", "R", "LW", "RW", "F"].includes(position || "") ? "forwards"
        : /defen/i.test(section) ? "defense"
        : /forward/i.test(section) ? "forwards" : undefined;
      if (group) positionGroups.set(id, group);
    }
  }
  const usageNumber = (id: number, window: typeof usageWindows[number]) =>
    side.lineup_usage?.[String(id)]?.[strength === "5v5" ? `${window}_5v5` : window];
  const usageRanges = new Map<string, [number, number]>();
  for (const group of ["forwards", "defense"] as const) {
    for (const window of usageWindows) {
      const values = [...positionGroups].filter(([, value]) => value === group)
        .map(([id]) => usageNumber(id, window))
        .filter((value): value is number => value != null && Number.isFinite(value));
      if (values.length) usageRanges.set(`${group}-${window}`, [Math.min(...values), Math.max(...values)]);
    }
  }
  const usageFormatting = (name: string, window: typeof usageWindows[number]) => {
    const id = side.lineup_player_ids?.[name];
    const group = id == null ? undefined : positionGroups.get(id);
    const value = id == null ? undefined : usageNumber(id, window);
    const range = group && usageRanges.get(`${group}-${window}`);
    if (value == null || !Number.isFinite(value) || !range || range[0] === range[1]) return {};
    const relative = (value - range[0]) / (range[1] - range[0]);
    const distance = Math.abs(relative - 0.5) * 2;
    const rgb = relative >= 0.5 ? "89, 190, 151" : "222, 132, 145";
    return {
      style: { backgroundColor: `rgba(${rgb}, ${0.04 + distance * 0.22})` },
      title: `${window === "season" ? "Season" : window.toUpperCase()} ${strength === "5v5" ? "5v5 " : ""}TOI among displayed ${side.team.abbrev} ${group}: ${clock(range[0])}–${clock(range[1])}. Green = higher; rose = lower.`,
    };
  };
  const usageValue = (name: string, window: "season" | "l10" | "l5") => {
    const playerId = side.lineup_player_ids?.[name];
    const usage = playerId == null ? undefined : side.lineup_usage?.[String(playerId)];
    const value = usage?.[strength === "5v5" ? `${window}_5v5` : window];
    if (value != null) return clock(value);
    let label: string, reason: string;
    if (playerId == null) {
      label = "Unmatched";
      reason = "Lineup name could not be matched to a unique NHL roster player.";
    } else if (usage?.[`${window}_games`] == null) {
      label = "NHL unavailable";
      reason = "NHL appearance logs are unavailable for this player.";
    } else if (usage[`${window}_games`] === 0) {
      label = "No prior GP";
      reason = "No eligible regular-season appearances before the selected game date in this statistical season.";
    } else if (strength === "5v5") {
      label = usage[`${window}_5v5_games`] == null ? "5v5 unavailable" : "No 5v5 data";
      reason = usage[`${window}_5v5_games`] == null
        ? "MoneyPuck five-on-five ice-time data is unavailable."
        : "MoneyPuck has no matched five-on-five ice time for these NHL appearances.";
    } else {
      label = "TOI unavailable";
      reason = "NHL appearances are present but usable ice time is unavailable.";
    }
    return <span className="toi-missing" title={reason}>{label}</span>;
  };
  return (
    <section>
      <div className="section-heading">
        <h2>{side.team.name}</h2>
        {hasFiveOnFive ? (
          <div className="segments compact">
            <button
              aria-pressed={strength === "all"}
              className={strength === "all" ? "selected" : ""}
              onClick={() => setStrength("all")}
            >
              All TOI
            </button>
            <button
              aria-pressed={strength === "5v5"}
              className={strength === "5v5" ? "selected" : ""}
              onClick={() => setStrength("5v5")}
            >
              5v5 TOI
            </button>
          </div>
        ) : (
          <span className="eyebrow">{sections.length ? "LATEST PROJECTION" : "ROSTER ONLY"}</span>
        )}
      </div>
      <Deployment key={side.team.abbrev+date} team={side.team.abbrev} date={date} />
      {sections.length ? (
        <>
          {side.lineup_source.status === "stale" && (
            <p className="confirmation warning">Cached projection; refresh unavailable. {side.lineup_source.error}</p>
          )}
          {sections
            .map(([name, players]) => {
              const numberedUnit = /^(forward line|defense pair)\s+\d+$/i.test(name);
              return (
              <div className="line-section" key={name}>
                {!numberedUnit && <h3>{name}</h3>}
                <div
                  className={`line-grid ${name === "Defensive Pairings" || name.startsWith("Defense pair") ? "pairs" : ""}`}
                  aria-label={numberedUnit ? name : undefined}
                >
                  {players.map((p, i) => {
                    const values = usageWindows.map(window => usageValue(p, window));
                    const first = values[0];
                    const sharedReason = typeof first !== "string" && values.every(
                      value => typeof value !== "string" && value.props.title === first.props.title,
                    );
                    return (
                      <div className="line-player" key={p + i}>
                        <LinePlayerHeading name={p} date={date} player={rosterById.get(side.lineup_player_ids?.[p] ?? -1)} />
                        {sharedReason ? <span className="line-usage-missing">{first}</span> : (
                          <div className="line-usage">
                            {values.map((value, index) => (
                              <span key={index} className={typeof value === "string" ? "line-toi" : "line-usage-missing"}
                                {...(typeof value === "string" ? usageFormatting(p, usageWindows[index]) : {})}>
                                <b>{["S", "L10", "L5"][index]}</b> {value}
                              </span>
                            ))}
                          </div>
                        )}
                        <CompactProps state={props} gameId={gameId} playerId={side.lineup_player_ids?.[p]} overOnly countsOnHover showSnapshot={false}
                          log={side.lineup_logs?.[String(side.lineup_player_ids?.[p] ?? "")]} />
                      </div>
                    );
                  })}
                </div>
              </div>
              );
            })}
          <p className="footnote">
            TOI shading: rose = lower, green = higher within this team’s displayed forwards or defense, per column.
            <br />
            Published {stamp(side.lineup?.updated_at || null)}{" "}
            <span className="divider">/</span> Retrieved{" "}
            {stamp(side.lineup_source.retrieved_at)}
          </p>
        </>
      ) : (
        <div className="unavailable">
          <span>Projected lines unavailable</span>
          <a href={side.lineup_source.url} target="_blank" rel="noreferrer">
            Daily Faceoff <ExternalLink size={12} />
          </a>
          <p>{side.lineup_source.error || "No published lineup available."}</p>
        </div>
      )}
      {!sections.length && rosterSkaters.length > 0 && (
        <div className="line-section">
          <h3>NHL roster only</h3>
          <p className="footnote">Line assignments and game participation unconfirmed. Retrieved {stamp(side.roster_source.retrieved_at)}{side.roster_source.status === "stale" ? " (stale)" : ""}.</p>
          <div className="line-grid">
            {rosterSkaters.map((p) => (
              <div className="line-player" key={p.id}>
                <LinePlayerHeading name={p.name} player={p} date={date} />
                <span>{p.position}</span>
                <CompactProps state={props} gameId={gameId} playerId={p.id} overOnly countsOnHover showSnapshot={false} log={side.lineup_logs?.[String(p.id)]} />
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="section-heading injury-heading">
        <h3>Injuries</h3>
        <span className="eyebrow">ESPN</span>
      </div>
      {side.injuries.map((p, i) => (
        <div className="injury" key={p.name + i}>
          <div>
            <strong>
              {p.player_id != null ? (
                <Link className="player-link" to={`/players?date=${date}&player=${p.player_id}`} title={`${p.name}. Open on Players`}>
                  {p.name}
                </Link>
              ) : p.name}
            </strong>
            <span className="confirmation warning">{p.status}</span>
          </div>
          <p>{p.note}</p>
          <time>{stamp(p.updated_at)}</time>
        </div>
      ))}
      {!side.injuries.length && (
        <p className="empty-inline">
          {side.injury_source.status === "unavailable"
            ? "Injury feed unavailable."
            : "No injuries listed by source."}
        </p>
      )}
    </section>
  );
}

function Matchup() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const window = params.get("window") === "last10" ? "last10" : "season";
  const tab = ["comparison", "lineups"].includes(
    params.get("tab") || "",
  )
    ? params.get("tab")!
    : "comparison";
  const { data, error, loading, refreshing, refresh } = useData<MatchupData>(
    `/api/matchups/${id}?window=${window}`,
  );
  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    next.set(key, value);
    setParams(next, { replace: true });
  };
  useEffect(() => {
    if (!data) return;
    document.title = `${data.game.away.abbrev} at ${data.game.home.abbrev} | NHL Matchups`;
    return () => {
      document.title = "NHL Matchups";
    };
  }, [data]);
  const slateDate = params.get("date") || data?.game.date || today();
  const props = usePlayerProps(data?.game.date || slateDate, Number(id), tab === "lineups" && !!data);
  return (
    <>
      <Link className="back-link" to={`/?date=${slateDate}`}>
        <ArrowLeft size={14} />
        Daily slate
      </Link>
      {loading ? (
        <Loading matchup />
      ) : error || !data ? (
        <StateMessage
          title="Matchup unavailable"
          detail={error || ""}
          retry={refresh}
        />
      ) : (
        <>
          <div className="matchup-meta">
            <span>{formatDate(data.game.date)}</span>
            <span className="divider">/</span>
            <GameStatus game={data.game} />
            <span className="divider">/</span>
            <span>{data.game.venue}</span>
          </div>
          <header className="matchup-heading">
            {(["away", "home"] as const).map((side, i) => (
              <React.Fragment key={side}>
                {i === 1 && (
                  <span className="at">
                    {isFinal(data.game)
                      ? `${data.game.away.score ?? "--"} : ${data.game.home.score ?? "--"}`
                      : "AT"}
                  </span>
                )}
                <div className={`matchup-team ${side}`}>
                  <TeamLogo team={data.game[side]} large />
                  <div>
                    <div className="eyebrow">{side.toUpperCase()}</div>
                    <h1>{data.game[side].name}</h1>
                    <div className="team-subline">
                      <span>{record(data[side].summary)}</span>
                      <span className="divider">/</span>
                      <span
                        className={
                          data[side].rest.back_to_back ? "warning" : "muted"
                        }
                      >
                        <Clock3 size={12} />
                        {data[side].rest.days == null
                          ? "Rest unavailable"
                          : data[side].rest.back_to_back
                            ? "Back-to-back"
                            : `${data[side].rest.days} rest days`}
                      </span>
                    </div>
                  </div>
                </div>
              </React.Fragment>
            ))}
          </header>
          <div className="matchup-toolbar">
            <nav className="tabs" aria-label="Matchup views">
              {[
                ["comparison", "Comparison"],
                ["lineups", "Lines & injuries"],
              ].map(([key, name]) => (
                <button
                  key={key}
                  className={tab === key ? "active" : ""}
                  aria-current={tab === key ? "page" : undefined}
                  onClick={() => update("tab", key)}
                >
                  {name}
                </button>
              ))}
            </nav>
            <div className="toolbar-right">
              <div className="segments">
                <button
                  aria-pressed={window === "season"}
                  className={window === "season" ? "selected" : ""}
                  onClick={() => update("window", "season")}
                >
                  Season
                </button>
                <button
                  aria-pressed={window === "last10"}
                  className={window === "last10" ? "selected" : ""}
                  onClick={() => update("window", "last10")}
                >
                  Last 10
                </button>
              </div>
              <RefreshMenu key={data.game.date} goalieDate={data.game.date} stats={{
                ariaLabel: "Refresh matchup",
                description: "Reload matchup stats, lines, injuries and goalie context. Cached sources refresh when due.",
                busy: refreshing, onClick: refresh,
              }}>
                {tab === "lineups" && <PropsRefreshButton state={props} gameId={data.game.id} />}
              </RefreshMenu>
            </div>
          </div>
          <div className="data-context">
            <span>
              {data.season_label} regular season
            </span>
            <span>
              {window === "last10"
                ? "Last 10 completed games / Goalies: last 10 appearances"
                : "Season to date"}{" "}
              <span className="divider">/</span> As of {data.as_of}
            </span>
          </div>
          {tab === "comparison" ? (
            <>
              <BookMovement key={data.game.id} game={data.game} />
              <div className="two-columns stats-columns">
                <Comparison data={data} />
                <Comparison data={data} advanced />
              </div>
              <section className="goalies-section">
                <div className="section-heading">
                  <h2>Goaltending</h2>
                  <a
                    href={`https://www.dailyfaceoff.com/starting-goalies/${data.game.date}`}
                    target="_blank"
                    rel="noreferrer"
                    className="source-link"
                  >
                    Starter updates <ExternalLink size={12} />
                  </a>
                </div>
                <p className="goalie-method">
                  Adj GSAx/60 adds 600 neutral minutes to the selected window. L5 Δ shows the last five
                  GSAx/60 minus the season rate. Workload uses games before {data.game.date < data.as_of ? data.game.date : data.as_of}.
                </p>
                <div className="two-columns">
                  <GoaliePanel key={`${id}-away`} side={data.away} />
                  <GoaliePanel key={`${id}-home`} side={data.home} />
                </div>
              </section>
              <section className="recent-section">
                <div className="section-heading">
                  <h2>Recent games</h2>
                  <span className="eyebrow">LATEST FIRST / REGULAR SEASON</span>
                </div>
                <div className="two-columns">
                  <RecentGames side={data.away} />
                  <RecentGames side={data.home} />
                </div>
              </section>
            </>
          ) : (
            <>
              <PropsControls state={props} gameId={data.game.id} />
              <div className="two-columns tab-content">
                <Lineups side={data.away} props={props} gameId={data.game.id} date={data.game.date} />
                <Lineups side={data.home} props={props} gameId={data.game.id} date={data.game.date} />
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}

function TeamsPage() {
  const [params] = useSearchParams();
  return params.get("view") === "market" ? <ClosingLinesPage league /> : <StanleyCup />;
}

function ClosingLinesPage({ league = false }: { league?: boolean }) {
  const [params] = useSearchParams();
  const season = params.get("season");
  const { data, error, refresh } = useData<ClosingLinesData>("/api/closing-lines" + (season && /^\d{8}$/.test(season) ? "?season=" + season : ""));
  if (error) return <StateMessage title="Closing lines unavailable" detail={error} retry={refresh} />;
  if (!data) return <Loading />;
  return <ClosingLines data={data} league={league} />;
}

function DashboardNav({ bets }: { bets: boolean }) {
  const location = useLocation();
  const [params] = useSearchParams();
  const date = params.get("date") || today();
  return (
    <nav className="dashboard-nav" aria-label="Dashboard views">
      <Link
        to={`/players?date=${date}`}
        aria-current={location.pathname === "/players" ? "page" : undefined}
      >
        Players
      </Link>
      <Link
        to={`/props?date=${date}`}
        aria-current={location.pathname === "/props" ? "page" : undefined}
      >
        Props
      </Link>
      <Link
        to={`/goalies?date=${date}`}
        aria-current={location.pathname === "/goalies" ? "page" : undefined}
      >
        Goalies
      </Link>
      <Link
        to={`/first-period?date=${date}`}
        aria-current={
          location.pathname.startsWith("/first-period") ? "page" : undefined
        }
      >
        First Period
      </Link>
      <Link
        to={`/streaks?date=${date}`}
        aria-current={location.pathname === "/streaks" ? "page" : undefined}
      >
        Streaks
      </Link>
      <Link
        to={`/stanley-cup?date=${date}`}
        aria-current={location.pathname === "/stanley-cup" ? "page" : undefined}
      >
        Teams
      </Link>
      <Link
        to={`/closing-lines?date=${date}`}
        aria-current={location.pathname === "/closing-lines" ? "page" : undefined}
      >
        Closing Lines
      </Link>
      {bets && <Link to="/bets" aria-current={location.pathname === "/bets" ? "page" : undefined}>My Bets</Link>}
    </nav>
  );
}

function TopbarBrand() {
  const location = useLocation();
  const [params] = useSearchParams();
  const date = params.get("date") || today();
  return (
    <Link
      to={`/?date=${date}`}
      className="nav-title"
      aria-current={location.pathname === "/" ? "page" : undefined}
    >
      NHL <span>Matchups</span>
    </Link>
  );
}

function App() {
  const bets = !!document.querySelector('meta[name="local-bets"]');
  return (
    <BrowserRouter>
      <OddsAdmin />
      <div className="topbar">
        <TopbarBrand />
        <TopbarDateControls />
        <DashboardNav bets={bets} />
      </div>
      <main>
        <Routes>
          <Route path="/" element={<Slate />} />
          <Route path="/props" element={<Props />} />
          {bets && <Route path="/bets" element={<Bets />} />}
          <Route path="/players" element={<Players />} />
          <Route path="/goalies" element={<Goalies />} />
          <Route path="/streaks" element={<Streaks />} />
          <Route path="/stanley-cup" element={<TeamsPage />} />
          <Route path="/closing-lines" element={<ClosingLinesPage />} />
          <Route
            path="/first-period"
            element={<FirstPeriod />}
          />
          <Route
            path="/first-period/matchups/:id"
            element={<FirstPeriod />}
          />
          <Route path="/matchups/:id" element={<Matchup />} />
          <Route path="*" element={<StateMessage title="Page not found" />} />
        </Routes>
      </main>
      <footer>
        Official statistics: NHL <span className="divider">/</span> Advanced
        statistics:{" "}
        <a
          href="https://moneypuck.com/data.htm"
          target="_blank"
          rel="noreferrer"
        >
          MoneyPuck
        </a>
        <span className="footer-right">
          Built by Gaurav Gandhi <span className="divider">/</span> All times Eastern
        </span>
      </footer>
    </BrowserRouter>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
