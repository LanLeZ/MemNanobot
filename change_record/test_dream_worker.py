"""Dream storage/concurrency contracts. Run with Flex's Python; no network/API calls."""
from __future__ import annotations

import copy
import json
import threading
import time
import unittest
from unittest.mock import patch

import test_worker as fixtures
from nanobot.agent.flexamem.dream_worker import windows
from nanobot.agent.flexamem.worker import Engine


class ReviewModel:
    def __init__(self):
        self.calls = 0

    def call(self, _role, prompt, **kwargs):
        self.calls += 1
        data = json.loads(prompt.split("\n", 1)[1])
        related = all("Atlas" in str(data[side]["pieces"]) for side in ("source", "target"))
        return {"status": "related" if related else "not_linked", "reason": "Same Atlas task" if related else "Different tasks",
                "source_piece": 0 if related else -1, "target_piece": 0 if related else -1}


class DreamWorkerTests(unittest.TestCase):
    setUp = fixtures.WorkerTests.setUp
    tearDown = fixtures.WorkerTests.tearDown
    sync = fixtures.WorkerTests.sync
    render = fixtures.WorkerTests.render

    def seed(self):
        for session, text in (("a", "Atlas port 9237"), ("b", "Atlas deployment troubleshooting"), ("c", "Java interface")):
            self.sync(session=session, text=text)

    def finish(self, live=None):
        self.engine.dream.future.result(timeout=5)
        batch_id = self.engine.dream.batch_id
        return self.engine.dream.commit({"batch_id": batch_id, "live": live or {"a": "g1", "b": "g1", "c": "g1"}})

    def test_committed_reviews_preserve_notes_reader_and_resume_after_ack_loss(self):
        self.seed()
        before = copy.deepcopy(self.engine.store.notes)
        rendered = self.render(live={"a": "g1", "b": "g1", "c": "g1"})["text"]
        model = ReviewModel()
        with patch("flexamem.llm.client.get_llm", return_value=model):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            result = self.finish()
        self.assertEqual(result["status"], "committed")
        self.assertEqual(model.calls, 3)
        reviews = self.engine.extra["dream"]["batches"][0]["reviews"]
        self.assertEqual([r["status"] for r in reviews].count("related"), 1)
        self.assertEqual([r["status"] for r in reviews].count("not_linked"), 2)
        for uid, note in before.items():
            after = self.engine.store.notes[uid]
            for field in ("raw", "short", "keywords", "tags", "desc", "links"):
                self.assertEqual(getattr(note, field), getattr(after, field))
            self.assertTrue((note.emb == after.emb).all())
        self.assertEqual(self.render(live={"a": "g1", "b": "g1", "c": "g1"})["text"], rendered)
        self.engine.dream.close()
        self.engine = Engine(self.path)
        # A caller that lost the commit response can recover without calculating again.
        self.assertEqual(self.engine.dream.poll({"batch_id": result["batch_id"]})["status"], "committed")
        with patch("flexamem.llm.client.get_llm", side_effect=AssertionError("No second API call")):
            self.assertEqual(self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})["status"], "empty")
        for evidence in reviews[0]["evidence"]:
            raw = self.engine.store.notes[evidence["uid"]].raw
            row = json.loads(raw.splitlines()[evidence["message_index"]])
            self.assertEqual(row[evidence["field"]][evidence["start"]:evidence["end"]], evidence["text"])

    def test_background_wait_does_not_block_front_sync_render_or_overwrite_latest_state(self):
        self.seed()
        entered, release = threading.Event(), threading.Event()
        model = ReviewModel()

        def paused(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test release missing")
            return model.call(*args, **kwargs)

        with patch("flexamem.llm.client.get_llm", return_value=type("Model", (), {"call": staticmethod(paused)})()):
            first = self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            self.assertTrue(entered.wait(3))
            try:
                self.assertEqual(self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})["batch_id"], first["batch_id"])
                self.sync(session="d", text="A new unrelated note")
                result = self.render(live={"a": "g1", "b": "g1", "c": "g1", "d": "g1"})
                self.assertEqual(result["stats"]["notes_available"], 4)
            finally:
                release.set()
            self.finish(live={"a": "g1", "b": "g1", "c": "g1", "d": "g1"})
        self.assertEqual(len(self.engine.store), 4)
        self.assertEqual(self.engine.extra["dream"]["cursor"], 2)
        self.assertIn("d", self.engine.extra["sources"])
        self.assertIn("view", self.engine.extra)

    def test_invalid_model_output_is_atomic_retryable_and_restart_recovers_range(self):
        self.seed()
        bad = type("Bad", (), {"call": staticmethod(lambda *a, **k: {"status": "related", "reason": "x", "source_piece": 99, "target_piece": 0})})()
        with patch("flexamem.llm.client.get_llm", return_value=bad):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            try:
                self.engine.dream.future.result(timeout=3)
            except ValueError:
                pass
            self.assertEqual(self.engine.dream.poll({"batch_id": self.engine.dream.batch_id})["status"], "failed")
        self.assertEqual(self.engine.extra["dream"]["cursor"], -1)
        self.assertEqual(self.engine.extra["dream"]["relations"], {})
        self.engine.dream.close()
        self.engine = Engine(self.path)
        retry_time = time.time() + 1000
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()), patch("nanobot.agent.flexamem.dream_worker.time.time", return_value=retry_time):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            self.finish()
        self.assertEqual(self.engine.extra["dream"]["batches"][0]["attempts"], 2)

    def test_deleted_candidate_and_reset_target_cannot_commit_old_evidence(self):
        self.seed()
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            result = self.finish(live={"a": "new-generation", "c": "g1"})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.engine.extra["dream"]["cursor"], -1)
        self.assertEqual(self.engine.store.order, ["u2"])
        self.assertEqual(self.engine.extra["dream"]["relations"], {})

    def test_failed_snapshot_save_and_interrupted_process_keep_pending_cursor(self):
        self.seed()
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            self.engine.dream.future.result(timeout=3)
            with patch.object(self.engine.store, "save", side_effect=OSError("disk failure")):
                with self.assertRaises(OSError):
                    self.finish()
        self.engine.dream.close()
        self.engine = Engine(self.path)
        self.assertEqual(self.engine.extra["dream"]["cursor"], -1)
        self.assertEqual(self.engine.extra["dream"]["relations"], {})
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()):
            self.engine.dream.begin({"live": {"a": "g1", "b": "g1", "c": "g1"}})
            self.finish()

    def test_order_holes_and_deleted_review_text_are_cleaned(self):
        self.seed()
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()):
            self.engine.dream.begin({"live": {"a": "g1", "c": "g1"}})
            self.finish(live={"a": "g1", "c": "g1"})
        self.assertEqual(self.engine.extra["dream"]["cursor"], 2)
        self.engine.prune({"c": "g1"})
        self.assertEqual(self.engine.extra["dream"]["batches"][0]["reviews"], [])

    def test_tool_evidence_coordinates_are_decoded_field_offsets(self):
        raw = json.dumps({"role": "assistant", "content": "", "tool_calls": [
            {"function": {"arguments": '{"path":"atlas.md","content":"Atlas port 9237"}'}}]}, ensure_ascii=False)
        result = windows({"uid": "u0", "raw": raw})
        self.assertEqual(result[0]["field"], "tool_calls.0.function.arguments")
        self.assertEqual(result[0]["text"], json.loads(raw)["tool_calls"][0]["function"]["arguments"])


if __name__ == "__main__":
    unittest.main()
