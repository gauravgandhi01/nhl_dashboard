import React, { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { todayEt, formatTimestamp } from "./dates";

type Budget = { key_count: number; known_keys: number; remaining: number; spent_today: number; daily_budget: number;
  provider_used?: number;
  plan?: { mode?: string; warning?: string; last_error?: string; capacity: number; projected: number; next: Record<string, number>;
    scheduled_today: number; ceilings: Record<string, number>; unattributed: number };
  feeds?: Record<string, number>;
  buckets?: Record<string, number>;
  memory?: { state: string; peak_mb: number; current_mb: number | null; limit_mb: number; deferred: number; recoveries: number };
};

function Monitor({ budget }: { budget: Budget }) {
  const { plan, feeds, memory, buckets } = budget;
  return <div className="odds-monitor">
    {plan?.warning && <p className="warning">{plan.warning}</p>}
    {plan?.last_error && <p className="warning">Last request error · {plan.last_error}</p>}
    {plan?.mode === "fallback" && <p className="warning">Incomplete forecast or balances. Conservative limits active.</p>}
    {plan?.mode === "adaptive" && <>
      <p>Monthly usage <strong>{budget.provider_used} / {plan.capacity}</strong> · Projected {plan.projected}
        <br />Scheduled today {plan.scheduled_today} credits (UTC)</p>
      {Object.entries(plan.ceilings).map(([name, limit]) =>
        <div key={name}><span>{name}</span><span>{buckets?.[name] || 0} / {limit} · {Math.max(0, limit - (buckets?.[name] || 0))} left</span></div>)}
      {!!plan.unattributed && <p>{plan.unattributed} provider credits outside this ledger</p>}
      <p>Feed usage and next planned refresh</p>
      {["moneylines", "first-period", "props", "futures"].map(name =>
        <div key={name}><span>{name}</span><span>{feeds?.[name] || 0} · {plan.next[name]
          ? formatTimestamp(new Date(plan.next[name]*1000).toISOString()) : "No pending slot"}</span></div>)}
    </>}
    {memory && <p className={memory.state === "normal" ? "muted" : "warning"}>
      Memory {memory.current_mb == null ? "unavailable" : Math.round(memory.current_mb) + " MB"} · Peak {Math.round(memory.peak_mb)} / {memory.limit_mb} MB
      <br />{memory.state} · {memory.deferred} deferrals · {memory.recoveries} recoveries
    </p>}
  </div>;
}

// Deliberately absent from navigation. The backend always requires authentication.
export function OddsAdmin() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const [token, setToken] = useState("");
  const [feed, setFeed] = useState("moneylines");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [budget, setBudget] = useState<Budget | null>(null);
  const [params] = useSearchParams();
  const date = params.get("date") || todayEt();
  const close = () => { setOpen(false); setToken(""); setMessage(""); setBudget(null); };
  useEffect(() => { if (open) dialog.current?.showModal(); }, [open]);
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if (event.altKey && event.shiftKey && event.code === "KeyO") {
        event.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, []);
  const request = async (refresh: boolean) => {
    setBusy(true); setMessage("");
    try {
      const query = new URLSearchParams({ date, feed });
      const response = await fetch(`/api/admin/odds/${refresh ? `refresh?${query}` : "budget"}`, {
        method: refresh ? "POST" : "GET",
        headers: { Authorization: `Bearer ${token}` },
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Odds request failed");
      setBudget(refresh ? body.budget : body);
      if (refresh) {
        const errors = new Set<string>();
        for (const [key, result] of Object.entries(body) as [string, any][]) {
          if (key === "budget") continue;
          if (result.error) errors.add(result.error);
          for (const game of Object.values(result.games || {}) as any[]) {
            if (game.error) errors.add(game.error);
          }
        }
        setMessage(errors.size ? [...errors].join("; ") : "Refresh checked. Recent cache and cooldowns still apply. Reload the page to view updated odds.");
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Odds request failed");
    } finally { setBusy(false); }
  };
  if (!open) return null;
  return <dialog ref={dialog} className="odds-admin" aria-labelledby="odds-admin-title" onCancel={close}>
    <h2 id="odds-admin-title">Odds refresh</h2>
    <p>{date} · Uses API credits. Repeated refreshes are limited.</p>
    <label>Admin token <input autoFocus type="password" autoComplete="off" value={token} onChange={e => setToken(e.target.value)} /></label>
    <label>Feed <select aria-label="Feed" value={feed} onChange={e => setFeed(e.target.value)}>
      <option value="moneylines">Moneylines + totals</option>
      <option value="props">Player props (slate)</option>
      <option value="first-period">First-period odds</option>
      <option value="all">All three feeds</option>
    </select></label>
    <div className="refresh-actions">
      <button className="refresh-button" disabled={busy || !token} onClick={() => void request(false)}>Check budget</button>
      <button className="refresh-button" disabled={busy || !token} onClick={() => void request(true)}>{busy ? "Working…" : "Refresh odds"}</button>
      <button className="refresh-button" disabled={busy} onClick={close}>Close</button>
    </div>
    {budget && <p>{budget.known_keys}/{budget.key_count} keys checked · {budget.remaining} known credits remaining · {budget.spent_today}/{budget.daily_budget} credits used today (UTC)</p>}
    {budget && <Monitor budget={budget} />}
    {message && <p role="status">{message}</p>}
  </dialog>;
}
