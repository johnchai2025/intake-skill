from __future__ import annotations

import csv
import fcntl
import importlib
import json
from pathlib import Path
from typing import Any, cast

from .cloud import transcribe_audio_cloud


QWEN_ASR_MODEL = "Qwen/Qwen3-ASR-1.7B"


def day_dir(data_dir: Path, day: str) -> Path:
    return data_dir / day


def transcript_path(data_dir: Path, day: str) -> Path:
    return day_dir(data_dir, day) / f"transcript_{day}.csv"


def audio_files_for_day(data_dir: Path, day: str) -> list[Path]:
    directory = day_dir(data_dir, day)
    if not directory.exists():
        return []
    return sorted(path for path in directory.glob("*.m4a") if path.is_file())


def write_transcript(rows: list[dict[str, str]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["speaker", "content"], extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({"speaker": row.get("speaker", ""), "content": row.get("content", "")})


def run_mock_asr(data_dir: Path, day: str, mock_text: str | None = None) -> dict[str, object]:
    files = audio_files_for_day(data_dir, day)
    rows = [
        {"speaker": "", "content": mock_text or f"Mock transcript for {path.name}."}
        for path in files
    ]
    output = transcript_path(data_dir, day)
    write_transcript(rows, output)
    return {
        "command": "asr",
        "engine": "mock",
        "day": day,
        "audio_count": len(files),
        "output_path": str(output),
        "output_dir": str(output.parent),
    }


def _transcribe_mlx(path: Path) -> list[dict[str, str]]:
    try:
        mlx_qwen3_asr = importlib.import_module("mlx_qwen3_asr")
    except ImportError as exc:
        raise RuntimeError("mlx engine requires mlx-qwen3-asr to be installed in this environment") from exc
    transcribe = cast(Any, mlx_qwen3_asr).transcribe
    result = transcribe(
        str(path),
        model=QWEN_ASR_MODEL,
        verbose=False,
        return_timestamps=False,
        return_chunks=True,
    )
    chunks = cast(list[dict[str, object]], getattr(result, "chunks", None) or [])
    return [
        {"speaker": "", "content": str(chunk.get("text", "")).strip()}
        for chunk in chunks
        if str(chunk.get("text", "")).strip()
    ]


def run_mlx_asr(data_dir: Path, day: str) -> dict[str, object]:
    files = audio_files_for_day(data_dir, day)
    rows: list[dict[str, str]] = []
    for path in files:
        rows.extend(_transcribe_mlx(path))
    output = transcript_path(data_dir, day)
    write_transcript(rows, output)
    return {
        "command": "asr",
        "engine": "mlx",
        "model": QWEN_ASR_MODEL,
        "day": day,
        "audio_count": len(files),
        "row_count": len(rows),
        "output_path": str(output),
        "output_dir": str(output.parent),
        "user_note": "The first real transcription can take a little while because the local speech model may need to download or warm up.",
    }


def run_cloud_asr(
    data_dir: Path,
    day: str,
    provider: str = "gemini",
    model: str | None = None,
    chunk_seconds: int = 1200,
    language_codes: tuple[str, ...] = (),
    base_url: str | None = None,
) -> dict[str, object]:
    files = audio_files_for_day(data_dir, day)
    rows: list[dict[str, str]] = []
    used_model = model
    for path in files:
        file_rows, provenance = transcribe_audio_cloud(
            path,
            provider=provider,
            model=model,
            chunk_seconds=chunk_seconds,
            language_codes=language_codes,
            base_url=base_url,
        )
        rows.extend(file_rows)
        used_model = str(provenance.get("asr_model") or used_model or "")
    output = transcript_path(data_dir, day)
    write_transcript(rows, output)
    return {
        "command": "asr",
        "engine": "cloud",
        "provider": provider,
        "model": used_model,
        "day": day,
        "audio_count": len(files),
        "row_count": len(rows),
        "output_path": str(output),
        "output_dir": str(output.parent),
    }


def transcribe_one_with_metadata(
    path: Path,
    engine: str = "cloud",
    mock_text: str | None = None,
    cloud_provider: str = "gemini",
    cloud_model: str | None = None,
    chunk_seconds: int = 1200,
    language_codes: tuple[str, ...] = (),
    base_url: str | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Transcribe a single audio file and return (rows, provenance_metadata)."""
    if engine == "mock":
        rows = [{"speaker": "", "content": mock_text or f"Mock transcript for {path.name}."}]
        return rows, {"asr_engine": "mock", "asr_model": "mock"}
    if engine == "mlx":
        return _transcribe_mlx(path), {"asr_engine": "mlx", "asr_model": QWEN_ASR_MODEL}
    if engine == "cloud":
        return transcribe_audio_cloud(
            path,
            provider=cloud_provider,
            model=cloud_model,
            chunk_seconds=chunk_seconds,
            language_codes=language_codes,
            base_url=base_url,
        )
    raise ValueError(f"unsupported ASR engine: {engine}")


def transcribe_one(
    path: Path,
    engine: str = "cloud",
    mock_text: str | None = None,
    cloud_provider: str = "gemini",
    cloud_model: str | None = None,
    chunk_seconds: int = 1200,
    language_codes: tuple[str, ...] = (),
    base_url: str | None = None,
) -> list[dict[str, str]]:
    """Transcribe a single audio file, returning speaker/content rows (per-file pipeline)."""
    rows, _ = transcribe_one_with_metadata(
        path,
        engine=engine,
        mock_text=mock_text,
        cloud_provider=cloud_provider,
        cloud_model=cloud_model,
        chunk_seconds=chunk_seconds,
        language_codes=language_codes,
        base_url=base_url,
    )
    return rows


def _transcript_is_current(data_dir: Path, day: str) -> bool:
    """Return True if the transcript CSV is newer than every audio file for that day."""
    output = transcript_path(data_dir, day)
    if not output.exists():
        return False
    files = audio_files_for_day(data_dir, day)
    if not files:
        return False
    return output.stat().st_mtime >= max(f.stat().st_mtime for f in files)


def run_asr(
    data_dir: Path,
    day: str,
    engine: str = "cloud",
    mock_text: str | None = None,
    cloud_provider: str = "gemini",
    cloud_model: str | None = None,
    chunk_seconds: int = 1200,
    language_codes: tuple[str, ...] = (),
    base_url: str | None = None,
) -> dict[str, object]:
    if _transcript_is_current(data_dir, day):
        return {
            "command": "asr",
            "engine": engine,
            "day": day,
            "status": "skipped",
            "reason": "transcript already up-to-date",
            "output_path": str(transcript_path(data_dir, day)),
        }

    lock_path = day_dir(data_dir, day) / ".asr.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {
                "command": "asr",
                "engine": engine,
                "day": day,
                "status": "skipped",
                "reason": "another ASR process is already running for this day",
            }
        try:
            if engine == "mock":
                result: dict[str, object] = run_mock_asr(data_dir, day, mock_text=mock_text)
            elif engine == "mlx":
                result = run_mlx_asr(data_dir, day)
            elif engine == "cloud":
                result = run_cloud_asr(
                    data_dir,
                    day,
                    provider=cloud_provider,
                    model=cloud_model,
                    chunk_seconds=chunk_seconds,
                    language_codes=language_codes,
                    base_url=base_url,
                )
            else:
                raise ValueError(f"unsupported ASR engine: {engine}")
        finally:
            lock_path.unlink(missing_ok=True)
    return result


def dumps_summary(summary: dict[str, object]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True)
