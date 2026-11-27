"""Container bootstrap and source portability checks, without Docker/network/API."""
import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("mvp_bootstrap", ROOT / "deploy/mvp/bootstrap.py")
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class DeploymentTests(unittest.TestCase):
    def test_new_config_uses_valid_container_paths_and_env_references(self):
        from nanobot.config.schema import Config
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "ANSWER_API_KEY": "private-answer-sentinel", "FLEXAMEM_API_KEY": "private-memory-sentinel",
            "NANOBOT_WEB_TOKEN": "private-password-sentinel"}, clear=True):
            root = Path(directory)
            path = bootstrap.prepare(root)
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("sentinel", raw)
            cfg = Config.model_validate(json.loads(raw))
            self.assertEqual(cfg.agents.defaults.workspace, str(root / "workspace"))
            self.assertEqual(cfg.agents.defaults.provider, "custom")
            self.assertFalse(cfg.agents.defaults.dream.enabled)
            path.write_text(raw + "\n", encoding="utf-8")
            bootstrap.prepare(root)
            self.assertEqual(path.read_text(encoding="utf-8"), raw + "\n")
            with patch.dict(os.environ, {"MEMORY_MODEL": "changed-backbone"}), self.assertRaisesRegex(ValueError, "separate"):
                bootstrap.prepare(root)

    def test_missing_credentials_fail_without_creating_partial_profile(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            root = Path(directory) / "profile"
            with self.assertRaisesRegex(ValueError, "ANSWER_API_KEY"):
                bootstrap.prepare(root)
            self.assertFalse(root.exists())

    def test_exported_runtime_matches_hash_manifest_and_contains_custom_retrieval(self):
        root = ROOT / "vendor/flexamem"
        manifest = json.loads((root / "SOURCE_MANIFEST.json").read_text(encoding="utf-8"))
        for relative, digest in manifest["files"].items():
            self.assertEqual(hashlib.sha256((root / relative).read_bytes()).hexdigest(), digest, relative)
        self.assertIn("src/flexamem/render/conversation.py", manifest["files"])
        self.assertIn("src/flexamem/methods/flow.py", manifest["files"])


if __name__ == "__main__":
    unittest.main()
