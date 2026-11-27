"""Create an isolated profile; never print provider credentials or alter the source config."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from nanobot.config.loader import get_config_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-config", type=Path, default=None)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--memory-model", required=True)
    parser.add_argument("--memory-base-url", default="")
    parser.add_argument("--json-mode", choices=["json_schema", "json_object"], default="json_schema")
    parser.add_argument("--token-field", choices=["max_completion_tokens", "max_tokens"], default="max_completion_tokens")
    args = parser.parse_args()
    source = (args.source_config or get_config_path()).expanduser().resolve()
    if not source.is_file():
        raise SystemExit("Source config not found; pass --source-config with your nanobot config path")
    profile = args.profile.resolve()
    profile.mkdir(parents=True, exist_ok=True)
    output = profile / "nanobot.json"
    if output == source:
        raise SystemExit("MVP config must be separate from your original config")
    if not output.exists():
        cfg = json.loads(source.read_text(encoding="utf-8-sig"))
        defaults = cfg.setdefault("agents", {}).setdefault("defaults", {})
        defaults["workspace"] = str(profile / "workspace")
        defaults.setdefault("dream", {})["enabled"] = False
        # The runtime additionally blocks native archival and Dream in flexamem mode.
        output.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        cfg = json.loads(output.read_text(encoding="utf-8"))
        if cfg.get("agents", {}).get("defaults", {}).get("workspace") != str(profile / "workspace"):
            raise SystemExit("Existing MVP profile has a different workspace; use another profile directory")
    models = profile / "memory-models.json"
    model_config = {
        "base_url": args.memory_base_url or None,
        "api_key_env": ["FLEXAMEM_API_KEY"], "max_concurrency": 2,
        "roles": {"memory": {"model": args.memory_model, "max_tokens": 4000}},
        "embedder": "sentence-transformers/all-MiniLM-L6-v2", "tokenizer": "o200k_base",
        "mvp_wire": {"json_mode": args.json_mode, "token_field": args.token_field},
    }
    if models.exists():
        existing = json.loads(models.read_text(encoding="utf-8"))
        # Renaming the credential variable does not change the memory model.
        if existing.get("api_key_env") == ["OPENAI_API_KEY"]:
            existing["api_key_env"] = ["FLEXAMEM_API_KEY"]
        if existing != model_config:
            raise SystemExit("Memory config differs; use a separate profile to avoid mixing model caches")
    models.write_text(json.dumps(model_config, ensure_ascii=False, indent=2), encoding="utf-8")
    (profile / "workspace").mkdir(exist_ok=True)
    print(f"MVP config: {output}")
    print(f"MVP workspace: {profile / 'workspace'}")
    print("Original config left unchanged. The profile config may contain copied credentials; do not share it.")


if __name__ == "__main__":
    main()
