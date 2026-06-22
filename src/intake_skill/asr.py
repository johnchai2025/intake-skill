from __future__ import annotations

import csv
import fcntl
import importlib
import json
from pathlib import Path
from typing import Any, cast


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
    return {"command": "asr", "engine": "mock", "day": day, "audio_count": len(files), "output_path": str(output), "output_dir": str(output.parent)}


def run_mlx_asr(data_dir: Path, day: str) -> dict[str, object]:
    try:
        mlx_qwen3_asr = importlib.import_module("mlx_qwen3_asr")
    except ImportError as exc:
        raise RuntimeError("mlx engine requires mlx-qwen3-asr to be installed in this environment") from exc

    rows: list[dict[str, str]] = []
    for path in audio_files_for_day(data_dir, day):
        transcribe = cast(Any, mlx_qwen3_asr).transcribe
        result = transcribe(
            str(path),
            model=QWEN_ASR_MODEL,
            verbose=False,
            return_timestamps=False,
            return_chunks=True,
        )
        chunks = cast(list[dict[str, object]], getattr(result, "chunks", None) or [])
        for chunk in chunks:
            text = str(chunk.get("text", "")).strip()
            if text:
                rows.append({"speaker": "", "content": text})
    output = transcript_path(data_dir, day)
    write_transcript(rows, output)
    return {
        "command": "asr",
        "engine": "mlx",
        "model": QWEN_ASR_MODEL,
        "day": day,
        "audio_count": len(audio_files_for_day(data_dir, day)),
        "row_count": len(rows),
        "output_path": str(output),
        "output_dir": str(output.parent),
        "user_note": "The first real transcription can take a little while because the local speech model may need to download or warm up.",
    }


def transcribe_one(path: Path, engine: str = "mlx", mock_text: str | None = None) -> list[dict[str, str]]:
    """Transcribe a single audio file, returning speaker/content rows (per-file pipeline)."""
    if engine == "mock":
        return [{"speaker": "", "content": mock_text or f"Mock transcript for {path.name}."}]
    if engine == "mlx":
        mlx_qwen3_asr = importlib.import_module("mlx_qwen3_asr")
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
    raise ValueError(f"unsupported ASR engine: {engine}")


def _transcript_is_current(data_dir: Path, day: str) -> bool:
    """Return True if the transcript CSV is newer than every audio file for that day."""
    output = transcript_path(data_dir, day)
    if not output.exists():
        return False
    files = audio_files_for_day(data_dir, day)
    if not files:
        return False
    return output.stat().st_mtime >= max(f.stat().st_mtime for f in files)


def run_asr(data_dir: Path, day: str, engine: str = "mock", mock_text: str | None = None) -> dict[str, object]:
    # Idempotency: skip if transcript already reflects current audio files.
    if _transcript_is_current(data_dir, day):
        return {
            "command": "asr",
            "engine": engine,
            "day": day,
            "status": "skipped",
            "reason": "transcript already up-to-date",
            "output_path": str(transcript_path(data_dir, day)),
        }

    # Concurrency lock: prevent two ASR processes running for the same day.
    # Closing the file descriptor automatically releases the flock.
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
        if engine == "mock":
            result: dict[str, object] = run_mock_asr(data_dir, day, mock_text=mock_text)
        elif engine == "mlx":
            result = run_mlx_asr(data_dir, day)
        else:
            raise ValueError(f"unsupported ASR engine: {engine}")
    lock_path.unlink(missing_ok=True)
    return result


def dumps_summary(summary: dict[str, object]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True)
