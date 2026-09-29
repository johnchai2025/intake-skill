"""Durable transcripts and narrowly scoped cleanup of processed intake audio copies."""
from __future__ import annotations
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Callable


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


def archive_recording(audio: Path, transcribe: Callable) -> Path:
    if audio.is_symlink():
        raise ValueError("Refusing symlink audio")
    sha = digest(audio)
    folder = audio.parent / "records" / sha
    folder.mkdir(parents=True, exist_ok=True)
    metadata = folder / "source.json"
    if metadata.exists():
        validate(folder)
        return folder
    rows = transcribe()
    if not rows or any(not r.get("content", "").strip() for r in rows):
        raise ValueError("Empty transcript or segment; audio retained")
    raw = json.dumps(rows, ensure_ascii=False, indent=2)
    text = "# 完整机器转录\n\n未经校听；段落编号不是时间戳。\n\n" + "\n\n".join(
        f"## S{i:03}\n\n{row['content']}" for i, row in enumerate(rows, 1)) + "\n"
    atomic_write(folder / "transcript.json", raw)
    atomic_write(folder / "transcript.md", text)
    info = {"audio_name": audio.name, "audio_sha256": sha,
            "transcript_sha256": digest(folder / "transcript.json"),
            "markdown_sha256": digest(folder / "transcript.md"),
            "quality_status": "pending", "segments": len(rows)}
    atomic_write(metadata, json.dumps(info, ensure_ascii=False, indent=2))
    validate(folder)
    return folder


def validate(folder: Path) -> dict:
    info = json.loads((folder / "source.json").read_text())
    rows = json.loads((folder / "transcript.json").read_text())
    if not rows or any(not r.get("content", "").strip() for r in rows):
        raise ValueError("Invalid transcript")
    for filename, key in [("transcript.json", "transcript_sha256"), ("transcript.md", "markdown_sha256")]:
        if digest(folder / filename) != info[key]:
            raise ValueError("Transcript changed: review before cleanup")
    return info


def finalize_after_report(audio: Path, folder: Path) -> dict:
    """Delete one verified intake copy only after its durable report exists."""
    info = validate(folder)
    report = folder / "report.md"
    if not report.exists() or not report.read_text(encoding="utf-8").lstrip().startswith("# "):
        raise ValueError("Valid report missing; audio retained")
    if audio.parent != folder.parent.parent or audio.name != info["audio_name"]:
        raise ValueError("Audio path does not match archived source; retained")
    if audio.is_symlink() or not audio.exists() or digest(audio) != info["audio_sha256"]:
        raise ValueError("Audio changed, missing, or is a symlink; retained")
    audio.unlink()
    info.update(processing_status="complete", audio_copy_status="deleted_after_report")
    atomic_write(folder / "source.json", json.dumps(info, ensure_ascii=False, indent=2))
    return {"status": "complete", "deleted_copy": str(audio), "transcript": str(folder / "transcript.md")}


def accept_transcript(data_dir: Path, day: str, record: str, reviewer: str, note: str) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", record) or not re.fullmatch(r"[0-9]{8}", day):
        raise ValueError("Invalid day or recording ID")
    directory = data_dir / day
    folder = directory / "records" / record
    if folder.resolve().parent != (directory / "records").resolve():
        raise ValueError("Record escapes archive")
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


def group_recordings(data_dir: Path, day: str, name: str, records: list[str]) -> dict:
    if not re.fullmatch(r"[0-9]{8}", day) or not name.strip() or len(set(records)) != len(records):
        raise ValueError("Invalid event or duplicate recordings")
    directory = data_dir / day
    parts = []
    for record in records:
        if not re.fullmatch(r"[0-9a-f]{64}", record):
            raise ValueError("Invalid recording ID")
        folder = directory / "records" / record
        info = validate(folder)
        parts.append(f"## 来源：{info['audio_name']}\n\n" + (folder / "transcript.md").read_text())
    if not parts:
        raise ValueError("No recordings selected")
    key = hashlib.sha256(json.dumps([name, records], ensure_ascii=False).encode()).hexdigest()
    target = directory / "events" / key
    target.mkdir(parents=True, exist_ok=True)
    atomic_write(target / "event.json", json.dumps({"name": name, "date": day, "ordered_records": records}, ensure_ascii=False, indent=2))
    atomic_write(target / "transcript.md", f"# {name}\n\n按用户确认的顺序关联；录制间隙不补写。\n\n" + "\n\n".join(parts))
    return {"event": str(target), "transcript": str(target / "transcript.md")}
