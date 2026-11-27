"""Main-process Dream API and coordination contracts (stdlib unittest)."""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from nanobot.agent.dream import run_dream
from nanobot.agent.flexamem.bridge import FlexMemory, FlexMemoryConfig
from nanobot.webui.dream_api import DreamReports
from nanobot.webui.ws_http import GatewayHTTPHandler


class DreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_flex_entry_serializes_manual_and_periodic_and_skips_native_tools(self):
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), dream_enabled=True), AsyncMock())
        memory._live = AsyncMock(return_value={"a": "g"})
        calls = []
        entered, release = asyncio.Event(), asyncio.Event()

        async def request(operation, **payload):
            calls.append(operation)
            if operation == "dream_begin":
                if calls.count("dream_begin") > 1:
                    return {"status": "empty", "had_input": False}
                entered.set()
                await release.wait()
                return {"status": "ready", "batch_id": "batch", "had_input": True}
            return {"status": "committed", "batch_id": "batch", "had_input": True}

        memory.worker.request = request
        loop = SimpleNamespace(context=SimpleNamespace(external_memory=True, memory=SimpleNamespace(dream_lock=asyncio.Lock())),
                               flex_memory=memory)
        first = asyncio.create_task(run_dream(loop, commit_prefix="periodic"))
        await entered.wait()
        second = asyncio.create_task(run_dream(loop, commit_prefix="manual"))
        await asyncio.sleep(0)
        self.assertEqual(calls, ["dream_begin"])
        release.set()
        a, b = await asyncio.gather(first, second)
        self.assertTrue(a.changed)
        self.assertEqual(a.batch_id, "batch")
        self.assertFalse(b.had_input)
        self.assertEqual(calls, ["dream_begin", "dream_commit", "dream_begin"])

    async def test_shutdown_cancels_calculation_without_advancing_or_hanging(self):
        memory = FlexMemory(FlexMemoryConfig(Path("python"), Path("."), dream_enabled=True), AsyncMock())
        memory._live = AsyncMock(return_value={})
        entered = asyncio.Event()

        async def request(operation, **payload):
            entered.set()
            await asyncio.Event().wait()

        memory.worker.request = request
        memory.worker.aclose = AsyncMock()
        from nanobot.agent.flexamem.dream import run_flex_dream
        task = asyncio.create_task(run_flex_dream(memory))
        await entered.wait()
        await memory.stop_dream()
        self.assertTrue(task.cancelled())
        memory.worker.aclose.assert_awaited_once()
        self.assertIn("disabled", (await run_flex_dream(memory))["error"])

    async def test_reports_recheck_generation_hide_deleted_evidence_and_scope_profile(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"NANOBOT_MEMORY_MODE": "flexamem"}):
            workspace = Path(directory)
            raw = json.dumps({"role": "user", "content": "Atlas secret-marker"})
            note = {"uid": "u0", "order": 0, "raw": raw, "short": "Atlas", "span": "turn 1", "time": "", "links": []}
            other = {**note, "uid": "u1", "order": 1}
            evidence = {"uid": "u0", "raw_hash": hashlib.sha256(raw.encode()).hexdigest(), "message_index": 0,
                        "field": "content", "role": "user", "start": 0, "end": 5, "text": "Atlas"}
            review = {"source": "u0", "target": "u1", "status": "related", "reason": "SECRET REASON", "evidence": [evidence, {**evidence, "uid": "u1"}]}
            batch = {"id": "batch", "status": "committed", "targets": ["u0", "u1"], "reviews": [review], "counts": {"related": 1, "not_linked": 0, "evidence_limited": 0}}
            payload = {"notes": [note, other], "extra": {"sources": {"a": {"generation": "g", "units": {"k": "u0", "k2": "u1"}}},
                                                  "dream": {"cursor": 0, "batches": [batch]}}}
            sessions = SimpleNamespace(state=AsyncMock())
            sessions.state.list_sessions.return_value = [{"key": "a"}]
            sessions.state.read_header.return_value = SimpleNamespace(key="a", generation="g", policy=SimpleNamespace(persist=True, log_content=True))
            api = DreamReports(workspace, sessions)
            api.path.parent.mkdir()
            with gzip.open(api.path, "wt") as stream:
                json.dump(payload, stream)
            report = await api.read()
            self.assertEqual(report["nodes"][0]["uid"], "u0")
            self.assertEqual(len(report["reviews"]), 1)
            self.assertEqual((await api.read(offset=50))["batch"], None)
            with self.assertRaises(ValueError):
                await api.read(uid="u0", store_id="other-profile")
            self.assertTrue((await api.read(uid="u0", store_id=api.store_id))["available"])
            sessions.state.read_header.return_value.generation = "new"
            filtered = await api.read()
            self.assertEqual(filtered["nodes"], [])
            self.assertEqual(filtered["reviews"], [])
            self.assertNotIn("SECRET REASON", json.dumps(filtered))
            self.assertFalse((await api.read(uid="u0", store_id=api.store_id))["available"])

    async def test_public_http_route_requires_auth_and_has_no_path_or_mutation_parameter(self):
        handler = SimpleNamespace(check_api_token=lambda request: False, dream_reports=SimpleNamespace(read=AsyncMock()))
        request = SimpleNamespace(path="/api/webui/dream")
        response = await GatewayHTTPHandler._dispatch_resolved(handler, None, request, "/api/webui/dream")
        self.assertEqual(response.status_code, 401)
        handler.dream_reports.read.assert_not_awaited()
        handler.check_api_token = lambda request: True
        for query in ("?path=../../secret", "?offset=-1", "?uid=a&uid=b", "?run=true"):
            request.path = "/api/webui/dream" + query
            response = await GatewayHTTPHandler._dispatch_resolved(handler, None, request, "/api/webui/dream")
            self.assertEqual(response.status_code, 400)
        request.path = "/api/webui/dream?batch_id=batch"
        handler.dream_reports.read.return_value = {"schema_version": 1, "enabled": True, "batches": []}
        response = await GatewayHTTPHandler._dispatch_resolved(handler, None, request, "/api/webui/dream")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
