import { Sportsbook } from "./Sportsbook";
import { useEffect, useState } from "react";
import { formatDate, formatTimestamp } from "./dates";
import { american } from "./PlayerProps";
import { fair } from "./marketScenarios";
import type { Game } from "./types";
import "./puckMarkets.css";

type Observation = {
  at: string;
  last_at: string;
  away: number | null;
  home: number | null;
  total: number | null;
  over: number | null;
  under: number | null;
};
type Opener = { away: number; home: number; at: string };
type BookHistory = {
  key: string;
  name: string;
  observations: Observation[];
  opener?: Opener | null;
  can_load_opener?: boolean;
};

export function BookMovement({ game }: { game: Game }) {
  const [books, setBooks] = useState<BookHistory[]>();
  const [selected, setSelected] = useState("");
  const [error, setError] = useState(false);
  const [loadingOpen, setLoadingOpen] = useState(false);
  const [openError, setOpenError] = useState(false);
  const loadOpeners = async () => {
    setLoadingOpen(true);
    setOpenError(false);
    try {
      const response = await fetch("/api/odds/moneyline/openers/" + game.id, {
        method: "POST",
      });
      const result = response.ok && (await response.json());
      if (!Array.isArray(result)) throw new Error();
      setBooks(result);
      setError(false);
    } catch {
      setOpenError(true);
    } finally {
      setLoadingOpen(false);
    }
  };
  useEffect(() => {
    const controller = new AbortController();
    const read = async () => {
      try {
        const response = await fetch("/api/odds/moneyline/history/" + game.id, {
          signal: controller.signal,
        });
        const data = response.ok && (await response.json());
        if (!Array.isArray(data)) throw new Error();
        if (!controller.signal.aborted) {
          setBooks(data);
          setError(false);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    };
    void read();
    const id = setInterval(() => {
      if (!document.hidden) void read();
    }, 300000);
    return () => {
      controller.abort();
      clearInterval(id);
    };
  }, [game.id]);

  const book = books?.find((b) => b.key === selected) ?? books?.[0];
  return (
    <details className="puck-panel">
      <summary>
        Pregame movement ·{" "}
        {books?.length ? books.map((b, i) => (
          <span key={b.key}>{i > 0 && " · "}<Sportsbook id={b.key} name={b.name} /></span>
        )) : "Sharp books"}
      </summary>
      {error && <p>Unable to update saved prices.</p>}
      {book ? (
        <>
          <label htmlFor="movement-book">Sportsbook</label>{" "}
          <select
            id="movement-book"
            value={book.key}
            onChange={(e) => setSelected(e.target.value)}
          >
            {books?.map((b) => (
              <option key={b.key} value={b.key}>
                {b.name}
              </option>
            ))}
          </select>
          {book.can_load_opener && (
            <button
              type="button"
              className="text-button opener-button"
              onClick={loadOpeners}
              disabled={loadingOpen}
            >
              {loadingOpen
                ? "Loading…"
                : "Load game openers · 10 PuckAPI credits"}
            </button>
          )}
          {openError && (
            <p role="alert">
              Could not verify opening prices. Saved observations are still
              available.
            </p>
          )}
          <MovementTable
            game={game}
            history={book.observations}
            opener={book.opener}
          />
        </>
      ) : (
        !error && (
          <p>
            {books
              ? "No sharp-book prices saved for this game. Pregame snapshots come from Moneylines + totals refreshes."
              : "Loading saved prices…"}
          </p>
        )
      )}
    </details>
  );
}

const price = (value: number | null) => (value == null ? "—" : american(value));

function MovementTable({
  game,
  history,
  opener,
}: {
  game: Game;
  history: Observation[];
  opener?: Opener | null;
}) {
  const lines = history.filter(
    (o): o is Observation & { home: number; away: number } =>
      o.home != null && o.away != null,
  );
  const latest = history[history.length - 1];
  const opening =
    opener &&
    lines.length > 0 &&
    Date.parse(opener.at) <= Date.parse(lines[0].at)
      ? { ...opener, last_at: opener.at, total: null, over: null, under: null }
      : null;
  return (
    <>
      {lines.length > 0 && (
        <MoneylineTrend
          game={game}
          history={opening ? [opening, ...lines] : lines}
          verified={!!opening}
        />
      )}
      <p>
        Last seen {formatTimestamp(latest.last_at)}.{" "}
        {opening
          ? "Open is the first moneyline posted by this book, per PuckAPI."
          : opener === undefined
            ? "First seen may be later than market open."
            : "No verified opener for this book. Showing local observations."}
      </p>
      <div className="table-scroll movement-prices">
        <table>
          <thead>
            <tr>
              <th>Observed</th>
              <th>{game.away.abbrev}</th>
              <th>{game.home.abbrev}</th>
              <th>Total</th>
              <th>Over</th>
              <th>Under</th>
            </tr>
          </thead>
          <tbody>
            {[...history].reverse().map((o) => (
              <tr key={o.at}>
                <td>{formatTimestamp(o.at)}</td>
                <td>{price(o.away)}</td>
                <td>{price(o.home)}</td>
                <td>{o.total ?? "—"}</td>
                <td>{price(o.over)}</td>
                <td>{price(o.under)}</td>
              </tr>
            ))}
            {opening && (
              <tr>
                <td>Open · {formatTimestamp(opening.at)}</td>
                <td>{price(opening.away)}</td>
                <td>{price(opening.home)}</td>
                <td>—</td>
                <td>—</td>
                <td>—</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

type Moneyline = Observation & { home: number; away: number };
function MoneylineTrend({
  game,
  history,
  verified,
}: {
  game: Game;
  history: Moneyline[];
  verified: boolean;
}) {
  const first = history[0],
    latest = history[history.length - 1];
  const current = (key: "home" | "away") =>
    first[key] === latest[key] && !verified
      ? american(latest[key])
      : american(first[key]) + " → " + american(latest[key]);
  const stamp = formatTimestamp(latest.last_at);
  const chance = (o: Moneyline) => fair(o.home, o.away) * 100;
  const delta = chance(latest) - chance(first);
  const changed = history.some(
    (o) => o.home !== first.home || o.away !== first.away,
  );
  const values = history.map(chance);
  const min = Math.min(...values) - 0.5,
    max = Math.max(...values) + 0.5;
  const duration = Date.parse(latest.last_at) - Date.parse(first.at);
  const path = history
    .flatMap((o) => (o.last_at === o.at ? [o] : [o, { ...o, at: o.last_at }]))
    .map((o) =>
      [
        2 + (596 * (Date.parse(o.at) - Date.parse(first.at))) / (duration || 1),
        58 - (56 * (chance(o) - min)) / (max - min),
      ].join(","),
    )
    .join(" ");
  return (
    <>
      <div className="movement-row">
        {verified && <span>Open → Latest</span>}
        <b>
          {game.away.abbrev} {current("away")}
        </b>
        <b>
          {game.home.abbrev} {current("home")}
        </b>
      </div>
      <p>
        {game.home.abbrev} win probability without margin{" "}
        {chance(latest).toFixed(1)}%
        {latest.last_at !== first.at && (
          <>
            {" "}
            · {delta > 0 ? "+" : ""}
            {delta.toFixed(1)} percentage points since{" "}
            {verified ? "open" : "first seen"}
          </>
        )}
        {latest.last_at === first.at && " · First observation"}
      </p>
      {duration > 0 && changed && (
        <div className="movement-chart">
          <svg
            viewBox="0 0 600 60"
            role="img"
            aria-label={game.home.abbrev + " win probability over time"}
          >
            <polyline
              points={path}
              stroke="currentColor"
              fill="none"
              strokeWidth="2"
            />
          </svg>
          <div>
            <span>
              {formatTimestamp(first.at)} · {chance(first).toFixed(1)}%
            </span>
            <span>
              {stamp} · {chance(latest).toFixed(1)}%
            </span>
          </div>
        </div>
      )}
    </>
  );
}

type Skater = { player_id: number; name: string };
type Unit = {
  players: Skater[];
  games: number;
  seconds: number;
  share_pct: number;
  xgf?: number;
  xga?: number;
  xgf_pct: number | null;
};
const groups = {
  forward_lines: "5v5 forwards",
  defense_pairs: "5v5 defense",
  power_play_units: "Power play",
  penalty_kill_units: "Penalty kill",
};
type Report = Record<keyof typeof groups, Unit[]> & {
  games: { game_date: string; opponent: string }[];
  players: (Skater & {
    games: number;
    toi_per_game_seconds: number;
    power_play_share_pct: number | null;
    shorthanded_share_pct: number | null;
  })[];
};
type Result = {
  report: Report | null;
  enabled: boolean;
  remaining: number;
  cutoff: string;
};
const minutes = (value: number) =>
  Math.floor(Math.round(value) / 60) +
  ":" +
  String(Math.round(value) % 60).padStart(2, "0");
const percent = (value: number | null) => (value == null ? "—" : value + "%");

function Usage({ report, player }: { report: Report; player?: number }) {
  const [group, setGroup] = useState<keyof typeof groups | "players">(
    player ? "players" : "forward_lines",
  );
  const players = report.players.filter(
    (p) => !player || p.player_id === player,
  );
  const units =
    group === "players"
      ? []
      : (report[group] || []).filter(
          (r) => !player || r.players.some((p) => p.player_id === player),
        );
  const five = group === "forward_lines" || group === "defense_pairs";
  return (
    <>
      <p>
        Actual shifts ·{" "}
        {report.games
          .map((g) => formatDate(g.game_date) + " vs " + g.opponent)
          .join(" · ")}
      </p>
      <label>
        Usage{" "}
        <select
          value={group}
          onChange={(e) => setGroup(e.target.value as typeof group)}
        >
          {Object.entries(groups).map(([k, label]) => (
            <option value={k} key={k}>
              {label}
            </option>
          ))}
          <option value="players">Individual shares</option>
        </select>
      </label>
      <div className="table-scroll">
        {group === "players" ? (
          <table>
            <thead>
              <tr>
                <th>Player</th>
                <th>GP</th>
                <th>TOI/G</th>
                <th>PP %</th>
                <th>PK %</th>
              </tr>
            </thead>
            <tbody>
              {players.map((p) => (
                <tr key={p.player_id}>
                  <td>{p.name}</td>
                  <td>{p.games}</td>
                  <td>{minutes(p.toi_per_game_seconds)}</td>
                  <td>{percent(p.power_play_share_pct)}</td>
                  <td>{percent(p.shorthanded_share_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Combination</th>
                <th>GP</th>
                <th>TOI</th>
                <th>Share</th>
                {five && (
                  <>
                    <th>xGF</th>
                    <th>xGA</th>
                    <th>xGF%</th>
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {units.map((u, i) => (
                <tr key={i}>
                  <td>{u.players.map((p) => p.name).join(" · ")}</td>
                  <td>{u.games}</td>
                  <td>{minutes(u.seconds)}</td>
                  <td>{percent(u.share_pct)}</td>
                  {five && (
                    <>
                      <td>{u.xgf ?? "—"}</td>
                      <td>{u.xga ?? "—"}</td>
                      <td>{percent(u.xgf_pct)}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <p>
        {(group === "players" ? players : units).length
          ? "Share of team time at the listed strength."
          : "No matching shifts in the sample."}
      </p>
    </>
  );
}

export function Deployment({
  team,
  date,
  player,
}: {
  team: string;
  date: string;
  player?: number;
}) {
  const url = "/api/deployment/" + team + "?date=" + date;
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  async function read(post: boolean, signal?: AbortSignal) {
    setError("");
    setBusy(true);
    try {
      const r = await fetch(url, { method: post ? "POST" : "GET", signal });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail || "Shift report unavailable.");
      if (!signal?.aborted) setResult(body);
    } catch (e) {
      if (!signal?.aborted)
        setError(e instanceof Error ? e.message : "Shift report unavailable.");
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }
  useEffect(() => {
    if (!open) return;
    const ctrl = new AbortController();
    void read(false, ctrl.signal);
    return () => ctrl.abort();
  }, [url, open]);
  return (
    <details
      className="puck-panel"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>{team} deployment · Last 5 games</summary>
      {error && (
        <p role="alert" className="warning">
          {error}
        </p>
      )}
      {busy ? (
        <p>Loading shifts…</p>
      ) : result?.report ? (
        <Usage report={result.report} player={player} />
      ) : (
        result && (
          <>
            <p>
              PuckAPI shift charts before {result.cutoff}. One lookup covers all
              skaters on this team.
            </p>
            {result.enabled ? (
              <button
                disabled={!result.remaining}
                className="text-button"
                onClick={() => void read(true)}
              >
                Load {team} · 10 credits · {result.remaining} lookups left this
                month
              </button>
            ) : (
              <p>Deployment lookups disabled.</p>
            )}
          </>
        )
      )}
    </details>
  );
}
