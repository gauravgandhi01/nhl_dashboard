export type Match = {
  id: number;
  date: string;
  home: string;
  away: string;
  home_score?: number;
  away_score?: number;
};
export type Leg = {
  id: string;
  raw: string;
  market: string;
  label: string;
  game?: Match;
  pid?: number;
  player?: string;
  name?: string;
  team?: string;
  teams: string[];
  issue?: string;
  manual?: boolean;
  resolution?: "void" | "standalone";
  suggestions?: number[];
  last5?: number;
  last10?: number;
  actual?: number;
  rest?: string;
  model?: string;
  forecast?: number;
  last_price?: number;
  close?: number;
};
export type Ticket = {
  id: string;
  pick: string;
  date: string;
  kind: string;
  book: string;
  selection: string;
  odds: number | null;
  result: string;
  net: number | null;
  risk: number;
  win: number | null;
  dims: Record<string, string[]>;
  legs: Leg[];
};
export type PlayerOption = {
  id: number;
  name: string;
  team: string;
  game: number;
};
export type Ledger = {
  tickets: Ticket[];
  source: string;
  updated: string;
  supplemented_at?: string | null;
  warning?: string;
  players: Record<string, PlayerOption[]>;
  games: Record<string, Match[]>;
  totals: Stats;
  groups: Record<string, Group[]>;
};
export type Comparison = {
  selected: number[];
  passed: number[];
  through: string;
  missing: number;
  unresolved: number;
  simulated: Record<string, { roi: number | null; n: number }>;
  teams: Record<string, number[]>;
};
export type Stats = {
  tickets: number;
  selections: number;
  samples: number;
  wins: number;
  losses: number;
  pushes: number;
  hit: number | null;
  cashouts: number;
  profit: number;
  risk: number;
  roi: number | null;
  flat: number | null;
  net: number;
  free: number;
  opened: number;
  exposure: number;
  possible: number | null;
};
export type Group = Stats & { label: string };
export type Criteria = Record<string, string>;
export const dimensions = [
  "Market",
  "Line",
  "Player",
  "Team",
  "Opponent",
  "Venue",
  "Rest",
  "Road trip",
  "Recent form",
  "Book",
  "Odds",
  "Stake",
  "Month",
  "Day",
  "Model",
  "Timing",
  "Status",
];
export const cash = (cents: number | null, signed = false, decimals = 2) =>
  cents == null
    ? "—"
    : (cents < 0 ? "−" : signed && cents > 0 ? "+" : "") +
      "$" +
      (Math.abs(cents) / 100).toLocaleString("en-US", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      });
export const percent = (v: number | null | undefined) =>
  v == null ? "—" : (100 * v).toFixed(1) + "%";
export const tone = (n: number | null) =>
  !n ? "" : n > 0 ? "b-positive" : "b-negative";
export const price = (n: number | null | undefined) =>
  n == null ? "—" : n > 0 ? "+" + n : String(n);
export const filterTickets = (rows: Ticket[], filters: Criteria) =>
  rows.filter((t) =>
    Object.entries(filters).every(([k, v]) => t.dims[k]?.includes(v)),
  );
export const matchLabel = (g: Match) => g.away + " @ " + g.home;
export const resultText = (r: string) =>
  ({ W: "Win", L: "Loss", P: "Push", CO: "Cash out" })[r] || r || "Open";
