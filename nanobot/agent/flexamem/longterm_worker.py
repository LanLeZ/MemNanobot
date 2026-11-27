"""Evidence-backed long-term records and one-way, restricted Markdown projections."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .worker import Engine

TARGETS = ("user", "soul", "memory", "wiki")
BEGIN = "<!-- flexamem:auto:start -->"
END = "<!-- flexamem:auto:end -->"
TEMPLATE = Path(__file__).resolve().parents[2] / "templates/agent/flex_longterm.md"
REF_SCHEMA = {"type": "object", "properties": {"uid": {"type": "string"}, "message_index": {"type": "integer"},
              "quote": {"type": "string"}}, "required": ["uid", "message_index", "quote"], "additionalProperties": False}
ENTRY_SCHEMA = {"type": "object", "properties": {
    "target": {"type": "string", "enum": list(TARGETS)}, "key": {"type": "string"},
    "scope": {"type": "string"}, "text": {"type": "string"}, "explicit": {"type": "boolean"},
    "evidence": {"type": "array", "items": REF_SCHEMA}},
    "required": ["target", "key", "scope", "text", "explicit", "evidence"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"entries": {"type": "array", "items": ENTRY_SCHEMA}},
          "required": ["entries"], "additionalProperties": False}


def state(extra: dict) -> dict:
    data = extra.setdefault("longterm", {"schema": 1, "cursors": {"user_soul": -1, "knowledge": -1},
        "records": {}, "note_meta": {}, "last_run": 0, "next_retry_at": 0, "attempts": 0,
        "projection": {"pending": True, "version": 0, "applied": -1, "error": None}})
    if data["schema"] != 1:
        raise ValueError("Unsupported long-term storage schema")
    return data


def invalidate(extra: dict, keep: set[str]) -> None:
    data = state(extra)
    changed = False
    for row in data["records"].values():
        # Conservative invalidation: any missing contributing evidence requires re-review.
        all_refs = row["source_refs"] + [ref for version in row["history"] for ref in version["source_refs"]]
        if row["status"] == "active" and any(ref["uid"] not in keep for ref in all_refs):
            row.update(status="invalidated", body="", key="", scope="", source_refs=[], history=[])
            changed = True
    data["note_meta"] = {uid: row for uid, row in data["note_meta"].items() if uid in keep}
    for meta in data["note_meta"].values():
        meta["relevant_wiki"] = [ref for ref in meta["relevant_wiki"]
                                 if data["records"].get(ref["wiki_id"], {}).get("status") == "active"]
    if changed:
        data["projection"].update(pending=True, version=data["projection"]["version"] + 1)
        # Surviving raw sources are re-reviewed; deleted content is never model input again.
        data["cursors"] = {"user_soul": -1, "knowledge": -1}


def prepare(engine: Engine, request: dict) -> dict | None:
    if not engine.store.order:
        return None
    data = state(engine.extra)
    if data["next_retry_at"] > time.time():
        return None
    cursor = min(data["cursors"].values())
    pending = [uid for uid in engine.store.order if engine.store.notes[uid].order > cursor]
    if not pending:
        return None
    rows = engine.extra.get("storage", {}).get("units", {})
    urgent = any(rows.get(uid, {}).get("urgent") for uid in pending)
    first = min((rows.get(uid, {}).get("created_at", 0) for uid in pending), default=0)
    if request.get("automatic") and not urgent and len(pending) < request.get("threshold", 8) and time.time() - first < request.get("wait", 900):
        return None
    # Whole raw Units, bounded by total size; a single oversize Unit stays pending for explicit review.
    from flexamem.llm.tokens import count
    selected, tokens = [], 0
    for uid in pending[:8]:
        note = engine.store.notes[uid]
        size = count(note.raw)
        if size > 12000:
            data["error"] = "oversize_raw_unit_requires_review"
            break
        if tokens + size > 12000:
            break
        selected.append({"uid": uid, "raw": note.raw, "scope": rows.get(uid, {}).get("scope", "")})
        tokens += size
    if not selected:
        return None
    existing, human_context, context_tokens = [], {}, 0
    root = engine.path.parent.parent.resolve()
    for relative in ("USER.md", "SOUL.md", "memory/MEMORY.md"):
        path = root / relative
        if not path.resolve().is_relative_to(root):
            raise ValueError("Profile context path escapes workspace")
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if BEGIN in text and END in text:
                text = text[:text.index(BEGIN)] + text[text.index(END) + len(END):]
            text = text.strip()[:800]
            size = count(text)
            if text and context_tokens + size <= 2400:
                human_context[relative] = text
                context_tokens += size
    scopes = {u["scope"] for u in selected if u["scope"]}
    for row in reversed(list(data["records"].values())):
        if row["status"] != "active" or (scopes and row["scope"] != "global" and row["scope"] not in scopes):
            continue
        record = {"id": row["id"], "target": row["target"], "key": row["key"], "scope": row["scope"], "text": row["body"][:1600]}
        size = count(json.dumps(record, ensure_ascii=False))
        if context_tokens + size > 2400:
            continue
        existing.append(record)
        context_tokens += size
        if len(existing) == 40:
            break
    return {"units": selected, "upper": engine.store.notes[selected[-1]["uid"]].order,
            "existing": existing, "human_context": human_context}


def extract(payload: dict) -> dict:
    from flexamem.llm.client import get_llm
    prompt = TEMPLATE.read_text(encoding="utf-8") + "\n" + json.dumps(payload, ensure_ascii=False)
    return get_llm().call("memory", prompt, phase="longterm", schema=SCHEMA, cache=True)


def validate(result: dict, payload: dict) -> list[dict]:
    rows = {u["uid"]: [json.loads(line) for line in u["raw"].splitlines()] for u in payload["units"]}
    entries = result.get("entries")
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError("Invalid long-term entries")
    verified = []
    for entry in entries:
        if entry.get("target") not in TARGETS or any(not isinstance(entry.get(k), str) or not entry[k].strip()
                                                    for k in ("key", "text", "scope")):
            raise ValueError("Invalid long-term record")
        if len(entry["text"]) > 8000 or len(entry["key"]) > 160 or len(entry["scope"]) > 200:
            raise ValueError("Long-term record exceeds bounds")
        if BEGIN in entry["text"] or END in entry["text"]:
            raise ValueError("Projection marker in model output")
        refs = entry.get("evidence")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 24:
            raise ValueError("Evidence required")
        evidence = []
        for ref in refs:
            index, uid, quote = ref.get("message_index"), ref.get("uid"), ref.get("quote")
            if uid not in rows or isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(rows[uid]):
                raise ValueError("Invalid evidence location")
            message = rows[uid][index]
            text = message.get("content", "")
            if not isinstance(quote, str) or not quote.strip() or quote not in text:
                raise ValueError("Evidence quote is absent from raw")
            if entry["target"] in {"user", "soul"} and message.get("role") != "user":
                raise ValueError("Profiles require user-authored evidence")
            start = text.index(quote)
            evidence.append({"uid": uid, "message_index": index, "field": "content", "start": start,
                             "end": start + len(quote), "raw_hash": hashlib.sha256(next(u["raw"] for u in payload["units"] if u["uid"] == uid).encode()).hexdigest()})
        if entry["target"] in {"user", "soul"} and entry.get("explicit") is not True:
            continue  # Never turn repeated behavior into an adopted standing instruction.
        if entry["target"] in {"user", "soul", "memory"} and entry["scope"] != "global":
            raise ValueError("Project knowledge belongs in scoped Wiki")
        if entry["target"] == "wiki" and entry["scope"] == "global":
            raise ValueError("Wiki requires an explicit project/task scope")
        verified.append({**entry, "source_refs": evidence})
    return verified


def apply(extra: dict, payload: dict, entries: list[dict]) -> None:
    data = state(extra)
    for entry in entries:
        identity = json.dumps([entry["target"], entry["scope"], entry["key"]], ensure_ascii=False)
        uid = hashlib.sha256(identity.encode()).hexdigest()[:24]
        old = data["records"].get(uid)
        refs = entry["source_refs"]
        history = copy.deepcopy(old.get("history", [])) if old else []
        if old and old["body"] == entry["text"] and old["status"] == "active":
            refs = [*old["source_refs"], *[r for r in refs if r not in old["source_refs"]]]
            version = old["version"]
        else:
            version = old["version"] + 1 if old else 1
            if old and old["status"] == "active":
                history.append({"version": old["version"], "body": old["body"], "source_refs": old["source_refs"]})
        record = {"id": uid, "wiki_id": uid if entry["target"] == "wiki" else None,
                  "kind": "wiki" if entry["target"] == "wiki" else "profile", "target": entry["target"],
                  "key": entry["key"], "scope": entry["scope"], "body": entry["text"], "version": version,
                  "source_refs": refs, "status": "active", "history": history[-5:],
                  "access_policy": "linked_only" if entry["target"] == "wiki" else "bootstrap"}
        data["records"][uid] = record
        if entry["target"] == "wiki":
            for ref in refs:
                meta = data["note_meta"].setdefault(ref["uid"], {"kind": "episode", "unit_id": ref["uid"],
                    "knowledge_candidate": [], "wiki_scope": [], "relevant_wiki": []})
                if entry["scope"] not in meta["wiki_scope"]:
                    meta["wiki_scope"].append(entry["scope"])
                meta["knowledge_candidate"] = [r for r in refs if r["uid"] == ref["uid"]]
                link = {"wiki_id": uid, "version_at_link": version, "reason": entry["key"], "evidence": meta["knowledge_candidate"]}
                meta["relevant_wiki"] = [r for r in meta["relevant_wiki"] if r["wiki_id"] != uid] + [link]
    data["cursors"] = {"user_soul": payload["upper"], "knowledge": payload["upper"]}
    data.update(last_run=time.time(), next_retry_at=0, attempts=0, error=None)
    data["projection"].update(pending=True, version=data["projection"]["version"] + 1)


def replace_block(path: Path, text: str) -> None:
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    if old.count(BEGIN) != old.count(END) or old.count(BEGIN) > 1 or (BEGIN in old and old.index(BEGIN) > old.index(END)):
        raise ValueError("Malformed automatic block; preserve file for manual repair")
    block = BEGIN + "\n" + text + "\n" + END
    if BEGIN in old:
        new = old[:old.index(BEGIN)] + block + old[old.index(END) + len(END):]
    else:
        new = old + ("\n\n" if old else "") + block + "\n"
    if new == old:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".flex.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(new)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def project(engine: Engine, live: dict) -> dict:
    engine.prune(live)
    if "longterm" not in engine.extra:
        return {"status": "unchanged", "version": 0}
    extra = copy.deepcopy(engine.extra)
    data = state(extra)
    projection = data["projection"]
    if not projection["pending"]:
        return {"status": "unchanged", "version": projection["applied"]}
    root = engine.path.parent.parent.resolve()
    records = list(data["records"].values())
    def write(relative: str, text: str) -> None:
        path = root / relative
        if not path.resolve().is_relative_to(root):
            raise ValueError("Projection path escapes workspace")
        replace_block(path, text)

    try:
        for target, relative in (("user", "USER.md"), ("soul", "SOUL.md"), ("memory", "memory/MEMORY.md")):
            text = "\n".join(f"- {r['body']} <!-- entry:{r['id']} v{r['version']} -->" for r in records if r["target"] == target and r["status"] == "active")
            if target == "memory" and any(r["target"] == "wiki" and r["status"] == "active" for r in records):
                text += "\nProject knowledge: [Wiki index](../wiki/index.md). Read only when relevant."
            write(relative, text)
        wiki = [r for r in records if r["target"] == "wiki"]
        for row in wiki:
            evidence = json.dumps(row["source_refs"], ensure_ascii=False)
            text = f"# {row['scope']} / {row['key']}\n\nVersion: {row['version']}\n\n{row['body']}\n\nEvidence: `{evidence}`" if row["status"] == "active" else "Source invalidated; re-review required."
            write(f"wiki/{row['id']}.md", text)
        index = "\n".join(f"- [{r['scope']} / {r['key']}]({r['id']}.md)" for r in wiki if r["status"] == "active")
        write("wiki/index.md", index)
        projection.update(pending=False, applied=projection["version"], error=None)
    except (OSError, ValueError) as exc:
        projection.update(pending=True, error=type(exc).__name__)
    engine._commit(engine.store, extra)
    return {"status": "pending" if projection["pending"] else "committed", **projection}
