import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import type { Game, SlateData } from "./types";

export const isLive = (game: Game) => ["LIVE", "CRIT"].includes(game.state);
export const isFinal = (game: Game) => ["OFF", "FINAL", "OVER"].includes(game.state);

type ScoreFeed = Pick<SlateData, "date" | "games" | "score_refresh_seconds" | "scores_stale" | "error">;

// Only the score feed updates in the background. Comparison data and odds stay in place.
export function useScores(slate: SlateData | null) {
  const [update, setUpdate] = useState<{ base: SlateData; feed: ScoreFeed } | null>(null);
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
          setUpdate({ base: slate, feed });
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
      away: { ...game.away, score: latest.away.score },
      home: { ...game.home, score: latest.home.score },
    };
  });
  return { games, stale: feed?.scores_stale ?? slate?.scores_stale };
}

export function ScoreStatus({ game }: { game: Game }) {
  const phase = game.period_type === "SO" ? "SO"
    : game.period_type === "OT" ? (game.period && game.period > 4 ? `${game.period - 3}OT` : "OT")
    : null;
  if (isFinal(game)) return <span className="status">Final{phase && `/${phase}`}</span>;
  const period = phase ?? (game.period ? `P${game.period}` : "");
  const clock = game.clock?.inIntermission ? "Intermission" : phase === "SO" ? "" : game.clock?.timeRemaining;
  return <span className="status live"><i aria-hidden="true" />{["Live", period, clock].filter(Boolean).join(" · ")}</span>;
}

export function ScoreLine({ game }: { game: Game }) {
  return (
    <span className="score-line" aria-live="polite" aria-atomic="true">
      <span>{game.away.abbrev}</span>
      <b>{game.away.score ?? "–"}</b>
      <span aria-hidden="true">–</span>
      <b>{game.home.score ?? "–"}</b>
      <span>{game.home.abbrev}</span>
    </span>
  );
}

export function GoalList({ game }: { game: Game }) {
  if (!game.goals?.length) {
    const scoreless = game.away.score === 0 && game.home.score === 0;
    return <div className="goal-list muted">{scoreless ? "No goals yet" : "Scoring summary unavailable"}</div>;
  }
  return (
    <ol className="goal-list" aria-label="Scoring summary">
      {game.goals.map((goal, index) => (
        <li key={index}>
          <span className="goal-team">{goal.team}</span>
          <span>
            <strong>{goal.scorer}</strong>
            {goal.assists && <span className="goal-assists"> {goal.assists.length ? `(${goal.assists.join(", ")})` : "(unassisted)"}</span>}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function Scoreboard({ games }: { games: Game[] }) {
  if (!games.length) return null;
  return (
    <section className="scoreboard" aria-label="Live and final scores">
      {games.map(game => (
        <details key={game.id} className="score-tile">
          <summary title="Show or hide goal scorers and assists">
            <ScoreLine game={game} />
            <ScoreStatus game={game} />
            <ChevronDown size={13} aria-hidden="true" />
          </summary>
          <GoalList game={game} />
        </details>
      ))}
    </section>
  );
}
