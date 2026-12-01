"""The L2 book at a moment of the day: the top levels on each side, with cumulative size.

    python l2/book_at.py [FILE] [--at 12:00] [--levels 10]

It reads the continuity file next to the data file and says so when the
moment is inside a gap in the feed (the book shown is then the last known,
out of date). The book is that of the last update at or before --at, and its
time is printed with it: in a file that ends early (a preview cut, such as
Depth Replay's ten-minute Binance sample) it can be well before --at, and the
script then says where the file ends. Without FILE it uses the free sample of
Hyperliquid BTC for 27 November 2026 (11 MB).
"""

import argparse
from datetime import datetime, time, timezone
from pathlib import Path

import alphaquick as aq
from alphaquick import l2, names, samples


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

    # The file's day comes from its name: a file holds what was received during
    # its UTC day, so its first records can carry a time of the day before.
    first = next(iter(aq.read_l2(path)), None)
    if first is None:
        raise SystemExit(f"{path.name} holds no L2 records")
    parsed = names.parse_l2_name(path)
    day = datetime.strptime(parsed.day, "%Y%m%d").date() if parsed else first.datetime.date()
    moment = datetime.combine(day, time.fromisoformat(args.at), timezone.utc)

    until = aq.datetime_to_ticks(moment)
    book = l2.book_at(path, until)
    bids, asks = book.depth(args.levels)
    if not bids and not asks:
        raise SystemExit(f"the book is empty at {moment:%H:%M:%S} UTC: the file starts at {first.datetime:%H:%M:%S}")
    # book.time: the last depth update applied. book.at_end: the file has no
    # depth update after the moment, so the book is the file's last.
    observed = aq.ticks_to_datetime(book.time)
    ends_before = book.at_end and book.time < until
    print(feed_kind(path))
    print(f"{path.name}: book at {moment:%Y-%m-%d %H:%M:%S} UTC, as of the last book update before then "
          f"({observed:%H:%M:%S.%f}"[:-3] + ")" + ("" if book.consistent else " (in the middle of a batch of updates)"))
    if not book.known:
        gap = book.gap
        print(f"warning: {moment:%H:%M:%S} is inside a gap in the feed"
              + (f" ({gap.reason}, since {gap.datetime:%H:%M:%S.%f} UTC)" if gap else "")
              + ": the levels below are the last ones before it, not the venue's book")
    elif not Path(l2.continuity_path(path)).is_file():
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
        print(f"\nThe file ends at {observed:%H:%M:%S.%f}"[:-3] + f" UTC, before {moment:%H:%M:%S}: the book above is "
              f"as of then, not {moment:%H:%M}, and the file does not show whether it changed after.")


if __name__ == "__main__":
    main()
