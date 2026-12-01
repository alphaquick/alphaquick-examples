"""Check l2/bars.py's output against the file it was made from.

    python tests/check_bars.py BARS.parquet [L2 FILE] [--every 1s]

- Every bar's bid and ask are the ones in force at the bar's end: the last
  book row before it, none when that row is a gap (from a break in the feed
  until the fresh book after it), and no price for a side without levels.
- No whole bar inside a gap of the continuity file (from its gap line to the
  seed that ends it, at the seed's venue time when it has one) has a quote.
- The bars hold every trade of the file, with the same volume.
Without FILE it uses the free sample of Hyperliquid BTC for 27 November 2026.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from alphaquick import frames, l2, samples


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("bars")
    parser.add_argument("file", nargs="?")
    parser.add_argument("--every", default="1s")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("l2-btc-hyperliquid")
    bars = pd.read_parquet(args.bars)
    step = pd.Timedelta(args.every)
    failures = []

    # 1. The quote at each bar's end, a side without levels included.
    quotes = frames.l2_quotes(path, one_sided=True)
    times = quotes["time"].to_numpy()
    ends = (bars.index + step).to_numpy()
    last = np.searchsorted(times, ends, side="left") - 1  # the last row before the bar's end (-1: none yet)
    for column in ("bid", "ask"):
        values = np.append(quotes[column].to_numpy(dtype=float), np.nan)  # [-1] is the missing value
        expected = values[last]
        got = bars[column].to_numpy()
        wrong = ~((np.isnan(got) & np.isnan(expected)) | (got == expected))
        if wrong.any():
            failures.append(f"{int(wrong.sum()):,} bars have a {column} other than the quote in force at their end, "
                            f"first at {bars.index[wrong.argmax()]}")
    two_sided = bars["bid"].notna() & bars["ask"].notna()
    if not bars["spread"].notna().equals(two_sided):
        failures.append("a bar has a spread without both a bid and an ask, or none with both")

    # 2. Bars wholly inside a gap of the continuity file have no quote.
    continuity = l2.continuity_path(path)
    inside = 0
    if continuity is not None and Path(continuity).is_file():
        lines = l2.read_continuity(continuity)
        gap_start = None
        for line in lines:
            at = line.get("received_at_ms") or line.get("written_at_ms") or line.get("time_ms")
            if line.get("kind") == "gap" and at is not None:
                gap_start = gap_start or pd.Timestamp(at, unit="ms", tz="UTC")
            elif line.get("kind") == "seed" and gap_start is not None:
                # The fresh book carries the venue's time (ts_ms) when the seed has one:
                # the records are in venue time, and it may be earlier than its receipt.
                seed = pd.Timestamp(line.get("ts_ms") or at, unit="ms", tz="UTC")
                enclosed = bars.loc[(bars.index >= gap_start) & (bars.index + step <= seed)]
                inside += len(enclosed)
                quoted = enclosed["bid"].notna() | enclosed["ask"].notna()
                if quoted.any():
                    failures.append(f"{int(quoted.sum())} bars inside the gap {gap_start:%H:%M:%S.%f} .. {seed:%H:%M:%S.%f} have a quote")
                gap_start = None
    else:
        print(f"(no continuity file next to {path.name}: only the quote rows are checked)")

    # 3. Every trade is in the bars.
    trades = frames.l2_trades(path)
    if int(bars["trades"].sum()) != len(trades):
        failures.append(f"the bars hold {int(bars['trades'].sum()):,} trades, the file {len(trades):,}")
    if not np.isclose(bars["volume"].sum(), trades["volume"].sum(), rtol=0, atol=1e-6):
        failures.append(f"the bars' volume {bars['volume'].sum():.8f} is not the file's {trades['volume'].sum():.8f}")

    if failures:
        print("FAIL: " + "\n      ".join(failures))
        sys.exit(1)
    print(f"ok: {len(bars):,} bars of {args.every}: each holds the quote in force at its end, "
          f"{inside:,} bars wholly inside the feed's gaps have none, all {len(trades):,} trades counted")


if __name__ == "__main__":
    main()
