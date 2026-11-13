from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .asr import run_asr
from .audio import make_sample_audio
from .cloud import probe_audio_duration, segment_transcript_text, split_audio_chunks
from .config import DEFAULT_SOURCE_DIR, IntakeConfig, load_config
from .cron import append_cron
from .dashboard import serve_dashboard
from .postprocess import run_postprocess, run_smart_per_file
from .retention import accept_transcript, archive_recording, group_recordings, save_report
from .sync import sync_voice_memos


def today() -> str:
    return datetime.now().strftime("%Y%m%d")


def json_print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def add_common_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", default=None, help=f"Voice Memos source directory. Default: {DEFAULT_SOURCE_DIR}")
    parser.add_argument("--data-dir", default=None, help="Local intake data directory. Default: ./data")
    parser.add_argument("--repo-root", default=None, help="Repository root. Default: installed package repository root")


def _resolve_asr_engine(requested: str | None, local_flag: bool, config: IntakeConfig) -> str:
    if local_flag:
        if requested is not None and requested != "mlx":
            raise ValueError(f"--local conflicts with --asr-engine/--engine {requested}")
        return "mlx"
    if requested is not None:
        return requested
    return "mlx" if config.runtime_mode == "local" else "cloud"


def _read_text_input(file_arg: str | None, use_stdin: bool, label: str) -> str:
    if file_arg and use_stdin:
        raise ValueError(f"Specify either {label} file path or --stdin, not both")
    if use_stdin:
        return sys.stdin.read()
    if file_arg:
        return Path(file_arg).expanduser().read_text(encoding="utf-8")
    raise ValueError(f"Provide {label} via file argument or --stdin")


