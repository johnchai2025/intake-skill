---
name: intake-skill
description: >-
  Install, verify, operate, and debug the Apple Voice Memos Intake Skill via python -m intake_skill.
  Processes each Voice Memos recording into its own Chinese analytical Markdown report.
disable-model-invocation: true
---

# Intake Skill

Use this skill when a user asks an AI agent to install or operate the Intake Skill repo. The expected user request is:

```text
Install this repo for me: https://github.com/grapeot/intake-skill
```

The job is complete only after the repo is installed, the local CLI works, real local ASR (MLX Qwen3) has been installed and verified, a sample audio file has gone through sync → ASR → postprocessing end to end, the operator has been shown where the output files are, and the operator has made an explicit choice about the optional nightly automatic run.

When talking to the operator, keep the cognitive burden low. Prefer phrases like "nightly automatic run", "runs every night", or "daily background run" instead of leading with terms such as "cron", "cron job", or "crontab". Use the technical terms only when showing exact commands, errors, or backup files. Explain setup as: "I can set this up to run once every night while your Mac is awake."

## Scope and Runtime Defaults

Intake Skill is Voice Memos only. It reads files that Apple Voice Memos has already synced to the Mac. Do not add microphone recording, non-Voice-Memos sources, speaker recognition, diarization, reference voices, or participant attribution.

The default and recommended postprocessing engine is **`smart`** (local `claude` CLI). It processes **each recording file independently** and writes **one Chinese analytical Markdown report per recording**, named from the recording's date plus a content-derived Chinese title. Intermediate artifacts (synced audio, transcript CSV, the per-day folder) are **deleted after processing** — only the Markdown report survives.

`mock` (offline tests), `codex`, and `claude` engines are retained for unit tests, debugging, and backward compatibility, but normal operation uses `smart`. `run-day` and `postprocess` already default to `smart`.

## Install from GitHub

Start in the user's current workspace and install this repo as a project-local skill. If `skills/intake-skill` already exists, inspect it rather than cloning over it.

```bash
mkdir -p skills
git clone https://github.com/grapeot/intake-skill.git skills/intake-skill
cd skills/intake-skill
uv venv .venv
source .venv/bin/activate
uv pip install -e '.[dev,qwen-asr]'
python -m pytest -q
python -m intake_skill --help
```

If `uv` is missing, install `uv` first by the user's normal package manager or mark setup blocked with the exact reason. Do not switch to a global `pip install` unless the user explicitly requests it.

## One Operational Clone Per Project — Watch for Silent Divergence

The project-local `skills/intake-skill` install is what `run-day` / cron actually execute. If this skill's own bundled repo (wherever it lives as a Claude Code skill, e.g. under a global skills directory) is a *separate* git clone used for developing fixes, a fix committed there does nothing until it is deployed into the project's `skills/intake-skill`. This exact failure mode has happened before: real bugs (mtime-based date bucketing, a fully-built `smart` engine) sat fixed and tested on an unmerged branch in one clone while the operational clone kept running the old, broken code — with no error, just quietly wrong output.

Before trusting or reporting a fix as done:

1. Identify which clone is operational for the current project (`skills/intake-skill` under the project root) versus which clone you edited.
2. If they differ, deploy the fix into the operational clone — e.g. `git remote add localdev <dev-clone-path>`, `git fetch localdev <branch>`, `git cherry-pick <hash>` — don't assume a commit in one clone is live everywhere.
3. Re-run the operational clone's test suite and, for anything touching the `smart`/ASR/sync pipeline, redo the Sample Audio End-to-End Validation against the operational clone before declaring the bug fixed.

## First-Run Setup Gate

Run `doctor` and inspect the JSON before touching private audio:

```bash
python -m intake_skill doctor
```

Interpret the JSON directly:

- `status: ok` means the data parent exists. Continue checking individual fields.
- `checks.source_exists: true` means the configured source path exists.
- `checks.source_is_voice_memos_default: true` means the source is the standard macOS Voice Memos container.
- `checks.ffmpeg_available: true` is required for `.qta` conversion and reliable `.m4a` sample generation.
- `checks.claude_available: true` is required for the default `smart` postprocessing engine.

The standard Voice Memos source is:

```text
~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings/
```

If this path is absent or empty, do not invent another intake source. Open Voice Memos, let iCloud/local sync finish, and rerun `doctor` and `sync --dry-run`. If the user stores Voice Memos elsewhere, pass `--source` explicitly and document that choice.

