import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { formatDate } from "./dates";
import {
  fields,
  perspectives,
  scenario,
  summary,
  type ClosingLinesData,
  type Perspective,
} from "./marketScenarios";
import "./closingLines.css";

export type { ClosingLinesData } from "./marketScenarios";
const price = (value: number | null) =>
  value == null ? (
    <span className="muted" title="No closing price available">
      —
    </span>
  ) : value > 0 ? (
    "+" + value
  ) : (
    value
  );
const pct = (v: number) => (100 * v).toFixed(1) + "%";
const difference = (v: number) => (
  <span className={v > 0 ? "positive" : v < 0 ? "market-negative" : ""}>
    {v > 0 ? "+" : ""}
    {v.toFixed(1)}
  </span>
);
const seasonName = (s: number) =>
  String(s).slice(0, 4) + "–" + String(s).slice(-2);

function Filters({
  data,
  league,
}: {
  data: ClosingLinesData;
  league: boolean;
}) {
  const [params, setParams] = useSearchParams();
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key === "season") {
      const absent = value === "20232024" ? "UTA" : "ARI";
      for (const club of ["team", "opponent"])
        if (next.get(club) === absent) next.delete(club);
    }
    setParams(next, { replace: true });
  }
  const teams = Object.entries(data.teams)
    .sort((a, b) => a[1].localeCompare(b[1]))
    .map(([code, name]) => [code, name + " (" + code + ")"]);
  const select = (
    key: string,
    label: string,
    options: string[][],
    fallback = "",
  ) => (
    <label className={"filter-" + key}>
      {label}
      <select
        value={params.get(key) || fallback}
        onChange={(e) => update(key, e.target.value)}
      >
        {options.map(([code, name]) => (
          <option key={code} value={code}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
  const clear = () => {
    const next = new URLSearchParams(params);
    fields.forEach((k) => next.delete(k));
    setParams(next, { replace: true });
  };
  return (
    <div
      className={league ? "market-filters" : "market-filters market-scenarios"}
    >
      {data.seasons?.length
        ? select(
            "season",
            "Season",
            data.seasons.map((s) => [String(s), seasonName(s)]),
            String(data.season),
          )
        : null}
      {!league && select("team", "Team", [["", "All teams"], ...teams])}
      {select("venue", "Venue", [
        ["", "Home or away"],
        ["home", "Home"],
        ["away", "Away"],
      ])}
      {select("role", "Market role", [
        ["", "Any role"],
        ["favorite", "Favorite"],
        ["underdog", "Underdog"],
        ["even", "Pick’em"],
        ...(league ? [] : [["missing", "Unpriced"]]),
      ])}
      <div className="market-bounds">
        {select("strict", "Minimum ML", [
          ["", "≥ At least"],
          ["1", "> Above"],
        ])}
        <input
          aria-label="Minimum moneyline"
          value={params.get("min") || ""}
          placeholder="+150"
          onChange={(e) => update("min", e.target.value)}
        />
      </div>
      <label>
        Maximum ML
        <input
          aria-label="Maximum moneyline"
          placeholder="No limit"
          value={params.get("max") || ""}
          onChange={(e) => update("max", e.target.value)}
        />
      </label>
      {select("rest", "Schedule", [
        ["", "Any rest"],
        ["b2b", "Back-to-back"],
        ["rested", "Rested"],
        ["disadvantage", "B2B vs rested"],
        ["advantage", "Rested vs B2B"],
        ["both", "Both on B2B"],
      ])}
      {select("last", "Recent games", [
        ["", "Full season"],
        ...["5", "10", "20"].map((n) => [n, "Last " + n]),
      ])}
      {select("stage", "Stage", [
        ["", "All games"],
        ["02", "Regular season"],
        ["03", "Playoffs"],
      ])}
      {!league &&
        select("opponent", "Opponent", [["", "Any opponent"], ...teams])}
      <button className="text-button" onClick={clear}>
        Reset filters
      </button>
    </div>
  );
}

function Teams({
  rows,
  data,
}: {
  rows: Perspective[];
  data: ClosingLinesData;
}) {
  const [params] = useSearchParams();
  const cols = {
    team: "Team",
    n: "Priced",
    wins: "Wins",
    expected: "Expected wins",
    diff: "Wins vs expected",
    rate: "Win %",
    market: "Market %",
  };
  type Sort = keyof typeof cols;
  const [sort, setSort] = useState<Sort>("diff");
  const [asc, setAsc] = useState(false);
  const groups = Object.keys(data.teams)
    .map((team) => ({ team, ...summary(rows.filter((r) => r.team === team)) }))
    .filter((item) => item.n);
  groups.sort(
    (a, b) =>
      (asc ? 1 : -1) *
      (sort === "team"
        ? data.teams[a.team].localeCompare(data.teams[b.team])
        : a[sort] - b[sort]),
  );
  return !groups.length ? (
    <p className="state-message">No priced games match these filters.</p>
  ) : (
    <div className="table-scroll">
      <table className="market-ranking" aria-label="Teams versus market">
        <thead>
          <tr>
            {(Object.keys(cols) as Sort[]).map((k) => (
              <th
                key={k}
                aria-sort={
                  sort !== k ? "none" : asc ? "ascending" : "descending"
                }
              >
                <button
                  onClick={() => {
                    setAsc(k === sort ? !asc : k === "team");
                    setSort(k);
                  }}
                >
                  {cols[k]}
                  {sort === k ? (asc ? " ↑" : " ↓") : ""}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {groups.map((r) => {
            const next = new URLSearchParams(params);
            next.delete("view");
            next.set("team", r.team);
            return (
              <tr key={r.team}>
                <td>
                  <Link to={"/closing-lines?" + next}>
                    {data.teams[r.team]} ↗
                  </Link>
                </td>
                <td>{r.n}</td>
                <td>{r.wins}</td>
                <td>{r.expected.toFixed(1)}</td>
                <td>{difference(r.diff)}</td>
                <td>{pct(r.rate)}</td>
                <td>{pct(r.market)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ClosingLines({
  data,
  league = false,
}: {
  data: ClosingLinesData;
  league?: boolean;
}) {
  const [params] = useSearchParams();
  const filters = scenario(params);
  const sides = useMemo(() => perspectives(data.games), [data.games]);
  const rows = sides.filter(filters.matches);
  const matches = new Set(rows.map((r) => r.game.id));
  const games = data.games.filter((g) => matches.has(g.id));
  const active = new Set(rows.map((r) => r.game.id + r.side));
  const directional = rows.length > 0 && rows.length === games.length;
  const stats = summary(rows);
  const through = data.games[0]?.date;
  const ranking = new URLSearchParams(params);
  ranking.delete("team");
  ranking.delete("opponent");
  if (ranking.get("role") === "missing") ranking.delete("role");
  ranking.set("view", "market");
  const teamCell = (code: string, highlight: boolean) => (
    <td className={highlight ? "positive" : undefined}>
      <div className="closing-team" title={data.teams[code]}>
        <img
          src={`https://assets.nhle.com/logos/nhl/svg/${code}_light.svg`}
          alt=""
          loading="lazy"
          onError={(e) => {
            e.currentTarget.hidden = true;
          }}
        />
        <span className="closing-name">{data.teams[code] || code}</span>
        <span className="closing-code">{code}</span>
      </div>
    </td>
  );
  return (
    <section className="closing-lines">
      <div className="page-heading">
        <div>
          <h1>{league ? "Teams vs. market" : "Closing moneylines"}</h1>
          <p className="subline">
            {data.season_label} · PuckAPI median · American odds
            {through &&
              " · Through " + formatDate(through) + "/" + through.slice(0, 4)}
          </p>
        </div>
        <Link
          className="text-button"
          to={league ? "/stanley-cup" : "/stanley-cup?" + ranking}
        >
          {league ? "Team statistics" : "Teams vs. market"} ↗
        </Link>
      </div>
      <Filters data={data} league={league} />
      <p className="market-note">
        Filters apply to the same team. Last 5, 10 or 20 counts games before
        other filters. Enter signed prices such as +150 or −180.
      </p>
      {league && (
        <p className="market-note">
          Expected wins sum each team's closing win probabilities after removing
          the margin. Only games priced on both sides count. Select a team to
          see its games.
        </p>
      )}
      {!through ? (
        <div className="state-message">
          <h2>No closing lines imported for {data.season_label}</h2>
          <p>
            Run <code>.venv/bin/python -m backend.closing_lines</code> to load
            this season.
          </p>
        </div>
      ) : filters.error ? (
        <p className="warning" role="alert">
          {filters.error}
        </p>
      ) : league ? (
        <Teams rows={rows} data={data} />
      ) : (
        <>
          <div className="closing-summary" role="status">
            <strong>
              {games.length} {games.length === 1 ? "game" : "games"}
            </strong>
            {directional && stats.n > 0 && (
              <>
                <span>
                  {stats.wins}–{stats.n - stats.wins} · {pct(stats.rate)} wins
                </span>
                <span>
                  Expected {stats.expected.toFixed(1)} wins ·{" "}
                  {pct(stats.market)}
                </span>
                <span>Wins vs. expected {difference(stats.diff)}</span>
                {stats.n < rows.length && (
                  <span>{rows.length - stats.n} unpriced excluded</span>
                )}
              </>
            )}
          </div>
          {!games.length ? (
            <div className="state-message">No games match these filters.</div>
          ) : (
            <table aria-label="Closing moneylines">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Away</th>
                  <th>Away ML</th>
                  <th>Home</th>
                  <th>Home ML</th>
                  <th title="Away – Home">Final</th>
                </tr>
              </thead>
              <tbody>
                {games.map((g) => (
                  <tr key={g.id}>
                    <td>
                      <time dateTime={g.date}>{formatDate(g.date)}</time>
                    </td>
                    {teamCell(g.away, !active.has(g.id + "home"))}
                    <td className="closing-price">{price(g.away_ml)}</td>
                    {teamCell(g.home, !active.has(g.id + "away"))}
                    <td className="closing-price">{price(g.home_ml)}</td>
                    <td>
                      {g.away_score}–{g.home_score}
                      {g.ended_in && g.ended_in !== "REG" && (
                        <small> {g.ended_in}</small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}
