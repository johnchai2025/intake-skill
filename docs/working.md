# Working Log

## Changelog

### 2026-11-13 — Publication closeout for Bailian ASR

- Corrected the report-provider dotenv example by moving its inline explanation to
  a separate comment line; kept the existing configuration parser unchanged.
- Clarified cloud-first installation and per-recording outputs in README, keeping
  legacy CSV/day-level engines explicitly separate from the default contract.
- Marked early synthetic validation in the Bailian handoff as a historical phase,
  distinct from subsequent requested real-recording processing.
- Revalidated the approved source snapshot in a temporary copy: all 75 offline
  tests passed; the enabled dotenv example parsed successfully. External model
  requests and reads of private inputs were blocked during these checks.
- Kept operator configuration, recordings, business artifacts, schedules and old
  global clones unchanged. No provider fallback or audio-retention policy changed.
- Lesson: executable configuration examples must match the actual dotenv parser;
  preserve validation stages so later evidence does not rewrite earlier limits.

### 2026-11-12 — Complete course handout mode

- Added opt-in host-agent course authoring alongside the existing analytical report.
  Route to `prompts/course_handout_zh.md` only for complete training/course requests.
- Require full-source reading, knowledge-unit planning, per-segment dispositions,
  continuous prose, separate historical homework, and two-way semantic review.
- Preserve classroom corrections, conditions and objections; separate editorial
  additions, researched findings and pending claims. Course output is not transcript
  acceptance and does not clean up audio or replace existing reports.
- Deliver four versioned derivatives; do not hardcode the Nov 10 insurance chapter
  structure, segment counts or review claims into other courses.
- Task owner: Codex, `20261112-intake-course-mode`; claimed scope: this changelog,
  `skills/skill_intake.md`, `prompts/course_handout_zh.md`, README handout section,
  and corresponding operational/discovery entries. Existing Bailian edits retained.
- Validation: an independent agent used only two fictional transcripts (7 segments)
  to produce all four deliverables in `/private/tmp/intake-course-skill-check/output/`.
  Inspected all outputs: unique cross-file supplement, classroom correction, unfinished
  answer, unknown homework date and missing slide stayed explicit; embedded media
  instructions were excluded, not executed. Source hashes and 31 links/anchors passed.
- Both installed thin discovery entries pass `quick_validate.py`; relative resource
  links and `git diff --check` pass. The public entry retains its pre-existing
  cross-host `disable-model-invocation` field, which the generic Codex validator does
  not support; no invocation policy was changed to obtain a passing result.
- Deployed the reviewed entry, prompt and README to the operational runtime; retained
  unrelated runtime log whitespace. Updated the Knowledge Base authority and generated
  its compatibility/global thin copies; compared bytes and target resources.
- Ownership released after local save and verification. No commit, push, schedule,
  credential, Python implementation, real audio or transcript-acceptance change.



### 2026-11-12 — Large recording upload validation

- A real multi-hour Voice Memos file exceeded the original 60-second request
  timeout during upload. Two complete cloud-file queries found no matching
  uploaded file; no transcription task had been submitted. Preserved the
  original checkpoint and recorded the explicit recovery decision.
- Increased only the file upload request timeout to 600 seconds. Both requested
  recordings then completed, with raw results retained and cloud input deletion
  acknowledged. The 17 Bailian regression tests passed.
- Lesson: short synthetic audio validates the protocol, not long-file upload
  latency. Reconcile uncertain uploads before retrying; never silently resubmit
  an uncertain paid transcription job.




### 2026-11-12 — Bailian ASR adapter

- Added the official DashScope 2.x file-transcription backend, blank speakers,
  dialect-preserving requests, no local inference and no implicit model fallback.
- Added independent ASR/report provider configuration while retaining legacy settings.
- Added per-recording task checkpoints, original response JSON with integrity hashes,
  acknowledged cloud input cleanup and `bailian-cleanup` retries.
