import { useEffect, useId, useState, type HTMLAttributes } from "react";
import { createPortal } from "react-dom";
import { formatTimestamp } from "./dates";
import { Sportsbook } from "./Sportsbook";
import { maxNetWin } from "./propLiquidity";

type Quote = {
  bookmaker?: string;
  market?: string;
  book?: string;
  price: number;
  effective_price?: number | null;
  bet_limit?: number;
  updated_at?: string | null;
  captured_at?: number;
};

export type Limits<S extends string> = Partial<
  Record<`${S}_bet_limit`, number>
>;

// Read all fields from the same outcome, including when best prices come from different books.
type Side = "home" | "away" | "over" | "under";
export function sideQuote(
  row: Limits<Side> &
    Partial<Record<Side, number>> &
    Partial<
      Record<
        `${Side}_bookmaker` | `${Side}_name` | `${Side}_updated_at`,
        string | null
      >
    > & { bookmaker?: string; name?: string; updated_at?: string | null },
  side: Side,
): Quote | undefined {
  const price = row[side];
  if (price == null) return;
  return {
    price,
    bookmaker: row[`${side}_bookmaker`] ?? row[`${side}_name`] ?? row.bookmaker,
    book: row[`${side}_name`] ?? row.name,
    bet_limit: row[`${side}_bet_limit`],
    updated_at:
      row[`${side}_updated_at`] ??
      (row.bookmaker !== "best" ? row.updated_at : null),
  };
}

type Props = HTMLAttributes<HTMLElement> & {
  as?: "span" | "strong" | "b";
  quote?: Quote;
};

export function PriceTag({ quote, as: Tag = "span", ...props }: Props) {
  if (quote && (quote.bookmaker || quote.book)?.toLowerCase() === "novig")
    return <NovigPrice as={Tag} quote={quote} {...props} />;
  return <Tag {...props} />;
}

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

function quoteTime(quote: Quote) {
  const reported = formatTimestamp(quote.updated_at ?? null, "");
  if (reported) return <small>Quoted {reported}</small>;
  if (quote.captured_at) {
    const saved = new Date(quote.captured_at * 1000);
    if (Number.isFinite(saved.getTime()))
      return <small>Saved {formatTimestamp(saved.toISOString())}</small>;
  }
  return quote.bet_limit != null ? <small>Saved snapshot</small> : null;
}

function NovigPrice({
  quote,
  as: Tag = "span",
  children,
  title,
  ...props
}: Props & { quote: Quote }) {
  const id = useId();
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const hide = () => setAnchor(null);
  useEffect(() => {
    if (!anchor) return;
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") hide();
    };
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
      window.removeEventListener("keydown", escape);
    };
  }, [anchor]);

  const value = quote.bet_limit;
  const win = quote.market?.startsWith("player_") ? maxNetWin(quote) : null;
  const amount =
    value != null && Number.isFinite(value) && value >= 0
      ? dollars.format(value)
      : null;
  const price = Math.round(quote.effective_price ?? quote.price);
  const odds = (price > 0 ? "+" : "") + price;
  const above = anchor && anchor.top > 155;
  return (
    <Tag
      tabIndex={0}
      aria-label={title}
      {...props}
      title=""
      data-novig=""
      aria-describedby={anchor ? id : undefined}
      onMouseEnter={(e) => setAnchor(e.currentTarget.getBoundingClientRect())}
      onMouseLeave={hide}
      onFocus={(e) => setAnchor(e.currentTarget.getBoundingClientRect())}
      onBlur={hide}
    >
      {children}
      {anchor &&
        createPortal(
          <div
            id={id}
            role="tooltip"
            className="novig-tooltip"
            style={{
              left: `clamp(min(117px, 50vw), ${anchor.left + anchor.width / 2}px, 100vw - 117px)`,
              ...(above
                ? { bottom: innerHeight - anchor.top + 8 }
                : { top: anchor.bottom + 8 }),
            }}
          >
            <div>
              <Sportsbook name="Novig" /> Novig <b>{odds}</b>
            </div>
            {price !== quote.price && (
              <small>Raw {quote.price > 0 ? "+" : ""}{quote.price} · Taker fee included</small>
            )}
            {amount ? (
              <>
                <strong>{amount}</strong> available at this price
                {win != null && <small>Est. max net win {dollars.format(win)}</small>}
              </>
            ) : (
              "Liquidity unavailable"
            )}
            {quoteTime(quote)}
          </div>,
          document.body,
        )}
    </Tag>
  );
}
