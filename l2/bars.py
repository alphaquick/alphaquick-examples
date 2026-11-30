"""One-second bars from an L2 file: best bid and ask, spread, volume by aggressor, VWAP and CVD.

    python l2/bars.py [FILE] [--every 1s] [-o bars.parquet]

It works on a best-bid-and-offer file too (BINANCE_BBO_USDM, HYPERLIQUID_BBO,
...), which has quotes and no trades. Quotes are left out inside the gaps the
continuity file next to the data file lists (a bar there keeps no quote).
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
    # The best bid and ask whenever the book is consistent and known (a gap in the
    # feed is a row of missing values), and every trade.
    quotes = frames.l2_quotes(path).set_index("time")
    trades = frames.l2_trades(path).set_index("time")
    if quotes.empty:
        raise SystemExit(f"{path.name} has no complete quote (is it an L2 file?)")
    continuity = Path(str(path).removesuffix(".bin.lz4") + ".continuity.jsonl")
    if continuity.is_file():
        gaps = f"{int(quotes['bid'].isna().sum()):,} gaps in the feed"
    else:
        gaps = "gaps in the feed not known (no continuity file next to it)"
        print(f"(no {continuity.name} next to the file: quotes are carried through any gap in the feed)")
    if trades.empty:  # a best-bid-and-offer file
        trades = trades.set_axis(pd.DatetimeIndex([], tz="UTC", name="time"))

    bars = quotes[["bid", "ask"]].resample(args.every).last()
    buys = trades["volume"].where(trades["side"] == "buy", 0.0)
    sells = trades["volume"].where(trades["side"] == "sell", 0.0)
    flow = pd.DataFrame({
        "volume": trades["volume"].resample(args.every).sum(),
        "buy_volume": buys.resample(args.every).sum(),
        "sell_volume": sells.resample(args.every).sum(),
        "trades": trades["volume"].resample(args.every).count(),
        "notional": (trades["price"] * trades["volume"]).resample(args.every).sum(),
    })
    bars = bars.join(flow, how="outer")
    bars[["bid", "ask"]] = bars[["bid", "ask"]].ffill()  # a bar with no update keeps the last quote
    bars[flow.columns] = bars[flow.columns].fillna(0)
    bars["spread"] = bars["ask"] - bars["bid"]
    bars["vwap"] = bars["notional"] / bars["volume"].where(bars["volume"] > 0)
    bars["cvd"] = (bars["buy_volume"] - bars["sell_volume"]).cumsum()  # cumulative volume delta
    bars = bars.drop(columns="notional")

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", None)
    pd.set_option("display.float_format", lambda v: f"{v:.10g}")  # every digit of a small price
    print(bars.dropna(subset=["bid", "ask"]).head(10))  # from the first full quote
    print(f"\n{len(bars):,} bars of {args.every}, {len(trades):,} trades, {gaps}, "
          f"from {bars.index[0]:%Y-%m-%d %H:%M:%S} to {bars.index[-1]:%H:%M:%S} UTC")
    print(f"median spread {bars['spread'].median():g}, total volume {bars['volume'].sum():,.4f}, "
          f"final CVD {bars['cvd'].iloc[-1]:+,.4f}")
    bars.to_parquet(args.output)
    print(f"saved {args.output}")


if __name__ == "__main__":
    main()
