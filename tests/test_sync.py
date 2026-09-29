from __future__ import annotations

import importlib
import json
import os
from datetime import datetime
from pathlib import Path


sync = importlib.import_module("intake_skill.sync")


def write_recording(path: Path, stamp: datetime) -> None:
    path.write_bytes(b"fake-audio")
    timestamp = stamp.timestamp()
    os.utime(path, (timestamp, timestamp))


def test_sync_dry_run_plans_without_writing(tmp_path) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    write_recording(source / "memo.m4a", datetime(2026, 5, 12, 9, 30))

    summary = sync.sync_voice_memos(source, data, dry_run=True)

    assert summary["counts"]["copy"] == 1
    destination = data / "20260512" / "20260512_0930_watch.m4a"
    assert not destination.exists()


def test_sync_is_idempotent_when_destination_exists(tmp_path) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    write_recording(source / "memo.m4a", datetime(2026, 5, 12, 9, 30))

    first = sync.sync_voice_memos(source, data, dry_run=False)
    second = sync.sync_voice_memos(source, data, dry_run=False)

    assert first["counts"]["copy"] == 1
    assert second["counts"]["skip"] == 1
    assert sync.build_sync_plan(source, data)[0].action == "skip"


def test_sync_skips_audio_removed_after_completed_report(tmp_path) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    recording = source / "20260929 101112-ABC.m4a"
    recording.write_bytes(b"audio")
    destination = sync.destination_for(recording, data)
    record = destination.parent / "records" / ("a" * 64)
    record.mkdir(parents=True)
    (record / "transcript.md").write_text("# 完整转录\n内容", encoding="utf-8")
    (record / "report.md").write_text("# 分析稿\n内容", encoding="utf-8")
    (record / "source.json").write_text(
        json.dumps(
            {
                "audio_name": destination.name,
                "processing_status": "complete",
                "audio_copy_status": "deleted_after_report",
            }
        ),
        encoding="utf-8",
    )

    plan = sync.build_sync_plan(source, data)

    assert len(plan) == 1
    assert plan[0].action == "skip"
    assert plan[0].reason == "completed transcript and report already archived"
    assert not destination.exists()


def test_sync_uses_filename_date_not_mtime(tmp_path) -> None:
    # Real Voice Memos files: "YYYYMMDD HHMMSS-<HEXID>.m4a" names the actual
    # recording time. mtime instead reflects when iCloud last synced/copied
    # the file to this Mac, which can be months later. The bucketed day and
    # destination filename must follow the filename, not mtime.
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    recording = source / "20180107 141317-45921CE4.m4a"
    write_recording(recording, datetime(2026, 5, 12, 9, 30))

    summary = sync.sync_voice_memos(source, data, dry_run=True)

    destination = data / "20180107" / "20180107_141317_watch.m4a"
    assert summary["items"][0]["destination"] == str(destination)


def test_sync_falls_back_to_mtime_for_non_standard_filenames(tmp_path) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    write_recording(source / "custom-name.m4a", datetime(2026, 5, 12, 9, 30, 0))

    summary = sync.sync_voice_memos(source, data, dry_run=True)

    destination = data / "20260512" / "20260512_093000_watch.m4a"
    assert summary["items"][0]["destination"] == str(destination)


def test_sync_date_filter_limits_plan_to_one_day(tmp_path) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    write_recording(source / "may12.m4a", datetime(2026, 5, 12, 9, 30))
    write_recording(source / "may13.m4a", datetime(2026, 5, 13, 9, 30))

    summary = sync.sync_voice_memos(source, data, dry_run=True, day="20260512")

    assert summary["day"] == "20260512"
    assert summary["counts"]["copy"] == 1
    assert len(summary["items"]) == 1
    assert "may12.m4a" in summary["items"][0]["source"]
    assert "may13.m4a" not in summary["items"][0]["source"]
