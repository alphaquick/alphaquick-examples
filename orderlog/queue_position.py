"""Follow one resting order through its queue: how its place improves until it is filled or canceled.

    python orderlog/queue_position.py [FILE] [--at 12:00] [--oid OID]

Without --oid it picks the order at the back of the best bid's queue at --at.
In a HIP-4 outcome market each side ("Yes" and "No") has its own book, and at
one price (in Yes terms) both books share the queue: the exchange puts the
orders placed as sells ahead of the orders placed as buys, each group by
arrival. A buy of Yes at the best bid has every sell of No at that price ahead
of it, however late those came.

The queue order is the order of the orders' open events. It is exact except
among orders at one price placed within 400 ms of each other: there
Hyperliquid's priority fees can put a later post-only order first, and the fee
is not in the exchange's order or fill data. HIP-4 markets have no priority
fees.

Without FILE it uses the free sample of PURR/USDC (spot), 24 November 2026 (15 MB).
"""

import argparse
from datetime import datetime, time, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def main() -> None:
    parser = argparse.ArgumentParser(description="Follow one order through its queue.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    parser.add_argument("--at", default="12:00", help="when to pick the order, UTC HH:MM[:SS] (default 12:00)")
    parser.add_argument("--oid", type=int, help="the order id to follow (default: the back of the best bid queue)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-purr", quiet=False)

    replay = aq.Replay(path)
    replay.run(until=0)  # the file's first block: META and the book at 00:00 UTC
    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    day = datetime.strptime(str(replay.meta.day), "%Y%m%d").date()
    try:
        at = time.fromisoformat(args.at)
    except ValueError:
        raise SystemExit(f"--at {args.at}: not a UTC time of day such as 12:00 or 12:00:30") from None
    replay.run(until=aq.datetime_to_ticks(datetime.combine(day, at, timezone.utc)))
    book = replay.book

    outcome = replay.meta.is_outcome  # a HIP-4 file: both side books in one
    names = replay.outcome.sides if replay.outcome else ("Yes", "No")
    if args.oid is None:
        best = book.best_bid()
        if best is None:
            raise SystemExit(f"no bids rest at {args.at}: pick another time, or an order with --oid")
        queue = [o for o in book.queue(ol.BID, best) if o.size > 0]  # both books in an outcome market
        if not queue:
            raise SystemExit(f"no order rests at the best bid at {args.at}: pick another time, or an order with --oid")
        if outcome:
            def placed(o):
                second, side, _ = ol.as_placed(o.side, o.price, o.flags)
                return f"{o.size / aq.SCALE:g} {'buy' if side == ol.BID else 'sell'} {names[1] if second else names[0]}"
            print(f"best bid {best / aq.SCALE:g}: {', '.join(placed(o) for o in queue)} "
                  "(front of the queue first: the orders placed as sells, then those placed as buys)")
        oid = queue[-1].oid
    else:
        oid = args.oid
    order = book.orders.get(oid)
    if order is None:
        raise SystemExit(f"order {oid} is not resting at {args.at}")
    if outcome:
        # As placed: a buy of the second side at q is kept as an ask at 1 - q of the first.
        second, side, price = ol.as_placed(order.side, order.price, order.flags)
        print(f"order {oid}: {'buy' if side == ol.BID else 'sell'} {order.size / aq.SCALE:g} "
              f"{names[1] if second else names[0]} at {price / aq.SCALE:g}, "
              f"account {replay.address(order.user_id)}")
    else:
        side = "bid" if order.side == ol.BID else "ask"
        print(f"order {oid}: {side} {order.size / aq.SCALE:g} at {order.price / aq.SCALE:g}, "
              f"account {replay.address(order.user_id)}")

    last = None
    filled = 0
    for record in replay:  # carries on from --at, applying each record
        if type(record) is ol.Trade and oid in (record.maker_oid, record.taker_oid):
            filled += record.size
            # In an outcome market, at the price of the order's own book.
            at = ol.as_placed(order.side, record.price, order.flags)[2] if outcome else record.price
            print(f"  {replay.datetime:%H:%M:%S.%f}  filled {record.size / aq.SCALE:g} at {at / aq.SCALE:g}")
        elif type(record) is ol.Order and record.oid == oid and record.status in ol.REMOVING_STATUSES:
            print(f"  {replay.datetime:%H:%M:%S.%f}  {record.status_name}; filled {filled / aq.SCALE:g} in all")
            return
        position = book.queue_position(oid)
        if position is not None and position != last:
            ahead, size = position
            print(f"  {replay.datetime:%H:%M:%S.%f}  {ahead} orders ahead, {size / aq.SCALE:,.3f} in size")
            last = position
    print(f"still resting at the end of the file; filled {filled / aq.SCALE:g}")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
