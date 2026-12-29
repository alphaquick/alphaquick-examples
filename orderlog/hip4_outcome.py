"""A HIP-4 prediction market through a day: the price of "Yes", and the mints and merges hour by hour.

    python orderlog/hip4_outcome.py [FILE]

The file must hold both books of an outcome market (META flag 1). Prices are
the first side's, as shares of 1, so the mid reads as the market's probability
of it: a rough figure when the bid and the ask are far apart, so both are
printed beside it. Each hour's mid is the book's at the end of the block of
the hour's last trade; an hour without a trade has no row.
Without FILE it uses the free sample of the "2026/2027 UEFA Champions League
winner - Arsenal" market, both books, 24 November 2026 (1 MB).
orderlog/hip4_book.py shows the books, queues and trades of such a market.
"""

import argparse
from collections import Counter
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def main() -> None:
    parser = argparse.ArgumentParser(description="A HIP-4 prediction market through a day.")
    parser.add_argument("file", nargs="?", help="an outcome-market order-log file (default: a free sample)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-hip4", quiet=False)

    replay = aq.Replay(path)
    kinds = {}  # hour -> Counter of trade kinds, and the size traded
    mids = {}   # hour -> (mid, bid, ask) at the end of the block of the hour's last trade
    traded = None  # the hour of a trade whose block has not ended yet

    def note_mid(hour: int) -> None:
        bid, ask = replay.book.best_bid(), replay.book.best_ask()
        if bid is not None and ask is not None:
            mids[hour] = ((bid + ask) / 2 / aq.SCALE, bid / aq.SCALE, ask / aq.SCALE)

    for record in replay:
        kind = type(record)
        if kind is ol.Meta and not record.is_outcome:
            raise SystemExit(f"{path.name} is not an outcome market with both books")
        if kind is ol.Block and traded is not None:
            # A BLOCK changes no order: the book now is the book at the end of
            # the block before. Read the mid there, not right after the trade:
            # inside a block the book still holds the taker's own order, which
            # the block's later records fill or remove, and can look crossed.
            note_mid(traded)
            traded = None
        if kind is not ol.Trade:
            continue
        hour = replay.datetime.hour
        row = kinds.setdefault(hour, Counter())
        row[replay.last_trade_kind.name.lower()] += 1
        row["size"] += record.size
        traded = hour
    if traded is not None:
        note_mid(traded)

    if replay.meta is None or replay.outcome is None:
        raise SystemExit(f"{path.name} is not an outcome market with both books (is it an order-log file?)")
    info = replay.outcome
    yes, no = info.sides
    print(f"{info.title} (outcome {info.outcome})")
    if info.question:
        print(f"question: {info.question}")
    print(f"sides: {yes} / {no}; the mid reads as the market's probability of {yes} (rough when bid and ask are far apart)")
    if info.settled is not None:
        print(f"settled: {yes} paid {info.settled}")
    print(f"\n{'hour':>5} {'mid':>8} {'bid':>8} {'ask':>8} {'trades':>7} {'mints':>6} {'merges':>7} {'one book':>9} "
          f"{'system':>7} {'size':>12}")
    for hour in sorted(kinds):
        row = kinds[hour]
        one_book = row["first_book"] + row["second_book"]
        trades = one_book + row["mint"] + row["merge"] + row["unknown"] + row["system"]
        mid, bid, ask = (f"{value:.4f}" for value in mids[hour]) if hour in mids else ("-", "-", "-")
        print(f"{hour:>4}h {mid:>8} {bid:>8} {ask:>8} {trades:>7} {row['mint']:>6} {row['merge']:>7} {one_book:>9} "
              f"{row['system']:>7} {row['size'] / aq.SCALE:>12,.0f}")
    print("\nAn hour without a trade has no row; '-' is an hour whose last trade left a side of the book empty.")
    print("A mint creates a pair of tokens (a buy on each book); a merge redeems one (a sell on each).")
    print("System prints (settlements, outcome actions) are booked without a match in the book.")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
