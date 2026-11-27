"""Read-only MVP1.2 storage inspection. Uses only Python's standard library."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path


def inspect(workspace: Path, uid: str | None = None) -> dict:
    path = workspace / ".flexamem/snapshot.json.gz"
    if not path.exists():
        return {"snapshot": "not created yet"}
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        payload = json.load(stream)
    extra = payload["extra"]
    storage, longterm = extra.get("storage", {}), extra.get("longterm", {})
    notes = {row["uid"]: row for row in payload["notes"]}
    result = {"notes": len(notes), "legacy_note_ids": [uid for uid in notes if uid not in storage.get("units", {})],
              "writer_cursor": storage.get("writer_cursor"),
              "sources": {key: {"generation": src["generation"], "open_turns": len(src["open"]),
                         "open_turn_keys": [r["key"] for r in src["open"]], "scope": src["scope"]}
                         for key, src in storage.get("sources", {}).items()},
              "units": [{k: row[k] for k in ("uid", "session", "generation", "turn_keys", "status", "reason", "tokens", "oversize", "error", "attempts")}
                        for row in storage.get("units", {}).values()],
              "longterm": {key: longterm.get(key) for key in ("cursors", "last_run", "error", "next_retry_at", "projection")},
              "records": list(longterm.get("records", {}).values()), "note_meta": longterm.get("note_meta", {}),
              "relations": list(extra.get("dream", {}).get("relations", {}).values())}
    if uid:
        result["selected_note"] = notes.get(uid)
        result["selected_pending_unit"] = storage.get("units", {}).get(uid) if uid not in notes else None
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--uid")
    args = parser.parse_args()
    print(json.dumps(inspect(args.workspace, args.uid), ensure_ascii=False, indent=2))
