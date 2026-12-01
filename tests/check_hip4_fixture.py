"""Run the HIP-4 scripts on a small made-up outcome file and check the mid they report.

    python tests/check_hip4_fixture.py

The file has one block with a trade: a taker buys Yes at up to 0.80, takes the
whole 0.70 ask, and the rest of its order is canceled later in the same block.
Right after the trade the book still holds that rest as a bid at 0.80 (mid
0.775); at the end of the block it is gone (bid 0.60, ask 0.75: mid 0.675).
The hour's mid must be the one at the end of the block.
"""

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCALE = 100_000_000  # prices and sizes are x 10^8
SECOND = 10_000_000  # 100 ns ticks
T0 = 639_283_104_000_000_000  # 2026-10-23 00:00:00 UTC in ticks since 0001-01-01
EPOCH = 621_355_968_000_000_000  # 1970-01-01 in ticks
BID, ASK = 1, 2


def header(kind: int, size: int, time: int) -> bytes:
    return struct.pack("<hHq", kind, size, time)


def meta(coin: str) -> bytes:
    name = coin.encode()
    body = struct.pack("<IHBBHHIQQB", int.from_bytes(b"HLC1", "little"), 1, 0, 254, 65535, 1, 20261023, 1000,
                       (T0 - EPOCH) * 100, len(name)) + name  # flags 1: an outcome market, both books
    return header(16, 12 + len(body), T0) + body


def outcome(text: str) -> bytes:
    body = struct.pack("<H", 1) + text.encode()
    return header(22, 12 + len(body), T0) + body


def block(number: int, time: int) -> bytes:
    ns = (time - EPOCH) * 100
    return header(17, 36, time) + struct.pack("<QQQ", number, ns, ns)


def user(user_id: int) -> bytes:
    return header(21, 36, T0) + struct.pack("<I", user_id) + bytes([user_id]) * 20


def snap(oid: int, side: int, price: float, size: float, user_id: int) -> bytes:
    return header(20, 44, T0) + struct.pack("<BBBxQqqI", side, 1, 0, oid, round(price * SCALE), round(size * SCALE), user_id)


def order(status: int, oid: int, side: int, price: float, size: float, user_id: int, tif: int, time: int) -> bytes:
    return header(18, 45, time) + struct.pack("<BBBBBQqqI", status, side, tif, 0, 0, oid, round(price * SCALE),
                                              round(size * SCALE), user_id)


def trade(taker_side: int, price: float, size: float, maker_oid: int, taker_oid: int, maker: int, taker: int, time: int) -> bytes:
    return header(19, 70, time) + struct.pack("<BBqqQQIIqq", taker_side, 3, round(price * SCALE), round(size * SCALE),
                                              maker_oid, taker_oid, maker, taker, 0, 0)


def run(script: str, path: Path) -> str:
    done = subprocess.run([sys.executable, str(HERE.parent / "orderlog" / script), str(path)], capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"FAIL: {script} on the made-up outcome file:\n{done.stdout}{done.stderr}")
    return done.stdout


def main() -> None:
    at = T0 + 600 * SECOND  # 00:10:00
    records = (
        meta("HIP4:77") + outcome("outcome=77\ntitle=A made-up market\nside0=Yes\nside1=No\n")
        + block(1000, T0 - SECOND) + user(1) + user(2) + user(3)
        + snap(1, BID, 0.60, 10, 1) + snap(3, ASK, 0.70, 5, 2) + snap(4, ASK, 0.75, 10, 2)
        + block(1001, at)
        + order(0, 9, BID, 0.80, 8, 3, tif=3, time=at)        # the taker's order opens: buy 8 at up to 0.80
        + trade(BID, 0.70, 5, 3, 9, 2, 3, time=at)            # it takes the whole 0.70 ask
        + order(1, 3, ASK, 0.70, 0, 2, tif=1, time=at)        # the maker order is filled
        + order(2, 9, BID, 0.80, 3, 3, tif=3, time=at)        # the taker's remaining 3 are canceled
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "A-made-up-market_id77_HLC_20261023.bin.lz4"
        frame = b"\x00" + records  # one frame, stored as it is
        path.write_bytes(struct.pack("<i", 65536) + struct.pack("<i", len(frame)) + frame)

        hourly = run("hip4_outcome.py", path)
        row = next((line.split() for line in hourly.splitlines() if line.strip().startswith("0h")), None)
        if row is None or row[1] != "0.6750":
            raise SystemExit(f"FAIL: hip4_outcome.py: the mid of hour 0 is not 0.6750, the book at the end of the block:\n{hourly}")
        print("ok: hip4_outcome.py reads the hour's mid at the end of the block, not with the taker's order still in the book")

        book = run("hip4_book.py", path)
        if "01:00   67.50%" not in book or "first_book" not in book:
            raise SystemExit(f"FAIL: hip4_book.py: the chance at the end of hour 0 is not 67.50%:\n{book}")
        print("ok: hip4_book.py gives the same chance at the end of the hour")


if __name__ == "__main__":
    main()
