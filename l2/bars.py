"""One-second bars from an L2 file: best bid and ask, spread, volume by aggressor, VWAP and CVD.

    python l2/bars.py [FILE] [--every 1s] [-o bars.parquet]

It works on a best-bid-and-offer file too (BINANCE_BBO_USDM, HYPERLIQUID_BBO,
...), which has quotes and no trades. Quotes are left out inside the gaps the
continuity file next to the data file lists: a bar that ends inside a gap, from
the break until the fresh book after it, has no bid, ask or spread, while its
trades still count. A bar with no update keeps the quote of the bar before only
while the book is known. A side of the book with no level at a bar's end (its
last level was removed) has no price in that bar, and the bar has no spread;
the other side keeps its price. A file with trades and no book gives bars of
trades only.
Without FILE it uses the free sample of Hyperliquid BTC for 27 November 2026
(11 MB, downloaded once). The bars are printed and saved as Parquet.
"""

import argparse
from pathlib import Path

import pandas as pd

from alphaquick import frames, names, samples


def feed_kind(path: Path) -> str:
    """What the file's venue code says it holds."""
    parsed = names.parse_l2_name(path)
    if parsed is None:
        return "an L2 file"
    venue = parsed.venue
    if "BBO" in venue.upper() or venue == "BINANCE_HFT":
        # BINANCE_BBO_*, HYPERLIQUID_BBO, BINANCE_HFT (to 25 Nov 2026), the node's *_bbo
        return f"{parsed.symbol} on {venue}: a best-bid-and-offer feed, one level per side and no trades"
    return f"{parsed.symbol} on {venue}: depth and trades"


def main() -> None:
    parser = argparse.ArgumentParser(description="One-second (or other) bars from an L2 file.")
    parser.add_argument("file", nargs="?", help="an L2 .bin.lz4 file (default: a free sample)")
    parser.add_argument("--every", default="1s", help="bar length as a pandas frequency: 1s, 5s, 1min ... (default 1s)")
    parser.add_argument("-o", "--output", default="bars.parquet")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("l2-btc-hyperliquid", quiet=False)

    print(feed_kind(path))
    # The best bid and ask after every update while the book is consistent and
    # known, a side without levels as a missing price (one_sided), a gap in the
    # feed as a row with known False; and every trade.
    quotes = frames.l2_quotes(path, one_sided=True).set_index("time")
    trades = frames.l2_trades(path).set_index("time")
    if quotes.empty and trades.empty:
        raise SystemExit(f"{path.name} has no book update and no trade (is it an L2 file?)")
    if quotes.empty:
        print("(no book in the file: the bars have trades and no quote)")
    continuity = Path(str(path).removesuffix(".bin.lz4") + ".continuity.jsonl")
    if continuity.is_file():
        gaps = f"{int((~quotes['known']).sum()):,} gaps in the feed"
    else:
        gaps = "gaps in the feed not known (no continuity file next to it)"
        print(f"(no {continuity.name} next to the file: quotes are carried through any gap in the feed)")
    if trades.empty:  # a best-bid-and-offer file
        trades = trades.set_axis(pd.DatetimeIndex([], tz="UTC", name="time"))

    # The quote in force at the end of each bar: the bar's last row, a gap row
    # and a side without levels included. pandas' last() skips missing values,
    # so a missing price is held as a marker until the bars are filled forward,
    # then made missing again: a bar with no row keeps the state of the bar
    # before it, a missing side or an unknown book included.
    gap = float("-inf")

    def per_bar(rows):
        # One grid for quotes and trades, counted from 1970-01-01 00:00 UTC.
        # pandas' default starts each series' grid at the midnight before its
        # own first row: with a bar length that does not divide a day (7s),
        # quotes that begin just before midnight and trades that begin after
        # it would then fall on two different grids.
        return rows.resample(args.every, origin="epoch")

    state = per_bar(quotes[["bid", "ask"]].fillna(gap)).last()
    buys = trades["volume"].where(trades["side"] == "buy", 0.0)
    sells = trades["volume"].where(trades["side"] == "sell", 0.0)
    flow = pd.DataFrame({
        "volume": per_bar(trades["volume"]).sum(),
        "buy_volume": per_bar(buys).sum(),
        "sell_volume": per_bar(sells).sum(),
        "trades": per_bar(trades["volume"]).count(),
        "notional": per_bar(trades["price"] * trades["volume"]).sum(),
    })
    bars = state.join(flow, how="outer")
    # One row per bar from the first quote or trade to the last, none missing.
    bars = bars.reindex(pd.date_range(bars.index[0], bars.index[-1], freq=args.every, name="time"))
    bars[["bid", "ask"]] = bars[["bid", "ask"]].ffill().replace(gap, float("nan"))
    bars[flow.columns] = bars[flow.columns].fillna(0)
    bars["spread"] = bars["ask"] - bars["bid"]
    bars["vwap"] = bars["notional"] / bars["volume"].where(bars["volume"] > 0)
    bars["cvd"] = (bars["buy_volume"] - bars["sell_volume"]).cumsum()  # cumulative volume delta
    bars = bars.drop(columns="notional")
    if int(bars["trades"].sum()) != len(trades):  # every trade belongs to one bar
        raise SystemExit(f"the bars hold {int(bars['trades'].sum()):,} of the file's {len(trades):,} trades: "
                         f"--every {args.every} does not make one grid of bars")

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", None)
    pd.set_option("display.float_format", lambda v: f"{v:.10g}")  # every digit of a small price
    print(bars.dropna(subset=["bid", "ask"]).head(10))  # from the first full quote
    unquoted = int(bars["spread"].isna().sum())  # no bid, no ask, or neither
    print(f"\n{len(bars):,} bars of {args.every}, {len(trades):,} trades ({int(bars['trades'].sum()):,} in the bars), "
          f"{gaps}, {unquoted:,} bars without a two-sided quote, "
          f"from {bars.index[0]:%Y-%m-%d %H:%M:%S} to {bars.index[-1]:%H:%M:%S} UTC")
    print(f"median spread {bars['spread'].median():g}, total volume {bars['volume'].sum():,.4f}, "
          f"final CVD {bars['cvd'].iloc[-1]:+,.4f}")
    bars.to_parquet(args.output)
    print(f"saved {args.output}")


if __name__ == "__main__":
    main()
