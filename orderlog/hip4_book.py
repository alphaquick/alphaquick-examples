"""A HIP-4 prediction market from its order log: what it is, its two books, the chance it gives, and its trades.

    python orderlog/hip4_book.py [FILE] [--at 12:00] [--levels 8] [--queue 3]

A HIP-4 outcome market has two sides ("Yes" and "No"), each a token with its
own order book, and the books trade with each other. The file holds both
books in the first side's terms: every price is Yes's, as a share of 1, and an
order to buy No at 0.86888 is written as an ask at 0.13112 on the second
book. This script shows

  * the market's description (the file's OUTCOME record),
  * both books as one ladder in Yes prices, with the number of Yes-book and
    No-book orders at each price and the No price beside it,
  * the chance the market gives Yes (the mid) and each book's best prices,
    as placed,
  * the queue at the best prices, both books in the exchange's order (the
    orders placed as sells ahead of those placed as buys), each order as
    placed ("sell No at 0.86824"),
  * the day's trades by kind, system prints apart, with each side's notional,
  * the chance hour by hour, sampled at the end of each hour by the block clock.

Without FILE it uses the free sample of the "2026/2027 UEFA Champions League
winner - Arsenal" market, both books, 24 November 2026 (1 MB).
"""

import argparse
from collections import Counter
from datetime import datetime, time, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples

ONE = aq.SCALE  # one unit of collateral per pair: Yes price + No price = 1


def share(value: int) -> str:
    return f"{value / aq.SCALE:.5f}".rstrip("0").rstrip(".")


