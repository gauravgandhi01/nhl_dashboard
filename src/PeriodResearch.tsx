import { useEffect, useState } from "react";
import { formatTimestamp } from "./dates";
import { Sportsbook } from "./Sportsbook";
import { american } from "./PlayerProps";
import { implied } from "./propBoard";

type Metric = {
  n: number;
  predicted: number;
  observed: number;
  brier: number;
  log_loss: number;
  auc: number | null;
  mae?: number;
  rmse?: number;
};
type Evaluation = {
  rotation: Metric;
  starters: Metric;
  v1: Metric;
  v2?: Metric;
  counts?: { observed: number[]; v2: number[]; v3: number[] };
  league: Metric;
  calibration: { lower: number; n: number; predicted: number; observed: number }[];
  intervals: { v1: number[]; league: number[]; v2?: number[] };
  segments: Record<string, Metric>;
  verified_pairs: number;
};
export type Report = {
  params: { family: string; variant?: string };
  adjustment?: { n: number; over: number };
  trained: number;
  version: string;
  holdout: Evaluation;
  current: Evaluation;
  issues: Record<string, number>;
  live_games: number;
  lag?: number;
  seasons: number[];
  prospective?: {
    n: number;
    predicted: number;
    observed: number;
    brier: number;
    market_brier: number;
    v2_brier?: number;
  };
};
type GoalForm = { sample: number; gsax: number; matched_sv: number | null; xsv: number; danger_sv: number };
export type Profile = {
  games: number;
  xgf: number | null;
  xga: number | null;
  danger: number | null;
  early: number | null;
  pp: number | null;
  even: number | null;
  nets: Record<string, GoalForm>;
};
export type Scenario = {
  v2?: { over: number; total: number };
  away_goals: number;
  home_goals: number;
  goals: number[];
  over: number;
  total: number;
};
export type Market = {
  over: number;
  under: number;
  total: number;
  name?: string;
  bookmaker?: string;
  over_bookmaker?: string;
  under_bookmaker?: string;
  fair_over?: number;
  paired_books?: number;
};

const hiddenBooks = new Set([
  "draftkings",
  "dk",
  "ballybet",
  "bb",
  "betmgm",
  "mgm",
  "betrivers",
  "mybookie",
  "mybookieag",
]);
export function visibleFirstPeriodBook(key?: string, name?: string) {
  return ![key, name].some((book) => book && hiddenBooks.has(book.toLowerCase().replace(/[^a-z0-9]/g, "")));
}
type Observation = {
  over: number;
  under: number;
  at: number;
  source: string | null;
  forecast: { over: number; total: number; version: string } | null;
};
type Pair = { book: string; name: string; total: number; first: Observation; latest: Observation };

const stamp = (n: number) => formatTimestamp(new Date(n * 1000).toISOString());
const pct = (p: number) => (100 * p).toFixed(1) + "%";
const diff = (n: number) => (n > 0 ? "+" : "") + (100 * n).toFixed(1) + " pp";
const noVig = (m: Pick<Market, "over" | "under">) => implied(m.over) / (implied(m.over) + implied(m.under));
const period = (year: number) => String(year).slice(0, 4) + "–" + String(year).slice(-2);

