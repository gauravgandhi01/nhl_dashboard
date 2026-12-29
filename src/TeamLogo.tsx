import { useState } from "react";
import type { Team } from "./types";

export function TeamLogo({ team, large = false, dark = false, alt = typeof team === "string" ? team : "" }: {
  team: Team | string;
  large?: boolean;
  dark?: boolean;
  alt?: string;
}) {
  const [failed, setFailed] = useState<string>();
  const abbrev = typeof team === "string" ? team : team.abbrev;
  const source = typeof team === "string" ? `https://assets.nhle.com/logos/nhl/svg/${team}_dark.svg` : team.logo;
  const logo = dark ? source?.replace(/_light\.svg$/, "_dark.svg") : source;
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