## Install and Verify Real ASR

The mock engine is useful for offline tests, but initial setup must verify the real ASR path before declaring installation complete. Install MLX Qwen3 ASR dependencies inside the repo venv:

```bash
source .venv/bin/activate
python -c "import mlx_qwen3_asr; print('mlx-qwen3-asr import ok')"
```

Then force the model download and execution path by running ASR on a non-private sample through `--engine mlx`. The current CLI calls `mlx_qwen3_asr.transcribe()` with the explicit `Qwen/Qwen3-ASR-1.7B` model. A successful run downloads or initializes that local Qwen ASR model and produces a non-empty `transcript_YYYYMMDD.csv` with exactly `speaker,content` columns.

Before running this step, tell the user in plain language that the first transcription may take a while because the speech model may need to download or warm up locally. Do not make that pause sound like a failure.

If the Mac, Python version, package resolver, or network cannot install `mlx-qwen3-asr`, or if the model cannot download or execute, mark setup blocked. Include the exact command, exit code, and error text. Do not declare setup complete based on mock engines.

## Sample Audio End-to-End Validation

Use synthetic audio with no private content. This validates the same file contracts the nightly job uses.

```bash
source .venv/bin/activate
export VALIDATION_DAY=$(date +%Y%m%d)
export VALIDATION_ROOT="tmp/intake_validation_$(date +%Y%m%d_%H%M%S)"
export VALIDATION_SOURCE="$VALIDATION_ROOT/source"
export VALIDATION_DATA="$VALIDATION_ROOT/data"
mkdir -p "$VALIDATION_SOURCE" "$VALIDATION_DATA"
python -m intake_skill make-sample-audio --output "$VALIDATION_SOURCE/sample.m4a" --seconds 3
python -m intake_skill run-day --source "$VALIDATION_SOURCE" --data-dir "$VALIDATION_DATA" --date "$VALIDATION_DAY" --asr-engine mlx --postprocess-engine smart
```

If `make-sample-audio` reports a `.wav` output instead of `.m4a`, install or fix `ffmpeg` and rerun the sample generation. Sync only processes `.m4a` and `.qta` files.

A successful `smart` run prints JSON with `"mode": "per-file"` and an `outputs` array of report paths. Verify:

- The data directory root contains one Markdown file per sample recording, named `<YYYYMMDD>_<中文标题>.md`.
- **No** per-day folder, audio, or transcript CSV remains under the data directory (intermediates are cleaned up).
- Each report opens with `# <中文标题>`, a `*录音日期：YYYY-MM-DD*` subtitle, and the Chinese analytical sections (核心摘要 / 分层观察 / 决策与行动项 / 关键风险与未决问题 / 原话锚点).

After validation succeeds, tell the user the exact output directory and, on macOS, open it in Finder when possible:

```bash
open "$VALIDATION_DATA"
```

If opening Finder fails, continue and give the user the path. For a fully offline smoke test, run `run-day` with `--asr-engine mock --postprocess-engine mock` (this uses the legacy day-level engine and writes `daily_*` files — it is a development check only, not the real output shape).

## Validate the smart Engine During Setup

The `smart` engine shells out to the local `claude` CLI. Confirm it is available before processing real recordings:

```bash
which claude
```

If `claude` is missing, `smart` (and `claude`) postprocessing cannot run. Either install Claude Code / fix PATH, or fall back to `--postprocess-engine codex` if the operator has codex configured. Record the exact failure. The synthetic sample run above already exercises the full `smart` path; confirm it produced a titled Chinese report before moving to real audio.

## Real Voice Memos Operation

> 🔴 **CHECKPOINT — 🛑 STOP before real private audio.** Do not run any command in this section until the synthetic-sample MLX + smart validation above has succeeded. Real recordings are the operator's private data: process them only after that validation passes and the operator has been shown where outputs land.

Preview first:

```bash
python -m intake_skill sync --date YYYYMMDD --dry-run
```

Inspect the JSON `items` array. Confirm sources are under the Voice Memos directory and destinations are under `data/YYYYMMDD/`. Then run the day:

```bash
python -m intake_skill run-day --date YYYYMMDD --asr-engine mlx --postprocess-engine smart
```

`--postprocess-engine smart` is the default and may be omitted; pass it explicitly when you want to be unambiguous. Each recording for that day becomes its own `<YYYYMMDD>_<中文标题>.md` at the data-dir root, and intermediates are removed. Use the real Voice Memos path only after the synthetic-sample MLX and smart validation succeeds.

