"""Where the recording of an L2 file started, broke and was rebuilt, from its .continuity.jsonl sidecar.

    python l2/continuity.py [FILE.continuity.jsonl]

Each `seed` line is a full copy of the book written into the data file (at the
start of the day, after the recorder started, or after a gap). Each `gap` line
marks where the venue feed broke: from there to the next seed the file holds
no depth updates and the book is unknown. AlphaQuick's own recordings mark
gaps since 26 November 2026: their files up to 25 November 2026 have only
seed lines with the reason `legacy_seed` (one per recorder start) and, for
node venues, `incident`/`gap`/`no_loss`/`resume_complete` lines, so a file
without a gap line can still have lost data. Hyperliquid L2 History marks the
breaks of the recording Hyperliquid publishes (`aws_recording_gap`) on every
day. A reason `delisted` means the venue no longer lists the instrument: no
data was lost. A file of trades alone has no continuity file.

For each gap it gives how long the book was unknown, to the seed that ends
it, by the recorder's clock (`received_at_ms`); the records of the data file
mostly carry the venue's time, so the stretch without depth updates there can
be a little shorter or longer. Without FILE it uses the continuity file of
the free sample of Hyperliquid BTC for 27 November 2026.
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from alphaquick import samples


def when(ms):
    return "-" if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def main() -> None:
    parser = argparse.ArgumentParser(description="Seeds and gaps of an L2 file.")
    parser.add_argument("file", nargs="?", help="a .continuity.jsonl file (default: a free sample's)")
    args = parser.parse_args()
    path = Path(args.file) if args.file else samples.fetch("l2-btc-hyperliquid-continuity", quiet=False)

    if not path.name.endswith(".continuity.jsonl"):
        raise SystemExit(f"{path.name} is not a .continuity.jsonl file (it sits next to the .bin.lz4 of the same name)")
    lines = []
    for line in path.read_text().splitlines():
        if line.strip():
            try:
                lines.append(json.loads(line))
            except ValueError:
                pass  # a torn last line after a crash
    notes = {"gap": "book unknown until the next seed", "resume_complete": "no data lost",
             "no_loss": "no data lost", "incident": "break detected; see the line that closes it",
             "writer_failure": "recorder stopped writing"}
    # A gap's reason can say more than its kind.
    gap_notes = {"delisted": "the venue no longer lists the instrument: nothing was lost",
                 "shutdown": "the recorder was stopped; book unknown until the next seed",
                 "aws_recording_gap": "a break in the recording Hyperliquid publishes; book unknown until the next seed"}
    print(f"{path.name}: {len(lines)} line{'s' if len(lines) != 1 else ''}")
    for entry in lines:
        # The set of kinds and fields may grow: read the ones you need, ignore the rest.
        kind = entry.get("kind", "?")
        at = entry.get("received_at_ms") or entry.get("detected_at_ms") or entry.get("recovery_at_ms")
        ordinal = entry.get("ordinal", entry.get("clear_ordinal", "?"))
        note = gap_notes.get(entry.get("reason"), notes["gap"]) if kind == "gap" else notes.get(kind, "")
        print(f"  {ordinal!s:>6}  {kind:<15} {entry.get('reason', ''):<17} received {when(at)} UTC  {note}")
    # How long each gap lasted: to the next seed, by received_at_ms.
    for i, entry in enumerate(lines):
        if entry.get("kind") != "gap" or entry.get("received_at_ms") is None:
            continue
        end = next((e for e in lines[i + 1:] if e.get("kind") == "seed" and e.get("received_at_ms")), None)
        start = entry["received_at_ms"]
        if end is None:
            print(f"  gap at {when(start)} UTC ({entry.get('reason', '?')}): no seed after it in this file")
        else:
            print(f"  gap at {when(start)} UTC ({entry.get('reason', '?')}): the book was unknown for "
                  f"{(end['received_at_ms'] - start) / 1000:,.3f} s, until the {end.get('reason', '')} seed")
    gaps = sum(e.get("kind") == "gap" for e in lines)
    later_seeds = max(0, sum(e.get("kind") == "seed" for e in lines) - 1)
    # The earlier recorder (files up to 25 November 2026) wrote seeds with the
    # reason legacy_seed and did not detect lost messages.
    legacy = any(e.get("reason") == "legacy_seed" for e in lines)
    if not gaps and not later_seeds:
        print("one seed and no gap line" + ("" if legacy else ": recorded as one stream"))
    else:
        print(f"{gaps} gap(s): the book is unknown from each gap to the next seed; "
              f"{later_seeds} later seed(s) (a resync, a recorder restart, or a snapshot the venue sent)")
    if legacy and not gaps:
        print("this file is from the earlier recorder (up to 25 November 2026), which did not mark lost data: "
              "no gap line does not mean nothing was lost" + (", and the book starts again at each later seed" if later_seeds else ""))

if __name__ == "__main__":
    main()
