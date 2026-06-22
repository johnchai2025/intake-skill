from __future__ import annotations

import fcntl
import importlib
import time
from pathlib import Path

import pytest

asr = importlib.import_module("intake_skill.asr")


def _make_audio(day_dir: Path, name: str, mtime_offset: float = 0.0) -> Path:
    audio = day_dir / name
    audio.write_bytes(b"fake-audio")
    if mtime_offset:
        t = time.time() + mtime_offset
        import os
        os.utime(audio, (t, t))
    return audio


def test_skips_when_transcript_is_newer_than_audio(tmp_path: Path) -> None:
    day = "20260512"
    d = tmp_path / day
    d.mkdir()
    audio = _make_audio(d, "20260512_0930_watch.m4a")

    # First run: creates transcript.
    result1 = asr.run_asr(tmp_path, day, engine="mock")
    assert result1.get("status") != "skipped"

    # Touch the transcript so it is strictly newer than the audio file.
    transcript = Path(str(result1["output_path"]))
    t = audio.stat().st_mtime + 1
    import os
    os.utime(transcript, (t, t))

    # Second run: transcript is newer → skip without re-running MLX.
    result2 = asr.run_asr(tmp_path, day, engine="mock")
    assert result2["status"] == "skipped"
    assert result2["reason"] == "transcript already up-to-date"


def test_reruns_when_new_audio_is_added(tmp_path: Path) -> None:
    day = "20260512"
    d = tmp_path / day
    d.mkdir()
    _make_audio(d, "20260512_0930_watch.m4a")

    result1 = asr.run_asr(tmp_path, day, engine="mock")
    transcript = Path(str(result1["output_path"]))
    import os
    os.utime(transcript, (transcript.stat().st_mtime + 1,) * 2)

    # Idempotency check passes; a second call would skip.
    result2 = asr.run_asr(tmp_path, day, engine="mock")
    assert result2["status"] == "skipped"

    # A new audio file is added later — transcript is now stale.
    new_audio = _make_audio(d, "20260512_1400_watch.m4a", mtime_offset=2.0)
    assert new_audio.stat().st_mtime > transcript.stat().st_mtime

    result3 = asr.run_asr(tmp_path, day, engine="mock")
    assert result3.get("status") != "skipped", "should re-run when new audio is newer"


def test_lock_blocks_concurrent_asr_for_same_day(tmp_path: Path) -> None:
    day = "20260512"
    d = tmp_path / day
    d.mkdir()
    _make_audio(d, "20260512_0930_watch.m4a")

    lock_path = d / ".asr.lock"
    lock_path.touch()
    lock_file = lock_path.open("w")
    fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        result = asr.run_asr(tmp_path, day, engine="mock")
        assert result["status"] == "skipped"
        assert result["reason"] == "another ASR process is already running for this day"
        assert not (d / f"transcript_{day}.csv").exists(), "transcript must not be written while locked"
    finally:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        lock_file.close()


def test_lock_file_is_cleaned_up_after_run(tmp_path: Path) -> None:
    day = "20260512"
    d = tmp_path / day
    d.mkdir()
    _make_audio(d, "20260512_0930_watch.m4a")

    asr.run_asr(tmp_path, day, engine="mock")

    assert not (d / ".asr.lock").exists(), ".asr.lock must be removed after a successful run"
