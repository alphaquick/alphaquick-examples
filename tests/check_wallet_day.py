"""Run orderlog/wallet_day.py on small made-up files and check what it reports.

    python tests/check_wallet_day.py

Each case is a made-up BTC day (a perpetual) with the accounts' positions at
00:00 and a few trades, and a made-up wallet file of the same day:

- A position held at 00:00 that reverses, closes and opens again: the 00:00
  entry printed is the one of 00:00 (not the day's last), and the reversal
  starts one counted round trip (short 1 from 100 to 90: +10 before fees).
- A position held at 00:00 that ends the day flat: no crash, and the carried
  trip counts in nothing.
- A file with no trades: no busiest account, a plain message.
- An account that only placed an order: a report of nothing, no crash.
- A file without POSITION records (as published before 29 November 2026):
  the 00:00 position is "not known", not "flat", and an account that held a
  position before its first fill has no day PnL.
- --hip3-multiplier on a main-dex file: refused.

The drawdown is labelled as measured at the account's fills, and the fees as
worked out by the rule.
"""

import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import lz4.frame

HERE = Path(__file__).resolve().parent
SCALE = 100_000_000  # prices and sizes are x 10^8
HOUR = 36_000_000_000  # 100 ns ticks
T0 = 639_283_104_000_000_000  # 2026-10-23 00:00:00 UTC in ticks since 0001-01-01
EPOCH = 621_355_968_000_000_000  # 1970-01-01 in ticks
BID, ASK = 1, 2
ONE, TWO, IDLE = 1, 2, 3


def address(user_id: int) -> str:
    return "0x" + f"{user_id:02x}" * 20


def header(kind: int, size: int, time: int) -> bytes:
    return struct.pack("<hHq", kind, size, time)


def meta(coin: str) -> bytes:
    name = coin.encode()
    body = struct.pack("<IHBBHHIQQB", int.from_bytes(b"HLC1", "little"), 1, 5, 0, 0, 0, 20261023, 1000,
                       (T0 - EPOCH) * 100, len(name)) + name
    return header(16, 12 + len(body), T0) + body


def block(number: int, time: int) -> bytes:
    ns = (time - EPOCH) * 100
    return header(17, 36, time) + struct.pack("<QQQ", number, ns, ns)


def user(user_id: int) -> bytes:
    return header(21, 36, T0) + struct.pack("<I", user_id) + bytes([user_id]) * 20


def position(user_id: int, size: float, entry_notional: float) -> bytes:
    return header(23, 52, T0) + struct.pack("<IBBHqqqQ", user_id, 0, 0, 10, round(size * SCALE),
                                            round(entry_notional * SCALE), 0, 0)


def snap(oid: int, side: int, price: float, size: float, user_id: int) -> bytes:
    """One order of the book at 00:00 (SNAPORDER)."""
    return header(20, 44, T0) + struct.pack("<BBBxQqqI", side, 1, 0, oid, round(price * SCALE), round(size * SCALE), user_id)


def book() -> bytes:
    """A book at 00:00 with the mid at 100: the price the 00:00 positions are marked at."""
    return snap(101, BID, 99.0, 1.0, TWO) + snap(102, ASK, 101.0, 1.0, TWO)


def order(oid: int, side: int, price: float, size: float, user_id: int, time: int) -> bytes:
    return header(18, 45, time) + struct.pack("<BBBBBQqqI", 0, side, 1, 0, 0, oid, round(price * SCALE),
                                              round(size * SCALE), user_id)


def trade(taker_side: int, price: float, size: float, maker: int, taker: int, maker_pos: float, taker_pos: float,
          time: int) -> bytes:
    return header(19, 70, time) + struct.pack("<BBqqQQIIqq", taker_side, 3, round(price * SCALE), round(size * SCALE),
                                              1, 2, maker, taker, round(maker_pos * SCALE), round(taker_pos * SCALE))


def write(directory: Path, name: str, records: bytes) -> Path:
    path = directory / name
    frame = b"\x00" + records  # one frame, stored as it is
    path.write_bytes(struct.pack("<i", 65536) + struct.pack("<i", len(frame)) + frame)
    return path


def wallet_file(directory: Path) -> Path:
    lines = [{"type": "meta", "date": 20261023, "note": "made up"},
             {"a": address(ONE), "fee_rates": [0.0004, 0.0001, 0.0006, 0.0003]}]
    path = directory / "WALLETS_HLC_20261023.jsonl.lz4"
    path.write_bytes(lz4.frame.compress("".join(json.dumps(line) + "\n" for line in lines).encode(), block_linked=False))
    return path


def run(path: Path, wallets: Path, *extra: str) -> str:
    done = subprocess.run([sys.executable, str(HERE.parent / "orderlog" / "wallet_day.py"), str(path), "--wallets", str(wallets), *extra],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"FAIL: wallet_day.py {path.name} {' '.join(extra)}:\n{done.stdout}{done.stderr}")
    return done.stdout


def expect(text: str, *parts: str) -> None:
    for part in parts:
        if part not in text:
            raise SystemExit(f"FAIL: wallet_day.py should say {part!r}:\n{text}")


