"""Run with nanobot's Python: stdlib unittest, no network or paid API."""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from nanobot.agent.context import ContextBuilder
from nanobot.agent.flexamem.bridge import FlexMemory, FlexMemoryConfig, MemoryWorker, completed_units
from nanobot.agent.loop import AgentLoop
from nanobot.agent.tools.filesystem import ReadFileTool
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.bus.queue import MessageBus
from nanobot.providers.base import LLMProvider, LLMResponse, LLMUsage, ToolCallRequest
from nanobot.runtime_context import RuntimeContextBlock, append_runtime_context
from nanobot.session.manager import Session


def turn(question="port?", answer="port 9237"):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


class Provider(LLMProvider):
    def __init__(self, path=None):
        super().__init__(provider_name="mvp-test")
        self.requests = []
        self.path = path

    def get_default_model(self):
        return "fixture"

    def estimate_prompt_tokens(self, messages, tools=None, model=None):
        return len(json.dumps(messages, ensure_ascii=False)) + len(json.dumps(tools)), "fixture-chars"

    async def chat(self, messages, **kwargs):
        self.requests.append(copy.deepcopy(messages))
        if self.path is not None and len(self.requests) == 1:
            return LLMResponse(content=None, usage=LLMUsage.reported(input_tokens=100, output_tokens=10), tool_calls=[
                ToolCallRequest(id="read1", name="read_file", arguments={"path": str(self.path)}),
            ])
        return LLMResponse(content="answer from fixture", usage=LLMUsage.reported(input_tokens=100, output_tokens=10))


class FixtureWorker:
    def __init__(self):
        self.calls = []

    async def request(self, op, **payload):
        self.calls.append((op, payload))
        if op == "sync":
            return {"added": len(payload["units"])}
        return {"text": "EVIDENCE: original deployment port is 9237", "stats": {"fixture": True}}

    async def aclose(self):
        pass


