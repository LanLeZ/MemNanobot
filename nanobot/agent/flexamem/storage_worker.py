"""Durable turn grouping and bounded independent Note writes, owned by the worker."""
from __future__ import annotations

import copy
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .worker import Engine


def encoded(messages: list[dict]) -> str:
    return "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in messages)


def explicit_request(turn: dict) -> bool:
    text = str(turn["messages"][0].get("content", "")).lower()
    return any(word in text for word in ("以后都", "长期记住", "请记住", "纠正之前", "always remember", "from now on"))


def state(extra: dict) -> dict:
    data = extra.setdefault("storage", {"schema": 2, "sources": {}, "units": {}, "writer_cursor": -1})
    if data["schema"] != 2:
        raise ValueError("Unsupported grouped storage schema")
    return data


def clean_storage(extra: dict, live: dict) -> None:
    data = state(extra)
    data["sources"] = {key: value for key, value in data["sources"].items()
                       if live.get(key) == value["generation"]}
    data["units"] = {uid: row for uid, row in data["units"].items()
                     if live.get(row["session"]) == row["generation"]}


class StorageEngine:
    def __init__(self, engine: Engine):
        self.engine = engine

    def sync(self, request: dict) -> dict:
        from flexamem.llm.tokens import count

        session, generation, turns = request["session"], request["generation"], request["units"]
        options = request["grouping"]
        target, maximum = int(options["target"]), int(options["maximum"])
        if not 0 < target <= maximum or float(options["idle"]) <= 0:
            raise ValueError("Invalid Unit grouping thresholds")
        keys = [row["key"] for row in turns]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate turn keys")
        extra = copy.deepcopy(self.engine.extra)
        data = state(extra)
        existing = extra["sources"].get(session)
        if existing and existing["generation"] != generation:
            self.engine.prune({**{s: r["generation"] for s, r in extra["sources"].items()}, session: generation})
            extra = copy.deepcopy(self.engine.extra)
            data = state(extra)
        old = extra["sources"].setdefault(session, {"generation": generation, "units": {}})
        source = data["sources"].setdefault(session, {
            "generation": generation, "turns": {}, "open": [], "updated_at": time.time(),
            "scope": request.get("scope", ""), "migration_turns": list(old["units"]),
        })
        # A sealed range is immutable. Changed source text must use reset/generation.
        known = set(source["turns"]) | set(source["migration_turns"])
        if not known.issubset(set(keys)):
            raise ValueError("Committed turn range changed; reset the source before rewriting it")
        now = time.time()

        def seal(reason: str) -> None:
            if not source["open"]:
                return
            rows = source["open"]
            messages = [msg for row in rows for msg in row["messages"]]
            raw = encoded(messages)
            order = extra["next_order"]
            uid = f"u{order}"
            key = "group:" + hashlib.sha256(json.dumps([session, generation, [r["key"] for r in rows]]).encode()).hexdigest()
            data["units"][uid] = {
                "uid": uid, "key": key, "order": order, "session": session, "generation": generation,
                "turn_keys": [r["key"] for r in rows], "raw": raw, "tokens": count(raw),
                "time": rows[0].get("time", ""), "span": " | ".join(r.get("span", "") for r in rows),
                "scope": source["scope"], "reason": reason, "oversize": count(raw) > maximum,
                "status": "pending", "attempts": 0, "error": None, "next_retry_at": 0,
                "created_at": now, "urgent": any(explicit_request(r) for r in rows),
            }
            for row in rows:
                source["turns"][row["key"]] = uid
            source["open"] = []
            extra["next_order"] += 1

        scope = request.get("scope", "")
        if scope != source["scope"]:
            seal("scope")
            source["scope"] = scope
        open_keys = {row["key"] for row in source["open"]}
        for turn in turns:
            if turn["key"] in known or turn["key"] in open_keys:
                continue
            current = [m for row in source["open"] for m in row["messages"]]
            if current and count(encoded(current + turn["messages"])) > maximum:
                seal("maximum")
            source["open"].append(copy.deepcopy(turn))
            source["updated_at"] = now
            current = [m for row in source["open"] for m in row["messages"]]
            if count(encoded(current)) >= target or explicit_request(turn):
                seal("explicit" if explicit_request(turn) else "target")
        if request.get("flush") or now - source["updated_at"] >= float(options["idle"]):
            seal("flush" if request.get("flush") else "idle")
        # Raw/open and sealed work is durable before any model call.
        self.engine._commit(self.engine.store, extra)
        added = self.write_pending(int(options.get("workers", 2)), retry_session=session if request.get("flush") else None)
        return {**self.status({}), "added": added}

    def write_pending(self, workers: int = 2, *, retry_session: str | None = None) -> int:
        from flexamem.memory.writer import flow_write
        from flexamem.memory import writer, prompts
        from flexamem.memory.linker import flow_link
        from flexamem.types import Note, Unit

        extra = copy.deepcopy(self.engine.extra)
        pending = sorted((r for r in state(extra)["units"].values() if r["status"] != "written"), key=lambda r: r["order"])
        # Stop at a failed gap. No later Note can pass an earlier unfinished writer.
        batch = []
        for row in pending[:8]:
            if row["next_retry_at"] > time.time() and row["session"] != retry_session:
                break
            batch.append(row)
        if not batch:
            return 0
        prompts.FLOW_WRITER = (Path(__file__).resolve().parents[2] / "templates/agent/flex_writer.md").read_text(encoding="utf-8")
        writer.get_llm()

        def extract(row):
            unit = Unit(uid=row["uid"], order=row["order"], source=json.dumps([row["session"], row["generation"]], ensure_ascii=False),
                        time=row["time"], span=row["span"], text=row["raw"], tokens=row["tokens"], messages=[])
            note = Note.from_unit(unit)
            try:
                flow_write(note)
                return note, None
            except Exception as exc:
                return None, type(exc).__name__

        store = self.engine._subset(self.engine.store, set(self.engine.store.order))
        # The shared client was initialized above, before starting extraction threads.
        with ThreadPoolExecutor(max_workers=max(1, min(4, workers))) as pool:
            outcomes = list(pool.map(extract, batch))
        added, blocked = 0, False
        for row, (note, error) in zip(batch, outcomes):
            row["attempts"] += 1
            if error:
                row.update(status="failed", error=error, next_retry_at=time.time() + min(300, 15 * 2 ** min(row["attempts"], 4)))
                blocked = True
            elif not blocked:
                # Linking/embedding mutates only this private copy; save failure keeps the old snapshot.
                flow_link(store, note, evolve=False)
                row.update(status="written", error=None, next_retry_at=0)
                row.pop("raw", None)
                extra["sources"][row["session"]]["units"][row["key"]] = row["uid"]
                state(extra)["writer_cursor"] = row["order"]
                added += 1
        extra.pop("view", None)
        self.engine._commit(store, extra)
        return added

    def status(self, request: dict) -> dict:
        data = state(self.engine.extra)
        pending = {key: [r["key"] for r in src["open"]] + [
            key for key, uid in src["turns"].items() if data["units"][uid]["status"] != "written"]
            for key, src in data["sources"].items()}
        groups = {key: [row["turn_keys"] for row in data["units"].values() if row["session"] == key]
                  for key in data["sources"]}
        return {"sessions": list(data["sources"]), "pending": pending, "groups": groups,
                "notes": len(self.engine.store), "writer_cursor": data["writer_cursor"],
                "units": [{k: row[k] for k in ("uid", "session", "order", "status", "error", "attempts", "reason", "tokens", "turn_keys")}
                          for row in data["units"].values()]}
