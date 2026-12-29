import { useEffect, useState } from "react";
import { TeamLogo } from "./TeamLogo";
import type { Game, SlateData } from "./types";

export const isLive = (game: Game) => ["LIVE", "CRIT"].includes(game.state);
export const isFinal = (game: Game) => ["OFF", "FINAL", "OVER"].includes(game.state);

type ScoreFeed = Pick<SlateData, "date" | "games" | "score_refresh_seconds" | "scores_stale" | "error">;

// Only the score feed updates in the background. Comparison data and odds stay in place.
export function useScores(slate: ScoreFeed | null) {
  const [update, setUpdate] = useState<{ base: ScoreFeed; feed: ScoreFeed } | null>(null);
  useEffect(() => {
    if (!slate?.score_refresh_seconds) return;
    const controller = new AbortController();
    let delay = slate.score_refresh_seconds;
    let timer: ReturnType<typeof setTimeout>;
    let running = false;
    const schedule = () => {
      if (delay && !document.hidden && !controller.signal.aborted)
        timer = setTimeout(load, delay * 1000);
    };
    const load = async () => {
      if (running || document.hidden || controller.signal.aborted) return;
      running = true;
      try {
        const response = await fetch(`/api/scores?date=${slate.date}`, { signal: controller.signal });
        if (!response.ok) throw new Error();
        const feed: ScoreFeed = await response.json();
        if (feed.date !== slate.date || feed.error || feed.scores_stale || !Array.isArray(feed.games))
          throw new Error();
        if (!controller.signal.aborted) {
          setUpdate(prev => {
            const previousGames = new Map((prev?.base === slate ? prev.feed : slate).games.map(g => [g.id, g]));
            const games = feed.games.map(game => {
              const previous = previousGames.get(game.id);
              return (isLive(game) || isFinal(game)) && !game.first_period_result && previous?.first_period_result
                ? { ...game, first_period_result: previous.first_period_result }
                : game;
            });
            return { base: slate, feed: { ...feed, games } };
          });
          delay = feed.score_refresh_seconds ?? 0;
        }
      } catch {
        if (!controller.signal.aborted)
          setUpdate(prev => ({ base: slate, feed: { ...(prev?.base === slate ? prev.feed : slate), scores_stale: true } }));
      } finally {
        running = false;
        schedule();
      }
    };
    const onVisibility = () => {
      clearTimeout(timer);
      if (!document.hidden && delay) void load();
    };
    schedule();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [slate]);

  const feed = update?.base === slate ? update.feed : null;
  const scores = new Map(feed?.games.map(g => [g.id, g]));
  const games = (slate?.games ?? []).map(game => {
    const latest = scores.get(game.id);
    if (!latest) return game;
    return {
      ...game, state: latest.state, schedule_state: latest.schedule_state, start: latest.start,
      period: latest.period, period_type: latest.period_type, clock: latest.clock, goals: latest.goals,
      first_period_result: latest.first_period_result,
      away: { ...game.away, score: latest.away.score },
      home: { ...game.home, score: latest.home.score },
    };
  });
  return { games, stale: feed?.scores_stale ?? slate?.scores_stale };
}

export function ScoreStatus({ game, compact = false }: { game: Game; compact?: boolean }) {
  const phase = game.period_type === "SO" ? "SO"
    : game.period_type === "OT" ? (game.period && game.period > 4 ? `${game.period - 3}OT` : "OT")
    : null;
  if (isFinal(game)) return <span className="status">Final{phase && `/${phase}`}</span>;
  const period = phase ?? (game.period ? `P${game.period}` : "");
  if (compact && game.clock?.inIntermission) {
    return (
      <span className="status live">
        <span>{period && `${period} · `}<abbr title="Intermission">INT</abbr></span>
      </span>
    );
  }
  const clock = game.clock?.inIntermission ? "Intermission" : phase === "SO" ? "" : game.clock?.timeRemaining;
  const timing = [period, clock].filter(Boolean).join(" · ");
  if (compact) return <span className="status live">{timing || "Live"}</span>;
  return <span className="status live"><i aria-hidden="true" />{["Live", timing].filter(Boolean).join(" · ")}</span>;
}

export function ScoreLine({ game, logos = false }: { game: Game; logos?: boolean }) {
  return (
    <span className="score-line" aria-live="polite" aria-atomic="true">
      {logos ? <TeamLogo team={game.away} alt={game.away.name || game.away.abbrev} /> : <span>{game.away.abbrev}</span>}
      <b>{game.away.score ?? "–"}</b>
      <span aria-hidden="true">–</span>
      <b>{game.home.score ?? "–"}</b>
      {logos ? <TeamLogo team={game.home} alt={game.home.name || game.home.abbrev} /> : <span>{game.home.abbrev}</span>}
    </span>
  );
}

function countedName(totals: Map<string, number>, team: string, name: string, id?: number | string | null) {
  const key = `${team}:${id ?? name}`;
  const count = (totals.get(key) ?? 0) + 1;
  totals.set(key, count);
  return count > 1 ? `${name} (${count})` : name;
}

export function GoalList({ game }: { game: Game }) {
  if (!game.goals?.length) {
    const scoreless = game.away.score === 0 && game.home.score === 0;
    return <div className="goal-list muted">{scoreless ? "No goals yet" : "Scoring summary unavailable"}</div>;
  }
  const teams = [game.away, game.home];
  const goalCounts = new Map<string, number>();
  const assistCounts = new Map<string, number>();
  return (
    <ol className="goal-list" aria-label="Scoring summary">
      {game.goals.map((goal, index) => {
        const team = teams.find(side => side.abbrev === goal.team);
        return (
          <li key={index}>
            {team ? <TeamLogo key={team.abbrev} team={team} alt={team.name || team.abbrev} /> : <span>{goal.team}</span>}
            <span>
              <strong>{countedName(goalCounts, goal.team, goal.scorer, goal.scorer_id)}</strong>
              {goal.assists && (
                <span className="goal-assists">
                  {" "}({goal.assists.length
                    ? goal.assists.map((name, i) => countedName(assistCounts, goal.team, name, goal.assist_ids?.[i])).join(", ")
                    : "unassisted"})
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function Scoreboard({ games }: { games: Game[] }) {
  if (!games.length) return null;
  return (
    <section className="scoreboard" aria-label="Live and final scores" tabIndex={0}>
      {games.map(game => (
        <div key={game.id} className="score-tile">
          <ScoreLine game={game} logos />
          <ScoreStatus game={game} compact />
        </div>
      ))}
    </section>
  );
}
