"""Run with Flex-Amem's Python. JSON-lines stdout; diagnostics only on stderr.

No nanobot imports: the child uses only its own environment and the editable
upstream flexamem package. A response is acknowledged only after atomic save.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.metadata
import json
import os
import sys
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

if __package__:
    from .dream_worker import DreamEngine, clean_dream
    from .storage_worker import StorageEngine, clean_storage
    from .json_contract import messages_with_contract, validate as validate_json
else:
    from dream_worker import DreamEngine, clean_dream
    from storage_worker import StorageEngine, clean_storage
    from json_contract import messages_with_contract, validate as validate_json


def configure_client(cfg: dict) -> None:
    """Explicit compatibility options; never guess or retry using a different wire format."""
    from flexamem.llm import client

    options = cfg.get("mvp_wire", {})
    mode = options.get("json_mode", "json_schema")
    token_field = options.get("token_field", "max_completion_tokens")
    if mode not in {"json_schema", "json_object"} or token_field not in {"max_completion_tokens", "max_tokens"}:
        raise ValueError("Invalid mvp_wire JSON mode or token field")
    if mode == "json_schema" and token_field == "max_completion_tokens":
        return
    existing = client._LLM
    if existing is not None and existing.cfg == cfg:
        return

    class CompatibleMemoryLLM(client.LLM):
        def call(self, role, messages, *, schema=None, **kwargs):
            if schema is not None and mode == "json_object":
                messages = messages_with_contract(messages, schema)
            return super().call(role, messages, schema=schema, **kwargs)

        def cached(self, role, messages, *, schema=None, salt=None):
            if schema is not None and mode == "json_object":
                messages = messages_with_contract(messages, schema)
            return super().cached(role, messages, schema=schema, salt=salt)

        def _request(self, spec, messages, schema, max_tokens=None, tools=None, tool_choice=None,
                     response_format=None, reasoning_effort=None):
            import openai

            kw = {"model": spec["model"], "messages": messages}
            if max_tokens or spec.get("max_tokens"):
                kw[token_field] = max_tokens or spec["max_tokens"]
            if reasoning_effort or spec.get("reasoning_effort"):
                kw["reasoning_effort"] = reasoning_effort or spec["reasoning_effort"]
            if "temperature" in spec:
                kw["temperature"] = spec["temperature"]
            if tools:
                kw["tools"] = tools
                if tool_choice:
                    kw["tool_choice"] = tool_choice
            if schema is not None:
                kw["response_format"] = ({"type": "json_object"} if mode == "json_object" else
                                         {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}})
            if response_format is not None:
                kw["response_format"] = response_format
            # Upstream call/cache/ledger/JSON parsing remain in use. Only the explicitly
            # configured API payload differs; bad requests are reported immediately.
            for attempt in range(4):
                try:
                    with self._sem:
                        started = time.monotonic()
                        response = self.client.chat.completions.create(**kw)
                    if schema is not None and mode == "json_object" and response.choices[0].finish_reason != "length":
                        # JSON-object mode guarantees JSON syntax, not the required fields.
                        # Reject malformed results before upstream _call puts them in its cache.
                        text = response.choices[0].message.content or ""
                        try:
                            parsed = json.loads(client._strip_fence(text))
                        except json.JSONDecodeError as exc:
                            raise ValueError("Memory response is not valid JSON") from exc
                        validate_json(parsed, schema)
                    return response, time.monotonic() - started
                except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError):
                    if attempt == 3:
                        raise
                    time.sleep(2 ** attempt)

    client._LLM = CompatibleMemoryLLM(cfg)


class Engine:
    def __init__(self, path: Path):
        from flexamem.llm.client import load_model_config
        from flexamem.llm.ledger import set_ledger
        from flexamem.memory.store import NoteStore

        self.path = path
        set_ledger(path.parent / "ledger.jsonl")
        self.store, self.extra = NoteStore.load(path) if path.exists() else (NoteStore(), {})
        if self.extra and self.extra.get("format") != 1:
            raise ValueError("Unsupported Flex-Amem snapshot format")
        cfg = load_model_config()
        configure_client(cfg)
        fingerprint = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
        if self.extra.get("config") not in (None, fingerprint):
            previous_cfg = copy.deepcopy(cfg)
            if cfg.get("api_key_env") == ["FLEXAMEM_API_KEY"]:
                previous_cfg["api_key_env"] = ["OPENAI_API_KEY"]
            previous_fingerprint = hashlib.sha256(json.dumps(previous_cfg, sort_keys=True).encode()).hexdigest()
            if self.extra["config"] != previous_fingerprint:
                raise ValueError("Memory model config changed; use a separate MVP workspace")
        self.extra.update(format=1, config=fingerprint)
        self.extra.setdefault("sources", {})
        self.extra.setdefault("next_order", 0)
        self.dream = DreamEngine(self)
        self.storage = StorageEngine(self)

    def _commit(self, store, extra: dict) -> None:
        store.save(self.path, extra=extra)
        self.store, self.extra = store, extra

    def prune(self, live: dict) -> int:
        extra = copy.deepcopy(self.extra)
        removed = set()
        for session, source in list(extra["sources"].items()):
            if live.get(session) != source["generation"]:
                removed.update(source["units"].values())
                del extra["sources"][session]
        if removed or extra["sources"] != self.extra["sources"]:
            store = self._subset(self.store, set(self.store.order) - removed)
            clean_dream(extra, set(store.order))
            clean_storage(extra, live)
            if __package__:
                from .longterm_worker import invalidate
            else:
                from longterm_worker import invalidate
            invalidate(extra, set(store.order))
            extra.pop("view", None)
            self._commit(store, extra)
        return len(removed)

    @staticmethod
    def _subset(store, keep: set[str]):
        from flexamem.memory.store import NoteStore

        result = NoteStore()
        for uid in store.order:
            if uid in keep:
                note = copy.deepcopy(store.notes[uid])
                note.links = [link for link in note.links if link in keep]
                result.add(note)
        return result

    def sync(self, request: dict) -> dict:
        if request.get("grouping"):
            return self.storage.sync(request)
        from flexamem.llm.tokens import count
        from flexamem.methods.flow import FlowMethod
        from flexamem.types import Unit

        session, generation, units = request["session"], request["generation"], request["units"]
        if not isinstance(session, str) or not isinstance(generation, str) or not isinstance(units, list):
            raise ValueError("sync requires session, generation and a list of units")
        for unit in units:
            if not isinstance(unit, dict) or not isinstance(unit.get("key"), str) or not isinstance(unit.get("messages"), list):
                raise ValueError("Invalid Unit")
        keys = [unit["key"] for unit in units]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate Unit keys")
        extra = copy.deepcopy(self.extra)
        old = extra["sources"].get(session, {})
        mapping = old.get("units", {}) if old.get("generation") == generation else {}
        obsolete = set(old.get("units", {}).values()) - {mapping[key] for key in keys if key in mapping}
        store = self._subset(self.store, set(self.store.order) - obsolete)
        mapping = {key: uid for key, uid in mapping.items() if key in keys}
        source = json.dumps([session, generation], ensure_ascii=False)
        method = FlowMethod(store=store, evolve=False, zoom=300, split=0.3, link_discount=0.5, workers=2)
        added = 0
        for item in units:
            if item["key"] in mapping:
                continue
            order = extra["next_order"]
            raw = "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in item["messages"])
            unit = Unit(uid=f"u{order}", order=order, source=source, time=str(item.get("time", "")),
                        span=str(item.get("span", "")), text=raw, tokens=count(raw), messages=item["messages"])
            method.write([unit])
            mapping[item["key"]] = unit.uid
            extra["next_order"] += 1
            added += 1
        extra["sources"][session] = {"generation": generation, "units": mapping}
        if added or obsolete or old != extra["sources"][session]:
            # Merges reference a particular visible view and are rebuilt after membership changes.
            extra.pop("view", None)
            clean_dream(extra, set(store.order))
            self._commit(store, extra)
        return {"added": added, "removed": len(obsolete), "notes": len(self.store)}

    def render(self, request: dict) -> dict:
        from flexamem.interface import Query
        from flexamem.llm.embed import embed_one
        from flexamem.memory.merge import MergeState
        from flexamem.methods.flow import FlowMethod
        from flexamem.types import MergeNode
        from flexamem.render.conversation import ConversationPieces, hybrid_candidates
        from flexamem.render.renderer import candidates

        allowance, query, live = request["allowance"], request["query"], request["live"]
        if isinstance(allowance, bool) or not isinstance(allowance, int) or allowance < 0:
            raise ValueError("allowance must be a non-negative integer")
        if not isinstance(query, str) or not isinstance(live, dict):
            raise ValueError("render requires query and live session generations")
        pruned = self.prune(live)
        extra = copy.deepcopy(self.extra)
        store = self._subset(self.store, set(self.store.order))
        current = extra["sources"].get(request["session"], {})
        exclude = set(request.get("exclude", []))
        excluded_ids = {uid for key, uid in current.get("units", {}).items() if key in exclude}
        for uid, row in extra.get("storage", {}).get("units", {}).items():
            if row["session"] == request["session"] and set(row["turn_keys"]) & exclude:
                excluded_ids.add(uid)
        view = self._subset(store, set(store.order) - excluded_ids)
        signature = hashlib.sha256(json.dumps(view.order).encode()).hexdigest()
        saved = extra.get("view", {})
        mode = os.environ.get("NANOBOT_FLEX_RETRIEVAL", "hybrid")
        if mode not in {"dense", "hybrid"}:
            raise ValueError("NANOBOT_FLEX_RETRIEVAL must be dense or hybrid")
        ranking = {}

        def ranker(store, query):
            if mode == "hybrid":
                return hybrid_candidates(store, query, ranking)
            result = candidates(store, query.emb, True, 0.5)
            ranking.update(query=query.text, policy="dense-original", ranking=[
                {"uid": uid, "dense_rank": i + 1, "dense_score": float(score)}
                for i, (uid, score) in enumerate(result)])
            return result

        method = FlowMethod(store=view, evolve=False, zoom=300, split=0.3, link_discount=0.5, workers=2,
                            candidate_ranker=ranker, diagnostics=True,
                            piece_index=ConversationPieces() if mode == "hybrid" else None)
        if saved.get("signature") == signature:
            ms = MergeState()
            ms.top = saved["top"]
            ms.nodes = {uid: MergeNode(**node) for uid, node in saved["nodes"].items()}
            ms.synced = saved["synced"]
            ms.n_merges = saved["n_merges"]
            ms.n_growing = saved["n_growing"]
            method.ms = ms
        started = time.monotonic()
        if allowance and len(view):
            reference = request.get("ref_allowance", allowance)
            if isinstance(reference, bool) or not isinstance(reference, int) or reference < 0:
                raise ValueError("Invalid reference allowance")
            rendered = method.render(Query(text=query, emb=embed_one(query)), allowance, reference)
            text, tokens, stats = rendered.text, rendered.tokens, rendered.stats
            trace = stats.setdefault("retrieval_trace", {})
            trace.update(ranking)
        else:
            text, tokens, stats = "", 0, {}
        extra["view"] = {
            "signature": signature, "top": method.ms.top,
            "nodes": {uid: asdict(node) for uid, node in method.ms.nodes.items()},
            "synced": method.ms.synced, "n_merges": method.ms.n_merges,
            "n_growing": method.ms.n_growing,
        }
        self._commit(store, extra)
        return {"text": text, "tokens": tokens,
                "stats": {**stats, "notes_available": len(view), "excluded_recent": len(excluded_ids),
                          "excluded_recent_ids": [uid for uid in store.order if uid in excluded_ids],
                          "pruned": pruned, "latency_s": round(time.monotonic() - started, 3)}}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    from filelock import FileLock

    args.state.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(args.state) + ".lock", timeout=0):
        serve(args.state)


def serve(path: Path) -> None:
    protocol = sys.stdout
    sys.stdout = sys.stderr
    engine = None
    for line in sys.stdin:
        request: dict[str, Any] = {}
        try:
            decoded = json.loads(line)
            if not isinstance(decoded, dict):
                raise ValueError("Request must be an object")
            request = decoded
            op = request.get("op")
            if op == "ping":
                result = {"backend": "flexamem", "python": sys.version.split()[0],
                          "package": importlib.metadata.version("flexamem")}
            else:
                if op not in {"sync", "render", "storage_status", "project", "dream_begin", "dream_poll", "dream_commit"}:
                    raise ValueError("Unknown memory operation")
                if engine is None:
                    engine = Engine(path)
                if op.startswith("dream_"):
                    result = getattr(engine.dream, op.removeprefix("dream_"))(request)
                elif op == "storage_status":
                    result = engine.storage.status(request)
                elif op == "project":
                    if __package__:
                        from .longterm_worker import project
                    else:
                        from longterm_worker import project
                    result = project(engine, request["live"])
                else:
                    result = engine.sync(request) if op == "sync" else engine.render(request)
            response = {"id": request.get("id"), "ok": True, "result": result}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            # Drop potentially mutated in-memory state; reload the last committed snapshot.
            if engine is not None:
                engine.dream.close()
            engine = None
            response = {"id": request.get("id"), "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(response, ensure_ascii=False), file=protocol, flush=True)
    if engine is not None:
        engine.dream.close()


if __name__ == "__main__":
    main()