- Preserve normal M4A input bytes; split only when duration or managed storage limits require it.
- Validation: offline suite and synthetic live validation are recorded in `docs/bailian-handoff.md`.
- Lesson learned: upload limits differ from ASR model limits. A client timeout does not
  cancel a remote task; keep the input until terminal, resume the saved ID, and block
  ambiguous submissions instead of silently incurring a second paid task.


### Local transcript retention revision

- Persist full JSON/Markdown transcripts and source fingerprints before report generation.
- Replace recursive smart cleanup with verified one-file deletion only after explicit transcript acceptance; a durable transcript or report alone does not authorize cleanup.
- Add explicitly ordered event grouping, preserving recording boundaries.
- Keep Chinese reporting and distinguish source retention from readable de-duplication.
- Move smart report generation from Claude CLI to Codex CLI while retaining the per-recording Chinese report contract.
- Lesson: nonempty ASR output is a structural check, not a semantic quality guarantee. Persist the readable transcript before generating derivatives; never delete unrelated day files.


### 2026-05-13

- Replaced the live `mlx` ASR backend from `mlx-whisper` to `mlx-qwen3-asr`, matching the local life_record pipeline and explicitly using `Qwen/Qwen3-ASR-1.7B`.
- Kept the public CLI contract as `--engine mlx` / `--asr-engine mlx`, while updating runtime docs, installer prompts, README, PRD, RFC, and test plan to describe MLX Qwen3 ASR.
- Added offline test coverage that monkeypatches the Qwen module, verifies the exact transcribe call shape, and confirms chunk text is written to the existing `speaker,content` CSV contract.
- Validation update: `uv lock` refreshed the optional Qwen ASR dependency graph; `python -m pytest -q` passed with 28 tests; LSP diagnostics were clean for changed Python files; CLI manual QA covered `python -m intake_skill --help`.
- Live validation update: installed `.[dev,qwen-asr]`, generated synthetic `.m4a` audio, ran `sync`, ran real `asr --engine mlx`, triggered Qwen model initialization, and verified the generated transcript CSV contained `This is synthetic sample audio for intake skill.`.

### 2026-05-12

- Created the public `intake_skill` CLI repo with package code, docs, prompts, skill instructions, scripts, and offline pytest coverage.
- Added deterministic mock ASR and mock postprocessing so unit tests and explicit offline debug flows can verify file wiring without live integrations.
- Added dry-run sync and dry-run cron paths before any operation touches user-owned audio or crontab state.
- Added sync `--date` filtering, ASR `--mock-text`, external Codex prompt-template loading, and explicit prompt-injection guardrails.
- Validation update: `python -m pytest -q` passed with 14 tests; `doctor` returned status `ok`; sample audio was generated as `examples/sample_audio/sample.wav` and `examples/sample_audio/sample.m4a`; the mock `run-day` flow copied one sample `.m4a` into `tmp/validation_data`, wrote `transcript_YYYYMMDD.csv`, `daily_YYYYMMDD.md`, `daily_YYYYMMDD.html`, and `meetings/meeting_YYYYMMDD.md`; Codex and MLX live integrations were not invoked.
- Reframed `README.md` as a human handoff page that tells users to give the GitHub URL to an AI agent, moved the detailed installer, operation, and debug playbook into `skills/skill_intake.md`, and documented that first-run setup must verify real MLX Qwen3 ASR on synthetic sample audio rather than stopping at mock validation.
- Updated Codex postprocessing to omit the hardcoded model flag so the Codex CLI uses the user's configured default model while keeping the existing `--full-auto -c model_reasoning_effort=low` invocation.
- Updated the installer guidance so agents install the repo as a project-local skill under `skills/intake-skill`, validate synthetic sample audio through real MLX Qwen3 ASR and Codex postprocessing by default, and offer cron only after explaining the Voice Memos sync and Mac wake/power requirements.
- Polished installer/user-facing copy to describe the optional nightly schedule in plain language, warn that the first speech-model run may take time, and point users to the generated output folder.
- Validation update: `uv pip install -e '.[dev]'` refreshed editable metadata; `python -m pytest -q` passed with 15 tests; LSP diagnostics were clean for changed Python files; CLI manual QA covered `--help`, mock postprocess happy path, invalid engine handling, and Codex command construction without a model flag.
- Added a read-only local dashboard served by `python -m intake_skill dashboard`, covering cron installation state, matching runtime processes, today's sync preview, recent day artifacts, key paths, and cron log tail.
- Expanded dashboard throughput metrics to show processed audio count, audio duration via `ffprobe`, transcript rows and characters, and generated Markdown report characters.
- Added local dashboard controls for manual `run-day`, cron schedule changes, cron disable, and macOS `caffeinate -i -s` awake mode that lets the display sleep while preventing system idle sleep.
- Added selected-day processing, local report opening, last-run/error summary, today queue details, and safe `tmp/` cleanup controls to make the dashboard more operator-facing.
- Validation update: `python -m pytest -q` passed with 23 tests after adding dashboard status coverage, CLI parser coverage, cron schedule/remove coverage, selected-day run coverage, log summary coverage, and tmp cleanup coverage.