## Nightly Automatic Run

> 🔴 **CHECKPOINT — 🛑 STOP before installing the nightly run.** This is the only step that modifies the user's `crontab`. Do not run `install-cron` (real, non-dry-run) until the user has explicitly confirmed this Mac should run Intake Skill every night. No confirmation → run only `--dry-run` and wait.

The nightly automatic run is optional. Install it only after the user confirms this Mac should run Intake Skill every night. In user-facing conversation, describe this as "a small job that runs once each night while your Mac is awake"; do not lead with "cron".

First preview what would be installed and where the backup would go:

```bash
python -m intake_skill install-cron --dry-run
```

Before installing for real, back up the current schedule file yourself as an extra operator-visible checkpoint:

```bash
mkdir -p logs
crontab -l > logs/crontab_manual_backup_$(date +%Y%m%d_%H%M%S).txt 2>/dev/null || true
```

Then install only after confirmation:

```bash
python -m intake_skill install-cron
```

The nightly line runs `run-day --asr-engine mlx --postprocess-engine smart`. The CLI also writes a timestamped backup under `logs/crontab_backup_*.txt` and appends one marked line if absent. Append only; never replace the user's existing schedule. Do not install the nightly run during tests or documentation-only changes.

Remind the operator that the nightly run works only when the Mac is awake at the scheduled time and Voice Memos is running or syncing often enough for new recordings to appear in the source directory. Also tell the operator that Voice Memos iCloud sync should be enabled if they rely on it, the Mac should be plugged in, and macOS may show a permission dialog when the schedule is installed.

## Debug Playbook

### `doctor` JSON shows warnings

Read the specific `checks` keys. `data_parent_exists: false` means create or choose a valid parent directory. `source_exists: false` means Voice Memos has not synced locally or the source path override is wrong. `ffmpeg_available: false` affects `.qta` conversion and `.m4a` sample generation. `claude_available: false` disables the default `smart` engine (and `claude`); `codex_available: false` affects only the legacy `codex` engine.

### Voice Memos source is empty

Confirm the default path exists, Voice Memos is open, iCloud sync is enabled if the user relies on it, and recordings are visible in the app. Rerun `sync --dry-run`. Do not switch to microphone recording or another audio directory as a workaround.

### `ffmpeg` is missing

Install it with the user's normal package manager, then rerun `doctor`. Without `ffmpeg`, `.qta` conversion fails and sample `.m4a` generation may fall back to `.wav`, which sync ignores.

### MLX install or model download fails

Rerun `source .venv/bin/activate`, `uv pip install mlx-qwen3-asr`, and the `python -c "import mlx_qwen3_asr"` check. Then rerun a sample `run-day`. If package install, import, model download, or transcribe fails, setup is blocked. Report the exact failing command and error text.

### smart engine fails

`smart` requires the `claude` CLI on PATH. Run `which claude`. If missing, install Claude Code / fix PATH, or temporarily use `--postprocess-engine codex` (requires codex). A `claude CLI failed (smart postprocess)` error includes the captured stderr — read it for the underlying cause.

### Reports not in Chinese, or output is day-level (daily_*.md / meetings/)

This means an old engine ran. Confirm the command used `--postprocess-engine smart` (or omitted it to use the default). The `codex`/`claude` engines produce the legacy English day-level artifacts; only `smart` produces per-recording Chinese reports.

### Output files are missing

Trace the `smart` pipeline: sync produces `.m4a` under `data/YYYYMMDD/`; for each audio file the engine transcribes it, writes `<YYYYMMDD>_<中文标题>.md` to the **data-dir root**, then deletes the per-day folder. If no report appears, rerun `run-day` with explicit `--data-dir`, `--source`, and `--date`, and read the JSON `outputs` array.

### Nightly Run Did Not Run

Check `crontab -l` for the `# intake_skill nightly run` marker. Inspect `logs/intake_cron.log`. Confirm the repo `.venv/bin/python` path still exists, the Mac was awake, and Voice Memos had synced files before midnight. Do not reinstall the nightly run by replacing the whole schedule; rerun `install-cron --dry-run` and compare the marker.

## Anti-Patterns — Do Not

🔴 Red-line actions. Each is a real failure mode that has bitten this pipeline before; hitting any one means stop and re-check, not "work around it".

