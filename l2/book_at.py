"""The L2 book at a moment of the day: the top levels on each side, with cumulative size.

    python l2/book_at.py [FILE] [--at 12:00] [--levels 10]

It reads the continuity file next to the data file and says so when the
moment is inside a gap in the feed (the book shown is then the last known,
out of date). The book is that of the last update at or before --at, and its
time is printed with it. When the file has no update after --at, that time
can be well before it, and the script says so: in a whole file the book did
not change again; a preview (such as Depth Replay's ten-minute Binance
sample) or a file cut short does not show whether it did. A file of trades
alone (the HIP-3 and spot files of Hyperliquid L2 History) has no book. On an
order-log file it shows the file's aggregated L2 view. Without FILE it uses
the free sample of Hyperliquid BTC for 27 November 2026 (11 MB).
"""

import argparse
from datetime import datetime, time, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import l2, names, samples


def feed_kind(path: Path) -> str:
    """What the file's venue code says it holds."""
    order_log = names.parse_orderlog_name(path)
    if order_log is not None:
        return (f"{order_log.coin}, Hyperliquid order log: its aggregated L2 view (every order is in the file: "
                "see the orderlog/ scripts)")
    parsed = names.parse_l2_name(path)
    if parsed is None:
        return "an L2 file"
    venue = parsed.venue
    if "BBO" in venue.upper() or venue == "BINANCE_HFT":
        # BINANCE_BBO_*, HYPERLIQUID_BBO, BINANCE_HFT (to 25 Nov 2026), the node's *_bbo
        return f"{parsed.symbol} on {venue}: a best-bid-and-offer feed, one level per side and no trades"
    return f"{parsed.symbol} on {venue}"


def px(value: float) -> str:
    """A price with the digits it has: 61,656, 0.072167 (two fixed decimals would show 0.07)."""
    return f"{value:,.8f}".rstrip("0").rstrip(".")


def main() -> None:
    parser = argparse.ArgumentParser(description="The L2 book at a moment of the day.")
    parser.add_argument("file", nargs="?", help="an L2 .bin.lz4 file (default: a free sample)")
    parser.add_argument("--at", default="12:00", help="a UTC time of day, HH:MM or HH:MM:SS (default 12:00)")
    parser.add_argument("--levels", type=int, default=10)
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("l2-btc-hyperliquid", quiet=False)

    try:
        at = time.fromisoformat(args.at)
    except ValueError:
        raise SystemExit(f"--at {args.at}: not a UTC time of day such as 12:00 or 12:00:30") from None
    # The file's day comes from its name: a file holds what was received during
    # its UTC day, so its first records can carry a time of the day before (an
    # order-log file's first block is timed just before 00:00).
    first = next(iter(aq.read_l2(path)), None)
    if first is None:
        raise SystemExit(f"{path.name} holds no L2 records")
    parsed = names.parse_orderlog_name(path) or names.parse_l2_name(path)
    day = datetime.strptime(parsed.day, "%Y%m%d").date() if parsed else first.datetime.date()
    moment = datetime.combine(day, at, timezone.utc)

    until = aq.datetime_to_ticks(moment)
    book = l2.book_at(path, until)
    bids, asks = book.depth(args.levels)
    if book.time is None:  # no book update at or before the moment
        update = next((e for e in aq.read_l2(path) if type(e) is l2.DepthUpdate), None)
        if update is None:
            raise SystemExit(f"{path.name} holds trades only: there is no book to show (such a file has no "
                             "continuity file either)")
        raise SystemExit(f"no book yet at {moment:%H:%M:%S} UTC: the file's first book update is at "
                         f"{update.datetime:%H:%M:%S}")
    if not bids and not asks:
        raise SystemExit(f"the book is empty at {moment:%H:%M:%S} UTC (its last update, at "
                         f"{aq.ticks_to_datetime(book.time):%H:%M:%S}, left no level)")
    # book.time: the last depth update applied. book.at_end: the file has no
    # depth update after the moment, so the book is the file's last: it did
    # not change again that day, or the file is a preview or was cut short.
    observed = aq.ticks_to_datetime(book.time)
    ends_before = book.at_end and book.time < until
    print(feed_kind(path))
    if abs((observed.date() - day).days) > 1:
        # BITHUMB files from 29 June to 25 November 2026: the book updates carry no usable time.
        raise SystemExit(f"the book updates of {path.name} carry times around {observed.year:04}-{observed:%m-%d}, not the "
                         "file's day, so a moment of the day cannot be placed in it. A known issue of some files up to "
                         "25 November 2026: https://docs.alphaquick.io/data/l2-depth-trades#known-issues-in-files-up-to-25-november-2026")
    print(f"{path.name}: book at {moment:%Y-%m-%d %H:%M:%S} UTC, as of the last book update before then "
          f"({observed:%H:%M:%S.%f}"[:-3] + ")" + ("" if book.consistent else " (in the middle of a batch of updates)"))
    if not book.known:
        gap = book.gap
        print(f"warning: {moment:%H:%M:%S} is inside a gap in the feed"
              + (f" ({gap.reason}, since {gap.datetime:%H:%M:%S.%f} UTC)" if gap else "")
              + ": the levels below are the last ones before it, not the venue's book")
    elif names.parse_orderlog_name(path) is None and not Path(l2.continuity_path(path)).is_file():
        # An order-log file has no continuity file: its book is the day-start book and every order event after it.
        print("(no continuity file next to it: whether the moment is in a gap is not known)")
    print(f"{'cum. size':>14} {'size':>12} {'bid':>12} | {'ask':<12} {'size':<12} {'cum. size':<14}")
    cum_bid = cum_ask = 0
    for i in range(max(len(bids), len(asks))):
        left = right = ""
        if i < len(bids):
            price, size = bids[i]
            cum_bid += size
            left = f"{cum_bid / aq.SCALE:>14,.4f} {size / aq.SCALE:>12,.4f} {px(price / aq.SCALE):>12}"
        else:
            left = " " * 40
        if i < len(asks):
            price, size = asks[i]
            cum_ask += size
            right = f"{px(price / aq.SCALE):<12} {size / aq.SCALE:<12,.4f} {cum_ask / aq.SCALE:<14,.4f}"
        print(f"{left} | {right}")
    if bids and asks:
        mid = (bids[0][0] + asks[0][0]) / 2 / aq.SCALE
        spread = (asks[0][0] - bids[0][0]) / aq.SCALE
        print(f"mid {px(mid)}, spread {spread:g} ({spread / mid * 1e4:.2f} bps)")
    if ends_before:
        print(f"\nThe file's last book update is at {observed:%H:%M:%S.%f}"[:-3] + f" UTC, before {moment:%H:%M:%S}: "
              "the book above is as of then. In a whole file the book did not change again that day; a preview or "
              "a file cut short does not show whether it did.")


if __name__ == "__main__":
    try:
        main()
    except aq.FormatError as error:  # another kind of file, or a damaged one
        raise SystemExit(f"error: {error}") from None
