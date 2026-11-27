"""MVP1.2 storage contracts: real snapshot/writer/linker, deterministic external models."""
from __future__ import annotations

import copy
import json
import time
import threading
import unittest
from unittest.mock import patch

import test_worker as fixtures
from nanobot.agent.flexamem import longterm_worker as lt
from nanobot.agent.flexamem.worker import Engine


def turn(key, text="small question", tools=False):
    messages = [{"role": "user", "content": text}]
    if tools:
        messages += [{"role": "assistant", "content": "", "tool_calls": [
            {"id": "call1", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a.py"}'}}]},
            {"role": "tool", "tool_call_id": "call1", "content": "confirmed A接口 port 9237"}]
    return {"key": key, "messages": messages + [{"role": "assistant", "content": "answer"}], "span": key}


def entry(target="wiki", text="A uses 9237", uid="u0", quote="Atlas A port 9237", key="A interface"):
    return {"target": target, "key": key, "scope": "Atlas" if target == "wiki" else "global",
            "text": text, "explicit": True, "evidence": [{"uid": uid, "message_index": 0, "quote": quote}]}


class StorageTests(unittest.TestCase):
    setUp = fixtures.WorkerTests.setUp
    def tearDown(self):
        self.engine.dream.close()
        fixtures.WorkerTests.tearDown(self)

    def grouped(self, turns, session="a", generation="g1", target=10000, maximum=20000, **options):
        self.path = self.path.parent / "workspace/.flexamem/snapshot.json.gz" if self.path.parent.name != ".flexamem" else self.path
        self.engine.path = self.path
        return self.engine.sync({"session": session, "generation": generation, "units": turns,
            "grouping": {"target": target, "maximum": maximum, "idle": 60, "workers": 2}, **options})

    def finish(self, entries, live=None, automatic=False):
        live = live or {"a": "g1"}
        class ReviewModel:
            def call(self, *args, **kwargs):
                return {"status": "not_linked", "reason": "No supported dependency", "source_piece": -1, "target_piece": -1}
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()), \
             patch.object(lt, "extract", return_value={"entries": entries}):
            result = self.engine.dream.begin({"live": live, "storage": True, "automatic": automatic})
            if result["status"] == "running":
                self.engine.dream.future.result(timeout=5)
                result = self.engine.dream.commit({"live": live, "batch_id": result["batch_id"]})
        return result

    def test_group_short_turns_keep_tools_and_exact_coverage(self):
        turns = [turn("1"), turn("2", tools=True), turn("3")]
        self.assertEqual(self.grouped(turns)["notes"], 0)
        self.assertEqual(self.engine.storage.status({})["pending"]["a"], ["1", "2", "3"])
        result = self.grouped(turns, flush=True)
        self.assertEqual(result["notes"], 1)
        row = self.engine.extra["storage"]["units"]["u0"]
        self.assertEqual(row["turn_keys"], ["1", "2", "3"])
        self.assertEqual(json.loads(self.engine.store.notes["u0"].raw.splitlines()[3])["tool_calls"][0]["id"], "call1")
        self.assertEqual(self.grouped(turns, flush=True)["added"], 0)
        self.assertNotIn("raw", row)  # Successful Unit points to the immutable Note raw.

    def test_target_soft_max_and_oversize_do_not_split_turns(self):
        turns = [turn("1", "x" * 60), turn("2", "y" * 60), turn("3", "z" * 800)]
        from flexamem.llm.tokens import count
        from nanobot.agent.flexamem.storage_worker import encoded
        maximum = 2 * count(encoded(turns[0]["messages"])) - 1
        self.grouped(turns, target=maximum, maximum=maximum, flush=True)
        rows = list(self.engine.extra["storage"]["units"].values())
        self.assertEqual([r["turn_keys"] for r in rows], [["1"], ["2"], ["3"]])
        self.assertEqual(rows[0]["reason"], "maximum")
        self.assertTrue(rows[-1]["oversize"])
        self.assertIn("z" * 800, self.engine.store.notes["u2"].raw)

    def test_idle_tail_restart_explicit_scope_and_generation_boundaries(self):
        rows = [turn("1")]
        self.grouped(rows)
        self.engine.dream.close()
        self.engine = Engine(self.path)
        self.engine.extra["storage"]["sources"]["a"]["updated_at"] -= 61
        self.grouped(rows)
        self.assertEqual(self.engine.extra["storage"]["units"]["u0"]["reason"], "idle")
        rows += [turn("2", "请记住：以后都用中文回答")]
        self.grouped(rows)
        self.assertEqual(len(self.engine.store), 2)
        rows += [turn("3")]
        self.grouped(rows, scope="A")
        rows += [turn("4")]
        self.grouped(rows, scope="B", flush=True)
        self.assertEqual(self.engine.extra["storage"]["units"]["u2"]["scope"], "A")
        self.assertEqual(self.engine.extra["storage"]["units"]["u3"]["scope"], "B")
        self.grouped([turn("new")], generation="g2", flush=True)
        self.assertEqual(len(self.engine.store), 1)
        self.assertEqual(self.engine.store.order, ["u4"])

    def test_mvp10_migration_keeps_old_uid_raw_and_starts_new_boundary(self):
        old = turn("old")
        self.engine.sync({"session": "a", "generation": "g1", "units": [old]})
        before = copy.deepcopy(self.engine.store.notes["u0"])
        self.grouped([old, turn("new1"), turn("new2")], flush=True)
        self.assertEqual(self.engine.store.order, ["u0", "u1"])
        self.assertEqual(self.engine.store.notes["u0"].raw, before.raw)
        self.assertEqual(self.engine.store.notes["u0"].short, before.short)
        self.assertEqual(self.engine.extra["storage"]["units"]["u1"]["turn_keys"], ["new1", "new2"])

    def test_writer_failure_keeps_raw_and_cursor_cannot_skip_gap(self):
        original = fixtures.writer.flow_write
        def fail(note):
            if note.uid == "u0":
                raise RuntimeError("provider failure")
            original(note)
        with patch.object(fixtures.writer, "flow_write", side_effect=fail):
            result = self.grouped([turn("1"), turn("2")], target=1, maximum=1000)
        self.assertEqual(result["notes"], 0)
        self.assertEqual(result["writer_cursor"], -1)
        self.assertEqual(result["pending"]["a"], ["1", "2"])
        self.assertEqual(self.engine.extra["storage"]["units"]["u0"]["status"], "failed")
        self.assertEqual(self.grouped([turn("1"), turn("2")])["added"], 0)
        self.assertEqual(self.grouped([turn("1"), turn("2")], flush=True)["added"], 2)
        self.assertEqual(self.engine.extra["storage"]["writer_cursor"], 1)

    def test_snapshot_write_failure_leaves_recoverable_sealed_queue(self):
        self.grouped([turn("1")])
        original = self.engine._commit
        calls = 0
        def commit(store, extra):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("disk full at Note commit")
            original(store, extra)
        with patch.object(self.engine, "_commit", side_effect=commit), self.assertRaises(OSError):
            self.grouped([turn("1")], flush=True)
        self.engine.dream.close()
        self.engine = Engine(self.path)
        self.assertEqual(len(self.engine.store), 0)
        self.assertEqual(self.grouped([turn("1")])["added"], 1)

    def test_batch_writer_runs_independent_units_concurrently_in_source_order(self):
        barrier = threading.Barrier(2)
        original = fixtures.writer.flow_write
        def simultaneous(note):
            barrier.wait(timeout=3)
            original(note)
        with patch.object(fixtures.writer, "flow_write", side_effect=simultaneous):
            result = self.grouped([turn("1", "A content"), turn("2", "B content")], target=1, maximum=1000)
        self.assertEqual(result["added"], 2)
        self.assertEqual(self.engine.store.order, ["u0", "u1"])
        self.assertNotIn("B content", self.engine.store.notes["u0"].raw)
        self.assertNotIn("A content", self.engine.store.notes["u1"].raw)

    def test_overall_mvp10_to_cross_session_cards_profiles_and_source_cleanup(self):
        self.engine.sync({"session": "legacy", "generation": "g0", "units": [turn("old", "OLD_KEEP")]})
        a = [turn("a1", "Atlas A port 9237"), turn("a2", "A module configured", tools=True)]
        b = [turn("b1", "Atlas B must call A port 9237"), turn("b2", "请记住：以后都用中文回复")]
        self.grouped(a, session="a", flush=True)
        self.grouped(b, session="b", flush=True)
        live = {"legacy": "g0", "a": "g1", "b": "g1"}
        entries = [entry(uid="u1"), entry(uid="u2", quote="Atlas B must call A port 9237", key="B depends on A"),
                   entry("user", "用中文回复", uid="u2", quote="以后都用中文回复", key="language")]
        entries[-1]["evidence"][0]["message_index"] = 2
        def review(pairs):
            reviews = [{"source": p["source"], "target": p["target"], "status": "related", "reason": "Atlas B depends on A",
                        "evidence": [p["input"][s]["pieces"][0] for s in ("source", "target")]}
                       for p in pairs if {p["source"], p["target"]} == {"u1", "u2"}]
            return {"reviews": reviews, "model_calls": len(pairs)}
        with patch("nanobot.agent.flexamem.dream_worker.review_pairs", side_effect=review):
            self.finish(entries, live=live)
        self.assertEqual(self.engine.store.order, ["u0", "u1", "u2"])
        self.assertEqual(len(self.engine.extra["dream"]["relations"]), 1)
        self.assertEqual(lt.project(self.engine, live)["status"], "committed")
        root = self.path.parent.parent
        self.assertIn("用中文回复", (root / "USER.md").read_text(encoding="utf-8"))
        self.engine.dream.close()
        self.engine = Engine(self.path)
        self.assertEqual(self.grouped(a, session="a")["added"], 0)
        result = self.engine.render({"session": "new", "generation": "g1", "live": live,
                                    "query": "Atlas AB", "allowance": 3000, "exclude": []})
        self.assertIn("9237", result["text"])
        lt.project(self.engine, {"legacy": "g0", "b": "g1"})
        self.assertIn("u0", self.engine.store.notes)
        self.assertIn("u2", self.engine.store.notes)
        self.assertNotIn("u1", self.engine.store.notes)
        self.assertEqual(self.engine.extra["dream"]["relations"], {})
        active = [r for r in lt.state(self.engine.extra)["records"].values() if r["status"] == "active"]
        self.assertEqual({r["target"] for r in active}, {"user", "wiki"})
        from inspect_storage import inspect
        before = self.path.read_bytes()
        report = inspect(self.path.parent.parent, "u2")
        self.assertEqual(report["notes"], 2)
        self.assertEqual(report["legacy_note_ids"], ["u0"])
        self.assertIn("9237", report["selected_note"]["raw"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_longterm_profiles_wiki_versions_and_linked_only_storage(self):
        text = "Atlas A port 9237. 我长期只在广深找实习。以后都先核对工具结果再宣告完成。"
        self.grouped([turn("1", text)], flush=True)
        entries = [entry(), entry("user", "用户只在广深找实习", quote="我长期只在广深找实习", key="job location"),
                   entry("soul", "先核对工具结果再宣告完成", quote="以后都先核对工具结果再宣告完成", key="verify actions"),
                   entry("memory", "Shared runtime uses 9237", quote="Atlas A port 9237", key="runtime")]
        self.finish(entries)
        data = lt.state(self.engine.extra)
        self.assertEqual(len(data["records"]), 4)
        wiki = next(r for r in data["records"].values() if r["target"] == "wiki")
        self.assertEqual(wiki["access_policy"], "linked_only")
        self.assertEqual(len(self.engine.store), 1)  # No Wiki in dense/hybrid Note index.
        self.assertEqual(data["note_meta"]["u0"]["relevant_wiki"][0]["wiki_id"], wiki["id"])
        self.grouped([turn("1", text), turn("2", "Atlas A port 9240")], flush=True)
        self.finish([entry(text="A now uses 9240", uid="u1", quote="Atlas A port 9240")])
        wiki = lt.state(self.engine.extra)["records"][wiki["id"]]
        self.assertEqual(wiki["version"], 2)
        self.assertEqual(len(wiki["history"]), 1)
        self.assertEqual(len(self.engine.store), 2)

    def test_invalid_profile_evidence_is_rejected_and_can_retry(self):
        self.grouped([turn("1", "Atlas A port 9237")], flush=True)
        bad = entry("soul", quote="answer")
        bad["evidence"][0]["message_index"] = 1
        self.finish([bad])
        data = lt.state(self.engine.extra)
        self.assertEqual(data["cursors"]["user_soul"], -1)
        self.assertEqual(data["records"], {})
        self.assertEqual(data["error"], "ValueError")
        data["next_retry_at"] = 0
        self.finish([entry()])
        self.assertEqual(lt.state(self.engine.extra)["cursors"]["knowledge"], 0)

    def test_repeated_behavior_is_not_a_permanent_preference(self):
        self.grouped([turn("1", "这次请用中文")], flush=True)
        candidate = entry("user", quote="这次请用中文")
        candidate["explicit"] = False
        self.finish([candidate])
        self.assertEqual(lt.state(self.engine.extra)["records"], {})
        self.assertEqual(lt.state(self.engine.extra)["cursors"]["user_soul"], 0)

    def test_projection_preserves_human_blocks_retry_and_delete_cleans_derived_text(self):
        self.grouped([turn("1", "Atlas A port 9237")], flush=True)
        self.finish([entry(), entry("user", "USER_FACT", quote="Atlas A port 9237")])
        root = self.path.parent.parent
        (root / "USER.md").write_text("Human-owned instructions\n", encoding="utf-8")
        with patch.object(lt, "replace_block", side_effect=OSError("locked file")):
            self.assertEqual(lt.project(self.engine, {"a": "g1"})["status"], "pending")
        self.assertEqual(lt.project(self.engine, {"a": "g1"})["status"], "committed")
        text = (root / "USER.md").read_text(encoding="utf-8")
        self.assertIn("Human-owned instructions", text)
        self.assertIn("USER_FACT", text)
        memory = (root / "memory/MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("Wiki index", memory)
        self.assertNotIn("9237", memory)
        lt.project(self.engine, {})
        self.assertNotIn("USER_FACT", (root / "USER.md").read_text(encoding="utf-8"))
        self.assertIn("Human-owned instructions", (root / "USER.md").read_text(encoding="utf-8"))
        self.assertNotIn("9237", json.dumps(self.engine.extra, ensure_ascii=False))
        self.assertEqual(len(self.engine.store), 0)

    def test_automatic_threshold_timer_and_empty_run_avoid_model_calls(self):
        self.grouped([turn("1", "Atlas A port 9237")], flush=True)
        with patch("flexamem.llm.client.get_llm", side_effect=AssertionError("not due")):
            self.assertEqual(self.engine.dream.begin({"live": {"a": "g1"}, "storage": True, "automatic": True})["status"], "empty")
        self.engine.extra["storage"]["units"]["u0"]["created_at"] = time.time() - 901
        self.assertEqual(self.finish([entry()], automatic=True)["status"], "committed")
        with patch("flexamem.llm.client.get_llm", side_effect=AssertionError("no work")):
            self.assertEqual(self.engine.dream.begin({"live": {"a": "g1"}, "storage": True, "automatic": True})["status"], "empty")

    def test_source_reset_while_model_runs_cannot_commit_old_derived_entries(self):
        self.grouped([turn("1", "Atlas A port 9237")], flush=True)
        with patch("flexamem.llm.client.get_llm", return_value=fixtures.FixtureLLM()), patch.object(lt, "extract", return_value={"entries": [entry()]}):
            begun = self.engine.dream.begin({"live": {"a": "g1"}, "storage": True})
            self.engine.dream.future.result(timeout=5)
            self.engine.prune({"a": "g2"})
            result = self.engine.dream.commit({"live": {"a": "g2"}, "batch_id": begun["batch_id"]})
        self.assertEqual(result["status"], "failed")
        self.assertEqual(lt.state(self.engine.extra)["records"], {})
        self.assertNotIn("9237", json.dumps(self.engine.extra, ensure_ascii=False))

    def test_deleted_prior_wiki_context_invalidates_a_new_unit_calculation(self):
        self.grouped([turn("1", "Atlas A port 9237")], flush=True)
        self.finish([entry()])
        self.grouped([turn("b1", "Atlas A port 9240")], session="b", flush=True)
        class ReviewModel:
            def call(self, *args, **kwargs):
                return {"status": "not_linked", "reason": "No direct dependency", "source_piece": -1, "target_piece": -1}
        with patch("flexamem.llm.client.get_llm", return_value=ReviewModel()), \
             patch.object(lt, "extract", return_value={"entries": [entry(uid="u1", quote="Atlas A port 9240", text="A now uses 9240")]}), \
             patch.object(self.engine.store, "nearest", return_value=[]):
            begin = self.engine.dream.begin({"live": {"a": "g1", "b": "g1"}, "storage": True})
            self.engine.dream.future.result(timeout=5)
            # Only prior reference knowledge changes; selected Unit u1 remains valid.
            self.engine.prune({"b": "g1"})
            result = self.engine.dream.commit({"live": {"b": "g1"}, "batch_id": begin["batch_id"]})
        self.assertEqual(result["status"], "failed")
        self.assertIn("Long-term context changed", result["error"])
        self.assertTrue(all(r["status"] == "invalidated" for r in lt.state(self.engine.extra)["records"].values()))
        self.assertNotIn("9237", json.dumps(self.engine.extra, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