def users() -> bytes:
    return user(ONE) + user(TWO) + user(IDLE)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        wallets = wallet_file(tmp)

        # Long 1 at 100 at 00:00; sells 2 at 100 (reverses to short 1), buys 1 at 90 (flat: +10),
        # buys 1 at 106 (long again). The counterparty starts short 1.
        reversed_ = write(tmp, "BTC_HLC_20261023.bin.lz4",
                          meta("BTC") + block(1000, T0 - 1) + users() + book() + position(ONE, 1.0, 100.0) + position(TWO, -1.0, 100.0)
                          + block(1001, T0 + HOUR) + trade(ASK, 100.0, 2.0, TWO, ONE, -1.0, 1.0, T0 + HOUR)
                          + block(1002, T0 + 2 * HOUR) + trade(BID, 90.0, 1.0, TWO, ONE, 1.0, -1.0, T0 + 2 * HOUR)
                          + block(1003, T0 + 3 * HOUR) + trade(BID, 106.0, 1.0, TWO, ONE, 0.0, 0.0, T0 + 3 * HOUR))
        out = run(reversed_, wallets, "--account", address(ONE), "--csv", str(tmp / "fills.csv"))
        # Fees at 4 bps taker: the reversal (200 notional) shares its 0.08 by size, 0.04 to the short;
        # the close at 90 costs 0.036: the short's net is 10 - 0.076.
        # The day: +10 closed, the last long 1 opened at 106 and marked there, 0 at 00:00 (entry 100, mid 100);
        # fees 0.08 + 0.036 + 0.0424.
        expect(out, "at 00:00: +1.0 at 100", "round trips 1 ", "best +9.92", "max drawdown at the account's fills",
               "fees by the rule, 4 bps taker / 1 bps maker: its own rates (wallet file)",
               "day PnL before fees +10.00, after fees +9.84")
        if "at 00:00: +1.0 at 106" in out or "no round trip" in out:
            raise SystemExit(f"FAIL: the 00:00 entry or the round trip is wrong:\n{out}")
        rows = (tmp / "fills.csv").read_text().splitlines()
        if len(rows) != 4 or not rows[0].startswith("time,side,size,price,as,position_before,position_after"):
            raise SystemExit(f"FAIL: the CSV:\n{rows}")
        print("ok: a position held at 00:00 that reverses: the 00:00 entry, and one round trip counted")

        # Long 2 at 100 at 00:00, sold at 110: flat at the end.
        flat = write(tmp, "BTC_HLC_20261023.bin.lz4",
                     meta("BTC") + block(1000, T0 - 1) + users() + book() + position(ONE, 2.0, 200.0) + position(TWO, -2.0, 200.0)
                     + block(1001, T0 + HOUR) + trade(BID, 110.0, 2.0, ONE, TWO, 2.0, -2.0, T0 + HOUR))
        out = run(flat, wallets, "--account", address(ONE))
        expect(out, "at 00:00: +2.0 at 100", "realized (closed PnL) +20.00", "no round trip from flat to flat today")
        print("ok: a position held at 00:00 that ends flat: reported, and counted in no round trip")

        # No trade at all, and an account that only placed an order.
        quiet = write(tmp, "BTC_HLC_20261023.bin.lz4",
                      meta("BTC") + block(1000, T0 - 1) + users() + position(ONE, 1.0, 100.0) + position(TWO, -1.0, 100.0)
                      + block(1001, T0 + HOUR) + order(7, BID, 95.0, 1.0, IDLE, T0 + HOUR))
        out = run(quiet, wallets)
        expect(out, "has no fills")
        print("ok: a file without fills: a message, not a traceback")
        out = run(quiet, wallets, "--account", address(IDLE))
        expect(out, "at 00:00: flat", "fills 0 ", "no round trip")
        print("ok: an account that only placed an order: a report of nothing, not a traceback")

        # No POSITION records: the account was long 1 before its first fill, at a price the file does not hold.
        old = write(tmp, "BTC_HLC_20261023.bin.lz4",
                    meta("BTC") + block(1000, T0 - 1) + users() + book()
                    + block(1001, T0 + HOUR) + trade(ASK, 100.0, 2.0, TWO, ONE, -1.0, 1.0, T0 + HOUR)
                    + block(1002, T0 + 2 * HOUR) + trade(BID, 90.0, 1.0, TWO, ONE, 1.0, -1.0, T0 + 2 * HOUR))
        out = run(old, wallets, "--account", address(ONE))
        expect(out, "at 00:00: not known (this file has no POSITION records)", "day PnL before fees -, after fees -",
               "(no day PnL: the account's 00:00 position or its entry price is not in this file)")
        if "at 00:00: flat" in out:
            raise SystemExit(f"FAIL: a file without POSITION records does not show a flat account:\n{out}")
        print("ok: a file without POSITION records: the 00:00 position and the day PnL are not known")

        # A 00:00 position and no book at 00:00: nothing to mark the start at.
        no_book = write(tmp, "BTC_HLC_20261023.bin.lz4",
                        meta("BTC") + block(1000, T0 - 1) + users() + position(ONE, 2.0, 200.0) + position(TWO, -2.0, 200.0)
                        + block(1001, T0 + HOUR) + trade(BID, 110.0, 1.0, ONE, TWO, 2.0, -2.0, T0 + HOUR))
        out = run(no_book, wallets, "--account", address(ONE))
        expect(out, "at 00:00: +2.0 at 100", "(no day PnL: the book had no mid at 00:00 to mark the 00:00 position at)")
        print("ok: a 00:00 position without a 00:00 book: no day PnL, and it says why")

        refused = subprocess.run([sys.executable, str(HERE.parent / "orderlog" / "wallet_day.py"), str(old), "--wallets",
                                  str(wallets), "--hip3-multiplier", "2"], capture_output=True, text=True)
        if refused.returncode == 0 or "--hip3-multiplier is for a HIP-3 market" not in refused.stderr:
            raise SystemExit(f"FAIL: --hip3-multiplier on a main-dex file should be refused:\n{refused.stdout}{refused.stderr}")
        print("ok: --hip3-multiplier on a main-dex file is refused")


if __name__ == "__main__":
    main()
