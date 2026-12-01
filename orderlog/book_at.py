"""The order-level book at a moment: levels with their order counts, and who is at the front of each queue.

    python orderlog/book_at.py [FILE] [--at 12:00] [--levels 10] [--queue 5]

For a HIP-4 outcome market it names the market by its title and lists the
queue of each of its two books at the best prices, as the orders were placed
(see orderlog/hip4_book.py for more). The book is that of the file's last
block at or before --at, and that block's time is printed with it: in a file
that ends early (a preview cut, such as Order-Log Replay's 15-minute xyz:CL
sample) it can be well before --at, and the script then says where the file
ends. Without FILE it uses the free sample of PURR/USDC (spot), 24 November
2026 (15 MB, downloaded once).
"""

import argparse
from collections import Counter
from datetime import datetime, time, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def px(value: int) -> str:
    return f"{value / aq.SCALE:g}"


def main() -> None:
    parser = argparse.ArgumentParser(description="The order-level book at a moment.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    parser.add_argument("--at", default="12:00", help="a UTC time of day, HH:MM or HH:MM:SS (default 12:00)")
    parser.add_argument("--levels", type=int, default=10)
    parser.add_argument("--queue", type=int, default=5, help="orders to list at each best price")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-purr", quiet=False)

    replay = aq.Replay(path)
    replay.run(until=0)  # the file's first block: META and the book at 00:00 UTC
    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    day = datetime.strptime(str(replay.meta.day), "%Y%m%d").date()
    moment = datetime.combine(day, time.fromisoformat(args.at), timezone.utc)
    until = aq.datetime_to_ticks(moment)
    replay.run(until=until)  # carries on to the moment
    book = replay.book
    # replay.at_end: the file has no block after the moment, so the book is the file's last.
    observed = replay.block.datetime
    ends_before = replay.at_end and replay.block.time < until

    # A HIP-4 file's META coin is HIP4:<id>; its OUTCOME record has the title.
    name = f"{replay.outcome.title} ({replay.meta.coin})" if replay.outcome else replay.meta.coin
    print(f"{name} at {moment:%Y-%m-%d %H:%M:%S} UTC, as of the last block before then "
          f"(block {replay.block.number:,}, {observed:%H:%M:%S.%f}"[:-3] + f"): {len(book):,} resting orders")
    if book.outcome:
        yes, no = replay.outcome.sides if replay.outcome else ("Yes", "No")
        print(f"both books in {yes} prices: a level counts the orders of both")
    print(f"{'orders':>7} {'size':>14} {'bid':>10} | {'ask':<10} {'size':<14} {'orders':<7}")
    bids, asks = book.depth(ol.BID, args.levels), book.depth(ol.ASK, args.levels)
    for i in range(max(len(bids), len(asks))):
        left = f"{bids[i][2]:>7} {bids[i][1] / aq.SCALE:>14,.3f} {px(bids[i][0]):>10}" if i < len(bids) else " " * 33
        right = f"{px(asks[i][0]):<10} {asks[i][1] / aq.SCALE:<14,.3f} {asks[i][2]:<7}" if i < len(asks) else ""
        print(f"{left} | {right}")

    for side, best in ((ol.BID, book.best_bid()), (ol.ASK, book.best_ask())):
        if best is None:
            continue
        # In a HIP-4 file each book has its own queue at a price: an order of
        # one book is never ahead of an order of the other.
        for second in ((False, True) if book.outcome else (False,)):
            queue = [o for o in book.queue(side, best, second_side=second) if o.size > 0]
            label = f"the best {'bid' if side == ol.BID else 'ask'} {px(best)}"
            if book.outcome:
                if not queue:
                    continue
                _, placed, price = ol.as_placed(side, best, ol.ORDER_SECOND_SIDE if second else 0)
                label = f"{label}, {'buy' if placed == ol.BID else 'sell'} {(no if second else yes)} at {px(price)}"
            print(f"\nqueue at {label}: {len(queue)} orders, front first")
            for place, order in enumerate(queue[: args.queue], 1):
                print(f"  {place:>2}. {order.size / aq.SCALE:>12,.3f}  {replay.address(order.user_id)}  oid {order.oid}")

    busiest = Counter(order.user_id for order in book.orders.values()).most_common(3)
    print("\naccounts with the most resting orders:")
    for user_id, count in busiest:
        print(f"  {count:>5}  {replay.address(user_id)}")
    if ends_before:
        print(f"\nThe file ends at {observed:%H:%M:%S.%f}"[:-3] + f" UTC, before {moment:%H:%M:%S}: the book above is "
              f"as of then, not {moment:%H:%M}, and the file does not show whether it changed after.")


if __name__ == "__main__":
    main()
