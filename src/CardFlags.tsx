import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  ArrowRight,
  BatteryCharging,
  CalendarRange,
  CalendarDays,
  Clock3,
  DollarSign,
  Flag,
  Flame,
  House,
  Plane,
  ShieldAlert,
  SlidersHorizontal,
  Snowflake,
  TrendingDown,
  TrendingUp,
  X,
  ChartNoAxesCombined,
  ChartNoAxesColumnDecreasing,
} from "lucide-react";
import {
  flagSettings,
  parameters,
  rules,
  type FlagSettings,
  type Parameter,
  type Rule,
  type TeamSignal,
} from "./matchupFlags";
import type { Game } from "./types";
import { formatGameTime } from "./dates";
import { isFinal, isLive, ScoreStatus } from "./SlateScores";
import "./cardFlags.css";

const storageKey = "nhl.matchup-flags.v1";

export function useFlagSettings() {
  const [settings, setSettings] = useState(() => {
    try {
      return flagSettings(JSON.parse(localStorage.getItem(storageKey) || "{}"));
    } catch {
      return flagSettings();
    }
  });
  const [temporary, setTemporary] = useState(false);
  const [editing, setEditing] = useState(false);
  const controls = (
    <>
      <button
        type="button"
        className="flag-settings-button"
        aria-label="Flag settings"
        title="Configure matchup flags"
        onClick={() => setEditing(true)}
      >
        <SlidersHorizontal size={13} />
        <span>Flags</span>
      </button>
      {temporary && <small>Session only</small>}
      {editing && (
        <Settings
          initial={settings}
          close={() => setEditing(false)}
          apply={(value) => {
            setSettings(value);
            try {
              localStorage.setItem(storageKey, JSON.stringify(value));
              setTemporary(false);
            } catch {
              setTemporary(true);
            }
            setEditing(false);
          }}
        />
      )}
    </>
  );
  return { settings, controls };
}

function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return createPortal(
    <dialog
      className="flag-dialog"
      ref={ref}
      aria-labelledby={id}
      onCancel={close}
      onClick={(event) => {
        event.stopPropagation();
        if (event.target === ref.current) close();
      }}
    >
      <header>
        <h2 id={id}>{title}</h2>
        <button type="button" aria-label="Close" onClick={close}>
          <X size={17} />
        </button>
      </header>
      {children}
    </dialog>,
    document.body,
  );
}

function Settings({
  initial,
  close,
  apply,
}: {
  initial: FlagSettings;
  close: () => void;
  apply: (value: FlagSettings) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const field = (key: Parameter) => {
    const [label, , min, max] = parameters[key];
    return (
      <label className="flag-input">
        {label}
        <input
          type="number"
          aria-label={label}
          value={Number.isFinite(draft[key]) ? draft[key] : ""}
          min={min}
          max={max}
          step={1}
          required
          onChange={(e) => setDraft({ ...draft, [key]: e.currentTarget.valueAsNumber })}
        />
      </label>
    );
  };
  const rule = (key: Rule, content?: ReactNode) => (
    <div className="flag-rule">
      <label className="flag-toggle">
        <input
          type="checkbox"
          checked={draft.enabled[key]}
          onChange={(e) => setDraft({ ...draft, enabled: { ...draft.enabled, [key]: e.target.checked } })}
        />
        {rules[key]}
      </label>
      {content && <fieldset disabled={!draft.enabled[key]}>{content}</fieldset>}
    </div>
  );
  return (
    <Modal title="Flag settings" close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          apply(flagSettings(draft));
        }}
      >
        <div className="flag-options">
          <p>
            These settings apply to both slates in this browser. Trends use completed regular-season games
            before the matchup.
          </p>
          <div className="flag-columns">
            <section>
              <h3>Regression & form</h3>
              <div className="flag-windows">
                {field("window")}
                {field("baseline")}
              </div>
              {rule(
                "mismatch",
                <>
                  <div className="flag-windows">
                    {field("xg")}
                    {field("wins")}
                  </div>
                  <p>
                    Also flags the reverse split
                    {Number.isFinite(draft.xg) && Number.isFinite(draft.wins)
                      ? ` at ≤${100 - draft.xg}% xGF and ≥${100 - draft.wins}% wins`
                      : ""}
                    .
                  </p>
                </>,
              )}
              {rule("shooting", field("shooting"))}
              {rule("change", field("change"))}
              <p>
                Gaps compare the recent games with all earlier games, in percentage points (pp). xGF% is the
                share of expected goals at 5v5.
              </p>
            </section>
            <section>
              <h3>Schedule & rest</h3>
              {rule("rest", field("rest"))}
              {rule("three", field("three"))}
              {rule("four", field("four"))}
              {rule("trip", field("trip"))}
              {rule("returning", field("returning"))}
              {rule("overtime")}
              <p>Schedule counts include the selected game. Overtime includes shootouts.</p>
            </section>
          </div>
        </div>
        <footer>
          <button type="button" onClick={() => setDraft(flagSettings())}>
            Reset defaults
          </button>
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button type="submit">Apply flags</button>
        </footer>
      </form>
    </Modal>
  );
}

