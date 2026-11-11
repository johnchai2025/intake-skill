# RFC: Minimal Voice Memos Intake CLI

## Decision 1: Voice Memos as the Only Source

The first version supports only Apple Voice Memos files from the standard macOS group container. This keeps permission and privacy behavior understandable. Other recording sources can have different consent, filename, and metadata semantics, so they are outside the current public skill.

## Decision 2: File-Based Contracts

Every stage writes plain files under `data/YYYYMMDD/`. Sync produces normalized audio names, ASR produces one CSV, and postprocessing produces markdown, HTML, and meeting-note markdown. This file contract is easier for agents to inspect than hidden state in a database. Sync can now filter by one `YYYYMMDD` day before planning or copying, which lets agents validate a single day without scanning every synced Voice Memo into the plan.

## Decision 3: Mock Engines Are Wiring Checks, Not Setup Completion

Mock ASR and mock postprocessing are explicit test/debug engines. They are useful for unit tests and deterministic offline checks, while the default installer and functional paths validate real MLX Qwen3 ASR and Codex postprocessing on synthetic sample audio. `--mock-text` gives tests deterministic transcript content while preserving the exact `speaker,content` CSV contract.

Initial setup requires real ASR validation. The AI-facing install playbook instructs the installer to install `mlx-qwen3-asr`, force the `Qwen/Qwen3-ASR-1.7B` model download by transcribing synthetic sample audio, run Codex postprocessing, and block setup with an exact reason if the target Mac cannot complete that path.

## Decision 4: Optional Live Engines

MLX Qwen3 ASR and Codex postprocessing are runtime integrations. They are loaded dynamically or invoked through subprocesses, which keeps base package installation lightweight. Codex mode uses file-response prompting: the CLI reads `prompts/codex_postprocess.md`, combines it with concrete input and output paths, and adds prompt-injection guardrails that treat transcript content as untrusted source data. The Codex subprocess does not pass a model flag, so the local Codex CLI uses the user's configured default model.

## Decision 5: Cron Appends, Never Replaces

`install-cron` reads the current crontab, writes a timestamped backup under `logs/`, and appends one marked midnight line if absent. The cron line runs `run-day --asr-engine cloud --postprocess-engine smart`. It does not rewrite unrelated user cron entries except through the normal append operation.

## Decision 6: Cloud / Active-Model Default with Explicit Local Fork

To protect laptop battery life and support multi-agent execution (AntiGravity, Codex, Claude Code), the default execution fork routes ASR to configured cloud providers (`cloud` engine, auto-chunking long audio via `ffmpeg` and cleaning uploaded cloud files immediately) or host-native primitives (`split-audio`, `save-transcript`, `save-report`), and routes Stage 2 report generation to the active host model by default. Local MLX Qwen3 ASR (`--local` / `--asr-engine mlx`) is only invoked on explicit request (e.g., offline or privacy-local requirements), with strict isolation and no silent cross-boundary fallback.

## Runtime Defaults

Mock mode is retained for tests and explicit debugging. Cloud mode (`cloud`) is the default ASR path; host-agent `save-report` is the interactive Stage 2 default while `smart` (Codex CLI) and `cloud` remain available for headless runs. MLX mode stays strictly local and opt-in (`--local` or `INTAKE_RUNTIME_MODE=local`).
