import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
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
  compact = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  compact?: boolean;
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
      className={"flag-dialog" + (compact ? " compact" : "")}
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

function Badge({ signal }: { signal: TeamSignal }) {
  const Icon = icons.get(signal.id) ?? Flag;
  return (
    <>
      <Icon size={11} aria-hidden="true" />
      {signal.team}
    </>
  );
}

export function CardHeader({ game, signals }: { game: Game; signals: TeamSignal[] }) {
  const matchup = game.away.abbrev + " @ " + game.home.abbrev;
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
      {!warning && <CardSignals matchup={matchup} signals={signals} />}
      <ArrowRight size={16} className="card-arrow" />
    </div>
  );
}

function CardSignals({ signals, matchup }: { signals: TeamSignal[]; matchup: string }) {
  const id = useId();
  if (!signals.length) return null;
  const visible = signals.length > 3 ? signals.slice(0, 2) : signals;
  const extra = signals.length - visible.length;
  return (
    <span className="card-signals">
      {visible.map((signal, index) => {
        const tooltipId = `${id}-${index}`;
        return (
          <span className={`signal-flag signal-${signal.id}`} key={`${signal.team}-${signal.id}`}>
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
              <Badge signal={signal} />
            </span>
            <span className="signal-tooltip" id={tooltipId} role="tooltip">
              <strong aria-hidden="true">
                {signal.team} · {signal.label}
              </strong>
              {signal.detail}
            </span>
          </span>
        );
      })}
      {extra > 0 && <MoreFlags signals={signals} matchup={matchup} extra={extra} />}
    </span>
  );
}

function FlagList({ signals }: { signals: TeamSignal[] }) {
  return (
    <div className="flag-list">
      {signals.map((signal) => (
        <div key={signal.team + signal.id}>
          <span className={`signal-icon signal-${signal.id}`}>
            <Badge signal={signal} />
          </span>
          <div>
            <strong>{signal.label}</strong>
            <p>{signal.detail}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

function MoreFlags({ signals, matchup, extra }: { signals: TeamSignal[]; matchup: string; extra: number }) {
  const id = useId();
  const trigger = useRef<HTMLSpanElement>(null);
  const preview = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<"preview" | "dialog" | null>(null);
  const hidePreview = () => setView((current) => current === "preview" ? null : current);

  useLayoutEffect(() => {
    if (view !== "preview") return;
    const panel = preview.current!;
    const position = () => {
      const rect = trigger.current!.getBoundingClientRect();
      const below = window.innerHeight - rect.bottom;
      const above = rect.top > below && below < panel.scrollHeight + 12;
      const left = Math.min(rect.right - panel.offsetWidth, window.innerWidth - panel.offsetWidth - 12);
      panel.style.left = Math.max(12, left) + "px";
      panel.style.top = above ? "auto" : rect.bottom + "px";
      panel.style.bottom = above ? window.innerHeight - rect.top + "px" : "auto";
      panel.style.maxHeight = (above ? rect.top : below) - 12 + "px";
      panel.classList.toggle("above", above);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") hidePreview();
    };
    position();
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position);
    document.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position);
      document.removeEventListener("keydown", escape);
    };
  }, [view]);

  return (
    <span
      className="signal-flag"
      onPointerEnter={(e) => {
        if (e.pointerType !== "touch" && !view) setView("preview");
      }}
      onPointerLeave={hidePreview}
    >
      <span
        ref={trigger}
        role="button"
        tabIndex={0}
        className="signal-icon signal-more"
        aria-label={`Show all ${signals.length} flags for ${matchup}`}
        aria-describedby={view === "preview" ? id : undefined}
        aria-haspopup="dialog"
        onFocus={(e) => {
          if (e.currentTarget.matches(":focus-visible") && !view) setView("preview");
        }}
        onBlur={hidePreview}
        onClick={(e) => {
          e.preventDefault();
          e.currentTarget.focus();
          setView("dialog");
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setView("dialog");
          }
        }}
      >
        +{extra}
      </span>
      {view === "preview" && createPortal(
        <div ref={preview} className="flag-preview" id={id} role="tooltip"
          onClick={(e) => e.stopPropagation()}>
          <div className="flag-preview-panel">
            <header>{matchup} · {signals.length} flags</header>
            <FlagList signals={signals} />
          </div>
        </div>,
        document.body,
      )}
      {view === "dialog" && (
        <Modal title={matchup + " · Matchup flags"} close={() => setView(null)} compact>
          <FlagList signals={signals} />
        </Modal>
      )}
    </span>
  );
}
