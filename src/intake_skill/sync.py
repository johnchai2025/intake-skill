from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


SUPPORTED_EXTENSIONS = {".m4a", ".qta"}

# Apple Voice Memos names synced files "YYYYMMDD HHMMSS-<HEXID>.m4a". That
# filename encodes the actual recording time. File mtime does not: iCloud
# sync, copies, and re-syncs all touch mtime independently of when the
# recording was made, so relying on mtime silently buckets recordings into
# the wrong day.
FILENAME_TIMESTAMP_RE = re.compile(r"^(\d{8})[ _](\d{6})")


@dataclass(frozen=True)
class SyncItem:
    source: str
    destination: str
    action: str
    reason: str


def recording_timestamp(path: Path) -> datetime:
    match = FILENAME_TIMESTAMP_RE.match(path.stem)
    if match:
        try:
            return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime)


def recording_day(path: Path) -> str:
    return recording_timestamp(path).strftime("%Y%m%d")


def destination_for(source: Path, data_dir: Path) -> Path:
    stamp = recording_timestamp(source)
    day = stamp.strftime("%Y%m%d")
    name = f"{stamp.strftime('%Y%m%d_%H%M%S')}_watch.m4a"
    return data_dir / day / name


def completed_archive_exists(destination: Path) -> bool:
    """Return whether this intake filename already has a completed durable record."""
    records = destination.parent / "records"
    if not records.is_dir():
        return False
    for metadata in records.glob("*/source.json"):
        try:
            info = json.loads(metadata.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if (
            info.get("audio_name") == destination.name
            and info.get("processing_status") == "complete"
            and info.get("audio_copy_status") == "deleted_after_report"
            and (metadata.parent / "transcript.md").is_file()
            and (metadata.parent / "report.md").is_file()
        ):
            return True
    return False


def discover_voice_memos(source_dir: Path) -> list[Path]:
    if not source_dir.exists():
        return []
    files = [
        path
        for path in source_dir.rglob("*")
        if path.is_file()
        and path.suffix.lower() in SUPPORTED_EXTENSIONS
        and "ApplicationAssets" not in path.relative_to(source_dir).parts
    ]
    return sorted(files, key=lambda item: (recording_timestamp(item), str(item)))


def build_sync_plan(source_dir: Path, data_dir: Path, day: str | None = None) -> list[SyncItem]:
    items: list[SyncItem] = []
    for source in discover_voice_memos(source_dir):
        if day is not None and recording_day(source) != day:
            continue
        destination = destination_for(source, data_dir)
        if destination.exists():
            action = "skip"
            reason = "destination exists"
        elif completed_archive_exists(destination):
            action = "skip"
            reason = "completed transcript and report already archived"
        elif source.suffix.lower() == ".qta":
            action = "convert"
            reason = "qta source requires m4a conversion"
        else:
            action = "copy"
            reason = "new m4a source"
        items.append(SyncItem(str(source), str(destination), action, reason))
    return items


def execute_sync_plan(plan: list[SyncItem], dry_run: bool = False) -> list[SyncItem]:
    if dry_run:
        return plan
    executed: list[SyncItem] = []
    for item in plan:
        if item.action == "skip":
            executed.append(item)
            continue
        source = Path(item.source)
        destination = Path(item.destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if item.action == "copy":
            shutil.copy2(source, destination)
        elif item.action == "convert":
            convert_qta_to_m4a(source, destination)
        else:
            raise ValueError(f"unknown sync action: {item.action}")
        executed.append(item)
    return executed


def convert_qta_to_m4a(source: Path, destination: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("syncing .qta files requires ffmpeg so the output is a real .m4a file")
    subprocess.run(
        [ffmpeg, "-y", "-i", str(source), "-c:a", "aac", str(destination)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def sync_voice_memos(source_dir: Path, data_dir: Path, dry_run: bool = False, day: str | None = None) -> dict[str, object]:
    plan = build_sync_plan(source_dir, data_dir, day=day)
    execute_sync_plan(plan, dry_run=dry_run)
    counts = {"copy": 0, "convert": 0, "skip": 0}
    for item in plan:
        counts[item.action] = counts.get(item.action, 0) + 1
    return {
        "command": "sync",
        "dry_run": dry_run,
        "source_dir": str(source_dir),
        "data_dir": str(data_dir),
        "day": day,
        "counts": counts,
        "items": [asdict(item) for item in plan],
    }


def dumps_summary(summary: dict[str, object]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True)
