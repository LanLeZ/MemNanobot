"""Query-aware retrieval for JSONL conversation notes.

Stored JSONL and embeddings stay unchanged. Decode messages only for lexical
matching and excerpt views, so escaped newlines and JSON keys are not evidence.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

from flexamem.render.renderer import candidates
from flexamem.render.views import Excerpter, PieceIndex, STOP, split
from flexamem.llm.tokens import count


def terms(text: str) -> list[str]:
    """English identifiers plus overlapping CJK bigrams, without model downloads."""
    result = [w for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in STOP]
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        result.extend(run[i:i + 2] for i in range(len(run) - 1))
        if len(run) == 1:
            result.append(run)
    return result


def message_blocks(note) -> list[tuple[str, str, str]]:
    """Return role-labelled original message text; never open paths mentioned in it."""
    lines = note.raw.splitlines()
    try:
        rows = [json.loads(line) for line in lines]
    except (ValueError, TypeError):
        return [("", "", note.raw)]
    if not rows or any(not isinstance(row, dict) or "role" not in row for row in rows):
        return [("", "", note.raw)]
    blocks = []
    for position, row in enumerate(rows):
        head = f"message {position + 1}, {row['role']}"
        if row.get("tool_call_id"):
            head += f", call {row['tool_call_id']}"
        text = str(row.get("content") or "")
        calls = row.get("tool_calls", [])
        if calls:
            text += "\nTool calls: " + json.dumps(calls, ensure_ascii=False)
        blocks.append((head, "", head + ":\n" + text))
    return blocks


class ConversationPieces(PieceIndex):
    """Reuse Flex's piece selection and verbatim output with decoded message blocks."""

    def update(self, store):
        for uid in store.order:
            if uid in self.blocks:
                continue
            self.blocks[uid] = message_blocks(store.notes[uid])
            self.pieces[uid] = [(j, piece) for j, (_, _, text) in enumerate(self.blocks[uid]) for piece in split(text)]
            self.words[uid] = [terms(piece) for _, piece in self.pieces[uid]]
            self.tokens[uid] = [count(piece) for _, piece in self.pieces[uid]]
            self.df.update(word for words in self.words[uid] for word in set(words))
            self.N += len(self.words[uid])
            self.total += sum(map(len, self.words[uid]))

    def excerpter(self, store, qtext, q, limit, rank="bm25", record=True):
        return Excerpter(self, store, set(terms(qtext)), q, limit, rank, record)


def hybrid_candidates(store, query, diagnostics: dict) -> list[tuple[str, float]]:
    """Weighted reciprocal-rank fusion of dense/link candidates and lexical hits.

    Lexical scoring uses the best message piece or note metadata, avoiding a
    length penalty that would hide a long manual behind short acknowledgements.
    Keep the dense path for paraphrases; do not require an exact keyword match.
    """
    dense = candidates(store, query.emb, True, 0.5)
    vectors = store.sims(query.emb)
    dense_rank = {uid: rank + 1 for rank, (uid, _) in enumerate(dense)}
    qw = set(terms(query.text))
    documents, owners = [], []
    for uid in store.order:
        note = store.notes[uid]
        metadata = " ".join([note.short, note.desc, *note.keywords, *note.tags])
        texts = [metadata] + [piece for _, _, block in message_blocks(note) for piece in split(block)]
        for text in texts:
            documents.append(terms(text))
            owners.append(uid)
    df = Counter(word for doc in documents for word in set(doc))
    size = len(documents)
    average = sum(map(len, documents)) / max(size, 1) or 1
    lexical = dict.fromkeys(store.order, 0.0)
    for uid, doc in zip(owners, documents):
        tf = Counter(doc)
        score = sum(math.log(1 + (size - df[word] + 0.5) / (df[word] + 0.5))
                    * tf[word] * 2.2 / (tf[word] + 1.2 * (0.25 + 0.75 * len(doc) / average))
                    for word in qw if tf[word])
        lexical[uid] = max(lexical[uid], score)
    sparse = sorted((uid for uid in store.order if lexical[uid] > 0),
                    key=lambda uid: (-lexical[uid], store.notes[uid].order))
    sparse_rank = {uid: rank + 1 for rank, uid in enumerate(sparse)}
    pool = set(dense_rank) | set(sparse_rank)
    scores = {uid: (1 / (60 + dense_rank[uid]) if uid in dense_rank else 0)
                   + (2 / (60 + sparse_rank[uid]) if uid in sparse_rank else 0) for uid in pool}
    ordered = sorted(scores, key=lambda uid: (-scores[uid], store.notes[uid].order))
    diagnostics.update(query=query.text, policy="hybrid-rrf-v1", query_terms=sorted(qw),
                       ranking=[{"uid": uid, "dense_rank": dense_rank.get(uid),
                                 "dense_score": vectors.get(uid), "lexical_rank": sparse_rank.get(uid),
                                 "lexical_score": lexical[uid]} for uid in ordered])
    return [(uid, scores[uid]) for uid in ordered]
