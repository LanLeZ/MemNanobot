"""Main runtime contracts for grouped storage; no model API required."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from nanobot.agent.flexamem.bridge import FlexMemory, FlexMemoryConfig, completed_units
from nanobot.session.manager import Session


def messages(count=5):
    return [row for i in range(count) for row in (
        {"role": "user", "content": f"question {i}"}, {"role": "assistant", "content": f"answer {i}"})]


class StorageBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_and_partially_recent_units_keep_entire_raw_range(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = Session("a", messages=messages())
            keys = [row["key"] for row in completed_units(session.messages)]
            memory = FlexMemory(FlexMemoryConfig(Path("python"), root, recent_turns=1, unit_target=1000), AsyncMock())
            memory._live = AsyncMock(return_value={"a": session.generation})
            calls = []
            async def request(op, **payload):
                calls.append((op, payload))
                if op == "storage_status":
                    return {"pending": {"a": [keys[0]]}, "groups": {"a": [keys[2:]]}}
                return {"text": "", "stats": {}}
            memory.worker.request = request
            source = [{"role": "system", "content": "rules"}] + session.messages + [{"role": "user", "content": "next"}]
            with patch("nanobot.agent.flexamem.bridge.estimate_prompt_tokens_chain", return_value=(100, "fixture")):
                result = await memory.render_request(source, [], 10000, session=session, provider=None, model="fixture")
            self.assertEqual(result, source)
            self.assertEqual(calls[-1][1]["exclude"], keys)
            # With no pending first turn, a Unit overlapping recent must still stay whole.
            async def overlap(op, **payload):
                if op == "storage_status":
                    return {"pending": {"a": []}, "groups": {"a": [keys[2:]]}}
                return {"text": "", "stats": {}}
            memory.worker.request = overlap
            with patch("nanobot.agent.flexamem.bridge.estimate_prompt_tokens_chain", return_value=(100, "fixture")):
                result = await memory.render_request(source, [], 10000, session=session, provider=None, model="fixture")
            self.assertEqual([r["content"] for r in result if r["role"] == "user"], ["question 2", "question 3", "question 4", "next"])
            with patch("nanobot.agent.flexamem.bridge.estimate_prompt_tokens_chain", return_value=(10001, "fixture")), self.assertRaisesRegex(RuntimeError, "exceeds budget"):
                await memory.render_request(source, [], 10000, session=session, provider=None, model="fixture")

    async def test_inactive_session_scanner_and_shutdown_flush_read_committed_history(self):
        session = Session("a", messages=messages(2))
        sessions = AsyncMock()
        sessions.list_sessions.return_value = [{"key": "a"}]
        sessions.read.return_value = session
        sessions.read_header.return_value = session
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), unit_target=1000, unit_idle=.01), sessions)
        entered = asyncio.Event()
        calls = []
        async def request(op, **payload):
            calls.append((op, payload))
            if op == "sync":
                entered.set()
            return {"status": "unchanged"}
        memory.worker.request = request
        memory.worker.aclose = AsyncMock()
        memory.start()
        await asyncio.wait_for(entered.wait(), 2)
        await memory.aclose()
        syncs = [p for op, p in calls if op == "sync"]
        self.assertTrue(syncs[-1]["flush"])
        self.assertEqual(len(syncs[-1]["units"]), 2)
        self.assertIsNone(memory.maintenance_task)
        memory.worker.aclose.assert_awaited_once()

    async def test_stale_profile_projection_failure_blocks_context_use(self):
        session = Session("a", messages=messages(1))
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), unit_target=1000), AsyncMock())
        memory._live = AsyncMock(return_value={"a": session.generation})
        async def request(op, **payload):
            return {"status": "pending", "error": "PermissionError"} if op == "project" else {}
        memory.worker.request = request
        with self.assertRaisesRegex(RuntimeError, "projection is pending"):
            await memory.sync(session)

    async def test_threshold_and_timer_pass_through_shared_dream_lock(self):
        from nanobot.agent.flexamem.dream import run_flex_dream
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), unit_target=1000, dream_enabled=True,
                                dream_threshold=3, dream_wait=20), AsyncMock())
        memory._live = AsyncMock(return_value={})
        memory.scan = AsyncMock()
        calls = []
        async def request(op, **payload):
            calls.append((op, payload))
            return {"status": "empty", "had_input": False}
        memory.worker.request = request
        await asyncio.gather(run_flex_dream(memory, automatic=True), run_flex_dream(memory))
        begins = [p for op, p in calls if op == "dream_begin"]
        self.assertEqual([p["automatic"] for p in begins], [True, False])
        self.assertEqual(begins[0]["threshold"], 3)
        self.assertEqual(begins[0]["wait"], 20)
        memory.scan.assert_awaited_once_with(flush=True)

    async def test_dream_reports_failed_writer_instead_of_no_pending_notes(self):
        from nanobot.agent.flexamem.dream import run_flex_dream
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), unit_target=1000, dream_enabled=True), AsyncMock())
        memory.scan = AsyncMock()
        memory._live = AsyncMock(return_value={})
        async def request(op, **payload):
            if op == "storage_status":
                return {"units": [{"uid": "u0", "status": "failed", "error": "MemorySchemaError"}]}
            return {"status": "empty", "had_input": False}
        memory.worker.request = request
        result = await run_flex_dream(memory)
        self.assertIn("Note writer failed for u0", result["error"])
        self.assertIn("raw Units retained", result["error"])


if __name__ == "__main__":
    unittest.main()
