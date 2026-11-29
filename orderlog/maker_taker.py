"""Who traded: the notional each account traded as maker and as taker, and its share of the day.

    python orderlog/maker_taker.py [FILE] [--top 10]

Notional is price x size, each side at its own price: in a HIP-4 outcome file
prices are written in the first side's terms, so an order of the second
side's book traded at 1 - price, as it was placed. Without FILE it uses the
free sample of PURR/USDC (spot), 24 November 2026 (15 MB).
"""

import argparse
from pathlib import Path

import pandas as pd

from alphaquick import frames, orderlog as ol, samples


def main() -> None:
    parser = argparse.ArgumentParser(description="Maker and taker volume per account.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-purr", quiet=False)

    trades = frames.orderlog_trades(path)
    if trades.empty:
        raise SystemExit(f"{path.name} holds no order-log trades (is it an order-log file?)")
    # System prints (settlements, HIP-4 mints and merges, vault nettings) have no
    # book match; leave them out, as the exchange's own candles do.
    if "system_print" in trades:
        trades = trades[~trades["system_print"]].copy()
    trades["notional"] = trades["price"] * trades["size"]
    trades["maker_notional"] = trades["taker_notional"] = trades["notional"]
    if "kind" in trades:
        # HIP-4: the taker's book is the trade's TRADE_SECOND_SIDE flag; the maker's is the
        # same for a trade on one book and the other one for a mint or a merge.
        taker_second = (trades["flags"] & ol.TRADE_SECOND_SIDE) != 0
        maker_second = taker_second ^ trades["kind"].isin(["mint", "merge"])
        as_placed = (1 - trades["price"]) * trades["size"]  # the second book's own price
        trades["taker_notional"] = trades["notional"].where(~taker_second, as_placed)
        trades["maker_notional"] = trades["notional"].where(~maker_second, as_placed)
        trades["notional"] = (trades["maker_notional"] + trades["taker_notional"]) / 2
        print("HIP-4 outcome market: notional at each order's own price; a mint or merge of one pair is 1")
    table = pd.DataFrame({
        "as_maker": trades.groupby("maker")["maker_notional"].sum(),
        "as_taker": trades.groupby("taker")["taker_notional"].sum(),
        "fills": trades["maker"].value_counts().add(trades["taker"].value_counts(), fill_value=0),
    }).fillna(0)
    table["total"] = table["as_maker"] + table["as_taker"]
    table["share_%"] = 100 * table["total"] / (2 * trades["notional"].sum())  # each trade has two sides
    table["maker_%"] = 100 * table["as_maker"] / table["total"]
    table = table.sort_values("total", ascending=False)

    print(f"{len(trades):,} trades, {trades['notional'].sum():,.0f} notional, {len(table):,} accounts")
    pd.set_option("display.width", 160)
    print(table.head(args.top).round({"as_maker": 0, "as_taker": 0, "total": 0, "share_%": 2, "maker_%": 1})
          .astype({"fills": int}).to_string())
    print(f"the top {args.top} accounts took part in {table['share_%'].head(args.top).sum():.1f}% of the traded notional")


if __name__ == "__main__":
    main()
