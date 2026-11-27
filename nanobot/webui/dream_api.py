"""Read-only projection of committed Flex Dream data; never loads the Flex runtime."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from nanobot.session.manager import SessionManager
from nanobot.agent.flexamem.dream_worker import windows

SUMMARY_KEYS = ("id", "status", "upper", "cursor_before", "cursor_after", "candidate_pairs", "attempts", "error",
                "started_at", "finished_at", "model_calls", "usage")


class DreamReports:
    def __init__(self, workspace: Path, sessions: SessionManager | None):
        self.path = workspace / ".flexamem" / "snapshot.json.gz"
        self.sessions = sessions
        self.store_id = hashlib.sha256(str(workspace.resolve()).encode()).hexdigest()[:24]

    def _load(self) -> dict:
        if not self.path.exists():
            return {"notes": [], "extra": {}}
        with gzip.open(self.path, "rt") as stream:
            return json.load(stream)

    async def read(self, *, batch_id: str = "", offset: int = 0, uid: str = "", store_id: str = "") -> dict[str, Any]:
        if os.environ.get("NANOBOT_MEMORY_MODE", "native") != "flexamem":
            return {"schema_version": 1, "enabled": False, "batches": []}
        if uid and store_id != self.store_id:
            raise ValueError("Invalid memory store")
        payload = await asyncio.to_thread(self._load)
        extra = payload["extra"]
        live = {}
        if self.sessions is not None:
            for item in await self.sessions.state.list_sessions():
                header = await self.sessions.state.read_header(item["key"])
                if header is not None and header.policy.persist and header.policy.log_content:
                    live[header.key] = header.generation
        sources = {}
        for session, source in extra.get("sources", {}).items():
            if live.get(session) == source["generation"]:
                for key, value in source["units"].items():
                    sources[value] = {"session": session, "generation": source["generation"], "unit_key": key}
        notes = {row["uid"]: row for row in payload["notes"] if row["uid"] in sources}
        dream = extra.get("dream", {"cursor": -1, "batches": []})
        if uid:
            note = notes.get(uid)
            if note is None:
                return {"available": False, "uid": uid}
            return {"available": True, "uid": uid, "short": note["short"], "span": note["span"],
                    "time": note["time"], "source": sources[uid],
                    "pieces": windows(note),
                    "raw_hash": hashlib.sha256(note["raw"].encode("utf-8")).hexdigest()}
        batches = list(reversed(dream["batches"]))
        selected = next((b for b in batches if b["id"] == batch_id), None) if batch_id else next(iter(batches[offset:offset + 1]), None)
        summaries = [{key: b.get(key) for key in SUMMARY_KEYS} for b in batches[offset:offset + 10]]
        result = {"schema_version": 1, "enabled": True,
                  "scheduled": os.environ.get("NANOBOT_FLEX_DREAM", "0") == "1", "store_id": self.store_id,
                  "cursor": dream["cursor"], "pending": sum(n["order"] > dream["cursor"] for n in notes.values()),
                  "batches": summaries, "total_batches": len(batches), "history_limit": 50,
                  "batch": None, "nodes": [], "edges": [], "reviews": [], "truncated": False}
        if selected is None:
            return result
        reviews = []
        if selected["status"] == "committed":
            for review in selected["reviews"]:
                if review["source"] in notes and review["target"] in notes:
                    # Coordinates are useful only while their exact raw source still matches.
                    if all(e["raw_hash"] == hashlib.sha256(notes[e["uid"]]["raw"].encode("utf-8")).hexdigest()
                           for e in review["evidence"]):
                        reviews.append(review)
        targets = [value for value in selected["targets"] if value in notes]
        visible = list(dict.fromkeys(targets + [r[side] for r in reviews if r["status"] == "related"
                                               for side in ("source", "target")]))
        kept = set(visible[:20])
        result["nodes"] = [{"uid": value, "short": notes[value]["short"], "time": notes[value]["time"],
                            "session": sources[value]["session"], "is_target": value in targets} for value in visible[:20]]
        edges = [{"source": r["source"], "target": r["target"], "origin": "dream", "review_index": i}
                 for i, r in enumerate(reviews) if r["status"] == "related" and {r["source"], r["target"]} <= kept]
        seen = set()
        for value in kept:
            for other in notes[value]["links"]:
                pair = tuple(sorted((value, other)))
                if other in kept and pair not in seen:
                    seen.add(pair)
                    edges.append({"source": pair[0], "target": pair[1], "origin": "knn", "review_index": None})
        result.update(batch={**{key: selected.get(key) for key in SUMMARY_KEYS},
                             "targets": len(selected["targets"]), "available_targets": len(targets),
                             "reviewed": sum(selected.get("counts", {}).values()),
                             "unavailable_reviews": sum(selected.get("counts", {}).values()) - len(reviews),
                             **selected.get("counts", {})},
                      edges=edges, reviews=reviews, truncated=len(visible) > 20)
        return result
