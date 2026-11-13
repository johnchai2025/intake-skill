# Bailian integration handoff — 2026-11-12

## Scope and ownership

Owner: Codex. Task: add Bailian cloud ASR to the existing intake workflow.
Baseline: intake-skill master `5fda1e63c2b5d4b8005252ca9f8db62fa398be28`;
source worktree was clean at inspection. Earlier AntiGravity intake claims were released.
Implementation was prepared in an isolated temporary copy; a managed isolated
worktree is attached to the chat for the reviewable source snapshot.

Exact source scope:

- `.env.example`, `pyproject.toml`, `README.md`
- `skills/skill_intake.md`, `docs/working.md`, `docs/bailian-handoff.md`
- `src/intake_skill/bailian.py`, `config.py`, `cloud.py`, `cli.py`, `postprocess.py`, `retention.py`
- `tests/test_bailian.py`, `tests/conftest.py`

Local runtime configuration is separate operator state: `.env` selects Bailian and
references the user-authorized credential file and field. No API key is copied into
source, logs, the isolated worktree or this report. No shell bootstrap or Bailian CLI
was installed. The installed/tested official Python SDK version is 2.0.4.

## Contract

- Stage 1: explicit Bailian file ASR, blank speakers, dialect wording retained;
  no local inference, diarization or implicit model switching.
- Stage 2: current host agent through save-report, or a separately configured
  Gemini/OpenAI report backend.
- Normal M4A inputs remain unchanged; managed storage size limits can require
  splitting even though the ASR model accepts larger files.
- Persist task IDs, provider responses and input file IDs. Known tasks resume;
  uncertain submissions stop for review instead of silently duplicating charges.
- Terminal tasks attempt acknowledged cloud-input deletion; retry failures through
  bailian-cleanup. Pending/uncertain tasks retain inputs until their outcome is known.
- Cloud API deletion acknowledgement is not a claim about provider logs/backups.
- Local transcript acceptance is distinct from remote input cleanup. Retain full
  transcript, provider response and report; only remove the verified intake copy.

## Initial synthetic validation and coverage (before real-recording use)

- Full offline suite: **75 passed**, including SDK-shaped terminal failures,
  network interruption/resume, uncertain submission, deletion failure/retry,
  empty results, modified raw response, separate report/ASR routes and archive locking.
- Real cloud smoke: existing synthetic sample M4A uploaded to the authorized Beijing
  workspace; task completed with qwen-audio-3.1-asr-flash-filetrans; raw JSON and
  normalized JSON/Markdown persisted; deletion acknowledged by the API.
- Synthetic text matches the known generator phrase, including repetitions and a
  final phrase cut by the generator's fixed-duration audio loop. This does not prove
  accuracy on real recordings.
- Synthetic host-agent report saved; explicit agent acceptance removed only its
  intake copy. Transcript, raw response, report and original synthetic input survived.
- In this initial synthetic validation phase, no personal Voice Memos were read,
  synced, uploaded, accepted or deleted. Subsequent user-requested recording
  processing is a later phase, described below and in the working log.
- Independent assistant review found a real SDK failure-envelope cleanup issue and
  an ASR endpoint routing issue. Both were fixed and regression-tested; focused
  re-review reported no remaining blocker. Reviewer did not access credentials/cloud.

## Deployment boundaries

Apply the exact reviewed files only after source-fingerprint comparison. Preserve
operator data, existing .env entries, logs, venv, schedules and unrelated changes.
Install only the Bailian optional dependency into the project runtime venv.
Do not commit, push or merge branches as part of this change.

The legacy global clone has unrelated modified/untracked files and is not a safe
synchronization target. Do not overwrite it. The current discovery entries already
point to the project-local runtime; keep using that runtime. This is a deliberate
remaining clone-consistency limitation, not a claim that all clones are deployed.

## Remaining limits

At the end of initial synthetic validation, real-recording semantic accuracy,
multi-hour live performance, storage quota and actual billed amounts had not been
measured. Later requested real recordings, including multi-hour files, completed
after the upload timeout was increased to 600 seconds; see the working log
2026-11-12 large-recording entry. That later completion does not establish full
semantic accuracy, provider storage guarantees, or an audited billing total.
A completed/nonempty response is
structural success, never transcript acceptance. Ambiguous upload/submission outcomes
require cloud-side review; they are intentionally not automatically retried.

## Completion record

Status: completed locally; ownership released. On 2026-11-12 the reviewed source
was applied to the existing project runtime after exact baseline-fingerprint checks.
Installed DashScope 2.0.4 in that runtime's venv and configured a local reference to
the authorized credential field; no credential value was copied. Doctor confirms
cloud mode, Bailian ASR/model and an available key/SDK. Reports remain host-agent
first; no Gemini/OpenAI report API credentials are configured in this runtime.

After deployment, all **75 tests passed in 0.78s**. Reprocessing the same synthetic
input reused existing durable artifacts. All 14 changed/new source files matched
the isolated snapshot; an exact credential-literal scan of those files passed.
The isolated worktree remains attached as a development copy. Archive was attempted,
but the application refused because it is the chat primary checkout; no files were removed.
The project runtime remains locally modified, without a branch merge or push.
The legacy global clone was not synchronized because of its unrelated dirty state.
At that initial deployment checkpoint, no schedules or real audio were changed.
Later user-requested transcription is a separate operation, not part of this
synthetic deployment assertion. Detailed synthetic evidence is under
`/private/tmp/intake-bailian-live-20261112/`; it is test output, not user knowledge.

## 2026-11-13 source publication checks

The source snapshot was revalidated without reading operator dotenv values,
recordings, business data or logs, and without calling paid services. All 75
offline tests passed in a temporary source copy. The dotenv example now keeps its
report-provider explanation on a separate comment line and parses correctly when
enabled. Tests use fake provider clients and temporary samples; this is not a new
live transcription or semantic-accuracy assessment. Local environments and old
global clones were not refreshed or integrated for publication.
