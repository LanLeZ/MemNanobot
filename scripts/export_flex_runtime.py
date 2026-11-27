"""Export a source-only Flex snapshot, including local retrieval changes and hashes."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def export(source: Path, destination: Path) -> dict:
    source = source.resolve()
    paths = sorted((source / "src/flexamem").rglob("*.py"))
    paths += [source / name for name in ("pyproject.toml", "README.md", "LICENSE", "prepare_models.py")]
    if not paths or any(not p.is_file() for p in paths):
        raise ValueError("Expected the modified Flex-Amem checkout with prepare_models.py")
    manifest = {"upstream": "https://github.com/WujiangXu/Flex-Amem",
                "base_commit": subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip(),
                "local_changes_included": True, "files": {}}
    for path in paths:
        relative = path.relative_to(source)
        data = path.read_bytes()
        output = destination / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        manifest["files"][relative.as_posix()] = hashlib.sha256(data).hexdigest()
    (destination / "SOURCE_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[2] / "Flex-Amem")
    args = parser.parse_args()
    destination = Path(__file__).resolve().parents[1] / "vendor/flexamem"
    manifest = export(args.source, destination)
    print(f"Exported {len(manifest['files'])} source files; no environments, datasets, keys or runtime state.")
