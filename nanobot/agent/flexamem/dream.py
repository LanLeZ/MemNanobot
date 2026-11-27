"""Manual and scheduled Flex Dream coordination, without native file-writing tools."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .bridge import FlexMemory


async def run_flex_dream(memory: FlexMemory, *, automatic: bool = False) -> dict:
    async with memory.dream_lock:
        return await _run(memory, automatic=automatic)


async def _run(memory: FlexMemory, *, automatic: bool) -> dict:
    if memory.closing or not memory.config.dream_enabled:
        return {"error": "Flex Dream is disabled; restart with -EnableDream", "had_input": False}
    memory.dream_task = asyncio.current_task()
    try:
        if memory.config.unit_target and not automatic:
            await memory.scan(flush=True)
        options = ({"storage": True, "automatic": automatic, "threshold": memory.config.dream_threshold,
                    "wait": memory.config.dream_wait} if memory.config.unit_target else {})
        result = await memory.worker.request("dream_begin", live=await memory._live(), **options)
        async with asyncio.timeout(memory.config.timeout):
            while result["status"] == "running":
                await asyncio.sleep(0.25)
                result = await memory.worker.request("dream_poll", batch_id=result["batch_id"])
            if result["status"] == "ready":
                result = await memory.worker.request("dream_commit", batch_id=result["batch_id"], live=await memory._live())
        if memory.config.unit_target:
            result["projection"] = await memory.worker.request("project", live=await memory._live())
            storage = await memory.worker.request("storage_status")
            failed = [row for row in storage.get("units", []) if row["status"] == "failed"]
            if failed:
                detail = ", ".join(f"{row['uid']} ({row['error']})" for row in failed[:5])
                result["error"] = f"Note writer failed for {detail}; raw Units retained. Fix the writer error and run /dream to retry"
            if result["projection"].get("status") == "pending":
                result["error"] = "Markdown projection failed; committed records retained, projection will retry"
        if result["status"] not in {"empty", "committed"}:
            result["error"] = result.get("error") or "Dream interrupted; run again to resume"
        return result
    except asyncio.CancelledError:
        await memory.worker.aclose()
        raise
    except TimeoutError:
        await memory.worker.aclose()
        return {"error": "Dream timed out; pending range retained", "had_input": True}
    except Exception as exc:
        return {"error": f"Dream failed ({type(exc).__name__}); pending range retained", "had_input": True}
    finally:
        memory.dream_task = None
