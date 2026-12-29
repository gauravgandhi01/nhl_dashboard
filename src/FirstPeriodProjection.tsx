import { useState } from "react";
import { formatDate } from "./dates";
import {
  EvidenceV2, MarketStudy,
  FormV2,
  MarketGap,
  type Market,
  type Report,
  type Profile,
  type Scenario,
} from "./PeriodResearch";
import "./firstPeriodProjection.css";

type Net = {
  allowed: number;
  confirmed: number | null;
  rotation: number;
  choices: Record<string, number>;
};
export type Projection = {
  scenarios?: Record<string, Scenario>;
  profiles?: Record<string, Profile>;
  away: Net;
  home: Net;
  total: number;
  over: number;
};
type Scores = { mean: number; mae: number; rmse: number; p_over: number; brier: number };
const labels = {
  league: "League average",
  teams: "Teams only",
  rotation: "Teams + rotation",
  starters: "Known starters*",
};
export type Model = {
  research?: Report;
  warning?: string;
  games: number;
  warmup: number;
  shots: number;
  team_xg: number;
  goalie_xg: boolean;
  league_mean: number;
  backtest: null | {
    games: number;
    start: string;
    end: string;
    actual: number;
    hit_rate: number;
    known: number;
    empirical_brier: number;
    models: Record<keyof typeof labels, Scores>;
  };
};

const percent = (p: number) => (p * 100).toFixed(1) + "%";
const fair = (p: number) => {
  if (p <= 0 || p >= 1) return "—";
  return p <= 0.5 ? "+" + Math.round((100 * (1 - p)) / p) : String(-Math.round((100 * p) / (1 - p)));
};