def _resolve_audio_path(data_dir: Path, day: str, audio_arg: str) -> Path:
    candidate = Path(audio_arg).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()
    in_day = data_dir / day / candidate
    if in_day.exists():
        return in_day.resolve()
    return candidate.resolve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="intake-skill", description="Voice Memos intake CLI for AI agents")
    parser.add_argument("--version", action="version", version=f"intake-skill {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    accept = subparsers.add_parser("accept-transcript", help="Record actual transcript acceptance and delete its matching intake audio copy")
    add_common_paths(accept)
    accept.add_argument("--date", required=True)
    accept.add_argument("--record", required=True, help="Full SHA256 recording directory name")
    accept.add_argument("--reviewer", choices=["user", "agent"], required=True)
    accept.add_argument("--note", required=True, help="Actual checks and remaining limitations")

    group = subparsers.add_parser("group-recordings", help="Associate explicitly ordered recordings as one event")
    add_common_paths(group)
    group.add_argument("--date", required=True)
    group.add_argument("--name", required=True)
    group.add_argument("--records", nargs="+", required=True)

    split = subparsers.add_parser("split-audio", help="Split long audio into bounded chunks for host-agent or cloud transcription")
    add_common_paths(split)
    split.add_argument("--audio", required=True, help="Path to audio file to split if longer than --chunk-seconds")
    split.add_argument("--chunk-seconds", type=int, default=900, help="Maximum seconds per chunk. Default: 900")
    split.add_argument("--output-dir", default=None, help="Directory for output chunks. Default: repo tmp/ folder")

    save_tr = subparsers.add_parser("save-transcript", help="Normalize and atomically persist a transcript produced by the active host model")
    add_common_paths(save_tr)
    save_tr.add_argument("--date", required=True, help="Recording date as YYYYMMDD")
    save_tr.add_argument("--audio", required=True, help="Audio filename under data_dir/date or absolute audio path")
    save_tr.add_argument("--text-file", default=None, help="Path to UTF-8 transcript text file")
    save_tr.add_argument("--stdin", action="store_true", help="Read transcript text from stdin")
    save_tr.add_argument("--engine", default="host-agent", help="ASR provenance engine label. Default: host-agent")
    save_tr.add_argument("--model", default=None, help="Model name used for transcription (e.g. gemini-3.8-flash)")

    save_rp = subparsers.add_parser("save-report", help="Validate transcript and atomically persist report.md produced by the active host model")
    add_common_paths(save_rp)
    save_rp.add_argument("--date", required=True, help="Recording date as YYYYMMDD")
    save_rp.add_argument("--record", required=True, help="Full SHA256 recording directory name")
    save_rp.add_argument("--report-file", default=None, help="Path to UTF-8 Markdown report file")
    save_rp.add_argument("--stdin", action="store_true", help="Read Markdown report from stdin")
    save_rp.add_argument("--engine", default="host-agent", help="Report engine label. Default: host-agent")
    save_rp.add_argument("--model", default=None, help="Model name used for report generation (e.g. gemini-3.8-flash, sol)")

    cleanup = subparsers.add_parser("bailian-cleanup", help="Retry cleanup of completed Bailian uploads without resubmitting ASR")
    add_common_paths(cleanup)
    cleanup.add_argument("--date", required=True)

    doctor = subparsers.add_parser("doctor", help="Check local environment, cloud SDKs, and paths")
    add_common_paths(doctor)

    sync = subparsers.add_parser("sync", help="Copy or convert Voice Memos into dated intake folders")
    add_common_paths(sync)
    sync.add_argument("--date", default=None, help="Limit sync to recordings from one day as YYYYMMDD")
    sync.add_argument("--dry-run", action="store_true", help="Plan sync without writing files")

    asr = subparsers.add_parser("asr", help="Transcribe one day of synced audio")
    add_common_paths(asr)
    asr.add_argument("--date", default=today(), help="Day to transcribe as YYYYMMDD")
    asr.add_argument("--engine", choices=["cloud", "mlx", "mock"], default=None, help="ASR engine (default: INTAKE_RUNTIME_MODE, normally cloud)")
    asr.add_argument("--local", action="store_true", help="Explicitly use local MLX Qwen3 ASR instead of cloud")
    asr.add_argument("--cloud-provider", choices=["gemini", "openai", "bailian"], default=None, help="Cloud ASR provider override")
    asr.add_argument("--cloud-model", default=None, help="Cloud ASR model name override")
    asr.add_argument("--mock-text", default=None, help="Use this exact content for each mock transcript row")

    post = subparsers.add_parser("postprocess", help="Generate daily reports from a transcript")
    add_common_paths(post)
    post.add_argument("--date", default=today(), help="Day to postprocess as YYYYMMDD")
    post.add_argument("--engine", choices=["mock", "codex", "claude", "smart", "cloud"], default="smart")
    post.add_argument("--cloud-provider", choices=["gemini", "openai"], default=None, help="Cloud report provider override")
    post.add_argument("--cloud-model", default=None, help="Cloud report model name override")

    run_day = subparsers.add_parser("run-day", help="Run sync, ASR, and postprocess for one day")
    add_common_paths(run_day)
    run_day.add_argument("--date", default=today(), help="Day to process as YYYYMMDD")
    run_day.add_argument("--asr-engine", choices=["cloud", "mlx", "mock"], default=None, help="ASR engine (default: INTAKE_RUNTIME_MODE, normally cloud)")
    run_day.add_argument("--local", action="store_true", help="Explicitly use local MLX Qwen3 ASR instead of cloud (plug in AC power for long audio)")
    run_day.add_argument("--postprocess-engine", choices=["mock", "codex", "claude", "smart", "cloud"], default="smart")
    run_day.add_argument("--asr-only", action="store_true", help="Stop after durable transcript archive so the active host model can generate Stage 2 reports")
    run_day.add_argument("--cloud-provider", choices=["gemini", "openai"], default=None, help="Cloud provider override")
    run_day.add_argument("--asr-provider", choices=["gemini", "openai", "bailian"], default=None)
    run_day.add_argument("--report-provider", choices=["gemini", "openai"], default=None)
    run_day.add_argument("--cloud-asr-model", default=None, help="Cloud ASR model name override")
    run_day.add_argument("--cloud-report-model", default=None, help="Cloud report model name override")
    run_day.add_argument("--mock-text", default=None, help="Use this exact content for mock ASR during run-day")
    run_day.add_argument("--dry-run-sync", action="store_true", help="Plan sync only; ASR and postprocess still run against existing data")

    cron = subparsers.add_parser("install-cron", help="Set up the optional nightly run")
    add_common_paths(cron)
    cron.add_argument("--dry-run", action="store_true")

    dashboard = subparsers.add_parser("dashboard", help="Serve a local read-only monitoring dashboard")
    add_common_paths(dashboard)
    dashboard.add_argument("--host", default="127.0.0.1", help="Dashboard bind host")
    dashboard.add_argument("--port", type=int, default=8765, help="Dashboard port")

    sample = subparsers.add_parser("make-sample-audio", help="Create synthetic sample audio with no private content")
    add_common_paths(sample)
    sample.add_argument("--output", default="examples/sample.wav")
    sample.add_argument("--seconds", type=float, default=10.0)
    return parser


def _module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ModuleNotFoundError, ValueError):
        return False


