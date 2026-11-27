# Legacy FlexAMem integration snapshot

This repository preserves the experimental nanobot/FlexAMem integration before a clean restart on 2026-11-27. It is a reference implementation, not the baseline for the next integration. The restart goal is to connect FlexAMem storage and retrieval to nanobot, validate that path, and then add evidence-based conflict handling.

## Source and entry points

- nanobot upstream baseline: `b65c3ac7f`, from https://github.com/HKUDS/nanobot.
- Flex-Amem upstream baseline recorded by the experiment: `1687045e65c32783cc1bf5535ea8076833e2ac47`, from https://github.com/WujiangXu/Flex-Amem. Local modifications are included in `vendor/flexamem`; see its source manifest.
- Integration: `nanobot/agent/flexamem/` and the changes to agent context, execution, sessions, commands, and WebUI.
- Deployment instructions: `deploy/mvp/README.md` and `compose.mvp.yml`.
- Feature and acceptance history: `change_record/README_MVP1.2.md`, `change_record/ACCEPTANCE_MVP1_2_STORAGE.md`, `change_record/problem.md`, and `change_record/solution.md`.

## What this snapshot contains

The experiment includes recent-turn exclusion, FlexAMem retrieval and rendering, raw conversation/tool preservation, grouped Units and asynchronous Note writing, Dream relation processing, evidence-backed long-term records, Markdown projections, a Dream inspector, and deployment scaffolding. These features explain the snapshot's breadth; they are not all required for the clean restart.

## Verification and limitations

On 2026-11-27 the prepared checkout was compared by SHA-256 with every existing tracked or non-ignored source file in the working nanobot directory, excluding `.github/workflows/` and `change_record/evidence/`. No missing or differing files were found before this archive note was added. The comparison checks source preservation, not application correctness; no new runtime or model acceptance run was performed for this archival operation.

The source includes earlier test and acceptance records. Their original scope and limitations still apply. In particular, the latest writer JSON contract fix has offline regression evidence, while live model acceptance remains a separate check.

## Deliberately excluded

Virtual environments, dependency/model caches, API keys, private configuration, session databases, runtime memory, raw acceptance evidence, and GitHub Actions workflows are not part of this source snapshot. Public-source preservation is not a backup of private experiment data. The old local runtime directories must not be removed until remote source upload and the required local data disposition have been verified.

## Clean restart boundary

Start with an unmodified upstream nanobot checkout and a fresh runtime workspace. Use one explicit FlexAMem dependency source. Implement and validate writing, retrieval, and prompt injection first; add conflict handling afterward. Treat this snapshot as reference material and selectively reuse only code required by that boundary.