export function EvidenceV2({ report }: { report: Report }) {
  const [current, setCurrent] = useState(true);
  const test = current ? report.current : report.holdout;
  const live = report.prospective;
  const version = test.v2 ? "V3" : "V2";
  const comparison = test.v2 ? "V2" : "V1";
  const interval = test.intervals.v2 ?? test.intervals.v1;
  const better = test.rotation.brier < Math.min(test.league.brier, test.v1.brier, test.v2?.brier ?? 1);
  const clear = interval[1] < 0 && test.intervals.v1[1] < 0 && test.intervals.league[1] < 0;
  return (
    <details className="fp-evidence fp-v2">
      <summary>
        <b>{version} · Over 1.5</b>
        <span>
          {report.live_games} season games · {report.holdout.rotation.n + report.current.rotation.n} tested ·
          View results
        </span>
        <span className="warning">{clear && better ? "Experimental" : "No clear advantage"}</span>
      </summary>
      <p>
        Trained {stamp(report.trained)} · {report.params.family.replaceAll("_", " ")} · MoneyPuck shots and
        NHL game records. Each season starts with fresh team and goalie statistics.
      </p>
      {report.adjustment && (
        <p>
          League adjustment for this slate <strong>{diff(report.adjustment.over)}</strong> on Over 1.5, using{" "}
          {report.adjustment.n} earlier games. V3 adjusts the four goal probabilities toward this season’s
          scoring pattern. These historical replays informed development. Saved pregame forecasts provide the
          independent test.
        </p>
      )}
      <div className="segments">
        {[true, false].map((c) => (
          <button
            key={String(c)}
            aria-pressed={c === current}
            className={c === current ? "selected" : ""}
            onClick={() => setCurrent(c)}
          >
            {period(report.seasons[report.seasons.length - (c ? 1 : 2)])}{" "}
            {c ? "current test" : test.v2 ? "replay" : "holdout"}
          </button>
        ))}
      </div>
      <div className="fp-results">
        <div>
          <h3>
            {test.rotation.n} games · {pct(test.rotation.observed)} reached 2+ goals
          </h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Over 1.5</th>
                  <th>Brier</th>
                  <th>Log loss</th>
                  <th>AUC</th>
                  <th>MAE</th>
                  <th>RMSE</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["League rate", test.league],
                    ["V1", test.v1],
                    ...(test.v2 ? [["V2 · Rotation", test.v2] as const] : []),
                    [version + " · Rotation", test.rotation],
                    [version + " · Known starters", test.starters],
                  ] as const
                ).map(([label, s]) => (
                  <tr key={label} className={s === test.rotation ? "fp-active-model" : undefined}>
                    <td>{label}</td>
                    <td>{pct(s.predicted)}</td>
                    <td>{s.brier.toFixed(4)}</td>
                    <td>{s.log_loss.toFixed(4)}</td>
                    <td>{s.auc?.toFixed(3) ?? "—"}</td>
                    <td>{s.mae?.toFixed(3) ?? "—"}</td>
                    <td>{s.rmse?.toFixed(3) ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            Lower Brier, log loss and goal errors are better. Higher AUC means better ranking. Rotation uses
            earlier starts only. The known-starter test assumes actual NHL starters were known in advance (
            {test.verified_pairs} verified pairs).
          </p>
          <p className="warning">
            {version} rotation minus {comparison} Brier, 95% interval [
            {interval.map((v) => v.toFixed(4)).join(", ")}
            ].{" "}
            {better
              ? version + " had the lowest Brier score among the pregame models."
              : version + " did not beat all benchmarks."}{" "}
            {clear ? "" : "The results do not establish a reliable improvement."}
          </p>
        </div>
        <div>
          <h3>Calibration · {version} rotation</h3>
          <p>
            <span className="positive">Predicted</span> / <span className="fp-actual">Observed</span> · games
            grouped by forecast
          </p>
          {test.calibration.map((bin) => (
            <div key={bin.lower} className="fp-bin">
              <span>
                {bin.lower}–{bin.lower + 5}%<small>{bin.n} games</small>
              </span>
              <div>
                <i style={{ width: pct(bin.predicted) }} />
                <i style={{ width: pct(bin.observed) }} />
              </div>
              <span>
                {pct(bin.predicted)} / {pct(bin.observed)}
              </span>
            </div>
          ))}
          {test.counts && (
            <>
              <h3>First-period goals</h3>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Goals</th>
                      <th>V2</th>
                      <th>V3</th>
                      <th>Actual</th>
                    </tr>
                  </thead>
                  <tbody>
                    {test.counts.observed.map((p, i) => (
                      <tr key={i}>
                        <td>{i === 3 ? "3+" : i}</td>
                        <td>{pct(test.counts!.v2[i])}</td>
                        <td>{pct(test.counts!.v3[i])}</td>
                        <td>{pct(p)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <p>
            Small groups can swing sharply. The uncertainty interval resamples entire game dates. Training and
            historical tests exclude odds.
          </p>
        </div>
      </div>
      <h3>Saved pregame forecasts · Over 1.5</h3>
      <p>
        {live?.n ? (
          <>
            {live.n} completed games · {version} predicted {pct(live.predicted)} · Observed{" "}
            {pct(live.observed)} · {version}
            Brier {live.brier.toFixed(4)}
            {live.v2_brier != null && <> · V2 Brier {live.v2_brier.toFixed(4)}</>} · Market Brier{" "}
            {live.market_brier.toFixed(4)}. Each game uses the last saved forecast for this version and the
            median no-vig probability from that refresh.
          </>
        ) : (
          "Results appear after games with saved " +
          version +
          " forecasts and paired 1.5 prices are final and imported."
        )}
      </p>
      <p>
        Same-day results are excluded. Team and goalie statistics reset each season. The Season, Last 5 and
        Last 10 controls affect the form tables.
      </p>
      {Object.keys(report.issues).length > 0 && (
        <p>
          Excluded inputs ·{" "}
          {Object.entries(report.issues)
            .map(([k, n]) => k + " (" + n + ")")
            .join(" · ")}
        </p>
      )}
    </details>
  );
}

export function MarketGap({ market, over }: { market?: Market; over: number }) {
  if (!market || market.total !== 1.5) return null;
  if (market.fair_over == null && market.over_bookmaker !== market.under_bookmaker) return null;
  const p = market.fair_over ?? noVig(market);
  const book = market.name || market.bookmaker;
  const consensus = (market.paired_books ?? 1) > 1;
  const label = consensus ? "Consensus" : book ? <Sportsbook compact id={market.bookmaker} name={book} /> : "Market";
  return (
    <div className="fp-gap">
      <span title={consensus ? `Median no-vig probability across ${market.paired_books} books` : book}>
        {label} no-vig O1.5
      </span>
      <span>
        {pct(p)} · {diff(over - p)}
      </span>
    </div>
  );
}

export function FormV2({
  profiles,
  keys,
  clubs,
}: {
  profiles: Record<string, Profile>;
  keys: string[];
  clubs: string[];
}) {
  return (
    <div className="fp-profiles">
      {["away", "home"].map((k, i) => {
        const p = profiles[k],
          net = p.nets[keys[i]] || p.nets["0"];
        return (
          <section key={k}>
            <h3>
              {clubs[i]} · 1P shot quality <small>{p.games} games</small>
            </h3>
            <div>
              {[
                ["xG for", p.xgf],
                ["xG against", p.xga],
                ["5v5 xG", p.even],
                ["PP xG", p.pp],
                ["High danger", p.danger],
                ["Attempts 0–10", p.early],
              ].map(([name, value]) => (
                <span key={String(name)}>
                  {name}
                  <b>{typeof value === "number" ? value.toFixed(2) : "—"}</b>
                </span>
              ))}
            </div>
            <p>
              {keys[i] === "0" ? "Rotation" : "Selected goalie"} ·{" "}
              {net.matched_sv != null ? (
                <>
                  Adjusted 1P GSAx {net.gsax.toFixed(2)} · SV {pct(net.matched_sv)} · Expected SV{" "}
                  {pct(net.xsv)} · High-danger SV {pct(net.danger_sv)}
                </>
              ) : (
                "No matched shot sample"
              )}
            </p>
          </section>
        );
      })}
    </div>
  );
}

export function BookHistory({
  id,
  refresh,
  showOutcome,
}: {
  id: number;
  refresh?: string | null;
  showOutcome: boolean;
}) {
  const [pairs, setPairs] = useState<Pair[]>([]);
  const [actual, setActual] = useState<number | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    setPairs([]);
    setActual(null);
    fetch("/api/first-period/odds/history/" + id, { signal: controller.signal })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then((d) => {
        if (!controller.signal.aborted) {
          setPairs(
            (d.pairs as Pair[] | undefined)?.filter((p) => visibleFirstPeriodBook(p.book, p.name)) ?? [],
          );
          setActual(d.actual ?? null);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [id, refresh]);
  return (
    <section className="fp-evidence fp-book-history">
      <h3>Pregame price history</h3>
      <p>Sharp books only · First and latest prices at each total.</p>
      {showOutcome && actual != null && (
        <p>
          Final first period · {actual} goals · {actual >= 2 ? "Over" : "Under"} 1.5
        </p>
      )}
      {!pairs.length ? (
        <p>
          {error
            ? "Price history unavailable."
            : "No observations yet. New prices are saved during existing 1P odds refreshes."}
        </p>
      ) : (
        <>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Sportsbook</th>
                  <th>Total</th>
                  <th>First · O / U</th>
                  <th>Last observed · O / U</th>
                  <th>Over move</th>
                  <th>No-vig over</th>
                  <th>Saved O1.5</th>
                </tr>
              </thead>
              <tbody>
                {pairs.map(({ book, name, total, first, latest }) => (
                  <tr key={book + ":" + total}>
                    <td title={name} aria-label={name}>
                      <Sportsbook compact id={book} name={name} />
                    </td>
                    <td>{total}</td>
                    {[first, latest].map((v, i) => (
                      <td
                        key={i}
                        title={v.source ? "Provider updated " + formatTimestamp(v.source) : undefined}
                      >
                        {american(v.over)} / {american(v.under)}
                        <small>{stamp(v.at)}</small>
                      </td>
                    ))}
                    <td>{first.at === latest.at ? "—" : diff(noVig(latest) - noVig(first))}</td>
                    <td>{pct(noVig(latest))}</td>
                    <td>
                      {latest.forecast && total === 1.5 ? (
                        <>
                          {pct(latest.forecast.over)}
                          <small>{latest.forecast.version?.split("-")[0].toUpperCase()}</small>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            Move measures the change in no-vig over probability at the same book and total. Last observations
            may precede the market close.
          </p>
        </>
      )}
    </section>
  );
}

type ClosingStudy = {
  cutoff: string;
  results: {
    season: number;
    total: boolean;
    v3: Metric;
    matched: Metric;
    market: Metric;
    interval: number[];
  }[];
};

export function MarketStudy() {
  const [study, setStudy] = useState<ClosingStudy | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/first-period/market-study", { signal: controller.signal })
      .then(r => r.ok ? r.json() : null).then(setStudy).catch(() => {});
    return () => controller.abort();
  }, []);
  if (!study?.results?.length) return null;
  return <details className="fp-evidence fp-v2">
    <summary><b>Closing market study</b><span>First period · Over 1.5 · Historical replay</span></summary>
    <p>Each replay trains on earlier seasons only. Lower Brier scores mean smaller probability errors. Matched V3 uses the same training games as the market model. Full V3 uses all available history.</p>
    <div className="table-scroll">
      <table aria-label="Closing market study">
        <thead><tr><th>Season</th><th>Inputs</th><th>Games</th><th>Full V3</th><th>Matched V3</th><th>With market</th><th>95% interval vs full V3</th></tr></thead>
        <tbody>{study.results.map(r=><tr key={r.season+String(r.total)}>
          <td>{period(r.season)}</td><td>{r.total?"ML + total":"ML"}</td><td>{r.market.n}</td>
          <td>{r.v3.brier.toFixed(5)}</td><td>{r.matched.brier.toFixed(5)}</td><td>{r.market.brier.toFixed(5)}</td>
          <td>{r.interval.map(v=>v.toFixed(5)).join(" to ")}</td></tr>)}</tbody>
      </table>
    </div>
    <p>Games before {study.cutoff} · PuckAPI closing moneylines, strength gap, rest and goalie interactions. Full-game totals tested where saved. Intervals resample game dates. Closing prices can arrive after forecast time. Live projections still use V3 without these inputs.</p>
  </details>;
}
