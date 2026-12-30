import { Sportsbook } from "./Sportsbook";
import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  Info,
  Layers,
  Ticket as TicketIcon,
  TriangleAlert,
  Trophy,
  Wallet,
  X,
} from "lucide-react";
import { ScoreLine, ScoreStatus, isFinal, isLive } from "./SlateScores";
import { TeamLogo } from "./TeamLogo";
import {
  cash,
  matchLabel,
  price,
  type Ledger,
  type Leg,
  type Ticket,
} from "./betStats";
import { formatDate, formatGameTime, todayEt } from "./dates";
import type { Game } from "./types";

export type LiveData = {
  games: Record<number, Game>;
  updates: Record<string, string>;
  stale: boolean;
  seconds: number;
};

type Entry = { leg: Leg; ticket: Ticket };

function groupGames(tickets: Ticket[], board?: LiveData) {
  const groups = new Map<number, Map<string, Entry[]>>();
  for (const ticket of tickets) {
    if (ticket.result) continue;
    for (const leg of ticket.legs) {
      if (leg.resolution === "void") continue;
      const id = leg.resolution === "standalone" ? -1 : leg.game?.id || 0;
      if (!groups.has(id)) groups.set(id, new Map());
      const picks = groups.get(id)!;
      // Only combine known, identical props. A surname alone can refer to different players.
      const key =
        id > 0 && leg.pid && !leg.issue
          ? [leg.pid, leg.label, ticket.kind].join(":")
          : leg.id;
      if (!picks.has(key)) picks.set(key, []);
      picks.get(key)!.push({ leg, ticket });
    }
  }
  const priority = (id: number) => {
    const game = board?.games[id];
    if (!game) return 3;
    return isLive(game) ? 0 : isFinal(game) ? 2 : 1;
  };
  return [...groups].sort(
    ([a, left], [b, right]) =>
      priority(a) - priority(b) ||
      (priority(a) === 1 ? 0 : right.size - left.size) ||
      (board?.games[a]?.start || "").localeCompare(
        board?.games[b]?.start || "",
      ),
  );
}

function Matchup({ game }: { game: Game }) {
  const started = isLive(game) || isFinal(game);
  return (
    <>
      <strong>
        {game.away.abbrev}
        {started ? (
          <ScoreLine game={game} logos />
        ) : (
          <>
            <TeamLogo team={game.away} />
            <span className="b-at">@</span>
            <TeamLogo team={game.home} />
          </>
        )}
        {game.home.abbrev}
      </strong>
      {started ? (
        <ScoreStatus game={game} compact />
      ) : (
        <small>
          <Clock3 size={13} aria-hidden />{" "}
          {game.date !== todayEt() && formatDate(game.date) + " · "}
          {formatGameTime(game.start)} ET
        </small>
      )}
    </>
  );
}

function Pick({ leg, ticket }: Entry) {
  if (leg.resolution || leg.market === "Other")
    return <span>{ticket.legs.length === 1 ? ticket.pick : leg.raw}</span>;
  const subject = leg.player || leg.name || leg.team || leg.teams.join("/");
  if (leg.game && (leg.market === "Game total" || leg.market === "1P total")) {
    return (
      <span>
        {leg.market} <em>{leg.label.slice(leg.market.length)}</em>
      </span>
    );
  }
  if (leg.market === "Puck line") return <span>{leg.raw}</span>;
  const stat = leg.label
    .replace(/^Points/, "PTS")
    .replace(/^Shots/, "SOG")
    .replace(/^Assists/, "AST");
  return (
    <span>
      {subject} <em>{stat}</em>
    </span>
  );
}

function Progress({ text, odds }: { text: string; odds: number | null }) {
  // Only abbreviate the numeric over/goal format. Keep all other market updates verbatim.
  const progress = /^(\d+) \/ (\d+) · (Reached|Short|Needs \d+|On line)$/.exec(
    text,
  );
  if (progress) {
    const [, value, target, status] = progress;
    const hit = status === "Reached",
      miss = status === "Short";
    return (
      <span
        className={
          "b-progress " + (hit ? "b-positive" : miss ? "b-negative" : "")
        }
        title={text}
      >
        <span className="b-sr">{text}</span>
        <span aria-hidden="true">
          {value}
          <span className="b-denom">/{target}</span>
        </span>
        {hit ? (
          <Check size={16} strokeWidth={3} aria-hidden />
        ) : miss ? (
          <X size={15} strokeWidth={2.6} aria-hidden />
        ) : status === "On line" ? (
          <span>On line</span>
        ) : (
          <span className="b-meter" aria-hidden>
            <i
              style={{ width: (100 * Number(value)) / Number(target) + "%" }}
            />
          </span>
        )}
      </span>
    );
  }
  if (text === "Upcoming")
    return (
      <span className="b-progress b-odds" title="Upcoming · ticket odds">
        <span className="b-sr">Upcoming · odds </span>
        {price(odds)}
      </span>
    );
  return <span className="b-other">{text}</span>;
}

