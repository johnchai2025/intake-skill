"""Durable transcripts and narrowly scoped cleanup of processed intake audio copies."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable


H1_LINE_RE = re.compile(r"^#\s+\S")


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def strip_report_preamble(content: str) -> str:
    """Drop any model commentary before the first '# ' heading."""
    lines = content.splitlines()
    for index, line in enumerate(lines):
        if H1_LINE_RE.match(line):
            return "\n".join(lines[index:])
    return content


def archive_recording(
    audio: Path,
    transcribe: Callable[[], list[dict[str, str]]],
    metadata_extra: dict[str, Any] | None = None,
) -> Path:
    if audio.is_symlink():
        raise ValueError("Refusing symlink audio")
    sha = digest(audio)
    folder = audio.parent / "records" / sha
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".archive.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another process is archiving this recording") from exc
        return _archive_recording_unlocked(audio, folder, sha, transcribe, metadata_extra)


def _archive_recording_unlocked(
    audio: Path, folder: Path, sha: str,
    transcribe: Callable[[], list[dict[str, str]]],
    metadata_extra: dict[str, Any] | None,
) -> Path:
    metadata = folder / "source.json"
    if metadata.exists():
        validate(folder)
        return folder
    rows = transcribe()
    if not rows or any(not r.get("content", "").strip() for r in rows):
        raise ValueError("Empty transcript or segment; audio retained")
    raw = json.dumps(rows, ensure_ascii=False, indent=2)
    text = "# 完整机器转录\n\n未经校听；段落编号不是时间戳。\n\n" + "\n\n".join(
        f"## S{i:03}\n\n{row['content']}" for i, row in enumerate(rows, 1)
    ) + "\n"
    atomic_write(folder / "transcript.json", raw)
    atomic_write(folder / "transcript.md", text)
    info: dict[str, Any] = {
        "audio_name": audio.name,
        "audio_sha256": sha,
        "transcript_sha256": digest(folder / "transcript.json"),
        "markdown_sha256": digest(folder / "transcript.md"),
        "quality_status": "pending",
        "segments": len(rows),
    }
    if metadata_extra:
        for key, value in metadata_extra.items():
            if value is not None and key not in info:
                info[key] = value
    atomic_write(metadata, json.dumps(info, ensure_ascii=False, indent=2))
    validate(folder)
    return folder


def validate(folder: Path) -> dict[str, Any]:
    info = json.loads((folder / "source.json").read_text(encoding="utf-8"))
    rows = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    if not rows or any(not r.get("content", "").strip() for r in rows):
        raise ValueError("Invalid transcript")
    for filename, key in [("transcript.json", "transcript_sha256"), ("transcript.md", "markdown_sha256")]:
        if digest(folder / filename) != info[key]:
            raise ValueError("Transcript changed: review before cleanup")
    for artifact in info.get("bailian_responses", []):
        raw_path = Path(artifact["path"])
        if not raw_path.resolve().is_relative_to(folder.resolve()) or raw_path.is_symlink():
            raise ValueError("Unsafe Bailian raw response path")
        if digest(raw_path) != artifact["sha256"]:
            raise ValueError("Bailian raw response changed: review before cleanup")
    return info


def _resolve_record_folder(data_dir: Path, day: str, record: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", record) or not re.fullmatch(r"[0-9]{8}", day):
        raise ValueError("Invalid day or recording ID")
    directory = data_dir / day
    folder = directory / "records" / record
    if folder.resolve().parent != (directory / "records").resolve():
        raise ValueError("Record escapes archive")
    return folder


def save_report(
    data_dir: Path,
    day: str,
    record: str,
    content: str,
    report_engine: str = "host-agent",
    report_model: str | None = None,
) -> dict[str, object]:
    """Validate durable transcript, strip preamble, and atomically write report.md."""
    folder = _resolve_record_folder(data_dir, day, record)
    info = validate(folder)
    cleaned = strip_report_preamble(content.strip())
    if not cleaned.startswith("# "):
        raise ValueError("Report is missing a title; audio retained")
    report_path = folder / "report.md"
    atomic_write(report_path, cleaned + "\n" if not cleaned.endswith("\n") else cleaned)
    info["report_engine"] = report_engine
    if report_model:
        info["report_model"] = report_model
    info["report_sha256"] = digest(report_path)
    atomic_write(folder / "source.json", json.dumps(info, ensure_ascii=False, indent=2))
    return {
        "command": "save-report",
        "status": "saved",
        "day": day,
        "record": record,
        "report": str(report_path),
        "report_engine": report_engine,
        "report_model": report_model,
        "audio_cleanup": "pending explicit transcript acceptance",
    }


def accept_transcript(data_dir: Path, day: str, record: str, reviewer: str, note: str) -> dict[str, Any]:
    folder = _resolve_record_folder(data_dir, day, record)
    directory = data_dir / day
    info = validate(folder)
    name = info["audio_name"]
    if Path(name).name != name or Path(name).suffix.lower() != ".m4a":
        raise ValueError("Unsafe audio name")
    audio = directory / name
    if audio.is_symlink() or (audio.exists() and digest(audio) != info["audio_sha256"]):
        raise ValueError("Audio changed or is a symlink; retained")
    if not note.strip():
        raise ValueError("Review note required")
    info.update(quality_status="accepted", reviewed_by=reviewer, review_note=note)
    atomic_write(folder / "source.json", json.dumps(info, ensure_ascii=False, indent=2))
    audio.unlink(missing_ok=True)
    return {"status": "accepted", "deleted_copy": str(audio), "transcript": str(folder / "transcript.md")}


def group_recordings(data_dir: Path, day: str, name: str, records: list[str]) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9]{8}", day) or not name.strip() or len(set(records)) != len(records):
        raise ValueError("Invalid event or duplicate recordings")
    directory = data_dir / day
    parts = []
    for record in records:
        if not re.fullmatch(r"[0-9a-f]{64}", record):
            raise ValueError("Invalid recording ID")
        folder = directory / "records" / record
        info = validate(folder)
        parts.append(f"## 来源：{info['audio_name']}\n\n" + (folder / "transcript.md").read_text(encoding="utf-8"))
    if not parts:
        raise ValueError("No recordings selected")
    key = hashlib.sha256(json.dumps([name, records], ensure_ascii=False).encode()).hexdigest()
    target = directory / "events" / key
    target.mkdir(parents=True, exist_ok=True)
    atomic_write(target / "event.json", json.dumps({"name": name, "date": day, "ordered_records": records}, ensure_ascii=False, indent=2))
    atomic_write(target / "transcript.md", f"# {name}\n\n按用户确认的顺序关联；录制间隙不补写。\n\n" + "\n\n".join(parts))
    return {"event": str(target), "transcript": str(target / "transcript.md")}
