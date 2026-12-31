import { Sportsbook } from "./Sportsbook";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { formatDate, formatTimestamp } from "./dates";
import { Overview, Trends, Filters } from "./BetInsights";
import { defaultTrendView } from "./TrendFilters";
import {
  cash,
  filterTickets,
  matchLabel,
  percent,
  price,
  resultText,
  tone,
  type Criteria,
  type Ledger,
  type Leg,
  type Ticket,
} from "./betStats";
import { Live, type LiveData } from "./BetLive";
import "./bets.css";

const tabs = ["Overview", "Trends & Spots", "Live", "History", "Review"];
type Update = (path: string, method: string, body?: object) => Promise<boolean>;
const multi = (t: Ticket) => ["Parlay", "Round Robin"].includes(t.kind);
const resolutionLabel = (l: Leg) =>
  l.resolution === "void"
    ? "Voided"
    : l.resolution === "standalone"
      ? "Standalone"
      : undefined;

function History({ data, initial }: { data: Ledger; initial: Criteria }) {
  const [filters, setFilters] = useState(initial);
  const [search, setSearch] = useState("");
  const [group, setGroup] = useState(false);
  const [sort, setSort] = useState<
    "date" | "book" | "pick" | "net" | "odds" | "risk" | "result"
  >("date");
  const [asc, setAsc] = useState(false);
  const [expanded, setExpanded] = useState("");
  const rows = filterTickets(data.tickets, filters).filter((t) =>
    [
      t.pick,
      t.book,
      t.kind,
      ...t.legs.map((l) =>
        [l.player, l.team, l.label, l.game ? matchLabel(l.game) : ""].join(" "),
      ),
    ]
      .join(" ")
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const buckets = new Map<string, Ticket[]>();
  for (const t of rows) {
    const key = group ? t.selection : t.id;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key)!.push(t);
  }
  const entries = [...buckets.entries()]
    .map(([id, items]) => {
      const t = items[0];
      return {
        ...t,
        id,
        items,
        risk: items.reduce((n, r) => n + r.risk, 0),
        net: items.every((r) => r.net == null)
          ? null
          : items.reduce((n, r) => n + (r.net ?? 0), 0),
        book: items.length > 1 ? items.length + " tickets" : t.book,
        odds: items.length > 1 ? null : t.odds,
        result: items.every((r) => r.result === t.result) ? t.result : "Mixed",
      };
    })
    .sort((a, b) => {
      const x = a[sort],
        y = b[sort];
      return (
        (typeof x === "string"
          ? x.localeCompare(String(y))
          : Number(x) - Number(y)) * (asc ? 1 : -1)
      );
    });
  return (
    <section className="b-card">
      <div className="b-row">
        <h2>
          {rows.length} tickets · {new Set(rows.map((t) => t.selection)).size}{" "}
          picks
        </h2>
        <div className="b-filters">
          <input
            type="search"
            placeholder="Find a pick, player or team"
            aria-label="Search tickets"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <label>
            <input
              type="checkbox"
              checked={group}
              onChange={(e) => setGroup(e.target.checked)}
            />{" "}
            Group picks
          </label>
        </div>
      </div>
      <Filters rows={data.tickets} filters={filters} change={setFilters} />
      <div className="b-scroll">
        <table>
          <thead>
            <tr>
              {(
                [
                  "date",
                  "pick",
                  "book",
                  "odds",
                  "risk",
                  "result",
                  "net",
                ] as const
              ).map((k) => (
                <th key={k}>
                  <button
                    onClick={() => {
                      setAsc(k === sort ? !asc : true);
                      setSort(k);
                    }}
                  >
                    {k}
                    {sort === k ? (asc ? " ↑" : " ↓") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {entries.map((t) => (
              <Fragment key={t.id}>
                <tr>
                  <td>{formatDate(t.date)}</td>
                  <td className="b-pick">
                    <button
                      aria-expanded={expanded === t.id}
                      onClick={() => setExpanded(expanded === t.id ? "" : t.id)}
                    >
                      {expanded === t.id ? (
                        <ChevronDown size={14} />
                      ) : (
                        <ChevronRight size={14} />
                      )}{" "}
                      {t.pick}
                    </button>
                    <small>
                      {t.legs
                        .map((l) =>
                          [
                            l.player || (l.resolution === "void" ? l.name : ""),
                            l.game
                              ? matchLabel(l.game)
                              : resolutionLabel(l) || l.issue,
                          ]
                            .filter(Boolean)
                            .join(" · "),
                        )
                        .join(" / ")}
                    </small>
                  </td>
                  <td>
                    <Sportsbook name={t.book} />
                  </td>
                  <td>{price(t.odds)}</td>
                  <td>{cash(t.risk)}</td>
                  <td>{resultText(t.result)}</td>
                  <td className={tone(t.net)}>{cash(t.net, true)}</td>
                </tr>
                {expanded === t.id && (
                  <tr>
                    <td colSpan={7} className="b-expanded">
                      {t.items.map((r) => (
                        <div key={r.id}>
                          <strong>
                            {r.date} · {r.pick} · {price(r.odds)} ·{" "}
                            <Sportsbook name={r.book} />
                          </strong>
                          <p>
                            {cash(r.risk)} to win {cash(r.win)} ·{" "}
                            {resultText(r.result)} · Net {cash(r.net, true)}
                          </p>
                          {r.legs.map((l) => (
                            <div key={l.id}>
                              {l.player || l.name || l.team} {l.label} ·{" "}
                              {l.game ? (
                                <>
                                  <Link
                                    to={
                                      "/matchups/" +
                                      l.game.id +
                                      "?date=" +
                                      r.date
                                    }
                                  >
                                    {matchLabel(l.game)} ↗
                                  </Link>{" "}
                                  {l.game.away_score != null &&
                                    l.game.home_score != null && (
                                      <>
                                        {l.game.away_score}–{l.game.home_score}
                                      </>
                                    )}{" "}
                                  {l.rest}{" "}
                                  {l.actual != null && (
                                    <>
                                      {" "}
                                      · Actual {l.actual} · Prior 5 / 10 avg{" "}
                                      {l.last5 ?? "—"} / {l.last10 ?? "—"}
                                    </>
                                  )}{" "}
                                  {l.forecast != null && (
                                    <> · Saved forecast {percent(l.forecast)}</>
                                  )}{" "}
                                  {l.close != null && (
                                    <> · Close {price(l.close)}</>
                                  )}
                                </>
                              ) : (
                                resolutionLabel(l) || l.issue
                              )}
                            </div>
                          ))}
                        </div>
                      ))}
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p>No tickets match these filters.</p>}
    </section>
  );
}

function Review({
  data,
  update,
  busy,
}: {
  data: Ledger;
  update: Update;
  busy: boolean;
}) {
  const [saved, setSaved] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [choice, setChoice] = useState("");
  const [query, setQuery] = useState("");
  const legs = data.tickets.flatMap((t) => t.legs.map((l) => ({ l, t })));
  const pending = legs.filter(({ l }) => l.issue);
  const mapped = legs.filter(({ l }) => l.manual);
  const displayed = (saved ? mapped : pending).filter(({ l, t }) =>
    (t.pick + " " + t.date + " " + l.player)
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const batch = legs.filter(({ l }) => selected.includes(l.id));
  const first = batch[0];
  function clear() {
    setSelected([]);
    setChoice("");
  }
  function compatible(t: Ticket, l: Leg) {
    if (l.market === "Other" || l.resolution) return false;
    if (!first) return true;
    return first.l.name
      ? !!l.name
      : !l.name &&
          l.teams.length === first.l.teams.length &&
          t.date === first.t.date;
  }
  const players = first
    ? (data.players[first.t.date] || [])
        .filter((p) =>
          batch.every(({ t }) =>
            data.players[t.date]?.some((q) => p.id === q.id),
          ),
        )
        .sort((a, b) => a.name.localeCompare(b.name))
    : [];
  const games = first ? data.games[first.t.date] || [] : [];
  const singleTeam = first?.l.teams.length === 1;
  const suggested = players.filter((p) => first.l.suggestions?.includes(p.id));
  return (
    <section className="b-card">
      <div className="b-row">
        <div className="b-switch">
          {["Needs review · " + pending.length, "Saved · " + mapped.length].map(
            (label, i) => (
              <button
                key={i}
                aria-pressed={saved === !!i}
                onClick={() => {
                  clear();
                  setSaved(!!i);
                  setQuery("");
                }}
              >
                {label}
              </button>
            ),
          )}
        </div>
        <input
          type="search"
          aria-label="Find review tickets"
          placeholder="Find a name or date"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      <p>
        Choose one or more legs. Only players available on every selected date
        are listed. Void a scratched leg or mark a ticket as standalone to skip
        matchup tracking. These local changes preserve the sheet result and can
        be undone under Saved.
      </p>
      {first && (
        <div className="b-filters b-mapper">
          <strong>{batch.length} selected</strong>
          <select
            aria-label="Assign selection"
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
          >
            <option value="">
              {first.l.name ? "Choose player" : "Choose game"}
            </option>
            {first.l.name ? (
              <>
                {!!suggested.length && (
                  <optgroup label="Suggestions">
                    {suggested.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} · {p.team}
                      </option>
                    ))}
                  </optgroup>
                )}
                <optgroup label="All eligible players">
                  {players
                    .filter((p) => !suggested.includes(p))
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} · {p.team}
                      </option>
                    ))}
                </optgroup>
              </>
            ) : (
              games.flatMap((g) =>
                (singleTeam ? [g.away, g.home] : [""]).map((team) => (
                  <option key={g.id + team} value={g.id + "/" + team}>
                    {team ? team + " · " : ""}
                    {matchLabel(g)}
                  </option>
                )),
              )
            )}
          </select>
          <button
            className="b-primary"
            disabled={!choice || busy}
            onClick={async () => {
              if (
                await update("/mappings", "PUT", {
                  ids: selected,
                  ...(first.l.name
                    ? { player: Number(choice) }
                    : {
                        game: Number(choice.split("/")[0]),
                        team: choice.split("/")[1] || null,
                      }),
                })
              )
                clear();
            }}
          >
            Save mapping
          </button>
          <button onClick={clear}>Clear</button>
          {!(first.l.name ? players : games).length && (
            <span>
              No matching options. Check the sheet or select fewer tickets.
            </span>
          )}
        </div>
      )}
      {displayed.map(({ l, t }) => (
        <div className="b-review" key={l.id}>
          <label>
            <input
              type="checkbox"
              checked={selected.includes(l.id)}
              disabled={!compatible(t, l) || busy}
              onChange={(e) => {
                setChoice("");
                setSelected(
                  e.target.checked
                    ? [...selected, l.id]
                    : selected.filter((x) => x !== l.id),
                );
              }}
            />
            <span>
              {t.pick}
              <small>
                {t.date} · <Sportsbook name={t.book} /> · {price(t.odds)} ·{" "}
                {cash(t.risk)}
              </small>
            </span>
          </label>
          <div>
            <span className={l.issue ? "b-warn" : ""}>
              {resolutionLabel(l) ||
                l.issue ||
                l.player ||
                l.team ||
                "Assigned"}
            </span>
            <small>
              {l.game
                ? matchLabel(l.game)
                : (l.name || l.teams.join("/") || t.kind) + " · " + l.label}
            </small>
          </div>
          {l.issue && !l.manual && (
            <button
              disabled={busy}
              onClick={async () => {
                if (
                  await update("/mappings", "PUT", {
                    ids: [l.id],
                    resolution: multi(t) ? "void" : "standalone",
                  })
                )
                  clear();
              }}
            >
              {multi(t) ? "Void leg" : "Mark as standalone"}
            </button>
          )}
          {l.manual && (
            <button
              disabled={busy}
              onClick={async () => {
                if (await update("/mappings/" + l.id, "DELETE")) clear();
              }}
            >
              Undo
            </button>
          )}
        </div>
      ))}
      {!displayed.length && (
        <p>
          {!saved && !pending.length
            ? "All tickets reviewed."
            : "No matching review items."}
        </p>
      )}
    </section>
  );
}

export function Bets() {
  const [params, setParams] = useSearchParams();
  const view = Math.max(
    0,
    ["overview", "trends", "live", "history", "review"].indexOf(
      params.get("view") || "overview",
    ),
  );
  const [data, setData] = useState<Ledger>(),
    [board, setBoard] = useState<LiveData>();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [filters, setFilters] = useState<Criteria>({});
  const [trendView, setTrendView] = useState(defaultTrendView);
  const version = useRef(0);
  const switchView = (index: number) => {
    setParams({
      view: ["overview", "trends", "live", "history", "review"][index],
    });
    window.scrollTo(0, 0);
  };
  const drill = (f: Criteria) => {
    setFilters(f);
    switchView(3);
  };
  const update: Update = async (path, method, body) => {
    const id = ++version.current;
    setBusy(true);
    try {
      const r = await fetch("/api/bets" + path, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!r.ok)
        throw Error((await r.json()).detail || "Could not load tickets.");
      const payload = await r.json();
      if (id === version.current) {
        setData(payload);
        setError("");
      }
      return true;
    } catch (e) {
      if (id === version.current)
        setError(e instanceof Error ? e.message : "Update failed.");
      return false;
    } finally {
      if (id === version.current) setBusy(false);
    }
  };
  useEffect(() => {
    let timer: number,
      active = true;
    const refresh = async () => {
      window.clearTimeout(timer);
      if (document.hidden || !active) return;
      await update("", "GET");
      if (active) timer = window.setTimeout(refresh, 60000);
    };
    void refresh();
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      version.current++;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);
  useEffect(() => {
    if (!data?.totals.opened) {
      setBoard(undefined);
      return;
    }
    let timer: number,
      running = false;
    const controller = new AbortController();
    const load = async () => {
      window.clearTimeout(timer);
      if (document.hidden || running || controller.signal.aborted) return;
      running = true;
      let seconds = 20;
      try {
        const r = await fetch("/api/bets/live", { signal: controller.signal });
        if (!r.ok) throw Error();
        const latest: LiveData = await r.json();
        seconds = latest.seconds;
        setBoard((old) =>
          latest.stale && old
            ? {
                ...latest,
                games: { ...old.games, ...latest.games },
                updates: {
                  ...old.updates,
                  ...Object.fromEntries(
                    Object.entries(latest.updates).filter(
                      ([k, v]) =>
                        !old.updates[k] ||
                        !["Score unavailable", "Player stats pending"].includes(
                          v,
                        ),
                    ),
                  ),
                },
              }
            : latest,
        );
      } catch {
        if (!controller.signal.aborted)
          setBoard((old) => ({
            ...(old || { games: {}, updates: {}, seconds }),
            stale: true,
          }));
      } finally {
        running = false;
        if (!controller.signal.aborted)
          timer = window.setTimeout(load, seconds * 1000);
      }
    };
    void load();
    document.addEventListener("visibilitychange", load);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", load);
    };
  }, [data]);
  const count = data?.tickets
    .flatMap((t) => t.legs)
    .filter((l) => l.issue).length;
  const latest = data?.tickets.reduce(
    (last, t) => (t.date > last ? t.date : last),
    "",
  );
  return (
    <div className="bets">
      <div className="b-row b-head">
        <div>
          <small>2026–27 · Local only</small>
          <h1>My Bets</h1>
        </div>
        <div className="b-filters">
          <small>
            {data
              ? data.source + " · Synced " + formatTimestamp(data.updated)
              : "Reading sheet…"}
            {latest && <small>Latest NHL ticket · {latest}</small>}
          </small>
          <button disabled={busy} onClick={() => update("/refresh", "POST")}>
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>
      <nav aria-label="Betting views">
        {tabs.map((label, i) => (
          <button
            key={label}
            aria-current={view === i ? "page" : undefined}
            onClick={() => {
              setFilters({});
              switchView(i);
            }}
          >
            {label}
            {i === 4 && !!count && <b>{count}</b>}
            {i === 2 && !!data?.totals.opened && <b>{data.totals.opened}</b>}
          </button>
        ))}
      </nav>
      {(error || data?.warning) && (
        <p className="b-warn" role="status">
          {error || data?.warning}
        </p>
      )}
      {data?.supplemented_at && (
        <p className="b-warn" role="status">
          The published feed is behind. Newer tickets and grades are from a
          local snapshot taken {formatTimestamp(data.supplemented_at)}. NHL
          stats still update live.
        </p>
      )}
      {data && !!data.tickets.length && (
        <>
          {(view === 2 || (view === 0 && data.totals.opened > 0)) && (
            <Live data={data} board={board} />
          )}
          {view === 0 && <Overview data={data} drill={drill} />}
          {view === 1 && (
            <Trends data={data} drill={drill} view={trendView} change={setTrendView} />
          )}
          {view === 3 && <History data={data} initial={filters} />}
          {view === 4 && <Review data={data} busy={busy} update={update} />}
        </>
      )}
    </div>
  );
}
