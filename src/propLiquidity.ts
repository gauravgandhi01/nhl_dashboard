import model from "../config/prop_model.json" with { type: "json" };

export const minimumWin = model.novigMinimumWin;

type Offer = { bookmaker?: string; price: number; effective_price?: number | null; bet_limit?: number | null };

export function maxNetWin(quote: Offer) {
  const price = quote.effective_price ?? quote.price;
  const stake = quote.bet_limit;
  if (stake == null || !Number.isFinite(stake) || stake < 0 || Math.abs(price) < 100) return null;
  return stake * (price > 0 ? price / 100 : 100 / -price);
}

export function eligibleSize(quote: Offer) {
  return quote.bookmaker !== "novig" || (maxNetWin(quote) ?? 0) + 1e-9 >= minimumWin;
}
