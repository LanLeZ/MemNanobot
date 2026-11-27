"""Run with Flex-Amem's Python. Real storage/render code, deterministic external models.

The byte tokenizer fixture uses tiktoken's actual encoding engine but is NOT
o200k_base. These tests do not measure real retrieval quality or provider costs.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import tiktoken

_encoding = tiktoken.Encoding(name="mvp-bytes", pat_str=r"(?s:.)",
                            mergeable_ranks={bytes([i]): i for i in range(256)}, special_tokens={})
# Avoid the network download during imports. All real counting/rendering uses this explicit fixture.
with patch.object(tiktoken, "get_encoding", return_value=_encoding):
    from nanobot.agent.flexamem.worker import Engine, configure_client
    from flexamem.llm import client, embed
    from flexamem.memory import linker, merge, writer
    from flexamem.render import views
    from flexamem.llm.tokens import count


class FixtureLLM:
    def call(self, role, prompt, **kwargs):
        if kwargs["phase"] == "write":
            return {"short": "Deployment configuration recorded", "keywords": ["deployment", "port", "configuration"],
                    "tags": ["project", "configuration"], "retrieval_desc": "Exact port and command in original record."}
        return "Earlier deployment and configuration work."


def vectors(texts):
    return np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(texts), 1))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "snapshot.json.gz"
        self.patches = [patch.object(writer, "get_llm", return_value=FixtureLLM()),
                        patch.object(merge, "get_llm", return_value=FixtureLLM()),
                        patch.object(linker, "embed", side_effect=vectors),
                        patch.object(views, "embed", side_effect=vectors),
                        patch.object(embed, "embed_one", return_value=np.array([1.0, 0.0], dtype=np.float32))]
        for item in self.patches:
            item.start()
        self.engine = Engine(self.path)

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def sync(self, session="a", generation="g1", key="turn1", text="port 9237"):
        return self.engine.sync({"session": session, "generation": generation, "units": [
            {"key": key, "messages": [{"role": "user", "content": text}], "span": "turn 1"}]})

    def render(self, allowance=3000, live=None, exclude=None):
        return self.engine.render({"session": "a", "generation": "g1", "query": "deployment port",
                                   "allowance": allowance, "live": live or {"a": "g1"}, "exclude": exclude or []})

    def test_idempotent_write_original_recovery_and_restart(self):
        from flexamem.llm.ledger import get_ledger
        get_ledger().record(phase="offline-test")
        self.assertTrue((self.path.parent / "ledger.jsonl").is_file())
        self.assertEqual(self.sync()["added"], 1)
        self.assertEqual(self.sync()["added"], 0)
        result = self.render()
        self.assertIn("9237", result["text"])
        self.assertLessEqual(count(result["text"]), 3000)
        trace = json.loads(json.dumps(result))["stats"]["retrieval_trace"]
        self.assertEqual(trace["query"], "deployment port")
        self.assertEqual(trace["candidates"][0]["uid"], "u0")
        self.assertEqual(trace["candidates"][0]["decision"], "raw")
        self.engine = Engine(self.path)
        self.assertEqual(self.sync()["added"], 0)
        self.assertIn("9237", self.render()["text"])

    def test_exclude_recent_and_prune_reset_or_deleted_sessions(self):
        self.sync()
        excluded = self.render(exclude=["turn1"])
        self.assertEqual(excluded["text"], "")
        self.assertEqual(excluded["stats"]["excluded_recent_ids"], ["u0"])
        self.assertEqual(self.render(live={"a": "new-generation"})["stats"]["notes_available"], 0)
        self.sync(session="b", text="DELETED_FACT")
        result = self.render(live={"a": "g1"})
        self.assertNotIn("DELETED_FACT", result["text"])

    def test_persisted_replay_bridge_and_real_render_exclude_the_same_units(self):
        # The two runtimes meet only at JSON, as in production. Capture real bridge
        # payloads in nanobot's environment, then execute them against the real engine.
        repo = Path(__file__).resolve().parents[1]
        native_python = repo / ".venv/Scripts/python.exe"
        if not native_python.is_file():
            self.skipTest("Local nanobot environment not installed")
        source = '''
import asyncio, copy, json, sys, tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
from nanobot.agent.flexamem.bridge import FlexMemory, FlexMemoryConfig
from nanobot.runtime_context import RuntimeContextBlock, append_runtime_context
from nanobot.session.manager import Session, SessionManager

class Capture:
    def __init__(self): self.calls = []
    async def request(self, op, **payload):
        self.calls.append(dict(op=op, **copy.deepcopy(payload)))
        return {"text": "", "stats": {}}

async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        workspace = root / "workspace"
        workspace.mkdir()
        manager = SessionManager(workspace, sessions_root=root / "sessions")
        session = Session("cli:replay")
        for i in range(3):
            content, marker = append_runtime_context("FACT_" + str(i), [RuntimeContextBlock("workspace", "INJECTED")])
            session.messages.append({"role": "user", "content": content, "input_id": str(i), "_runtime_context": marker})
            if i == 1:
                session.messages.extend([
                    {"role": "assistant", "content": "", "tool_calls": [{"id": "read1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
                    {"role": "tool", "tool_call_id": "read1", "content": "TOOL_FACT"},
                ])
            session.messages.append({"role": "assistant", "content": "answer " + str(i)})
        manager.save(session)
        session = manager._store.load(session.key)
        sessions = AsyncMock()
        sessions.list_sessions.return_value = []
        adapter = FlexMemory(FlexMemoryConfig(Path(sys.executable), root, recent_turns=2), sessions)
        capture = Capture()
        adapter.worker = capture
        await adapter.sync(session)
        await adapter.sync(session)
        prefix = [{"role": "system", "content": "rules"}]
        with patch('nanobot.agent.flexamem.bridge.estimate_prompt_tokens_chain', return_value=(100, 'fixture')):
            await adapter.render_request(prefix + session.get_history() + [{"role": "user", "content": "fresh"}], [], 10000, session=session, provider=None, model="fixture")
            session.messages.extend([{"role": "user", "content": "fresh"}, {"role": "assistant", "content": "done"}])
            await adapter.sync(session)
            await adapter.render_request(prefix + session.get_history() + [{"role": "user", "content": "next"}], [], 10000, session=session, provider=None, model="fixture")
        print(json.dumps(capture.calls))
asyncio.run(main())
'''
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        process = subprocess.run([str(native_python), "-c", source], cwd=repo, env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=45)
        self.assertEqual(process.returncode, 0, process.stderr)
        operations = json.loads(process.stdout)
        first, duplicate, render, advanced, render_advanced = operations
        self.assertEqual(self.engine.sync(first)["added"], 3)
        self.assertEqual(self.engine.sync(duplicate)["added"], 0)
        result = self.engine.render(render)
        self.assertEqual(result["stats"]["excluded_recent_ids"], ["u1", "u2"])
        self.assertEqual(result["stats"]["notes_available"], 1)
        self.assertIn("FACT_0", result["text"])
        self.assertNotIn("FACT_1", result["text"])
        self.assertNotIn("FACT_2", result["text"])
        self.assertNotIn("TOOL_FACT", result["text"])
        self.assertNotIn("INJECTED", result["text"])
        self.assertEqual(self.engine.sync(advanced)["added"], 1)
        self.engine = Engine(self.path)
        result = self.engine.render(render_advanced)
        self.assertEqual(result["stats"]["excluded_recent_ids"], ["u2", "u3"])
        self.assertIn("FACT_1", result["text"])
        self.assertIn("TOOL_FACT", result["text"])
        self.assertNotIn("FACT_2", result["text"])
        # A new session has no overlapping recent source: all old evidence is readable.
        result = self.engine.render({**render_advanced, "session": "cli:new", "exclude": []})
        self.assertEqual(result["stats"]["excluded_recent"], 0)
        self.assertIn("FACT_2", result["text"])

    def test_budget_degrades_to_excerpt_and_merge_state_survives_restart(self):
        long_text = "port 9237\n" + "irrelevant background. " * 400
        self.sync(text=long_text)
        result = self.render(allowance=700)
        self.assertLessEqual(count(result["text"]), 700)
        self.assertIn("u0", result["stats"].get("excerpted", []))
        units = [{"key": f"turn{i}", "messages": [{"role": "user", "content": f"port {9200+i}"}], "span": f"turn {i}"}
                 for i in range(12)]
        self.engine.sync({"session": "a", "generation": "g1", "units": units})
        self.render(allowance=450)
        merges = self.engine.extra["view"]["n_merges"]
        self.assertGreater(merges, 0)
        self.engine = Engine(self.path)
        self.assertEqual(self.engine.extra["view"]["n_merges"], merges)
        self.assertLessEqual(count(self.render(allowance=450)["text"]), 450)

    def test_failed_write_does_not_advance_committed_snapshot(self):
        self.sync()
        with patch.object(writer, "get_llm", side_effect=RuntimeError("API unavailable")):
            with self.assertRaisesRegex(RuntimeError, "API unavailable"):
                self.sync(key="different", text="new content")
        self.engine = Engine(self.path)
        self.assertEqual(len(self.engine.store), 1)
        self.assertIn("9237", self.render()["text"])

    def test_explicit_compatible_api_payload_uses_selected_json_and_token_fields(self):
        cfg = {"api_key_env": ["MVP_TEST_API_KEY"], "base_url": "https://example.invalid/v1",
               "roles": {"memory": {"model": "fixture", "max_tokens": 100}},
               "mvp_wire": {"json_mode": "json_object", "token_field": "max_tokens"}}
        with patch.dict(os.environ, {"MVP_TEST_API_KEY": "not-a-real-key", "FLEXAMEM_LLM_CACHE": str(self.path.parent / "llm.sqlite3")}), patch.object(client, "_LLM", None):
            configure_client(cfg)
            instance = client._LLM
            instance.client.close()
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"), finish_reason="stop")])
            create = MagicMock(return_value=response)
            instance.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            try:
                instance._request(cfg["roles"]["memory"], [{"role": "user", "content": "Return JSON"}], {"type": "object"})
                payload = create.call_args.kwargs
                self.assertEqual(payload["max_tokens"], 100)
                self.assertNotIn("max_completion_tokens", payload)
                self.assertEqual(payload["response_format"], {"type": "json_object"})
            finally:
                instance._cache._db.close()

    def test_json_object_contract_rejects_wrong_fields_before_cache_and_bypasses_old_cache(self):
        from nanobot.agent.flexamem.json_contract import MemorySchemaError
        cfg = {"api_key_env": ["MVP_TEST_API_KEY"], "base_url": "https://example.invalid/v1",
               "roles": {"memory": {"model": "fixture", "max_tokens": 100}},
               "mvp_wire": {"json_mode": "json_object", "token_field": "max_tokens"}}
        good = {"short": "Atlas A recorded", "keywords": ["Atlas"], "tags": ["project"], "retrieval_desc": "A interface evidence"}
        bad = {"note": good["short"], **{k: v for k, v in good.items() if k != "short"}}
        schema = writer.P.FLOW_WRITER_SCHEMA
        def response(value):
            return SimpleNamespace(usage=None, choices=[SimpleNamespace(finish_reason="stop",
                                   message=SimpleNamespace(content=json.dumps(value)))])
        with patch.dict(os.environ, {"MVP_TEST_API_KEY": "fixture", "FLEXAMEM_LLM_CACHE": str(self.path.parent / "json-contract.sqlite3")}), patch.object(client, "_LLM", None):
            configure_client(cfg)
            instance = client._LLM
            instance.client.close()
            create = MagicMock(side_effect=[response(bad), response(good)])
            instance.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            try:
                old_key = client._cache_key(instance.role("memory"), [{"role": "user", "content": "Unit raw"}], schema, None)
                instance._cache.put(old_key, {"out": bad, "usage": {}, "usage_v": 2})
                with self.assertRaisesRegex(MemorySchemaError, "missing required field short"):
                    instance.call("memory", "Unit raw", schema=schema, phase="write", cache=True)
                self.assertEqual(instance._cache._db.execute("SELECT count(*) FROM c").fetchone()[0], 1)
                self.assertIn('"short"', create.call_args.kwargs["messages"][0]["content"])
                self.assertEqual(instance.call("memory", "Unit raw", schema=schema, phase="write", cache=True), good)
                self.assertEqual(instance.cached("memory", "Unit raw", schema=schema), good)
                self.assertEqual(instance.call("memory", "Unit raw", schema=schema, phase="write", cache=True), good)
                self.assertEqual(create.call_count, 2)
            finally:
                instance._cache._db.close()

    def test_memory_key_is_separate_and_never_falls_back_to_answer_key(self):
        cfg = {"api_key_env": ["FLEXAMEM_API_KEY"], "base_url": "https://example.invalid/v1", "roles": {}}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "answer-key", "FLEXAMEM_API_KEY": "memory-key"}):
            instance = client.LLM(cfg, cache_path=self.path.parent / "key-test.sqlite3")
            try:
                self.assertEqual(instance.api_key, "memory-key")
            finally:
                instance.client.close()
                instance._cache._db.close()
            del os.environ["FLEXAMEM_API_KEY"]
            with self.assertRaises(client.LLMError):
                client.LLM(cfg, cache_path=self.path.parent / "missing-key.sqlite3")


if __name__ == "__main__":
    unittest.main()
