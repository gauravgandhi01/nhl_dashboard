import { useState } from "react";
import type { Team } from "./types";

export function TeamLogo({ team, large = false, alt = typeof team === "string" ? team : "" }: {
  team: Team | string;
  large?: boolean;
  alt?: string;
}) {
  const [failed, setFailed] = useState<string>();
  const abbrev = typeof team === "string" ? team : team.abbrev;
  const logo = typeof team === "string" ? `https://assets.nhle.com/logos/nhl/svg/${team}_dark.svg` : team.logo;
  const size = large ? " large" : "";
  return failed === logo || !logo ? (
    <span className={`logo fallback${size}`} role={alt ? "img" : undefined} aria-label={alt || undefined}>
      {abbrev}
    </span>
  ) : (
    <img className={`logo${size}`} src={logo} alt={alt} title={typeof team === "string" ? team : undefined}
      onError={() => setFailed(logo)} />
  );
}