class UnitTests(unittest.TestCase):
    def test_replayed_runtime_context_keeps_unit_identity_and_visible_text(self):
        for content in ("User wrote [Runtime Context] literally", [{"type": "text", "text": "visible text"}]):
            with self.subTest(content=content):
                augmented, marker = append_runtime_context(content, [RuntimeContextBlock("workspace", "INJECTED")])
                session = Session("cli:replay", messages=[
                    {"role": "user", "content": augmented, "input_id": "input-1", "_runtime_context": marker},
                    {"role": "assistant", "content": "done"},
                ])
                original = copy.deepcopy(session.messages)
                replay = session.get_history()
                self.assertEqual(replay[0]["content"], augmented)
                self.assertEqual(replay[0]["_meta"]["input_id"], "input-1")
                written = completed_units(session.messages)
                self.assertEqual(completed_units(replay)[0]["key"], written[0]["key"])
                expected = content if isinstance(content, str) else "visible text"
                self.assertEqual(written[0]["messages"][0]["content"], expected)
                self.assertEqual(session.get_history(include_runtime_context=False)[0]["content"], content)
                replay[0]["_meta"]["runtime_context"]["version"] = 999
                self.assertEqual(session.messages, original)

    def test_runtime_context_is_not_reingested_and_tool_tail_waits(self):
        rows = turn()
        rows[0]["content"] += "\n\nINJECTED"
        rows[0]["_runtime_context"] = {"version": 1, "suffix": "INJECTED"}
        complete = completed_units(rows)
        self.assertEqual(complete[0]["messages"][0]["content"], "port?")
        tool_turn = [{"role": "user", "content": "read"},
                     {"role": "assistant", "content": "", "tool_calls": [{"id": "x"}]}]
        self.assertEqual(completed_units(tool_turn), [])
        tool_turn += [{"role": "tool", "tool_call_id": "x", "content": "file"},
                      {"role": "assistant", "content": "done"}]
        self.assertEqual(len(completed_units(tool_turn)), 1)
        self.assertEqual(completed_units(rows)[0]["key"], complete[0]["key"])

    def test_external_context_omits_legacy_memory_and_summary_keeps_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "memory").mkdir()
            (root / "memory/MEMORY.md").write_text("LEGACY_ONLY", encoding="utf-8")
            (root / "USER.md").write_text("PROFILE_ONLY", encoding="utf-8")
            builder = ContextBuilder(root)
            native = builder.build_system_prompt(session_summary={"text": "OLD_SUMMARY", "last_active": "now"})
            self.assertIn("LEGACY_ONLY", native)
            builder.external_memory = True
            external = builder.build_system_prompt(session_summary={"text": "OLD_SUMMARY", "last_active": "now"})
            self.assertNotIn("LEGACY_ONLY", external)
            self.assertNotIn("OLD_SUMMARY", external)
            self.assertIn("PROFILE_ONLY", external)


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile = tempfile.TemporaryDirectory()
        self.config_patch = patch("nanobot.config.loader._current_config_path", Path(self.profile.name) / "config.json")
        self.config_patch.start()
        self.addCleanup(self.profile.cleanup)
        self.addCleanup(self.config_patch.stop)

    async def test_recent_window_replaces_old_history_and_budget_failure_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions = AsyncMock()
            sessions.list_sessions.return_value = []
            adapter = FlexMemory(FlexMemoryConfig(Path(sys.executable), root, recent_turns=1), sessions)
            fixture = FixtureWorker()
            adapter.worker = fixture
            session = Session("cli:a")
            raw = [{"role": "system", "content": "rules"}] + turn("OLD_RAW", "old") + turn("recent", "recent answer") + [{"role": "user", "content": "fresh"}]
            result = await adapter.render_request(raw, [], 5000, session=session, provider=Provider(), model="fixture")
            self.assertNotIn("OLD_RAW", json.dumps(result))
            self.assertIn("recent answer", json.dumps(result))
            self.assertIn("EVIDENCE", json.dumps(result))
            self.assertEqual(len(fixture.calls[-1][1]["exclude"]), 1)
            self.assertEqual(raw[1]["content"], "OLD_RAW")
            with self.assertRaisesRegex(RuntimeError, "Recent input alone exceeds"):
                await adapter.render_request(raw, [], 1, session=session, provider=Provider(), model="fixture")

    async def test_worker_ping_reuses_child_and_shutdown_reaps_it(self):
        flex_python = Path(__file__).resolve().parents[2].parent / "Flex-Amem/.venv/Scripts/python.exe"
        if not flex_python.is_file():
            self.skipTest("Local Flex-Amem environment not installed")
        with tempfile.TemporaryDirectory() as directory:
            worker = MemoryWorker(FlexMemoryConfig(flex_python, Path(directory), timeout=30))
            try:
                result = await worker.request("ping")
                self.assertEqual(result["backend"], "flexamem")
                process = worker.process
                await worker.request("ping")
                self.assertIs(worker.process, process)
            finally:
                await worker.aclose()
            self.assertIsNotNone(process.returncode)

    async def test_real_loop_two_model_rounds_keep_raw_tools_out_of_memory_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = root / "example.txt"
            text.write_text("TOOL_EVIDENCE", encoding="utf-8")
            provider = Provider(text)
            tools = ToolRegistry()
            tools.register(ReadFileTool(workspace=root, allowed_dir=root))
            with patch.dict(os.environ, {"NANOBOT_MEMORY_MODE": "flexamem", "NANOBOT_FLEX_PYTHON": sys.executable}):
                loop = AgentLoop(bus=MessageBus(), provider=provider, workspace=root,
                                 model="fixture", tool_registry=tools, max_iterations=3)
            adapter = loop.flex_memory
            self.assertIsNotNone(adapter)
            self.assertFalse(loop.consolidator.enabled)
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                await loop.consolidator.summarize_transcript([], None, runtime=None, session_key="test", tools=[])
            from nanobot.agent.dream import run_dream
            self.assertIn("disabled", (await run_dream(loop, commit_prefix="test")).error)
            fixture = FixtureWorker()
            adapter.worker = fixture
            try:
                await loop.process_direct("Read example.txt", session_key="cli:integration")
                self.assertEqual(len(provider.requests), 2)
                self.assertTrue(all("EVIDENCE: original" in json.dumps(rows) for rows in provider.requests))
                self.assertIn("TOOL_EVIDENCE", json.dumps(provider.requests[1]))
                stored = await loop.sessions.state.read("cli:integration")
                self.assertNotIn("EVIDENCE: original", json.dumps(stored.messages))
                self.assertIn("TOOL_EVIDENCE", json.dumps(stored.messages))
                self.assertTrue(any(op == "sync" and payload["units"] for op, payload in fixture.calls))
            finally:
                await loop.aclose()

    async def test_native_loop_keeps_legacy_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "memory").mkdir()
            (root / "memory/MEMORY.md").write_text("NATIVE_FACT", encoding="utf-8")
            provider = Provider()
            with patch.dict(os.environ, {"NANOBOT_MEMORY_MODE": "native"}):
                loop = AgentLoop(bus=MessageBus(), provider=provider, workspace=root,
                                 model="fixture", tool_registry=ToolRegistry())
            try:
                await loop.process_direct("hello", session_key="cli:native")
                self.assertIn("NATIVE_FACT", json.dumps(provider.requests[0]))
            finally:
                await loop.aclose()


if __name__ == "__main__":
    unittest.main()
