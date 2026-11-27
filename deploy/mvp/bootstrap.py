"""Generate portable configs with env references; never persist API key values."""
from __future__ import annotations

import json
import os
from pathlib import Path


def prepare(root: Path) -> Path:
    required = ("ANSWER_API_KEY", "FLEXAMEM_API_KEY", "NANOBOT_WEB_TOKEN")
    if any(not os.environ.get(name, "").strip() for name in required):
        raise ValueError("Set ANSWER_API_KEY, FLEXAMEM_API_KEY and NANOBOT_WEB_TOKEN in deploy/mvp/.env")
    workspace = root / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(exist_ok=True)
    models = {"base_url": os.environ.get("MEMORY_BASE_URL") or None,
        "api_key_env": ["FLEXAMEM_API_KEY"], "max_concurrency": 2,
        "roles": {"memory": {"model": os.environ.get("MEMORY_MODEL", "deepseek-chat"), "max_tokens": 4000}},
        "embedder": "sentence-transformers/all-MiniLM-L6-v2", "tokenizer": "o200k_base",
        "mvp_wire": {"json_mode": os.environ.get("MEMORY_JSON_MODE", "json_object"),
                     "token_field": os.environ.get("MEMORY_TOKEN_FIELD", "max_tokens")}}
    model_path = root / "memory-models.json"
    if model_path.exists() and json.loads(model_path.read_text(encoding="utf-8")) != models:
        raise ValueError("Memory model configuration changed: use a separate Compose project/volume")
    model_path.write_text(json.dumps(models, indent=2), encoding="utf-8")
    config = root / "config.json"
    if not config.exists():
        payload = {"agents": {"defaults": {"workspace": str(workspace),
                    "model": os.environ.get("ANSWER_MODEL", "deepseek-chat"), "provider": "custom",
                    "dream": {"enabled": False}}},
            "providers": {"custom": {"apiKey": "${ANSWER_API_KEY}",
                           "apiBase": os.environ.get("ANSWER_BASE_URL", "https://api.deepseek.com")}},
            "gateway": {"host": "127.0.0.1", "port": 18790},
            "channels": {"websocket": {"enabled": True, "host": "0.0.0.0", "port": 8765,
                "tokenIssueSecret": "${NANOBOT_WEB_TOKEN}", "websocketRequiresToken": True}},
            "tools": {"restrictToWorkspace": True, "webuiAllowRemotePackageInstall": False, "my": {"allowSet": False}}}
        config.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return config


def main() -> None:
    root = Path.home() / ".nanobot"
    config = prepare(root)
    print("[MVP] WebUI password: NANOBOT_WEB_TOKEN in your local deploy/mvp/.env", flush=True)
    os.execvp("nanobot", ["nanobot", "gateway", "--foreground", "--config", str(config)])


if __name__ == "__main__":
    main()
