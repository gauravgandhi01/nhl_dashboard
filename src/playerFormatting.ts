import type { Stats } from "./types";
import { peerRank } from "./peerRanks";

type Window = "last5" | "last10" | "season";
type Profile = { id: number; position: string; season_label: string; windows: Record<Window, Stats> };
export type Peers = Map<string, number[]>;
const totals = new Set(["goals", "assists", "points", "powerPlayPoints"]);
const advanced = new Set(["attempts_pg", "attempts60", "shots60", "points60", "ixg60", "hd60"]);
const metrics = [...totals, ...advanced, "points_pg", "shots_pg", "toi_pg", "point_games_pct"];
const group = (p: Profile, key: string) => `${p.season_label}:${p.position === "D" ? "D" : "F"}:${key}`;

export function buildPeers(players: Profile[]): Peers {
  const peers: Peers = new Map();
  // Split-squad games may list one player twice; filters must not change benchmarks.
  const unique = new Map(players.map(p => [`${p.season_label}:${p.id}`, p]));
  for (const p of unique.values()) {
    const s = p.windows.season;
    if ((s.games ?? 0) < 1) continue;
    for (const key of metrics) {
      const value = s[key];
      if (value == null || (advanced.has(key) && (s.advanced_games ?? 0) < 1)) continue;
      const id = group(p, key);
      const values = peers.get(id) || [];
      values.push(value);
      peers.set(id, values);
    }
  }
  return peers;
}

export function cellFormat(p: Profile, window: Window, key: string, peers: Peers, peerLabel = "nightly") {
  const s = p.windows[window], base = p.windows.season, value = s[key];
  const neutral = { className: "", title: "" };
  if (value == null) return neutral;
  if (key === "games") return value < 5
    ? { className: "sample-warning", title: `Small sample: ${value} appearances` } : neutral;
  if (key === "advanced_games") return {
    className: value < (s.games ?? 0) || value < 5 ? "sample-warning" : "muted",
    title: `MoneyPuck coverage: ${value}/${s.games ?? "unknown"} appearances; ${s.advanced_minutes?.toFixed(1) ?? "unknown"} minutes`,
  };
  if (!metrics.includes(key)) return neutral;
  if ((s.games ?? 0) < 1 || (advanced.has(key) && (s.advanced_games ?? 0) < 1))
    return { ...neutral, title: "Sample too small for performance coloring" };
  if (window === "season") {
    const values = peers.get(group(p, key)) || [];
    if (!values.length) return neutral;
    const { percentile: rank, className } = peerRank(values, value);
    return {
      className,
      title: `${Math.round(rank * 100)}th percentile among ${values.length} ${peerLabel} ${p.position === "D" ? "defensemen" : "forwards"} with recorded ${advanced.has(key) ? "MoneyPuck " : ""}GP; higher value, not overall player quality`,
    };
  }
  const baseline = base[key];
  if (baseline == null || (base.games ?? 0) < 1 || (advanced.has(key) && (base.advanced_games ?? 0) < 1)) return neutral;
  const current = totals.has(key) ? value / s.games! : value;
  const reference = totals.has(key) ? baseline / base.games! : baseline;
  const change = reference ? (current - reference) / reference : current > 0 ? 1 : 0;
  return {
    className: Math.abs(change) < .1 ? "" : `${change > 0 ? "form-up" : "form-down"}${Math.abs(change) >= .25 ? " form-strong" : ""}`,
    title: `${totals.has(key) ? "Per-game pace" : "Rate"}: ${current.toFixed(2)} vs season ${reference.toFixed(2)}${reference ? ` (${change >= 0 ? "+" : ""}${Math.round(change * 100)}%)` : ""}${key === "toi_pg" ? " seconds/game" : ""}`,
  };
}

type GoalieProfile = {
  windows: Record<Window, Stats>;
  ranks?: Record<string, {rank: number | null; eligible: number}>;
};
const goalieAdvanced = new Set(["gsax", "gsax60", "adjusted_gsax60"]);
const goalieMetrics = new Set(["sv", "gaa", ...goalieAdvanced]);

export function qualifies(g: GoalieProfile, key: string) {
  const base = g.windows.season;
  return (base.games ?? 0) >= 5 && (!goalieAdvanced.has(key) || (base.advanced_games ?? 0) >= 5);
}

export function goalieCellFormat(g: GoalieProfile, window: Window, key: string) {
  const stats = g.windows[window], base = g.windows.season, value = stats[key];
  const neutral = { className: "", title: "" };
  if (value == null) return neutral;
  if (key === "games" && value < 5)
    return { className: "sample-warning", title: `Small sample · ${value} appearances` };
  if (key === "trend_5") return {
    className: value >= .005 ? "form-up" : value <= -.005 ? "form-down" : "",
    title: `GSAx/60 · Last 5 ${g.windows.last5.gsax60?.toFixed(2)} vs season ${base.gsax60?.toFixed(2)}`,
  };
  if (!goalieMetrics.has(key)) return neutral;
  const advanced = goalieAdvanced.has(key);
  const coverage = advanced ? ` · ${stats.advanced_games}/${stats.games} matched GP · ${stats.advanced_minutes?.toFixed(0) ?? "—"} min` : "";
  if (!qualifies(g, key)) return {className: "", title: "Unranked · Requires 5 " + (advanced ? "matched " : "") + "GP" + coverage};
  if (window === "season") {
    const entry = g.ranks?.[key];
    if (!entry?.rank) return neutral;
    const fraction = entry.rank / entry.eligible;
    return {
      className: entry.eligible < 5 ? "" : fraction <= .2 ? "form-up form-strong" : fraction <= .4 ? "form-up"
        : fraction > .8 ? "form-down form-strong" : fraction > .6 ? "form-down" : "",
      title: `League rank ${entry.rank} of ${entry.eligible} · 5+ ${advanced ? "matched " : ""}GP` + coverage,
    };
  }
  // Compare signed rates directly. Dividing by negative season GSAx reverses the direction.
  if ((stats.games ?? 0) < 3 || (advanced && (stats.advanced_games ?? 0) < 3) ||
      key === "gsax" || key === "adjusted_gsax60" || base[key] == null)
    return { ...neutral, title: coverage.slice(3) };
  const delta = (value - base[key]) * (key === "gaa" ? -1 : 1);
  const digits = key === "sv" ? 3 : 2;
  return {
    className: Math.abs(delta) < .5 * 10 ** -digits
      ? "" : delta > 0 ? "form-up" : "form-down",
    title: `${value.toFixed(digits)} vs season ${base[key].toFixed(digits)}` + coverage,
  };
}
