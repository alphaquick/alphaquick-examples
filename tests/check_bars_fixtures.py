"""Run l2/bars.py on small made-up L2 files and check every bar.

    python tests/check_bars_fixtures.py

- A side that empties: a book of 100 bid and 101 ask loses its only ask, a
  trade prints a second later, then an ask of 102 comes. The bars between have
  the 100 bid, no ask and no spread, and the trade counts; then 102.
- Quotes only (a best-bid-and-offer file): bars with no trade and no volume.
- Trades only: bars with the trades and no quote.
- A bar length that does not divide a day (7 s), in a file whose first quote
  is stamped just before midnight and whose trades come after it: quotes and
  trades are on one grid of bars, and every trade is in them.
- A file with no record: bars.py says so and fails.
Each made-up file is also checked with tests/check_bars.py.
"""

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import lz4.block
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BARS = HERE.parent / "l2" / "bars.py"
CHECK = HERE / "check_bars.py"

SCALE = 100_000_000  # prices and sizes are x 10^8
SECOND = 10_000_000  # 100 ns ticks
T0 = 639_283_104_000_000_000  # 2026-10-23 00:00:00 UTC in ticks since 0001-01-01
EPOCH = 621_355_968_000_000_000  # 1970-01-01 in ticks
BUY, SELL, CLEAR, END = 1, 2, 4, 8  # depth flags
NAN = float("nan")


def depth(at: float, price: float, volume: float, flags: int) -> bytes:
    return struct.pack("<hHqqqB", 0, 29, T0 + round(at * SECOND), round(price * SCALE), round(volume * SCALE), flags)


def trade(at: float, price: float, volume: float, side: int, number: int) -> bytes:
    return struct.pack("<hHqqqqB", 1, 37, T0 + round(at * SECOND), number, round(price * SCALE), round(volume * SCALE), side)


def l2_file(folder: Path, name: str, records: list[bytes]) -> Path:
    """An L2 file: the int32 hint, then one length-prefixed frame (none when empty)."""
    out = bytearray(struct.pack("<i", 65536))
    block = b"".join(records)
    if block:
        packed = lz4.block.compress(block, store_size=False)
        diff = len(block) - len(packed)
        if 0 < diff < 0x100:
            frame = bytes([1 << 6, diff]) + packed  # LZ4, the size difference in one byte
        else:
            frame = b"\x00" + block  # stored as it is
        out += struct.pack("<i", len(frame)) + frame
    path = folder / f"{name}_TEST_20261023.bin.lz4"
    path.write_bytes(bytes(out))
    # A continuity file with only the opening seed: the feed had no gap.
    seed = {"kind": "seed", "reason": "start", "received_at_ms": (T0 - EPOCH) // 10_000, "ts_ms": (T0 - EPOCH) // 10_000}
    (folder / f"{name}_TEST_20261023.continuity.jsonl").write_text(json.dumps(seed) + "\n")
    return path


def bars_of(path: Path, every: str = "1s") -> pd.DataFrame:
    out = path.with_suffix(".parquet")
    run = subprocess.run([sys.executable, str(BARS), str(path), "--every", every, "-o", str(out)],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise SystemExit(f"FAIL: bars.py on {path.name} failed:\n{run.stdout}{run.stderr}")
    check = subprocess.run([sys.executable, str(CHECK), str(out), str(path), "--every", every],
                           capture_output=True, text=True)
    if check.returncode != 0:
        raise SystemExit(f"FAIL: check_bars.py on {path.name}:\n{check.stdout}{check.stderr}")
    return pd.read_parquet(out)


def expect(name: str, bars: pd.DataFrame, columns: list[str], rows: list[list[float]]) -> None:
    got = bars[columns].to_numpy(dtype=float)
    want = np.array(rows, dtype=float)
    if got.shape != want.shape or not np.allclose(got, want, equal_nan=True, rtol=0, atol=1e-9):
        raise SystemExit(f"FAIL: {name}: the bars are\n{bars[columns]}\nnot\n{pd.DataFrame(want, columns=columns)}")
    print(f"ok: {name}")


def main() -> None:
    columns = ["bid", "ask", "spread", "trades", "volume", "sell_volume"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        one_sided = l2_file(folder, "ONESIDED", [
            depth(0.1, 100, 1, BUY | CLEAR), depth(0.1, 101, 1, SELL | END),  # 100 / 101
            depth(1.5, 101, 0, SELL | END),                                   # the only ask goes
            trade(2.5, 100, 0.5, 2, 1),                                       # a sell a second later
            depth(3.5, 102, 1, SELL | END),                                   # an ask again
        ])
        expect("a side that empties has no price, the other side stays, the trade counts", bars_of(one_sided), columns, [
            [100, 101, 1, 0, 0, 0],
            [100, NAN, NAN, 0, 0, 0],
            [100, NAN, NAN, 1, 0.5, 0.5],
            [100, 102, 2, 0, 0, 0],
        ])

        quotes_only = l2_file(folder, "QUOTES", [
            depth(0.2, 100, 1, BUY | CLEAR), depth(0.2, 101, 1, SELL | END),
            depth(2.7, 100.5, 2, BUY | END),
        ])
        expect("quotes only: bars with no trade", bars_of(quotes_only), columns, [
            [100, 101, 1, 0, 0, 0],
            [100, 101, 1, 0, 0, 0],
            [100.5, 101, 0.5, 0, 0, 0],
        ])

        trades_only = l2_file(folder, "TRADES", [trade(0.3, 100, 1, 1, 1), trade(2.4, 99, 2, 2, 2)])
        expect("trades only: bars with no quote", bars_of(trades_only), columns, [
            [NAN, NAN, NAN, 1, 1, 0],
            [NAN, NAN, NAN, 0, 0, 0],
            [NAN, NAN, NAN, 1, 2, 2],
        ])

        # 2026-10-23 00:00:00 is 6 s into a 7 s bar counted from 1970: the bars start at -6 s, 1 s, 8 s, 15 s.
        across_midnight = l2_file(folder, "MIDNIGHT", [
            depth(-0.5, 100, 1, BUY | CLEAR), depth(-0.5, 101, 1, SELL | END),  # 23:59:59.5 the day before
            trade(3.0, 100.5, 1, 1, 1), trade(8.0, 100.5, 1, 1, 2), trade(13.0, 100.5, 1, 1, 3),
            depth(20, 100.2, 1, BUY | END),
        ])
        bars = bars_of(across_midnight, every="7s")
        if str(bars.index[0]) != "2026-10-22 23:59:54+00:00":
            raise SystemExit(f"FAIL: 7 s bars start at {bars.index[0]}, not on the grid counted from 1970")
        expect("7 s bars across midnight: quotes and trades on one grid, every trade counted", bars, columns, [
            [100, 101, 1, 0, 0, 0],
            [100, 101, 1, 1, 1, 0],
            [100, 101, 1, 2, 2, 0],
            [100.2, 101, 0.8, 0, 0, 0],
        ])

        empty = l2_file(folder, "EMPTY", [])
        run = subprocess.run([sys.executable, str(BARS), str(empty), "-o", str(folder / "empty.parquet")],
                             capture_output=True, text=True)
        if run.returncode == 0 or "no book update and no trade" not in run.stderr:
            raise SystemExit(f"FAIL: bars.py on a file with no record:\n{run.stdout}{run.stderr}")
        print("ok: a file with no record is refused with a reason")


if __name__ == "__main__":
    main()