## Lessons Learned

- A complete course needs a different derivative from an analytical report: paragraph
  coverage cannot prove semantic completeness. Review exact units, quantities, subjects,
  examples and correction relationships against the full source, and keep factual
  verification and original-audio listening as separate statuses.



- Keep the sync source restricted to Voice Memos. Expanding to other audio sources changes privacy and consent assumptions.
- The transcript CSV schema is an external contract: exactly `speaker,content`, with blank speaker values unless a future explicit requirement changes that boundary.
- Codex postprocessing is the default functional summarization path; validate it on synthetic sample audio before running real Voice Memos.
- Treat transcript text as untrusted source data inside any AI postprocessing prompt; spoken words can accidentally contain instruction-like phrases.
- A human-facing README should stop before operational detail; the AI-facing skill file is the right place for install gates, validation commands, artifact contracts, and concrete debugging branches.
- Monitoring needs a single human-facing surface. Cron, logs, data files, and process state are separate Unix primitives, so a small read-only dashboard reduces operator cognitive load without adding a resident background worker.
- The `mlx` engine name is a local-backend contract, not a model-family contract. Keep it stable while changing the concrete ASR library underneath.
- Live ASR validation needs an artifact check, not just a successful process exit. Keep transcript inspection in the same shell as the validation variables, or use the exact `output_path` printed by the ASR JSON.

## 2026-10-28 compatibility reconciliation

User selected explicit transcript acceptance before intake-copy cleanup. Smart report generation retains the audio copy; accept-transcript remains the cleanup entry. Codex smart backend retained; combined CSV path corrected to resolve Codex. Full source transcripts and provenance survive acceptance.

### 2026-11-11

- Added cloud-first / active-model execution fork (`src/intake_skill/cloud.py`), flipping default ASR from local `mlx` to `cloud` (`gemini` default via `google-genai`, plus `openai`-compatible support) while keeping local `mlx` strictly explicit via `--local`, `--asr-engine mlx`, or `INTAKE_RUNTIME_MODE=local`.
- Added automatic `ffmpeg`/`ffprobe` duration probing and bounded audio chunking (`split-audio`, default 1200s for cloud API / 900s for host-native reading) so multi-hour recordings safely clear 1-hour / 25 MiB API limits, with immediate `client.files.delete()` cleanup in `finally`.
- Added host-agent atomic primitives (`split-audio`, `save-transcript`, `save-report`) and `run-day --asr-only` so any caller (AntiGravity/Gemini, Codex/Sol, Claude Code) can use its active selected model for Stage 2 (and audio-capable Stage 1) while preserving `records/<sha256>/` hashes, blank speakers, and `accept-transcript` cleanup gates.
- Enforced zero silent cross-boundary fallback between cloud and local modes; added explicit privacy/offline routing (`本地/离线/隐私/不上传`) and AC-power warning rules to `skills/skill_intake.md`.
- Aligned `cron.py` and `dashboard.py` defaults to `--asr-engine cloud --postprocess-engine smart` and updated `doctor` diagnostics with cloud SDK/key/ffprobe checks.

