# Intake Skill

Local customization: default execution uses the active host/cloud model (`--asr-engine cloud`, configured Bailian, Gemini, or OpenAI-compatible provider) for low battery drain, while explicit `--local` (`--asr-engine mlx`) runs local MLX Qwen3 ASR (`Qwen/Qwen3-ASR-1.7B`) when offline/privacy-local processing is requested. Durable full transcripts and Chinese reports live in `data/YYYYMMDD/records/<sha256>/`. After actual transcript acceptance, the corresponding verified intake audio copy is deleted; the Voice Memos original is never targeted. See `skills/skill_intake.md` for current branching and smart behavior.

Intake Skill turns Apple Voice Memos that have already synced to a Mac into dated local intake artifacts: normalized audio files, transcript CSVs, daily Markdown and HTML reports, and meeting-note Markdown files.

This repo is meant to be installed by an AI agent as a project-local skill, not as a standard global Codex skill. Give the agent this URL from the workspace where you want the skill to live:

```text
https://github.com/grapeot/intake-skill
```

Ask it: "Install this repo for me: https://github.com/grapeot/intake-skill". The agent should clone the repo under the current folder, normally at `skills/intake-skill`, install the optional dependencies for the selected cloud provider, validate the workflow on synthetic sample audio, show where the sample outputs were written, and then explain the optional nightly automatic run in plain language. Install `mlx-qwen3-asr` and download its speech model only when the user explicitly chooses local processing; explain the first model download and power requirements before that validation.

The detailed installer and operating guide lives in [`skills/skill_intake.md`](skills/skill_intake.md). Human readers normally do not need to run commands from this README; the skill file contains the exact playbook an AI agent should follow.

## What It Does

Intake Skill is intentionally narrow. It reads Apple Voice Memos files from the standard macOS Voice Memos container, copies or converts them into `data/YYYYMMDD/`, archives full per-recording transcripts and source fingerprints, and produces Chinese analytical reports through the active host agent or the selected headless backend. Legacy CSV and day-level report engines remain available as explicit alternatives.

It does not record microphone audio. It does not add non-Voice-Memos intake. It does not perform speaker recognition, diarization, reference voice matching, or participant attribution.

The runtime pipeline is:

```text
Apple Voice Memos synced to this Mac
  -> sync local audio into data/YYYYMMDD/
  -> transcribe via cloud/active-host model (default) or explicit local MLX (--local)
  -> generate Chinese analytical report via active host model (save-report) or headless cloud/Codex
```

The main commands are:

```bash
python -m intake_skill doctor
python -m intake_skill sync --date YYYYMMDD --dry-run
python -m intake_skill run-day --date YYYYMMDD --asr-only
python -m intake_skill save-report --date YYYYMMDD --record <sha256> --report-file report.md
python -m intake_skill run-day --date YYYYMMDD --local   # explicit local MLX (plug in AC power)
python -m intake_skill dashboard
```

Most operators use one of two modes:

- manual mode: run `run-day` when they want the latest Voice Memos processed
- scheduled mode: install cron once, then use the dashboard to monitor status and trigger manual catch-up runs when needed

The default durable per-recording outputs live under:

```text
data/YYYYMMDD/
  YYYYMMDD_HHMMSS_watch.m4a  # retained until explicit transcript acceptance
  records/<audio-sha256>/
    source.json
    transcript.json
    transcript.md
    report.md                # created in Stage 2
    bailian/                 # Bailian checkpoints and raw responses, when used
```

Explicit legacy CSV/day-level engines instead write `transcript_YYYYMMDD.csv`,
`daily_YYYYMMDD.md`, `daily_YYYYMMDD.html`, and `meetings/*.md` inside the day
directory. These are not the default per-recording output contract. Analytical
reports and completed course handouts never trigger audio-copy acceptance.

## Runtime Boundary

