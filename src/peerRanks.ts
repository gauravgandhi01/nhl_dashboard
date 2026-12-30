// Give tied values the midpoint of their shared range for color and the same competition rank.
export function peerRank(values: number[], value: number, lowerBetter = false) {
  const ahead = values.filter((v) => lowerBetter ? v < value : v > value).length;
  const tied = values.filter((v) => v === value).length;
  const percentile = (values.length - ahead - tied / 2) / values.length;
  const className = percentile >= 0.9 ? "form-up form-strong"
    : percentile >= 0.75 ? "form-up"
    : percentile <= 0.1 ? "form-down form-strong"
    : percentile <= 0.25 ? "form-down"
    : "";
  return { rank: ahead + 1, tied: tied > 1, percentile, className };
}
