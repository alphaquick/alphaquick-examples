"""Follow one resting order through its queue: how its place improves until it is filled or canceled.

    python orderlog/queue_position.py [FILE] [--at 12:00] [--oid OID]

Without --oid it picks the order at the back of the best bid's queue at --at.
In a HIP-4 outcome market each side ("Yes" and "No") has its own book and its
own queue at every price: the best bid of the combined display can hold orders
of either book, and the order is followed in its own book's queue, with only
that book's orders ahead of it.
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
    replay.run(until=aq.datetime_to_ticks(datetime.combine(day, time.fromisoformat(args.at), timezone.utc)))
    book = replay.book

    outcome = replay.meta.is_outcome  # a HIP-4 file: both side books in one
    names = replay.outcome.sides if replay.outcome else ("Yes", "No")
    if args.oid is None:
        best = book.best_bid()
        if best is None:
            raise SystemExit(f"no bids rest at {args.at}: pick another time, or an order with --oid")
        # One queue per side book in an outcome market: list both, follow a non-empty one.
        queues = [(False, book.queue(ol.BID, best))] + ([(True, book.queue(ol.BID, best, second_side=True))] if outcome else [])
        if outcome:
            for second, queue in queues:
                print(f"best bid {best / aq.SCALE:g}, {names[1] if second else names[0]} book: "
                      f"{', '.join(f'{o.size / aq.SCALE:g}' for o in queue) or 'no orders'} (front of the queue first)")
        queue = next((q for _, q in queues if q), None)
        if queue is None:
            raise SystemExit(f"no order rests at the best bid at {args.at}: pick another time, or an order with --oid")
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
              f"{names[1] if second else names[0]} at {price / aq.SCALE:g} (its own book's queue), "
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
    main()
