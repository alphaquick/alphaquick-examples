"""How long resting orders (GTC and post-only) stay in the book before they are filled or removed.

    python orderlog/order_lifetimes.py [FILE]

An order's life runs from its open to the event that takes it out of the
book. It ends "filled", or "canceled": here that is every other removal, by
its owner (a modify too: the exchange cancels the old order and opens a new
one with a new id) or by the exchange (a self-trade, a reduce-only order with
nothing left to reduce, no balance and the like). A GTC order that crossed
the book when it arrived and was filled in that same block never rested: it
is counted apart and left out of the lifetimes.

Times come from the block clock (consensus time), so a life is the time
between two blocks: 0 ms is an order opened and ended in one block. Orders
resting at 00:00 have no open in the file and are not counted. Without FILE it
uses the free sample of PURR/USDC (spot), 24 November 2026 (15 MB).
"""

import argparse
from pathlib import Path

import pandas as pd

import alphaquick as aq
from alphaquick import orderlog as ol, samples


def main() -> None:
    parser = argparse.ArgumentParser(description="Order lifetimes: placed to canceled or filled.")
    parser.add_argument("file", nargs="?", help="an order-log .bin.lz4 file (default: a free sample)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("orderlog-purr", quiet=False)

    placed = {}   # oid -> (block time in ns, block number) it was placed
    took = set()  # orders that traded as the taker in the block they arrived
    ended = []    # (lifetime in ms, how it ended)
    crossed = 0   # filled in the block they arrived in, as the taker: never rested
    replay = aq.Replay(path)
    for record in replay:
        kind = type(record)
        if kind is ol.Trade:
            arrival = placed.get(record.taker_oid)
            if arrival is not None and arrival[1] == replay.block.number:
                took.add(record.taker_oid)
            continue
        if kind is not ol.Order:
            continue
        # Only orders placed to rest: IOC and market orders fill or go at once.
        if record.status == ol.Status.OPEN and record.tif in (ol.Tif.GTC, ol.Tif.ALO):
            placed[record.oid] = (replay.block.time_ns, replay.block.number)
        elif record.status in ol.REMOVING_STATUSES and record.oid in placed:
            opened_ns, opened_block = placed.pop(record.oid)
            was_taker = record.oid in took
            took.discard(record.oid)
            if record.status == ol.Status.FILLED and was_taker and opened_block == replay.block.number:
                crossed += 1
                continue
            # "canceled": every removal that is not a full fill.
            ended.append(((replay.block.time_ns - opened_ns) / 1e6,
                          "filled" if record.status == ol.Status.FILLED else "canceled"))

    if replay.meta is None:
        raise SystemExit(f"{path.name} is not an order-log file")
    frame = pd.DataFrame(ended, columns=["lifetime_ms", "end"])
    if frame.empty:
        raise SystemExit("no resting order was both placed and ended during this file")
    print(f"{len(frame):,} orders placed and ended during the file; {len(placed):,} still resting at its end")
    if crossed:
        print(f"({crossed:,} more crossed the book when they arrived and were filled in the same block: left out)")
    summary = frame.groupby("end")["lifetime_ms"].describe(percentiles=[0.1, 0.5, 0.9])
    pd.set_option("display.width", 160)
    print("lifetime in milliseconds (canceled: removed in any way but a full fill):")
    print(summary[["count", "10%", "50%", "90%", "max"]].round(0).to_string())
    canceled = frame[frame["end"] == "canceled"]["lifetime_ms"]
    if len(canceled):
        print(f"canceled within 1 s: {(canceled < 1000).mean():.1%}, within 10 s: {(canceled < 10_000).mean():.1%}")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
