"""Inspect a memory snapshot with the standard library; no model API or torch needed."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--raw", action="store_true", help="Also show original normalized interaction text")
    args = parser.parse_args()
    with gzip.open(args.snapshot, "rt") as stream:
        snapshot = json.load(stream)
    extra = snapshot.get("extra", {})
    print(f"Notes: {len(snapshot['notes'])}; sources: {len(extra.get('sources', {}))}")
    print(f"Saved view merge count: {extra.get('view', {}).get('n_merges', 0)}")
    for note in snapshot["notes"]:
        row = {key: note.get(key) for key in ("uid", "source", "span", "short", "keywords", "tags", "desc", "links")}
        if args.raw:
            row["raw"] = note.get("raw")
        print(json.dumps(row, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
