import { Sportsbook } from "./Sportsbook";
import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import {
  cash,
  percent,
  price,
  tone,
  dimensions,
  matchLabel,
  type Criteria,
  type Ledger,
  type Group,
  type Stats,
  type Ticket,
  type Comparison,
} from "./betStats";
import { formatDate } from "./dates";
import {
  TrendFilters,
  BreakdownControls,
  dimensionLabel,
  displayValue,
  type TrendView,
} from "./TrendFilters";

type Drill = (filters: Criteria) => void;
const record = (s: Stats) => [s.wins, s.losses, s.pushes].join("–");
const byVolume = (a: Group, b: Group) => b.tickets - a.tickets;

function Curve({ data, drill }: { data: Ledger; drill: Drill }) {
  const [monthly, setMonthly] = useState(false);
  const [hover, setHover] = useState<number>();
  const key = monthly ? "Month" : "Day";
  let sum = 0;
  const points = data.groups[key].map((d) => ({
    ...d,
    total: (sum += d.profit),
  }));
  const high = Math.max(1, ...points.map((d) => d.total)),
    low = Math.min(0, ...points.map((d) => d.total));
  const x = (i: number) => 4 + ((i + 1) * 690) / points.length,
    y = (n: number) => 10 + ((high - n) * 155) / (high - low);
  const path =
    "M4," +
    y(0) +
    points.map((d, i) => " L" + x(i) + "," + y(d.total)).join("");
  const selected =
    points[hover ?? points.length - 1] ?? points[points.length - 1];
  if (!selected) return null;
  return (
    <section className="b-card b-curve">
      <div className="b-row">
        <h2>Cumulative profit</h2>
        <div className="b-switch">
          {["Day", "Month"].map((k) => (
            <button
              key={k}
              aria-pressed={key === k}
              onClick={() => {
                setMonthly(k === "Month");
                setHover(undefined);
              }}
            >
              {k}
            </button>
          ))}
        </div>
      </div>
      <button
        className="b-readout"
        onClick={() => drill({ [key]: selected.label })}
      >
        {selected.label}{" "}
        <strong className={tone(selected.total)}>
          {cash(selected.total, true)}
        </strong>{" "}
        <span>
          {cash(selected.profit, true)} this {key.toLowerCase()}
        </span>
        <ArrowUpRight size={13} />
      </button>
      <svg
        viewBox="0 0 700 184"
        preserveAspectRatio="none"
        role="img"
        aria-label="Cumulative paid-bet profit"
        onPointerLeave={() => setHover(undefined)}
      >
        <defs>
          <linearGradient id="betFill" x1="0" x2="0" y1="0" y2="1">
            <stop stopColor="#83cbae" stopOpacity=".24" />
            <stop offset="1" stopColor="#83cbae" stopOpacity=".015" />
          </linearGradient>
        </defs>
        {[low, (low + high) / 2, high].map((n) => (
          <line
            key={n}
            x1="4"
            x2="694"
            y1={y(n)}
            y2={y(n)}
            stroke="#34383a"
            strokeDasharray="3 5"
          />
        ))}
        <path d={path + " L694,169 H4Z"} fill="url(#betFill)" />
        <line x1="4" x2="694" y1={y(0)} y2={y(0)} stroke="#687274" />
        <path
          d={path}
          fill="none"
          stroke="#93cbb1"
          strokeWidth="2.2"
          vectorEffect="non-scaling-stroke"
        />
        {points.map((d, i) => (
          <g key={d.label}>
            {selected === d && (
              <>
                <line
                  x1={x(i)}
                  x2={x(i)}
                  y1="5"
                  y2="169"
                  stroke="#8ba69e"
                  strokeDasharray="3 4"
                />
                <circle cx={x(i)} cy={y(d.total)} r="4" fill="#aee8cb" />
              </>
            )}
            <rect
              x={x(i) - 345 / points.length}
              y="0"
              width={690 / points.length}
              height="180"
              fill="transparent"
              cursor="pointer"
              onPointerMove={() => setHover(i)}
              onClick={() => drill({ [key]: d.label })}
            />
          </g>
        ))}
      </svg>
      <div className="b-row b-axis">
        <span>{monthly ? points[0].label : formatDate(points[0].label)}</span>
        <span>Paid bets · USD</span>
        <span>
          {monthly
            ? points[points.length - 1].label
            : formatDate(points[points.length - 1].label)}
        </span>
      </div>
    </section>
  );
}