export function ModelEvidence({ model }: { model: Model }) {
  if (model.research)
    return (
      <>
        <EvidenceV2 report={model.research} />
        <MarketStudy />
        {!!model.research.lag && (
          <p className="warning fp-forecast-note">
            The forecast is missing {model.research.lag} recent games. Waiting for the next update.
          </p>
        )}
      </>
    );
  const test = model.backtest;
  if (model.games < model.warmup)
    return (
      <p className="fp-forecast-note">
        First-period projections start after {model.warmup} completed regular-season games. {model.games}{" "}
        available.
      </p>
    );
  return (
    <details className="fp-evidence">
      <summary>
        {model.warning || "Experimental projections"}{" "}
        <span>
          Season baseline {model.league_mean.toFixed(2)} goals
          {test && <> · {test.games} games backtested</>}
        </span>
      </summary>
      <p>
        Each team’s scoring estimate combines first-period goals, shots, venue, recent form and cached
        full-game 5-on-5 expected goals. Goalie adjustments use first-period save rates and full-game goals
        allowed relative to expected goals. Small samples lean toward league averages.
      </p>
      <p>
        Confirmed goalies replace the team’s last 10 verified starts. The form buttons only change the
        comparison stats. The model uses the same history across all three views.
      </p>
      <p>
        Coverage across {model.games} games · {model.shots}/{2 * model.games} team shot records ·{" "}
        {model.team_xg}/{2 * model.games} team xG records · goalie xG{" "}
        {model.goalie_xg ? "available" : "unavailable"}. Missing factors contribute no adjustment.
      </p>
      {test && (
        <>
          <h3>
            Walk-forward results · {formatDate(test.start)} – {formatDate(test.end)}
          </h3>
          <p>
            Each game uses earlier dates only. Actual average {test.actual.toFixed(2)} goals · Over 1.5 hit{" "}
            {percent(test.hit_rate)}. Lower errors and Brier scores are better.
          </p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Forecast</th>
                  <th>Goals</th>
                  <th title="Mean absolute error in goals">MAE</th>
                  <th title="Root mean squared error in goals">RMSE</th>
                  <th>Over 1.5</th>
                  <th title="Mean squared probability error for at least two goals">Brier</th>
                </tr>
              </thead>
              <tbody>
                {(Object.keys(labels) as (keyof typeof labels)[]).map((k) => {
                  const score = test.models[k];
                  return (
                    <tr key={k}>
                      <td>{labels[k]}</td>
                      <td>{score.mean.toFixed(3)}</td>
                      <td>{score.mae.toFixed(3)}</td>
                      <td>{score.rmse.toFixed(3)}</td>
                      <td>{percent(score.p_over)}</td>
                      <td>{score.brier.toFixed(4)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p>
            Rotation uses earlier starts only. *The starter scenario assumes the actual goalies were known
            before puck drop ({test.known}/{test.games} verified pairs). Missing starters use rotation. The
            league’s running 2+ hit rate scored {test.empirical_brier.toFixed(4)} Brier.
          </p>
          <p className="warning">
            Small differences can be noise. This replay uses reconstructed statistics and does not establish a
            betting advantage.
          </p>
        </>
      )}
    </details>
  );
}

export function ProjectionStrip({ forecast }: { forecast: Projection }) {
  const goals = forecast.total.toFixed(2);
  const over = fair(forecast.over);
  return (
    <span
      className="fp-prediction"
      role="group"
      aria-label={`Projected first-period goals ${goals}, fair American odds for over 1.5 ${over}`}
    >
      <span title="Projected first-period goals" aria-hidden="true">{goals}</span>
      <span title="Fair American odds for over 1.5 first-period goals" aria-hidden="true">{over}</span>
    </span>
  );
}

type Club = { team: { abbrev: string }; goalies: { id: number; name: string }[] };
export function ProjectionDetail({
  forecast,
  away,
  home,
  market,
}: {
  forecast: Projection;
  away: Club;
  home: Club;
  market?: Market;
}) {
  const [picks, setPicks] = useState({ away: "", home: "" });
  const sides = { away, home };
  const allowed = (key: keyof typeof sides) => {
    const net = forecast[key];
    return picks[key] === "rotation" ? net.rotation : (net.choices[picks[key]] ?? net.allowed);
  };
  const keys = (["away", "home"] as const).map((k) =>
    picks[k] === "rotation" ? "0" : picks[k] || String(forecast[k].confirmed || 0),
  );
  const scenario = forecast.scenarios?.[keys.join("/")];
  const awayGoals = scenario?.away_goals ?? allowed("home"),
    homeGoals = scenario?.home_goals ?? allowed("away");
  const total = awayGoals + homeGoals;
  const zero = Math.exp(-total),
    one = total * zero,
    two = (one * total) / 2;
  const over = scenario?.over ?? 1 - zero - one;
  const changed = !!(picks.home || picks.away);
  return (
    <>
      <section className="fp-scenario">
        <div>
          <h2>{changed ? "Goalie scenario" : "First-period forecast"}</h2>
          <div className="fp-mean">
            <b>{total.toFixed(2)}</b> projected goals
          </div>
          <p>
            {away.team.abbrev} {awayGoals.toFixed(2)} &nbsp; + &nbsp; {home.team.abbrev}{" "}
            {homeGoals.toFixed(2)}
          </p>
          <div className="fp-fair">
            <span>
              Over 1.5 <strong>{percent(over)}</strong> · fair {fair(over)}
            </span>
            <span>
              Under 1.5 <strong>{percent(1 - over)}</strong> · fair {fair(1 - over)}
            </span>
          </div>
          {scenario?.v2 && (
            <p className="fp-v2-comparison">
              V2 comparison · {scenario.v2.total.toFixed(2)} goals · Over 1.5 {percent(scenario.v2.over)}
            </p>
          )}
          {scenario && <MarketGap market={market} over={over} />}
        </div>
        <div>
          <h3>Goal distribution</h3>
          {(scenario?.goals ?? [zero, one, two, 1 - zero - one - two]).map((p, i) => (
            <div className="fp-probability" key={i}>
              <span>{i === 3 ? "3+" : i}</span>
              <i>
                <b style={{ width: percent(p) }} />
              </i>
              <span>{percent(p)}</span>
            </div>
          ))}
        </div>
        <div>
          <h3>Test different starters</h3>
          {(["away", "home"] as const).map((key) => {
            const net = forecast[key],
              club = sides[key];
            const confirmed = club.goalies.find((g) => g.id === net.confirmed);
            return (
              <label key={key}>
                {club.team.abbrev}
                <select
                  aria-label={club.team.abbrev + " projection goalie"}
                  value={picks[key]}
                  onChange={(e) => setPicks({ ...picks, [key]: e.target.value })}
                >
                  <option value="">{confirmed ? confirmed.name + " · confirmed" : "Recent rotation"}</option>
                  {confirmed && <option value="rotation">Recent rotation</option>}
                  {club.goalies
                    .filter((g) => g.id !== net.confirmed)
                    .map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                </select>
              </label>
            );
          })}
          {changed ? (
            <button onClick={() => setPicks({ away: "", home: "" })}>
              Reset to {forecast.total.toFixed(2)} goals
            </button>
          ) : (
            <p>Unconfirmed starters use the recent rotation.</p>
          )}
        </div>
      </section>
      {forecast.profiles && (
        <FormV2 profiles={forecast.profiles} keys={keys} clubs={[away.team.abbrev, home.team.abbrev]} />
      )}
    </>
  );
}