function Selection({ entries, board }: { entries: Entry[]; board?: LiveData }) {
  const { leg, ticket } = entries[0];
  const books = [...new Set(entries.map((entry) => entry.ticket.book))];
  const kind =
    ticket.kind === "Parlay"
      ? "PAR"
      : ticket.kind === "Round Robin"
        ? "RR"
        : "";
  const update =
    leg.resolution === "standalone"
      ? "Awaiting grade"
      : board?.updates[leg.id] || leg.issue || "Checking…";
  return (
    <details className="b-leg">
      <summary>
        <span className="b-caption">
          <span className="b-market">
            <Pick leg={leg} ticket={ticket} />
            {kind && (
              <span
                className={"b-kind " + (kind === "RR" ? "b-rr" : "")}
                title={ticket.kind}
              >
                {kind}
              </span>
            )}
            {entries.length > 1 && (
              <span className="b-stack" title={entries.length + " tickets"}>
                <Layers size={12} aria-hidden />
                {entries.length}
                <span className="b-sr"> tickets</span>
              </span>
            )}
          </span>
          <span className="b-book-space">
            {books.length <= 2 && (
              <span>
                {books.map((book) => (
                  <Sportsbook iconOnly key={book} name={book} />
                ))}
              </span>
            )}
          </span>
        </span>
        {leg.issue ? (
          <span className="b-other b-warn">{leg.issue}</span>
        ) : (
          <Progress
            text={update}
            odds={
              entries.every((e) => e.ticket.odds === ticket.odds)
                ? ticket.odds
                : null
            }
          />
        )}
        <ChevronRight size={14} aria-hidden />
      </summary>
      <div className="b-slips">
        {!leg.issue && update !== "Upcoming" && <small>{update}</small>}
        {entries.map(({ leg: l, ticket: t }) => (
          <div key={l.id}>
            <strong>
              <Sportsbook name={t.book} /> · {price(t.odds)}
            </strong>{" "}
            · {cash(t.risk)} risk · {cash(t.win)} to win
            {kind && (
              <small>
                {t.kind} · {t.legs.filter((x) => x.game).length}/
                {t.legs.filter((x) => x.resolution !== "void").length} matched
              </small>
            )}
            <small>{t.pick}</small>
          </div>
        ))}
      </div>
    </details>
  );
}

export function Live({ data, board }: { data: Ledger; board?: LiveData }) {
  const [info, setInfo] = useState(false);
  const s = data.totals;
  const games = groupGames(data.tickets, board);
  return (
    <section className="b-live" aria-label="Open tickets">
      <div className="b-row b-live-head">
        <h2>
          <TicketIcon size={18} aria-hidden /> Open tickets · {s.opened}
          <button
            aria-label="How live tracking works"
            aria-expanded={info}
            onClick={() => setInfo(!info)}
          >
            <Info size={15} />
          </button>
        </h2>
        <div className="b-stakes">
          <span>
            <Wallet size={15} aria-hidden />
            Risk <b>{cash(s.exposure)}</b>
          </span>
          <span>
            <Trophy size={15} aria-hidden />
            To win <b className="b-positive">{cash(s.possible)}</b>
          </span>
        </div>
      </div>
      {info && (
        <p>
          Live stats are provisional. The sheet grades each ticket. Risk counts
          once per ticket, even across games. Expand a pick for ticket details.
        </p>
      )}
      {!s.opened ? (
        <p>No open wagers.</p>
      ) : (
        <>
          {board?.stale && (
            <p className="b-warn" role="status">
              <TriangleAlert size={14} aria-hidden /> Live stats delayed
            </p>
          )}
          <div className="b-games">
            {games.map(([id, picks]) => {
              const game = board?.games[id];
              const match = [...picks.values()][0][0].leg.game;
              return (
                <article key={id}>
                  <div className="b-match">
                    {game ? (
                      <Matchup game={game} />
                    ) : id === 0 ? (
                      <>
                        <strong className="b-warn">
                          <CircleHelp size={15} aria-hidden /> Unmatched
                        </strong>
                        <Link to="/bets?view=review">
                          Review <ChevronRight size={14} aria-hidden />
                        </Link>
                      </>
                    ) : (
                      <strong>
                        {match && id !== -1
                          ? matchLabel(match)
                          : "Standalone tickets"}
                      </strong>
                    )}
                  </div>
                  {[...picks].map(([key, entries]) => (
                    <Selection key={key} entries={entries} board={board} />
                  ))}
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
