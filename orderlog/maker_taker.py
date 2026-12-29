"""Who traded: the notional each account traded as maker and as taker, and its share of the day.

    python orderlog/maker_taker.py [FILE] [--top 10]

Notional is price x size, each side at its own price: in a HIP-4 outcome file
prices are written in the first side's terms, so an order of the second
side's book traded at 1 - price, as it was placed. The two sides of one trade
can then differ (in a mint or a merge they add to 1 a pair), so for such a
file the day's figure is the notional of both sides together.

An account's share is its part of all the sides of the day's trades: every
trade counts once for its maker and once for its taker, so an account on one
side of every trade has 50%. System prints are left out. Some addresses are
Hyperliquid's own (Hyperliquidity on spot books): the script says so under
the table. Without FILE it uses the free sample of PURR/USDC (spot),
24 November 2026 (15 MB).
"""

import argparse
from pathlib import Path

import pandas as pd

import alphaquick as aq
from alphaquick import frames, orderlog as ol, samples

#: Hyperliquid's own accounts that can be a side of a book trade.
SYSTEM_ACCOUNTS = {
    "0xffffffffffffffffffffffffffffffffffffffff": "Hyperliquidity, a Hyperliquid system account whose orders rest on spot books",
    "0xfefefefefefefefefefefefefefefefefefefefe": "a Hyperliquid system account",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Maker and taker volume per account.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-purr", quiet=False)

    trades = frames.orderlog_trades(path)
    if trades.empty:
        raise SystemExit(f"{path.name} holds no order-log trades (is it an order-log file?)")
    # System prints (settlements, liquidations, vault nettings, HIP-4 outcome
    # actions against the exchange) have no book match; leave them out, as the
    # exchange's own candles do. A HIP-4 mint or merge between two orders is a
    # book trade and stays in.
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
        print("HIP-4 outcome market: each side's notional is at its own order's price; the two sides of a mint "
              "or a merge add to 1 a pair")
    two_sided = trades["maker_notional"].sum() + trades["taker_notional"].sum()  # every trade has two sides
    table = pd.DataFrame({
        "as_maker": trades.groupby("maker")["maker_notional"].sum(),
        "as_taker": trades.groupby("taker")["taker_notional"].sum(),
        "fills": trades["maker"].value_counts().add(trades["taker"].value_counts(), fill_value=0),
    }).fillna(0)
    table["total"] = table["as_maker"] + table["as_taker"]
    table["share_%"] = 100 * table["total"] / two_sided
    table["maker_%"] = 100 * table["as_maker"] / table["total"]
    table = table.sort_values("total", ascending=False)

    if "kind" in trades:
        print(f"{len(trades):,} trades, {two_sided:,.0f} notional over the two sides of every trade, {len(table):,} accounts")
    else:
        print(f"{len(trades):,} trades, {trades['notional'].sum():,.0f} notional, {len(table):,} accounts")
    pd.set_option("display.width", 160)
    print(table.head(args.top).round({"as_maker": 0, "as_taker": 0, "total": 0, "share_%": 2, "maker_%": 1})
          .astype({"fills": int}).to_string())
    shown = table.head(args.top)
    print(f"the top {len(shown)} accounts are {shown['share_%'].sum():.1f}% of the two sides of the day's trades "
          "(a trade counts once for its maker and once for its taker)")
    for address, what in SYSTEM_ACCOUNTS.items():
        if address in shown.index:
            print(f"{address} is {what}, not a trader's account")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
