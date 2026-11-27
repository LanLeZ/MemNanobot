"""Download local model assets without shell-dependent inline Python quoting."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-root", type=Path, default=Path(__file__).resolve().parent / "artifacts/cache")
    parser.add_argument("--check-only", action="store_true", help="Show resolved paths without importing or downloading models")
    args = parser.parse_args()
    root = args.cache_root.expanduser().resolve()
    os.environ["HF_HOME"] = str(root / "huggingface")
    os.environ["TIKTOKEN_CACHE_DIR"] = str(root / "tiktoken")
    if args.check_only:
        print(json.dumps({"cache_root": str(root), "HF_HOME": os.environ["HF_HOME"],
                          "TIKTOKEN_CACHE_DIR": os.environ["TIKTOKEN_CACHE_DIR"]}, ensure_ascii=False))
        return
    root.mkdir(parents=True, exist_ok=True)
    from flexamem.llm.ledger import set_ledger

    set_ledger(root / "prepare-ledger.jsonl")
    from flexamem.llm.tokens import count

    print("Preparing tokenizer...", flush=True)
    print("Tokenizer ready:", count("memory"), flush=True)
    from flexamem.llm.embed import embed_one

    print("Preparing embedding model (first download can take a while)...", flush=True)
    print("Embedding ready:", embed_one("memory").shape, flush=True)


if __name__ == "__main__":
    main()