const icons = new Map([
  ["back_to_back", CalendarRange],
  ["inexperienced_goalie", ShieldAlert],
  ["losing_streak", TrendingDown],
  ["moneyline_move", DollarSign],
  ["rest", BatteryCharging],
  ["busy", CalendarDays],
  ["overtime", Clock3],
  ["trip", Plane],
  ["returning", House],
  ["hot", Flame],
  ["cold", Snowflake],
  ["improving", TrendingUp],
  ["declining", TrendingDown],
  ["lagging", ChartNoAxesCombined],
  ["leading", ChartNoAxesColumnDecreasing],
]);

export function CardHeader({ game, signals, alignToLogos = false }: {
  game: Game;
  signals: TeamSignal[];
  alignToLogos?: boolean;
}) {
  const matchup = game.away.abbrev + " @ " + game.home.abbrev;
  if (alignToLogos) {
    const upcoming = game.state === "FUT" || game.state === "PRE";
    const start = upcoming ? formatGameTime(game.start) : null;
    return (
      <div className="game-time main-card-flags">
        {upcoming && (
          <time className="puck-drop" dateTime={start ? game.start : undefined} title="Scheduled puck drop">
            {start ? <>{start} <span className="muted">ET</span></> : "TBD"}
          </time>
        )}
        <CardSignals signals={signals} awayTeam={game.away.abbrev} />
      </div>
    );
  }
  const warning =
    game.schedule_state === "PPD"
      ? "Postponed"
      : ["CNCL", "CANCELED", "CANCELLED"].includes(game.schedule_state)
        ? "Canceled"
        : null;
  return (
    <div className="game-time">
      {warning ? (
        <span className="status warning">{warning}</span>
      ) : isLive(game) || isFinal(game) ? (
        <ScoreStatus game={game} />
      ) : (
        <span className="status">{matchup}</span>
      )}
      {!warning && <CardSignals signals={signals} />}
      <ArrowRight size={16} className="card-arrow" />
    </div>
  );
}

function SignalIcon({ signal, showTeam }: { signal: TeamSignal; showTeam: boolean }) {
  const tooltipId = useId();
  const Icon = icons.get(signal.id) ?? Flag;
  return (
    <span className={`signal-flag signal-${signal.id}`}>
      <span
        className="signal-icon"
        role="img"
        tabIndex={0}
        aria-label={`${signal.team} · ${signal.label}`}
        aria-describedby={tooltipId}
        onClick={(event) => {
          event.preventDefault();
          event.currentTarget.focus();
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") event.preventDefault();
          if (event.key === "Escape") event.currentTarget.blur();
        }}
      >
        <Icon size={showTeam ? 11 : 13} aria-hidden="true" />
        {showTeam && signal.team}
      </span>
      <span className="signal-tooltip" id={tooltipId} role="tooltip">
        <strong aria-hidden="true">{signal.team} · {signal.label}</strong>
        {signal.detail}
      </span>
    </span>
  );
}

function CardSignals({ signals, awayTeam }: { signals: TeamSignal[]; awayTeam?: string }) {
  if (!signals.length) return null;
  const icon = (signal: TeamSignal) => (
    <SignalIcon key={`${signal.team}-${signal.id}`} signal={signal} showTeam={!awayTeam} />
  );
  if (!awayTeam) return <span className="card-signals">{signals.map(icon)}</span>;

  return (
    <span className="card-signals">
      <span className="away-flags">{signals.filter((s) => s.team === awayTeam).map(icon)}</span>
      <span className="home-flags">{signals.filter((s) => s.team !== awayTeam).map(icon)}</span>
    </span>
  );
}
