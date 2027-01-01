import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronDown, ClockAlert, RefreshCw } from "lucide-react";

type Action = {
  ariaLabel?: string;
  description: string;
  busy?: boolean;
  onClick: () => void;
};

export function RefreshButton({
  label, ariaLabel, description, detail, busy = false, disabled = false, onClick,
}: Action & { label: string; detail?: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      className="refresh-button"
      aria-label={ariaLabel || `Refresh ${label.toLowerCase()}`}
      aria-busy={busy}
      title={description}
      disabled={busy || disabled}
      onClick={onClick}
    >
      {label}
      {detail && <small>{detail}</small>}
    </button>
  );
}

export function RefreshMenu({ stats, goalieDate, staleOdds, className = "", children }: {
  stats?: Action & { label?: string };
  goalieDate?: string;
  staleOdds?: string;
  className?: string;
  children?: ReactNode;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  const [notice, setNotice] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!open) return;
    const outside = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [open]);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 5000);
    return () => clearTimeout(timer);
  }, [notice]);

  function close() {
    setOpen(false);
    toggle.current?.focus();
  }

  async function refreshGoalies() {
    if (!goalieDate || !stats || checking) return;
    const controller = new AbortController();
    request.current = controller;
    setChecking(true);
    setNotice("");
    try {
      const response = await fetch(`/api/starting-goalies/refresh?date=${goalieDate}`, {
        method: "POST", signal: controller.signal,
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (controller.signal.aborted) return;
      const uploaded = result.mode === "uploaded";
      if (result.status !== "available") {
        if (uploaded) {
          setNotice("No current Daily Faceoff upload for this date.");
          stats.onClick(); // Clear any confirmations that expired since page load.
        } else {
          setNotice(result.status === "stale"
            ? "Daily Faceoff unavailable. Keeping the last goalie report."
            : "Daily Faceoff unavailable. Try again later.");
        }
        return;
      }
      setNotice(uploaded ? "Loaded the latest Daily Faceoff upload." : "Starting goalies checked with Daily Faceoff.");
      stats.onClick();
    } catch {
      if (!controller.signal.aborted) setNotice("Couldn’t refresh starting goalies. Try again later.");
    } finally {
      if (!controller.signal.aborted) setChecking(false);
    }
  }

  return (
    <div className={`refresh-actions ${className}`} role="group" aria-label="Refresh data" ref={root}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.preventDefault();
          close();
        }
      }}>
      {staleOdds && (
        <span className="help stale-odds" role="img" aria-label={staleOdds} tabIndex={0}>
          <ClockAlert size={14} aria-hidden="true" />
          <span role="tooltip">{staleOdds}</span>
        </span>
      )}
      <button type="button" className="refresh-button refresh-trigger" ref={toggle}
        aria-controls={id} aria-expanded={open} onClick={() => setOpen(!open)}>
        <RefreshCw size={13} aria-hidden="true" />
        Refresh
        <ChevronDown size={12} aria-hidden="true" />
      </button>
      <div className="refresh-options" id={id} hidden={!open}
        onClick={(event) => { if ((event.target as Element).closest("button")) close(); }}>
        {stats && <RefreshButton label="Stats" {...stats} disabled={checking} />}
        {goalieDate && stats && (
          <RefreshButton label="Starting goalies" detail="Daily Faceoff"
            ariaLabel="Refresh starting goalies from Daily Faceoff"
            description="Check the Daily Faceoff goalie report for this date. No odds credits."
            busy={checking} disabled={stats.busy} onClick={refreshGoalies} />
        )}
        {children}
      </div>
      {notice && <span className="refresh-notice" role="status">{notice}</span>}
    </div>
  );
}
