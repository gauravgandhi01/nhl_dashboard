import { useState } from "react";

// Local copies from betting_report/logos. Match both the ledger and odds feed spellings.
const logos: Record<string, string> = {
  bally: "bally.png",
  ballys: "bally.png",
  ballybet: "bally.png",
  mgm: "betmgm.png",
  betmgm: "betmgm.png",
  bol: "betonline.png",
  betonline: "betonline.png",
  betonlineag: "betonline.png",
  bm: "bookmaker.png",
  bookie: "bookmaker.png",
  bookmaker: "bookmaker.png",
  caesars: "caesars.jpg",
  williamhillus: "caesars.jpg",
  dk: "draftkings.png",
  draftkings: "draftkings.png",
  fanatics: "fanatics.png",
  fd: "fanduel.png",
  fanduel: "fanduel.png",
  kalshi: "kalshi.png",
  novig: "novig.jpeg",
  pin: "pinnacle.webp",
  pinnacle: "pinnacle.webp",
  prophetx: "prophetx.png",
  betrivers: "rivers.png",
  rivers: "rivers.png",
};

const normalize = (name: string) =>
  name.toLowerCase().replace(/[^a-z0-9]/g, "");

const bookCodes: Record<string, string> = {
  betonlineag: "BO",
  draftkings: "DK",
  fanatics: "FN",
  fanduel: "FD",
  kalshi: "KL",
  novig: "NV",
  pinnacle: "PIN",
  prophetx: "PX",
  williamhill_us: "CZ",
  betonline: "BO",
  caesars: "CZ",
  williamhill: "CZ",
};
function sportsbookCode(key: string | undefined, name: string) {
  const known = bookCodes[key || ""] || bookCodes[normalize(name)];
  if (known) return known;
  const words =
    name.replace(/([a-z])([A-Z])/g, "$1 $2").match(/[A-Za-z0-9]+/g) || [];
  return (
    words.length > 1
      ? words
          .map((word) => word[0])
          .join("")
          .slice(0, 2)
      : words[0]?.slice(0, 2) || "--"
  ).toUpperCase();
}

export function Sportsbook({
  name,
  id,
  compact = false,
  iconOnly = false,
}: {
  name: string;
  id?: string;
  compact?: boolean;
  iconOnly?: boolean;
}) {
  const file = logos[normalize(id || "")] ?? logos[normalize(name)];
  const [failed, setFailed] = useState<string>();
  const label = compact ? sportsbookCode(id, name) : name;
  if (!file || failed === file) return iconOnly ? null : <>{label}</>;
  return (
    <span
      className="sportsbook"
      data-logo={file}
      role="img"
      aria-label={name}
      title={name}
    >
      <span aria-hidden="true">{label}</span>
      <img
        src={new URL(`./sportsbooks/${file}`, import.meta.url).href}
        alt=""
        onError={() => setFailed(file)}
      />
    </span>
  );
}