function Spotlights({ data, drill }: { data: Ledger; drill: Drill }) {
  const markets = data.groups.Market.filter((g) => g.samples >= 10);
  const best = [...markets].sort((a, b) => b.profit - a.profit)[0],
    worst = [...markets].sort((a, b) => a.profit - b.profit)[0];
  const favorite = [...data.groups.Line].sort(byVolume)[0];
  const player = [...data.groups.Player].sort(byVolume)[0];
  const month = data.groups.Month[data.groups.Month.length - 1];
  const cards: [string, string, Group][] = [];
  if (favorite) cards.push(["Most played", "Line", favorite]);
  if (best?.profit > 0) cards.push(["Largest gain", "Market", best]);
  if (worst?.profit < 0) cards.push(["Largest loss", "Market", worst]);
  if (player) cards.push(["Top player by volume", "Player", player]);
  if (month) cards.push(["Latest month", "Month", month]);
  return (
    <section className="b-card">
      <h2>Season patterns</h2>
      {cards.map(([label, k, g]) => (
        <button
          key={label}
          className="b-spot"
          onClick={() => drill({ [k]: g.label })}
        >
          <span>
            <small>{label}</small>
            {g.label}
          </span>
          <span>
            <b className={tone(g.profit)}>{cash(g.profit, true)}</b>
            <small>
              {g.tickets} tickets · {percent(g.roi)} ROI
            </small>
          </span>
          <ArrowUpRight size={14} />
        </button>
      ))}
    </section>
  );
}