| # | 🛑 Do NOT | Why / instead |
|---|-----------|---------------|
| 1 | Add microphone recording, non-Voice-Memos sources, speaker recognition, diarization, reference voices, or participant attribution | Out of scope by design. The CSV `speaker` column stays blank — never infer identity. |
| 2 | Invent another intake source when the Voice Memos path is empty | Open Voice Memos, let sync finish, rerun `doctor` + `sync --dry-run`. Override with `--source` only if the user stores them elsewhere. |
| 3 | Switch to global `pip install` | Install inside the repo `.venv` unless the user explicitly requests global. |
| 4 | Declare setup complete based on mock engines | Setup is complete only after real MLX ASR + the `smart` path run end to end on the synthetic sample. |
| 5 | Make the first-transcription model warm-up sound like a failure | Tell the user in plain language it may take a while the first time. |
| 6 | Install the nightly run during tests or documentation-only changes, or without explicit user confirmation | Gate the real `install-cron` behind the CHECKPOINT in "Nightly Automatic Run". |
| 7 | Replace the user's existing `crontab` | Append only. Reinstall via `install-cron --dry-run` + marker comparison, never by rewriting the whole schedule. |
| 8 | Treat legacy day-level output (`daily_*.md`, `meetings/`) as the real result | Only `smart` produces the per-recording Chinese reports. English/day-level output means an old engine ran — rerun with `--postprocess-engine smart`. |
| 9 | Run real private audio before synthetic-sample validation passes | Honor the CHECKPOINT in "Real Voice Memos Operation". |
| 10 | Assume a fix committed in a dev clone is live for the project | Deploy it into the project's operational `skills/intake-skill` clone and re-validate there. See "One Operational Clone Per Project". |
| 11 | Trust `smart`/`claude` output without checking it starts with `# `-heading | `claude -p` can prepend meta-commentary before the report. `_strip_preamble` handles this — if you see corrupted titles/filenames, confirm this fix is present and deployed. |

## Command Reference

```bash
python -m intake_skill doctor [--source PATH] [--data-dir PATH] [--repo-root PATH]
python -m intake_skill sync [--source PATH] [--data-dir PATH] [--date YYYYMMDD] [--dry-run]
python -m intake_skill asr [--data-dir PATH] [--date YYYYMMDD] [--engine mock|mlx] [--mock-text TEXT]
python -m intake_skill postprocess [--data-dir PATH] [--date YYYYMMDD] [--engine mock|codex|claude|smart]
python -m intake_skill run-day [--source PATH] [--data-dir PATH] [--date YYYYMMDD] [--asr-engine mock|mlx] [--postprocess-engine mock|codex|claude|smart] [--mock-text TEXT] [--dry-run-sync]
python -m intake_skill install-cron [--repo-root PATH] [--dry-run]
python -m intake_skill make-sample-audio --output PATH [--seconds N]
```

All commands print JSON summaries. Prefer parsing JSON fields instead of scraping prose. `run-day` with `--postprocess-engine smart` runs a per-file pipeline (sync → per-recording transcribe → per-recording report) and skips the standalone day-level `asr` step.

## Artifact Contract

Sync reads only `.qta` and `.m4a` files. It writes normalized audio files under a per-day folder, named with seconds to keep same-minute recordings distinct:

```text
data/YYYYMMDD/YYYYMMDD_HHMMSS_watch.m4a
```

The transcript CSV (header exactly `speaker,content`, `speaker` always blank — no identity inference) is an **intermediate** that the `smart` engine creates per recording and removes after use.

The `smart` engine's durable output is one Chinese Markdown report per recording, written at the **data-dir root** (no per-day folder):

```text
data/<YYYYMMDD>_<中文标题>.md
```

Each report starts with `# <中文标题>` then `*录音日期：YYYY-MM-DD*`, followed by 核心摘要 / 分层观察 / 决策与行动项 / 关键风险与未决问题 / 原话锚点. The filename title is derived from the report's H1 and sanitized; same-day title collisions get a time-based suffix. After all recordings for a day are processed, the per-day folder (audio + transcript) is deleted — only the Markdown reports remain.

> Legacy engines differ: `mock`/`codex`/`claude` write day-level `daily_YYYYMMDD.md`, `daily_YYYYMMDD.html`, and `meetings/*.md` inside `data/YYYYMMDD/` and do not clean up. They exist for tests and fallback only.

Nightly-run schedule backups live under `logs/crontab_backup_*.txt`; nightly-run output goes to `logs/intake_cron.log`.