def _bailian_key_configured() -> bool:
    from .bailian import credential
    try:
        return bool(credential())
    except (OSError, ValueError, RuntimeError):
        return False


def doctor_payload(source: str | None = None, data_dir: str | None = None, repo_root: str | None = None) -> dict[str, object]:
    config = load_config(source, data_dir, repo_root)
    data_parent = config.data_dir if config.data_dir.exists() else config.data_dir.parent
    checks = {
        "source_exists": config.source_dir.exists(),
        "source_is_voice_memos_default": str(config.source_dir) == str(Path(DEFAULT_SOURCE_DIR).expanduser().resolve()),
        "data_parent_exists": data_parent.exists(),
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "ffprobe_available": shutil.which("ffprobe") is not None,
        "say_available": shutil.which("say") is not None,
        "codex_available": shutil.which("codex") is not None,
        "claude_available": shutil.which("claude") is not None,
        "google_genai_available": _module_available("google.genai"),
        "openai_available": _module_available("openai"),
        "dashscope_available": _module_available("dashscope"),
        "bailian_api_key_configured": _bailian_key_configured(),
        "mlx_qwen3_asr_available": _module_available("mlx_qwen3_asr"),
        "gemini_api_key_configured": bool((os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()),
        "openai_api_key_configured": bool((os.environ.get("OPENAI_API_KEY") or "").strip()),
    }
    return {
        "command": "doctor",
        "status": "ok" if checks["data_parent_exists"] else "warning",
        "repo_root": str(config.repo_root),
        "source_dir": str(config.source_dir),
        "data_dir": str(config.data_dir),
        "runtime_config": {
            "default_runtime_mode": config.runtime_mode,
            "cloud_provider": config.cloud_provider,
            "asr_provider": config.cloud_asr_provider,
            "report_provider": config.cloud_report_provider,
            "cloud_asr_model": config.cloud_asr_model,
            "cloud_report_model": config.cloud_report_model,
            "cloud_chunk_seconds": config.cloud_chunk_seconds,
        },
        "checks": checks,
    }


def run(args: argparse.Namespace) -> dict[str, object]:
    config = load_config(args.source, args.data_dir, args.repo_root)
    if args.command == "bailian-cleanup":
        from .bailian import cleanup_day
        return cleanup_day(config.data_dir, args.date)
    if args.command == "accept-transcript":
        return accept_transcript(config.data_dir, args.date, args.record, args.reviewer, args.note)
    if args.command == "group-recordings":
        return group_recordings(config.data_dir, args.date, args.name, args.records)
    if args.command == "split-audio":
        audio_path = Path(args.audio).expanduser().resolve()
        key = hashlib.sha256(str(audio_path).encode("utf-8")).hexdigest()[:12]
        out_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else (config.repo_root / "tmp" / f"split_{key}")
        chunks = split_audio_chunks(audio_path, chunk_seconds=args.chunk_seconds, work_dir=out_dir)
        return {
            "command": "split-audio",
            "source_audio": str(audio_path),
            "duration_seconds": probe_audio_duration(audio_path),
            "chunk_seconds": args.chunk_seconds,
            "chunk_count": len(chunks),
            "chunks": [str(chunk) for chunk in chunks],
        }
    if args.command == "save-transcript":
        audio_path = _resolve_audio_path(config.data_dir, args.date, args.audio)
        raw_text = _read_text_input(args.text_file, args.stdin, "--text-file")
        rows = segment_transcript_text(raw_text)
        if not rows:
            raise ValueError("Transcript text is empty; audio retained")
        folder = archive_recording(
            audio_path,
            lambda: rows,
            metadata_extra={
                "asr_engine": args.engine,
                "asr_model": args.model,
            },
        )
        return {
            "command": "save-transcript",
            "status": "archived",
            "date": args.date,
            "record": folder.name,
            "segments": len(rows),
            "transcript": str(folder / "transcript.md"),
            "source_json": str(folder / "source.json"),
            "asr_engine": args.engine,
            "asr_model": args.model,
        }
    if args.command == "save-report":
        report_text = _read_text_input(args.report_file, args.stdin, "--report-file")
        return save_report(
            config.data_dir,
            args.date,
            args.record,
            report_text,
            report_engine=args.engine,
            report_model=args.model,
        )
    if args.command == "doctor":
        return doctor_payload(args.source, args.data_dir, args.repo_root)
    if args.command == "sync":
        return sync_voice_memos(config.source_dir, config.data_dir, dry_run=args.dry_run, day=args.date)
    if args.command == "asr":
        resolved_engine = _resolve_asr_engine(args.engine, args.local, config)
        cloud_provider = args.cloud_provider or config.cloud_asr_provider
        cloud_model = args.cloud_model or (None if args.cloud_provider and args.cloud_provider != config.cloud_asr_provider else config.cloud_asr_model)
        return run_asr(
            config.data_dir,
            args.date,
            engine=resolved_engine,
            mock_text=args.mock_text,
            cloud_provider=cloud_provider,
            cloud_model=cloud_model,
            chunk_seconds=config.cloud_chunk_seconds,
            language_codes=config.cloud_language_codes,
            base_url=config.cloud_asr_base_url,
        )
    if args.command == "postprocess":
        cloud_provider = args.cloud_provider or config.cloud_report_provider
        cloud_model = args.cloud_model or (None if args.cloud_provider and args.cloud_provider != config.cloud_report_provider else config.cloud_report_model)
        return run_postprocess(
            config.data_dir,
            args.date,
            engine=args.engine,
            cloud_provider=cloud_provider,
            cloud_model=cloud_model,
            cloud_base_url=config.cloud_base_url,
        )
    if args.command == "run-day":
        resolved_asr = _resolve_asr_engine(args.asr_engine, args.local, config)
        cloud_provider = args.asr_provider or args.cloud_provider or config.cloud_asr_provider
        report_provider = args.report_provider or args.cloud_provider or config.cloud_report_provider
        cloud_asr_model = args.cloud_asr_model or (None if cloud_provider != config.cloud_asr_provider else config.cloud_asr_model)
        cloud_report_model = args.cloud_report_model or (None if report_provider != config.cloud_report_provider else config.cloud_report_model)

        sync_summary = sync_voice_memos(config.source_dir, config.data_dir, dry_run=args.dry_run_sync, day=args.date)
        if args.postprocess_engine in ("smart", "cloud"):
            report_engine = "cloud" if args.postprocess_engine == "cloud" else "codex"
            post_summary = run_smart_per_file(
                config.data_dir,
                args.date,
                asr_engine=resolved_asr,
                mock_text=args.mock_text,
                cloud_provider=cloud_provider,
                cloud_asr_model=cloud_asr_model,
                cloud_report_model=cloud_report_model,
                cloud_base_url=config.cloud_asr_base_url,
                chunk_seconds=config.cloud_chunk_seconds,
                language_codes=config.cloud_language_codes,
                report_engine=report_engine,
                asr_only=args.asr_only,
                report_provider=report_provider,
                report_base_url=config.cloud_base_url,
            )
            return {
                "command": "run-day",
                "day": args.date,
                "asr_engine": resolved_asr,
                "steps": [sync_summary, post_summary],
            }
        asr_summary = run_asr(
            config.data_dir,
            args.date,
            engine=resolved_asr,
            mock_text=args.mock_text,
            cloud_provider=cloud_provider,
            cloud_model=cloud_asr_model,
            chunk_seconds=config.cloud_chunk_seconds,
            language_codes=config.cloud_language_codes,
            base_url=config.cloud_asr_base_url,
        )
        if args.asr_only:
            return {
                "command": "run-day",
                "day": args.date,
                "asr_engine": resolved_asr,
                "asr_only": True,
                "steps": [sync_summary, asr_summary],
            }
        post_summary = run_postprocess(
            config.data_dir,
            args.date,
            engine=args.postprocess_engine,
            cloud_provider=report_provider,
            cloud_model=cloud_report_model,
            cloud_base_url=config.cloud_base_url,
        )
        return {
            "command": "run-day",
            "day": args.date,
            "asr_engine": resolved_asr,
            "steps": [sync_summary, asr_summary, post_summary],
        }
    if args.command == "install-cron":
        return append_cron(config.repo_root, dry_run=args.dry_run)
    if args.command == "dashboard":
        server = serve_dashboard(args.host, args.port, config=config)
        return {"command": "dashboard", "url": server.url}
    if args.command == "make-sample-audio":
        return make_sample_audio(Path(args.output).expanduser().resolve(), seconds=args.seconds)
    raise ValueError(f"unsupported command: {args.command}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        json_print(run(args))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, indent=2, sort_keys=True), file=sys.stderr)
        return 1