function Groups({
  items,
  group,
  drill,
  min = 10,
}: {
  items: Group[];
  group: string;
  drill: Drill;
  min?: number;
}) {
  const [sort, setSort] = useState<keyof Group>("tickets");
  const [asc, setAsc] = useState(false);
  const columns: [keyof Group, string][] = [
    ["label", dimensionLabel(group)],
    ["tickets", "Tickets"],
    ["selections", "Picks"],
    ["wins", "W–L–P"],
    ["hit", "Hit"],
    ["risk", "Risk"],
    ["profit", "Profit"],
    ["roi", "ROI"],
    ["flat", "Flat ROI"],
    ["net", "All net"],
  ];
  const rows = [...items].sort(
    (a, b) =>
      (asc ? 1 : -1) *
      (sort === "label"
        ? a.label.localeCompare(b.label, "en", { numeric: true })
        : Number(a[sort]) - Number(b[sort])),
  );
  return (
    <div className="b-scroll">
      <table>
        <thead>
          <tr>
            {columns.map(([k, label]) => (
              <th key={k}>
                <button
                  onClick={() => {
                    setAsc(sort === k ? !asc : k === "label");
                    setSort(k);
                  }}
                >
                  {label}
                  {sort === k ? (asc ? " ↑" : " ↓") : ""}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.label}>
              <td>
                <button onClick={() => drill({ [group]: g.label })}>
                  {group === "Book" ? (
                    <Sportsbook name={g.label} />
                  ) : (
                    displayValue(group, g.label)
                  )}{" "}
                  {g.samples < min && (
                    <span
                      title={"Fewer than " + min + " distinct paid picks"}
                      className="b-warn"
                    >
                      •
                    </span>
                  )}
                </button>
              </td>
              <td>{g.tickets}</td>
              <td>{g.selections}</td>
              <td>{record(g)}</td>
              <td>{percent(g.hit)}</td>
              <td>{cash(g.risk)}</td>
              <td className={tone(g.profit)}>{cash(g.profit, true)}</td>
              <td className={tone(g.roi)}>{percent(g.roi)}</td>
              <td>{percent(g.flat)}</td>
              <td>{cash(g.net, true)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p>No groups match these filters and sample size.</p>}
    </div>
  );
}
function Notes({ min = 10 }: { min?: number }) {
  return (
    <p>
      <span className="b-warn">•</span> Fewer than {min} distinct settled paid
      picks. Tickets and picks include open and $0-risk entries. Records and
      returns use settled paid bets. Flat ROI gives each paid ticket equal
      weight. All net includes $0-risk wins.
    </p>
  );
}

export function Overview({ data, drill }: { data: Ledger; drill: Drill }) {
  const s = data.totals;
  return (
    <>
      <div className="b-metrics">
        {[
          [
            "Paid profit",
            cash(s.profit, true),
            cash(s.risk) + " risked",
            tone(s.profit),
          ],
          [
            "Paid ROI",
            s.roi == null ? "—" : (s.roi * 100).toFixed(2) + "%",
            percent(s.flat) + " flat ROI",
            tone(s.roi),
          ],
          [
            "Paid record",
            record(s),
            percent(s.hit) + " hit · " + s.cashouts + " cash-outs",
            "",
          ],
          [
            "All net",
            cash(s.net, true),
            cash(s.net - s.profit, true) + " from " + s.free + " zero-risk",
            tone(s.net),
          ],
          ["Open risk", cash(s.exposure), s.opened + " open tickets", ""],
        ].map(([label, value, note, c]) => (
          <div key={label}>
            <small>{label}</small>
            <strong className={c}>{value}</strong>
            <small>{note}</small>
          </div>
        ))}
      </div>
      <div className="b-split">
        <Curve data={data} drill={drill} />
        <Spotlights data={data} drill={drill} />
      </div>
      <section className="b-card">
        <div className="b-row">
          <h2>By market</h2>
          <small>
            {s.tickets} tickets · {s.selections} distinct picks
          </small>
        </div>
        <Groups items={data.groups.Market} group="Market" drill={drill} />
        <Notes />
      </section>
    </>
  );
}

export function Filters({
  rows,
  filters,
  change,
}: {
  rows: Ticket[];
  filters: Criteria;
  change: (f: Criteria) => void;
}) {
  const [key, setKey] = useState("Market");
  const values = [...new Set(rows.flatMap((t) => t.dims[key] || []))].sort();
  return (
    <div className="b-filters">
      <select
        aria-label="Filter dimension"
        value={key}
        onChange={(e) => setKey(e.target.value)}
      >
        {dimensions.map((k) => (
          <option key={k}>{k}</option>
        ))}
      </select>
      <select
        aria-label="Filter value"
        value=""
        onChange={(e) => change({ ...filters, [key]: e.target.value })}
      >
        <option disabled value="">
          Add filter…
        </option>
        {values.map((v) => (
          <option key={v}>{v}</option>
        ))}
      </select>
      {Object.entries(filters).map(([k, v]) => (
        <button
          key={k}
          className="b-chip"
          onClick={() => {
            const next = { ...filters };
            delete next[k];
            change(next);
          }}
        >
          {k} · {k === "Book" ? <Sportsbook name={v} /> : v} ×
        </button>
      ))}
      {!!Object.keys(filters).length && (
        <button onClick={() => change({})}>Clear all</button>
      )}
    </div>
  );
}

function Compare({
  comparison: c,
  drill,
  rest,
  team,
}: {
  comparison: Comparison;
  drill: Drill;
  rest?: string;
  team?: string;
}) {
  const leaders = Object.entries(c.teams)
    .filter(([, [n]]) => n > 0)
    .sort(([, a], [, b]) => b[0] / b[1] - a[0] / a[1])
    .slice(0, 5);
  const selected = c.simulated.selected,
    passed = c.simulated.passed;
  return (
    <>
      <div className="b-row">
        <h2>First period over 1.5</h2>
        <small>
          {team || "All teams"} · {rest || "All rest situations"}
        </small>
      </div>
      <p>
        Distinct games through {c.through} · {c.unresolved} unmatched tickets ·{" "}
        {c.missing} missing scores
      </p>
      {(["selected", "passed"] as const).map((k) => {
        const [hits, n] = c[k],
          rate = n ? hits / n : null;
        return (
          <div className="b-rate" key={k}>
            <span>{k === "selected" ? "Games bet" : "Other games"}</span>
            <div>
              <i style={{ width: percent(rate || 0) }} />
            </div>
            <b>{percent(rate)}</b>
            <small>
              {hits}/{n}
            </small>
          </div>
        );
      })}
      <p>
        Only team and rest filters apply. Each game counts once. Other games may
        include unmatched picks.
      </p>
      {leaders.length > 0 && (
        <>
          <p>Highest share of team games played</p>
          <div className="b-filters">
            {leaders.map(([team, [n, total]]) => (
              <button
                className="b-chip"
                key={team}
                onClick={() =>
                  drill({
                    Team: team,
                    Line: "1P total O1.5",
                    ...(rest ? { Rest: rest } : {}),
                  })
                }
              >
                {team} · {n}/{total}
              </button>
            ))}
          </div>
        </>
      )}
      {(selected.n > 0 || passed.n > 0) && (
        <p>
          Simulated flat ROI using the last pregame BetOnline price where
          recorded · games bet {percent(selected.roi)} ({selected.n}) · other
          games {percent(passed.roi)} ({passed.n}). Small samples can swing
          sharply.
        </p>
      )}
    </>
  );
}

function Models({ data, drill }: { data: Ledger; drill: Drill }) {
  const rows = data.tickets.filter((t) => t.legs[0].model);
  const prices = data.tickets.filter(
    (t) => t.legs[0].close || t.legs[0].last_price,
  );
  return (
    <section className="b-card">
      <h2>Archived prices & forecasts</h2>
      <p>
        {rows.length} tickets with a saved first-period forecast. The latest
        pregame estimate is compared with the break-even probability of your
        recorded price. Placement time is unknown.
      </p>
      {!!rows.length && (
        <Groups items={data.groups.Model} group="Model" drill={drill} />
      )}
      <details>
        <summary>
          {prices.length} price comparisons · {rows.length} forecasts
        </summary>
        <div className="b-scroll">
          <table>
            <thead>
              <tr>
                <th>Game</th>
                <th>Pick</th>
                <th>Book</th>
                <th>Bet</th>
                <th>ML close</th>
                <th>Last 1P quote</th>
                <th>Model</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {data.tickets
                .filter((t) => prices.includes(t) || rows.includes(t))
                .map((t) => {
                  const l = t.legs[0];
                  return (
                    <tr key={t.id}>
                      <td>
                        {formatDate(t.date)} · {matchLabel(l.game!)}
                      </td>
                      <td>{t.pick}</td>
                      <td>
                        <Sportsbook name={t.book} />
                      </td>
                      <td>{price(t.odds)}</td>
                      <td>{price(l.close)}</td>
                      <td>{price(l.last_price)}</td>
                      <td>{percent(l.forecast)}</td>
                      <td>{t.result}</td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
        <p>
          ML uses the imported closing line. First-period quotes use the same
          book and line when available. No retroactive forecasts.
        </p>
      </details>
    </section>
  );
}

function TrendSummary({ stats, open }: { stats: Stats; open: () => void }) {
  return (
    <div className="bt-summary" aria-label="Matching tickets" role="group">
      <button
        onClick={open}
        disabled={!stats.tickets}
        title="View matching tickets in History"
      >
        <small>
          Tickets <ArrowUpRight size={12} />
        </small>
        <strong>{stats.tickets}</strong>
        <small>{stats.selections} distinct picks</small>
      </button>
      <div>
        <small>Paid profit</small>
        <strong className={tone(stats.profit)}>
          {cash(stats.profit, true)}
        </strong>
        <small>{cash(stats.risk)} risked</small>
      </div>
      <div>
        <small>Paid ROI</small>
        <strong className={tone(stats.roi)}>{percent(stats.roi)}</strong>
        <small>{percent(stats.flat)} flat ROI</small>
      </div>
      <div>
        <small>Paid record</small>
        <strong>{record(stats)}</strong>
        <small>{percent(stats.hit)} hit rate</small>
      </div>
    </div>
  );
}

type Insights = {
  groups: Group[];
  summary: Stats;
  comparison: Comparison;
};
export function Trends({
  data,
  drill,
  view,
  change,
}: {
  data: Ledger;
  drill: Drill;
  view: TrendView;
  change: (view: TrendView) => void;
}) {
  const { group, filters } = view;
  // The default hides small samples only on the unfiltered season table.
  const minimum = view.minimum ?? (Object.keys(filters).length ? "" : "10");
  const params = new URLSearchParams({
    group,
    filters: JSON.stringify(filters),
  });
  if (filters.Team) params.set("team", filters.Team);
  if (filters.Rest) params.set("rest", filters.Rest);
  const query = params.toString();
  const [response, setResponse] = useState<{ query: string; body: Insights }>();
  const [failed, setFailed] = useState(false);
  const result = response?.query === query ? response.body : undefined;
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    fetch("/api/bets/insights?" + query, { signal: controller.signal })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((body) => {
        if (!controller.signal.aborted) setResponse({ query, body });
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [data, query]);
  // A total can belong to two teams. Keep its other team from replacing an active team on drill-down.
  const groups = (result?.groups ?? []).filter(
    (g) => !filters[group] || filters[group] === g.label,
  );
  const visible = groups.filter((g) => g.samples >= Number(minimum));
  const hidden = groups.length - visible.length;
  const legs = data.tickets
    .filter((t) => ["Parlay", "Round Robin"].includes(t.kind))
    .flatMap((t) => t.legs)
    .filter((l) => l.resolution !== "void");
  const legGroups = new Map<string, number>();
  for (const l of legs)
    legGroups.set(l.market, (legGroups.get(l.market) || 0) + 1);
  return (
    <>
      <section className="b-card bt-explore">
        <TrendFilters rows={data.tickets} view={view} change={change} />
        {failed && (
          <p className="b-warn" role="alert">
            Breakdown unavailable. Refresh to retry.
          </p>
        )}
        {result ? (
          <TrendSummary stats={result.summary} open={() => drill(filters)} />
        ) : (
          !failed && (
            <div className="bt-loading" role="status">
              Updating totals…
            </div>
          )
        )}
        <BreakdownControls view={view} change={change} minimum={minimum} />
        {result && (
          <>
            {visible.length > 0 ? (
              <Groups
                group={group}
                items={visible}
                drill={(f) => drill({ ...filters, ...f })}
              />
            ) : !groups.length ? (
              <p>
                {result.summary.tickets
                  ? "No " +
                    group.toLowerCase() +
                    " data for these tickets. Choose another grouping."
                  : "No matching tickets. Try clearing a filter."}
              </p>
            ) : null}
            {hidden > 0 && (
              <div className="b-row bt-hidden">
                <small>
                  {hidden} {hidden === 1 ? "row" : "rows"} below the minimum ·
                  Totals include all matching tickets
                </small>
                <button onClick={() => change({ ...view, minimum: "" })}>
                  Show all {groups.length}{" "}
                  {groups.length === 1 ? "row" : "rows"}
                </button>
              </div>
            )}
            <details className="bt-notes">
              <summary>How these numbers work</summary>
              <Notes />
              <p>
                The row minimum counts distinct settled paid picks. Filtered
                views show all rows by default. Team totals and sides use the
                selected team. Game totals count for both teams. Recent form
                compares the prior five and ten game averages for the prop stat.
              </p>
            </details>
          </>
        )}
      </section>
      <h2 className="bt-season">Season insights</h2>
      <div className="b-split">
        <section className="b-card">
          {result && (
            <Compare
              comparison={result.comparison}
              team={filters.Team}
              drill={drill}
              rest={filters.Rest}
            />
          )}
        </section>
        <section className="b-card">
          <h2>Multi-leg preferences</h2>
          <p>
            {legs.length} season legs · {legs.filter((l) => l.game).length}{" "}
            matched to games. Profit stays on each ticket.
          </p>
          <div className="b-filters">
            {[...legGroups]
              .sort((a, b) => b[1] - a[1])
              .map(([k, n]) => (
                <span key={k} className="b-chip">
                  {k} · {n}
                </span>
              ))}
          </div>
        </section>
      </div>
      <Models data={data} drill={drill} />
    </>
  );
}