def main() -> None:
    parser = argparse.ArgumentParser(description="A HIP-4 market: description, both books, chance, trades.")
    parser.add_argument("file", nargs="?", help="a HIP-4 order-log file with both books (default: a free sample)")
    parser.add_argument("--at", default="12:00", help="the moment of the book, UTC HH:MM[:SS] (default 12:00)")
    parser.add_argument("--levels", type=int, default=8)
    parser.add_argument("--queue", type=int, default=3, help="orders to list in the queue at each best price")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-hip4", quiet=False)

    # The whole day: trades by kind, and the chance at each hour's end.
    replay = aq.Replay(path)
    kinds: Counter = Counter()
    sizes: Counter = Counter()
    yes_notional: Counter = Counter()
    no_notional: Counter = Counter()
    hourly = {}  # hour -> (mid, bid, ask) as the book stood at the end of the hour
    hour = None
    for record in replay:
        kind = type(record)
        if kind is ol.Meta and not record.is_outcome:
            raise SystemExit(f"{path.name} is not a HIP-4 outcome file with both books (see orderlog/book_at.py)")
        if kind is ol.Block:
            # A BLOCK changes no order: the book now is the book at the end of the block before.
            now = record.datetime.hour if record.datetime.date() == day_of(replay) else None
            if hour is not None and now != hour:
                hourly[hour] = (replay.book.mid(), replay.book.best_bid(), replay.book.best_ask())
            hour = now
        elif kind is ol.Trade:
            name = replay.last_trade_kind.name.lower()
            kinds[name] += 1
            sizes[name] += record.size
            # One pair costs 1: a Yes token trades at the price, a No token at 1 - price.
            yes_leg = record.price * record.size // aq.SCALE
            no_leg = (ONE - record.price) * record.size // aq.SCALE
            if name in ("mint", "merge"):  # one order on each book
                yes_notional[name] += yes_leg
                no_notional[name] += no_leg
            elif name == "second_book" or (name in ("system", "unknown") and record.on_second_side):
                no_notional[name] += no_leg
            else:  # first_book, and a system print on the first book
                yes_notional[name] += yes_leg
    if hour is not None:
        hourly[hour] = (replay.book.mid(), replay.book.best_bid(), replay.book.best_ask())
    if replay.meta is None or replay.outcome is None:
        raise SystemExit(f"{path.name} is not a HIP-4 outcome file with both books (is it an order-log file?)")
    info = replay.outcome
    yes, no = info.sides

    print(f"{info.title}")
    print(f"  outcome {info.outcome} ({replay.meta.coin}), day {replay.meta.day}")
    if info.question:
        print(f"  question {info.question_id}: {info.question}")
    print(f"  sides: {yes} / {no}; a {yes} and a {no} token together are worth 1")
    if info.template:
        fields = ", ".join(f"{k}={v}" for k, v in info.fields)
        print(f"  template {info.template}" + (f" ({fields})" if fields else ""))
    if info.deployer:
        print(f"  deployer {info.deployer}" + (f" on {info.venue}" if info.venue else ""))
    if info.settled is None:
        print("  not settled when the file was written")
    else:
        print(f"  settled: {yes} paid {info.settled:g}" + (f" ({info.settle_detail})" if info.settle_detail else ""))

    # The book at the moment.
    day = datetime.strptime(str(replay.meta.day), "%Y%m%d").date()
    moment = datetime.combine(day, time.fromisoformat(args.at), timezone.utc)
    at = aq.Replay(path).run(until=aq.datetime_to_ticks(moment))
    book = at.book
    print(f"\nboth books at {moment:%H:%M:%S} UTC (block {at.block.number:,} at {at.block.datetime:%H:%M:%S}), "
          f"in {yes} prices; on the {no} book a bid is a sell of {no} at 1 - price, an ask a buy:")
    print(f"{no + ' px':>9} {yes + ' ord':>7} {no + ' ord':>6} {'size':>10} {yes + ' bid':>9} | "
          f"{yes + ' ask':<9} {'size':<10} {yes + ' ord':<7} {no + ' ord':<6} {no + ' px':<9}")
    bids, asks = book.depth(ol.BID, args.levels), book.depth(ol.ASK, args.levels)

    def counts(side, price):
        first = sum(1 for o in book.queue(side, price, second_side=False) if o.size > 0)
        second = sum(1 for o in book.queue(side, price, second_side=True) if o.size > 0)
        return first, second

    for i in range(max(len(bids), len(asks))):
        left = right = ""
        if i < len(bids):
            price, size, _ = bids[i]
            first, second = counts(ol.BID, price)
            left = f"{share(ONE - price):>9} {first:>7} {second:>6} {size / aq.SCALE:>10,.0f} {share(price):>9}"
        else:
            left = " " * 46
        if i < len(asks):
            price, size, _ = asks[i]
            first, second = counts(ol.ASK, price)
            right = f"{share(price):<9} {size / aq.SCALE:<10,.0f} {first:<7} {second:<6} {share(ONE - price):<9}"
        print(f"{left} | {right}")

    bid, ask = book.best_bid(), book.best_ask()
    if bid is not None and ask is not None:
        print(f"\nchance of {yes}: {(bid + ask) / 2 / aq.SCALE:.2%} (mid {share((bid + ask) // 2)}, "
              f"spread {share(ask - bid)}); of {no}: {1 - (bid + ask) / 2 / aq.SCALE:.2%}")
    for second, name in ((False, yes), (True, no)):
        best_buy = best_sell = None
        for order in book.orders.values():
            if bool(order.flags & ol.ORDER_SECOND_SIDE) != second or order.size <= 0:
                continue
            _, side, price = ol.as_placed(order.side, order.price, order.flags)
            if side == ol.BID:
                best_buy = price if best_buy is None else max(best_buy, price)
            else:
                best_sell = price if best_sell is None else min(best_sell, price)
        print(f"  {name} book: best buy {'-' if best_buy is None else share(best_buy)}, "
              f"best sell {'-' if best_sell is None else share(best_sell)}")

    # The queue at the best prices: both books share it, and the exchange puts
    # the orders placed as sells ahead of the orders placed as buys.
    for side, best in ((ol.BID, bid), (ol.ASK, ask)):
        if best is None:
            continue
        queue = [o for o in book.queue(side, best) if o.size > 0]
        print(f"\nqueue at the {yes} {'bid' if side == ol.BID else 'ask'} {share(best)} ({len(queue)} orders), "
              f"front first, as placed:")
        for place, order in enumerate(queue[: args.queue], 1):
            second, placed_side, placed_price = ol.as_placed(order.side, order.price, order.flags)
            verb = "buy" if placed_side == ol.BID else "sell"
            print(f"  {place:>2}. {order.size / aq.SCALE:>10,.0f}  {verb} {no if second else yes} at {share(placed_price):<8}"
                  f"  {at.address(order.user_id)}  oid {order.oid}")

    # The day's trades.
    what = {"first_book": f"{yes} changed hands", "second_book": f"{no} changed hands",
            "mint": "a buy on each book created pairs", "merge": "a sell on each book redeemed pairs",
            "unknown": "maker not in the book", "system": "system prints: settlements, outcome actions"}
    print(f"\ntrades of the day: {sum(kinds.values()):,}, tokens and notional in collateral")
    print(f"{'kind':<12} {'trades':>7} {'tokens':>10} {yes + ' side':>10} {no + ' side':>10}  what")
    for name in ("first_book", "second_book", "mint", "merge", "unknown", "system"):
        if not kinds[name]:
            continue
        if name == "system":
            print("  -- not book trades; the exchange's candles leave these out --")
        print(f"{name:<12} {kinds[name]:>7,} {sizes[name] / aq.SCALE:>10,.0f} {yes_notional[name] / aq.SCALE:>10,.2f} "
              f"{no_notional[name] / aq.SCALE:>10,.2f}  {what[name]}")

    print(f"\nthe chance of {yes} at the end of each hour (UTC, by the block clock):")
    print(f"{'at':>5} {'chance':>8} {yes + ' bid':>9} {yes + ' ask':>9}")
    for h in sorted(hourly):
        mid, b, a = hourly[h]
        chance = "-" if mid is None else f"{mid / aq.SCALE:.2%}"
        print(f"{h + 1:02d}:00 {chance:>8} {'-' if b is None else share(b):>9} {'-' if a is None else share(a):>9}")


def day_of(replay: ol.Replay):
    """The file's UTC day (the seed block before 00:00 belongs to the day before)."""
    return datetime.strptime(str(replay.meta.day), "%Y%m%d").date()


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
