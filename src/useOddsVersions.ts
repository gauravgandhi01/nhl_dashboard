import { useEffect, useRef } from "react";
import { todayEt } from "./dates";

export type OddsStamp = { fetched: number | null; attempted: number; failed: boolean; stale: boolean };
type Feed = "moneylines" | "first-period" | "props";
type Versions = {
  moneylines: OddsStamp | null;
  "first-period": Record<string, OddsStamp>;
  props: Record<string, OddsStamp>;
};

// Only the small version document is polled. A failed read keeps the old version
// so the next tick retries without dropping the prices already on screen.
export function useOddsVersions(
  date: string,
  feed: Feed,
  enabled: boolean,
  changed: (ids: string[], signal: AbortSignal) => Promise<void>,
  gameId?: number,
) {
  const callback = useRef(changed);
  callback.current = changed;
  useEffect(() => {
    if (!enabled || date !== todayEt()) return;
    let previous: Record<string, OddsStamp | null> | undefined;
    let running = false;
    const controller = new AbortController();
    const { signal } = controller;
    async function check() {
      if (document.hidden || running || signal.aborted || date !== todayEt()) return;
      running = true;
      try {
        const response = await fetch("/api/odds/versions?date=" + date, { signal, cache: "no-store" });
        if (!response.ok) return;
        const versions: Versions = await response.json();
        const current: Record<string, OddsStamp | null> = feed === "moneylines" ? { "0": versions.moneylines } : versions[feed];
        if (!current || signal.aborted) return;
        if (previous) {
          const ids = Object.keys(current).filter(id =>
            (gameId === undefined || String(gameId) === id) &&
            JSON.stringify(current[id]) !== JSON.stringify(previous?.[id]));
          if (ids.length) await callback.current(ids, signal);
        }
        previous = current;
      } catch {
        // Offline, changing dates, or an older backend. Keep the last good data.
      } finally {
        running = false;
      }
    }
    void check();
    const timer = window.setInterval(check, 60000);
    document.addEventListener("visibilitychange", check);
    window.addEventListener("focus", check);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
      window.removeEventListener("focus", check);
    };
  }, [date, feed, enabled, gameId]);
}

export async function readOdds<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: "no-store" });
  if (!response.ok) throw new Error("Cached prices unavailable");
  return response.json();
}