Cloud ASR (`--asr-engine cloud`, supporting Bailian via `dashscope`, Gemini via `google-genai`, and OpenAI-compatible APIs) and active host-model synthesis (`split-audio` / `save-transcript` / `save-report`) are the default path to avoid laptop battery drain. Local MLX Qwen3 ASR (`--local` / `--asr-engine mlx`) runs `Qwen/Qwen3-ASR-1.7B` locally only when explicitly requested (e.g. offline or privacy-sensitive recordings; plug in AC power for multi-hour audio). Codex and cloud API postprocessing remain available for headless batch runs.

The nightly automatic run is optional and should be enabled only after the operator confirms it. If enabled, the Mac must stay awake at the scheduled time, remain plugged in or otherwise powered, and Voice Memos must keep syncing often enough for new recordings to appear locally.

Cron runs with a minimal environment. The managed cron line sets a stable `PATH` that includes common Homebrew locations so tools such as `ffmpeg` and `ffprobe` can be found during scheduled runs.

## Local Dashboard

After installation, operators can start a local browser dashboard:

```bash
cd skills/intake-skill
source .venv/bin/activate
python -m intake_skill dashboard
```

The dashboard binds to `127.0.0.1:8765` by default. It is a local control surface for understanding how the pieces fit together:

- cron installation state, configured daily run time, and next scheduled run
- whether an intake, MLX Qwen3 ASR, or Codex postprocess process is currently running
- today's Voice Memos sync queue, including copy, convert, and skip actions
- recent processed days, audio counts, total audio duration, transcript rows and characters, generated report text, and report availability
- key local paths for source Voice Memos, generated data, and logs
- cron log tail plus a simple last-run status and last error summary
- temporary workspace size under `tmp/`

The dashboard also includes local controls:

- `Generate now`: run today's full `sync -> ASR -> Codex postprocess` pipeline immediately
- report links: open generated daily HTML reports from the recent-days table
- `Set schedule`: change the managed daily cron trigger time
- `Disable cron`: remove the managed Intake Skill cron entry while preserving unrelated crontab lines
- `Keep Mac awake`: start `caffeinate -i -s`, allowing the display to sleep while preventing system idle sleep
- `Stop awake mode`: stop the dashboard-managed `caffeinate` process
- `Clean tmp`: remove temporary files under this repo's `tmp/` directory without deleting `data/`

The dashboard is not a cloud service and does not run unless started. Its controls operate on local macOS primitives: `crontab`, `caffeinate`, local files, and the repo's Python CLI. Cron itself is separate from the dashboard; once installed, cron can run the pipeline even if the dashboard and Codex app are closed, provided the Mac is awake.

Dashboard binding guidance:

- `127.0.0.1` is the safe default and should be used on work or shared networks.
- Binding to a trusted home LAN or Tailscale address can be useful when the operator understands that anyone who can reach that address can try to access the dashboard.
- Do not expose this dashboard to the public internet.

The dashboard uses a per-server CSRF token for state-changing actions and serves generated report HTML with a restrictive Content Security Policy. Those protections reduce accidental cross-site control risk, but they do not turn the dashboard into an internet-facing application.

## For AI Agents

Use [`skills/skill_intake.md`](skills/skill_intake.md) as the source of truth for installation, verification, operation, debugging, command reference, and artifact contracts.

## Bailian cloud transcription

The existing workflow can use Bailian for Stage 1 without local ASR inference.
Use the project-local runtime and follow `skills/skill_intake.md`; install `.[bailian]`,
configure `INTAKE_ASR_PROVIDER=bailian`, and supply the API key locally.
The Bailian CLI is not required. Stage 2 reports continue using the active host agent,
or an independently configured cloud report provider. Completed input uploads have
tracked cleanup; interrupted tasks resume from persisted IDs. Full source transcripts
and raw results survive local intake-copy acceptance.

## Complete training handouts

Ask the agent to turn archived training transcripts into a complete, readable course.
The opt-in handout mode preserves unique teaching content, separates exercises and
homework, and produces a course entry plus a segment coverage and verification record.
It reuses existing transcripts and leaves analytical reports and audio retention intact.
See [`skills/skill_intake.md`](skills/skill_intake.md) for routing and
[`prompts/course_handout_zh.md`](prompts/course_handout_zh.md) for the authoring workflow.
This mode runs through the active host agent; it is not an automatic CLI batch engine.
