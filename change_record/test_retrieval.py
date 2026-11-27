"""Offline retrieval contracts; run in Flex's environment, no model downloads."""
from __future__ import annotations

import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

# Reuse the explicit byte-token fixture and offline writer from worker tests.
from test_worker import FixtureLLM, vectors
from flexamem.interface import Query
from flexamem.memory import merge
from flexamem.memory.store import NoteStore
from flexamem.methods.flow import FlowMethod
from flexamem.render import views
from flexamem.render.conversation import ConversationPieces, hybrid_candidates, terms
from flexamem.render.renderer import render_flow
from flexamem.memory.merge import MergeState
from flexamem.types import Note


def fixture_store():
    store = NoteStore()
    rows = [
        ("u0", "Java interface", "unrelated Java explanation " * 8, [1.0, 0.0]),
        ("u1", "Fictional service operations", "无关背景\n" * 80 + "健康检查必须校验 state=ok，降级时为 state=degraded。\n" + "更多背景\n" * 80, [0.1, 0.9]),
    ]
    for order, (uid, short, text, vector) in enumerate(rows):
        raw = json.dumps({"role": "assistant", "content": text}, ensure_ascii=False)
        store.add(Note(uid=uid, order=order, source="conversation", time="", span="turn 1", raw=raw,
                       raw_tokens=len(raw), short=short, emb=np.array(vector, dtype=np.float32)))
    return store


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.patches = [patch.object(views, "embed", side_effect=vectors),
                        patch.object(merge, "get_llm", return_value=FixtureLLM())]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_diagnostics_preserve_text_and_report_budget_skip_and_exact_drop(self):
        store = fixture_store()
        results = []
        for diagnostics in (False, True):
            result = render_flow(store, MergeState(), np.array([1.0, 0.0]), 400,
                                 candidate_order=[("u0", 1.0), ("u1", 0.5)], diagnostics=diagnostics)
            results.append(result)
        self.assertEqual(results[0].text, results[1].text)
        trace = results[1].stats["retrieval_trace"]["candidates"]
        self.assertEqual(trace[1]["decision"], "budget_skipped")
        self.assertGreater(trace[1]["raw_cost"], trace[1]["room_before"])
        # Exact final counting may retract a previously selected expansion.
        with patch('flexamem.render.renderer.count', side_effect=lambda text: 9999 if "full record" in text else 1):
            result = render_flow(store, MergeState(), np.array([1.0, 0.0]), 500,
                                 candidate_order=[("u0", 1.0)], diagnostics=True)
        self.assertEqual(result.stats["retrieval_trace"]["candidates"][0]["decision"], "exact_budget_dropped")

    def test_hybrid_promotes_chinese_evidence_and_recovers_decoded_original_without_files(self):
        store = fixture_store()
        before = copy.deepcopy(store.notes["u1"].__dict__)
        query = Query("健康检查降级时要校验什么？", np.array([1.0, 0.0]))
        diagnostic = {}
        ranked = hybrid_candidates(store, query, diagnostic)
        self.assertEqual(ranked[0][0], "u1")
        self.assertIn("健康", terms(query.text))
        method = FlowMethod(store=store, evolve=False, zoom=180, split=0.2, diagnostics=True,
                            candidate_ranker=lambda s, q: hybrid_candidates(s, q, diagnostic),
                            piece_index=ConversationPieces())
        # The reader has only saved notes: even accidental direct document reads fail.
        with patch('pathlib.Path.read_text', side_effect=AssertionError("file access disabled")):
            result = method.render(query, 900)
        self.assertIn("u1", result.stats["excerpted"])
        self.assertIn("state=ok", result.text)
        self.assertIn("state=degraded", result.text)
        self.assertIn("message 1, assistant", result.text)
        self.assertEqual(store.notes["u1"].raw, before["raw"])
        self.assertTrue(np.array_equal(store.notes["u1"].emb, before["emb"]))
        self.assertLessEqual(result.tokens, 900)

    def test_answer_harness_exposes_only_evidence_and_no_tools(self):
        from evaluate_retrieval import answer_only

        api = MagicMock()
        api.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="不知道", tool_calls=[]), finish_reason="stop")],
            usage=None)
        connection = MagicMock()
        connection.__enter__.return_value = api
        cfg = {"roles": {"memory": {"model": "fixture"}}, "base_url": "https://example.invalid",
               "mvp_wire": {"token_field": "max_tokens"}}
        with patch.dict(os.environ, {"FLEXAMEM_API_KEY": "fixture-not-real"}), \
                patch('openai.OpenAI', return_value=connection), \
                patch('pathlib.Path.read_text', side_effect=AssertionError("document reads disabled")):
            result = answer_only(cfg, "[u1] a path /private/manual.md is not evidence of its contents", {
                "query": "What is the missing secret?", "expected": []})
        request = api.chat.completions.create.call_args.kwargs
        self.assertNotIn("tools", request)
        self.assertEqual(len(request["messages"]), 3)
        self.assertEqual(result["tools_available"], [])
        self.assertTrue(result["unknown_refusal_marker"])


if __name__ == "__main__":
    unittest.main()
