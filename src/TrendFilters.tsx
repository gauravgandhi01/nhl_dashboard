import { useState } from "react";
import { ChevronDown, RotateCcw, SlidersHorizontal, X } from "lucide-react";
import {
  filterTickets,
  resultText,
  type Criteria,
  type Ticket,
} from "./betStats";

export type TrendView = {
  filters: Criteria;
  group: string;
  minimum: string | null;
};
export const defaultTrendView: TrendView = {
  filters: {},
  group: "Line",
  minimum: null,
};

const main = ["Market", "Line", "Player", "Team", "Book", "Month"];
const sections = [
  {
    name: "Game context",
    keys: ["Opponent", "Venue", "Rest", "Road trip", "Recent form"],
  },
  {
    name: "Ticket details",
    keys: ["Odds", "Stake", "Status", "Day", "Timing", "Model"],
  },
];
const names: Record<string, string> = {
  Book: "Sportsbook",
  Day: "Game date",
  Timing: "Bet timing",
  Model: "1P forecast",
  Stake: "Stake size",
  Odds: "Odds range",
  Status: "Result",
};
export const dimensionLabel = (key: string) => names[key] || key;
const ranges: Record<string, string[]> = {
  Odds: [
    "−150 or shorter",
    "−149 to −101",
    "Even to +149",
    "+150 to +299",
    "+300 or longer",
    "Unknown",
  ],
  Stake: ["$0", "Under $50", "$50–99", "$100–199", "$200+"],
};
const monthLabel = new Intl.DateTimeFormat("en-US", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
export function displayValue(key: string, value: string) {
  if (key === "Month" && /^\d{4}-\d\d$/.test(value))
    return monthLabel.format(new Date(value + "-01T00:00:00Z"));
  if (key === "Status") return resultText(value);
  return value;
}

type Props = { view: TrendView; change: (view: TrendView) => void };

export function TrendFilters({
  rows,
  view,
  change,
}: Props & { rows: Ticket[] }) {
  const [expanded, setExpanded] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const filters = view.filters;
  const active = Object.keys(filters);
  const extra = active.filter((key) => !main.includes(key));
  function set(key: string, value: string) {
    const next = { ...filters };
    if (value) next[key] = value;
    else delete next[key];
    change({ ...view, filters: next });
  }

  const matched = filterTickets(rows, filters);
  function field(key: string) {
    // Match every other choice so a filter can still be changed or cleared in place.
    const others = { ...filters };
    delete others[key];
    const pool = filters[key] ? filterTickets(rows, others) : matched;
    const options = new Set(pool.flatMap((t) => t.dims[key] || []));
    if (filters[key]) options.add(filters[key]);
    const range = ranges[key];
    const values = [...options].sort((a, b) =>
      range
        ? range.indexOf(a) - range.indexOf(b)
        : key === "Day" || key === "Month"
          ? b.localeCompare(a)
          : a.localeCompare(b, "en", { numeric: true }),
    );
    return (
      <label key={key} className={filters[key] ? "bt-selected" : ""}>
        {dimensionLabel(key)}
        <select
          aria-label={dimensionLabel(key)}
          value={filters[key] || ""}
          disabled={!values.length}
          onChange={(e) => set(key, e.target.value)}
        >
          <option value="">{values.length ? "All" : "N/A"}</option>
          {values.map((value) => (
            <option key={value} value={value}>
              {displayValue(key, value)}
            </option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <div
      className={"bt-filters" + (mobileOpen ? " bt-open" : "")}
      role="group"
      aria-label="Filter tickets"
    >
      <button
        type="button"
        className="bt-mobile"
        aria-expanded={mobileOpen}
        aria-controls="bt-options"
        onClick={() => setMobileOpen(!mobileOpen)}
      >
        <SlidersHorizontal size={14} /> Filter tickets
        {active.length ? " (" + active.length + ")" : ""}
        <ChevronDown size={14} />
      </button>
      <div id="bt-options">
        <div className="bt-fields">
          {main.map(field)}
          <div className="bt-actions">
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls="bt-more"
              onClick={() => setExpanded(!expanded)}
            >
              <SlidersHorizontal size={13} /> More filters
              {extra.length ? " (" + extra.length + ")" : ""}
              <ChevronDown size={13} />
            </button>
            <button
              type="button"
              aria-label="Clear all filters"
              title="Clear all filters"
              disabled={!active.length}
              onClick={() => change({ ...view, filters: {} })}
            >
              <RotateCcw size={14} />
            </button>
          </div>
        </div>
        <div hidden={!expanded} id="bt-more">
          {expanded &&
            sections.map((section) => (
              <fieldset key={section.name}>
                <legend>{section.name}</legend>
                <div className="bt-fields">{section.keys.map(field)}</div>
              </fieldset>
            ))}
        </div>
      </div>
      {active.length > 0 && (
        <div className="b-filters bt-chips">
          {active.map((key) => (
            <button
              className={
                "b-chip" +
                (main.includes(key) || expanded ? " bt-mobile-chip" : "")
              }
              key={key}
              onClick={() => set(key, "")}
              aria-label={"Remove " + dimensionLabel(key) + " filter"}
            >
              {dimensionLabel(key)} · {displayValue(key, filters[key])}{" "}
              <X size={12} />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function BreakdownControls({
  view,
  change,
  minimum,
}: Props & { minimum: string }) {
  return (
    <div className="b-row bt-controls">
      <label>
        Group rows by
        <select
          value={view.group}
          onChange={(e) => change({ ...view, group: e.target.value })}
        >
          {main.map((k) => (
            <option key={k} value={k}>
              {dimensionLabel(k)}
            </option>
          ))}
          {sections.map((s) => (
            <optgroup key={s.name} label={s.name}>
              {s.keys.map((k) => (
                <option key={k} value={k}>
                  {dimensionLabel(k)}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      <label title="Hide rows with fewer distinct settled paid picks. Totals stay the same.">
        Min. paid picks per row
        <input
          type="number"
          min="0"
          step="1"
          placeholder="All"
          value={minimum}
          onChange={(e) =>
            change({
              ...view,
              minimum:
                e.target.value === ""
                  ? ""
                  : String(Math.max(0, Math.floor(Number(e.target.value)))),
            })
          }
        />
      </label>
    </div>
  );
}
