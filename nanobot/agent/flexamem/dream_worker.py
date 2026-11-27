"""Flex-only Dream operations. The executor receives copies, never the live store."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

if __package__:
    from . import longterm_worker as longterm
else:
    import longterm_worker as longterm

if TYPE_CHECKING:
    from .worker import Engine

POLICY = "relations-v1"
HISTORY_LIMIT = 50
PROMPT_LIMIT = 12000


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def raw_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def clean_dream(extra: dict, keep: set[str]) -> None:
    """Remove derived text too: a deleted source must not survive in review reasons."""
    dream = extra.get("dream")
    if dream is None:
        return
    dream["relations"] = {key: row for key, row in dream["relations"].items()
                          if row["source"] in keep and row["target"] in keep}
    batches = list(dream["batches"])
    if dream.get("active_batch"):
        batches.append(dream["active_batch"])
    for batch in batches:
        batch["reviews"] = [row for row in batch["reviews"]
                            if row["source"] in keep and row["target"] in keep]
        payload = batch.get("longterm_input")
        if payload:
            invalid = any(u["uid"] not in keep for u in payload["units"])
            for row in payload["existing"]:
                record = extra.get("longterm", {}).get("records", {}).get(row["id"])
                refs = (record["source_refs"] + [ref for version in record["history"] for ref in version["source_refs"]]) if record else []
                invalid = invalid or not record or any(ref["uid"] not in keep for ref in refs)
            if invalid:
                batch["longterm_input"] = None


def windows(note: dict) -> list[dict]:
    """Coordinates use decoded string fields, not JSONL bytes. Bound text per note."""
    pieces, room = [], 2400
    for index, line in enumerate(note["raw"].splitlines()):
        row = json.loads(line)
        fields = [("content", row.get("content", ""))]
        for call_index, call in enumerate(row.get("tool_calls", [])):
            arguments = call.get("function", {}).get("arguments", "")
            if isinstance(arguments, str):
                fields.append((f"tool_calls.{call_index}.function.arguments", arguments))
        for field, text in fields:
            if not isinstance(text, str) or not text or room <= 0:
                continue
            excerpt = text[:min(1200, room)]
            pieces.append({"uid": note["uid"], "raw_hash": raw_hash(note["raw"]),
                           "message_index": index, "field": field, "role": row.get("role", ""),
                           "start": 0, "end": len(excerpt), "text": excerpt})
            room -= len(excerpt)
    return pieces


SCHEMA = {"type": "object", "properties": {
    "status": {"type": "string", "enum": ["related", "not_linked", "evidence_limited"]},
    "reason": {"type": "string"}, "source_piece": {"type": "integer"},
    "target_piece": {"type": "integer"}},
    "required": ["status", "reason", "source_piece", "target_piece"], "additionalProperties": False}


def review_pairs(pairs: list[dict]) -> dict:
    from flexamem.llm.client import get_llm
    from flexamem.llm.tokens import count

    reviews, calls = [], 0
    template = (Path(__file__).resolve().parents[2] / "templates/agent/flex_dream.md").read_text(encoding="utf-8").strip()
    for pair in pairs:
        prompt = template + "\n" + json.dumps(pair["input"], ensure_ascii=False)
        if count(prompt) > PROMPT_LIMIT:
            result = {"status": "evidence_limited", "reason": "Input exceeds review budget",
                      "source_piece": -1, "target_piece": -1}
        else:
            result = get_llm().call("memory", prompt, phase="dream", schema=SCHEMA, cache=True,
                                    unit=pair["source"], max_tokens=700)
            calls += 1
        status, reason = result.get("status"), result.get("reason")
        if status not in {"related", "not_linked", "evidence_limited"} or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Invalid Dream review")
        evidence = []
        if status == "related":
            for side in ("source", "target"):
                index = result.get(side + "_piece")
                pieces = pair["input"][side]["pieces"]
                if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(pieces):
                    raise ValueError("Related review lacks valid evidence")
                evidence.append(copy.deepcopy(pieces[index]))
        reviews.append({"source": pair["source"], "target": pair["target"], "status": status,
                        "reason": reason.strip()[:500], "evidence": evidence,
                        "window_limited": True, "input_hash": digest(pair["input"]), "policy_version": POLICY})
    return {"reviews": reviews, "model_calls": calls}


def calculate(pairs: list[dict], payload: dict | None) -> dict:
    result = review_pairs(pairs)
    if payload:
        try:
            result["longterm"] = longterm.validate(longterm.extract(payload), payload)
        except Exception as exc:
            # A profile failure must not roll back independently successful relation work.
            result["longterm_error"] = type(exc).__name__
    return result


class DreamEngine:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="flex-dream")
        self.future: Future | None = None
        self.batch_id: str | None = None

    def close(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)

    def event(self, batch: dict) -> None:
        # The snapshot is authoritative; a diagnostic-log failure cannot undo a commit.
        record = {key: batch.get(key) for key in ("id", "status", "upper", "cursor_before", "cursor_after",
                                                 "attempts", "candidate_pairs", "model_calls", "started_at", "finished_at")}
        try:
            with (self.engine.path.parent / "dream-runs.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
        except OSError:
            print("Dream diagnostic log unavailable; consult the committed snapshot", file=sys.stderr)

    @staticmethod
    def state(extra: dict) -> dict:
        dream = extra.setdefault("dream", {"schema_version": 1, "policy_version": POLICY,
                                          "cursor": -1, "active_batch": None, "batches": [], "relations": {}})
        if dream["schema_version"] != 1 or dream["policy_version"] != POLICY:
            raise ValueError("Unsupported Dream schema or policy")
        return dream

    def note_input(self, uid: str) -> dict:
        n = self.engine.store.notes[uid]
        source = next(({"session": session, "generation": src["generation"], "unit_key": key}
                       for session, src in self.engine.extra["sources"].items()
                       for key, value in src["units"].items() if value == uid), None)
        if source is None:
            raise ValueError("Note has no source mapping")
        return {"uid": uid, "raw": n.raw, "short": n.short, "desc": n.desc,
                "keywords": n.keywords, "tags": n.tags, "source": source}

    def begin(self, request: dict) -> dict:
        self.engine.prune(request["live"])
        payload = longterm.prepare(self.engine, request) if request.get("storage") else None
        extra = copy.deepcopy(self.engine.extra)
        dream = self.state(extra)
        old = dream["active_batch"]
        if old and self.future is not None and self.batch_id == old["id"]:
            return {"status": "running", "batch_id": old["id"], "had_input": True}
        if old and old.get("next_retry_at", 0) > time.time():
            return {"status": "failed", "batch_id": old["id"], "error": old["error"], "had_input": True}
        upper = old["upper"] if old else extra["next_order"] - 1
        gaps = [r["order"] for r in extra.get("storage", {}).get("units", {}).values() if r["status"] != "written"]
        if gaps:
            upper = min(upper, min(gaps) - 1)
        targets = [uid for uid in self.engine.store.order
                   if dream["cursor"] < self.engine.store.notes[uid].order <= upper][:4]
        if request.get("automatic") and not old:
            pending = [uid for uid in self.engine.store.order if dream["cursor"] < self.engine.store.notes[uid].order <= upper]
            earliest = min((extra.get("storage", {}).get("units", {}).get(uid, {}).get("created_at", 0) for uid in pending), default=time.time())
            draining = dream.get("scheduled_upper", -1) > dream["cursor"]
            if not draining and len(pending) < request.get("threshold", 8) and time.time() - earliest < request.get("wait", 900):
                targets = []
            elif pending:
                dream["scheduled_upper"] = max(dream.get("scheduled_upper", -1), upper)
        if not targets and not payload:
            if not request.get("automatic"):
                dream["cursor"] = max(dream["cursor"], upper)
            dream["active_batch"] = None
            self.engine._commit(self.engine.store, extra)
            return {"status": "empty", "had_input": False}
        upper = self.engine.store.notes[targets[-1]].order if targets else dream["cursor"]
        pairs, dependencies, seen = [], {}, set()
        for uid in targets:
            note = self.engine.store.notes[uid]
            dependencies[uid] = digest(self.note_input(uid))
            for other in self.engine.store.nearest(note.emb, 5, exclude=[uid]):
                a, b = sorted((uid, other))
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                inputs = {}
                for side, value in (("source", a), ("target", b)):
                    data = self.note_input(value)
                    dependencies[value] = digest(data)
                    inputs[side] = {"uid": value, "short": data["short"][:600], "desc": data["desc"][:600],
                                    "keywords": data["keywords"][:8], "tags": data["tags"][:5], "pieces": windows(data)}
                pairs.append({"source": a, "target": b, "input": inputs})
        if payload:
            for unit in payload["units"]:
                dependencies[unit["uid"]] = digest(self.note_input(unit["uid"]))
        batch = {"id": old["id"] if old else uuid4().hex, "status": "running", "upper": upper,
                 "cursor_before": dream["cursor"], "targets": targets, "dependencies": dependencies,
                 "candidate_pairs": len(pairs), "reviews": [], "attempts": old["attempts"] + 1 if old else 1,
                 "started_at": time.time(), "error": None, "next_retry_at": 0,
                 "model_calls": None, "usage": None, "policy_version": POLICY}
        batch["longterm_input"] = payload
        batch["context_dependencies"] = {row["id"]: digest(self.engine.extra["longterm"]["records"][row["id"]])
                                         for row in payload["existing"]} if payload else {}
        dream["active_batch"] = batch
        dream["batches"] = [b for b in dream["batches"] if b["id"] != batch["id"]][-HISTORY_LIMIT + 1:] + [batch]
        self.engine._commit(self.engine.store, extra)
        self.batch_id = batch["id"]
        self.event(batch)
        if pairs or payload:
            # Initialize the shared, thread-safe client before foreground calls can race it.
            from flexamem.llm.client import get_llm
            try:
                get_llm()
            except Exception as exc:
                return self.fail(f"Dream client initialization failed ({type(exc).__name__})")
        self.future = self.executor.submit(calculate, copy.deepcopy(pairs), copy.deepcopy(payload))
        return {"status": "running", "batch_id": batch["id"], "had_input": True}

    def fail(self, message: str) -> dict:
        extra = copy.deepcopy(self.engine.extra)
        batch = self.state(extra)["active_batch"]
        if batch:
            batch.update(status="failed", error=message, next_retry_at=time.time() + min(300, 15 * 2 ** min(batch["attempts"], 4)))
            for i, row in enumerate(extra["dream"]["batches"]):
                if row["id"] == batch["id"]:
                    extra["dream"]["batches"][i] = copy.deepcopy(batch)
            self.engine._commit(self.engine.store, extra)
            self.event(batch)
        self.future = None
        return {"status": "failed", "had_input": True, "error": message, "batch_id": self.batch_id}

    def poll(self, request: dict) -> dict:
        batch_id = request["batch_id"]
        for batch in self.engine.extra.get("dream", {}).get("batches", []):
            if batch["id"] == batch_id and batch["status"] == "committed":
                return {"status": "committed", "had_input": True, "batch_id": batch_id}
        if self.future is None or batch_id != self.batch_id:
            return {"status": "interrupted", "had_input": True, "batch_id": batch_id}
        if not self.future.done():
            return {"status": "running", "had_input": True, "batch_id": batch_id}
        try:
            self.future.result()
        except Exception as exc:
            return self.fail(f"Dream calculation failed ({type(exc).__name__})")
        return {"status": "ready", "had_input": True, "batch_id": batch_id}

    def commit(self, request: dict) -> dict:
        result = self.poll(request)
        if result["status"] != "ready":
            return result
        self.engine.prune(request["live"])
        extra = copy.deepcopy(self.engine.extra)
        dream = self.state(extra)
        batch = dream["active_batch"]
        if batch is None or batch["id"] != request["batch_id"]:
            raise ValueError("Dream batch changed")
        for uid, expected in batch["dependencies"].items():
            if uid not in self.engine.store.notes or digest(self.note_input(uid)) != expected:
                return self.fail("Source changed; retry the pending batch")
        records = extra.get("longterm", {}).get("records", {})
        for uid, expected in batch.get("context_dependencies", {}).items():
            if uid not in records or digest(records[uid]) != expected:
                return self.fail("Long-term context changed; retry against current evidence")
        assert self.future is not None
        outcome = self.future.result()
        payload = batch.pop("longterm_input", None)
        if payload:
            data = longterm.state(extra)
            if "longterm_error" in outcome:
                data["attempts"] += 1
                data.update(error=outcome["longterm_error"], next_retry_at=time.time() + min(300, 15 * 2 ** min(data["attempts"], 4)))
            else:
                longterm.apply(extra, payload, outcome["longterm"])
            batch["longterm_status"] = "failed" if "longterm_error" in outcome else "committed"
            batch["longterm_error"] = outcome.get("longterm_error")
        batch.update(status="committed", reviews=outcome["reviews"], model_calls=outcome["model_calls"],
                     finished_at=time.time(), cursor_after=batch["upper"])
        batch["counts"] = {status: sum(r["status"] == status for r in batch["reviews"])
                           for status in ("related", "not_linked", "evidence_limited")}
        for review in batch["reviews"]:
            if review["status"] == "related":
                key = ":".join((review["source"], review["target"]))
                dream["relations"][key] = {**review, "batch_id": batch["id"]}
        dream["batches"] = [copy.deepcopy(batch) if b["id"] == batch["id"] else b for b in dream["batches"]]
        dream["cursor"] = batch["upper"]
        dream["active_batch"] = None
        self.engine._commit(self.engine.store, extra)
        self.event(batch)
        self.future = None
        return {"status": "committed", "had_input": True, "batch_id": batch["id"],
                "reviewed": len(batch["reviews"]), "cursor": dream["cursor"],
                "error": ("Long-term extraction failed; its cursor is retained for retry" if outcome.get("longterm_error") else None),
                "longterm_status": batch.get("longterm_status")}
