from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


cli = importlib.import_module("intake_skill.cli")
cloud = importlib.import_module("intake_skill.cloud")
asr = importlib.import_module("intake_skill.asr")
config_mod = importlib.import_module("intake_skill.config")
retention = importlib.import_module("intake_skill.retention")


def test_config_reads_cloud_defaults_and_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTAKE_RUNTIME_MODE", raising=False)
    monkeypatch.delenv("INTAKE_CLOUD_PROVIDER", raising=False)
    monkeypatch.delenv("INTAKE_CLOUD_ASR_MODEL", raising=False)
    monkeypatch.delenv("INTAKE_CLOUD_REPORT_MODEL", raising=False)
    monkeypatch.delenv("INTAKE_CLOUD_CHUNK_SECONDS", raising=False)

    cfg = config_mod.load_config(source_dir=tmp_path, data_dir=tmp_path, repo_root=tmp_path)
    assert cfg.runtime_mode == "cloud"
    assert cfg.cloud_provider == "gemini"
    assert cfg.cloud_asr_model == "gemini-3.8-flash"
    assert cfg.cloud_report_model == "gemini-3.8-flash"
    assert cfg.cloud_chunk_seconds == 1200

    monkeypatch.setenv("INTAKE_CLOUD_PROVIDER", "openai")
    monkeypatch.setenv("INTAKE_CLOUD_CHUNK_SECONDS", "600")
    cfg_openai = config_mod.load_config(source_dir=tmp_path, data_dir=tmp_path, repo_root=tmp_path)
    assert cfg_openai.cloud_provider == "openai"
    assert cfg_openai.cloud_asr_model == "gpt-4o-transcribe"
    assert cfg_openai.cloud_report_model == "gpt-4o"
    assert cfg_openai.cloud_chunk_seconds == 600


def test_segment_transcript_text_splits_long_paragraphs_with_blank_speaker() -> None:
    para = "。".join(f"这是第{i}段测试语音转录文本，包含核心业务讨论细节" for i in range(1, 15)) + "。"
    rows = cloud.segment_transcript_text(para, target_chars=120, max_chars=150)
    assert len(rows) > 1
    assert all(row["speaker"] == "" for row in rows)
    assert all(row["content"].strip() for row in rows)
    assert all(len(row["content"]) <= 150 for row in rows)


def test_split_audio_chunks_returns_original_when_within_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    audio = tmp_path / "short.m4a"
    audio.write_bytes(b"short-audio")
    monkeypatch.setattr(cloud, "probe_audio_duration", lambda _: 120.0)

    chunks = cloud.split_audio_chunks(audio, chunk_seconds=1200, work_dir=tmp_path / "out")
    assert chunks == [audio]


def test_split_audio_chunks_runs_ffmpeg_when_over_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    audio = tmp_path / "long.m4a"
    audio.write_bytes(b"long-audio")
    out_dir = tmp_path / "chunks"
    monkeypatch.setattr(cloud, "probe_audio_duration", lambda _: 4200.0)
    monkeypatch.setattr(cloud.shutil, "which", lambda name: f"/usr/bin/{name}")

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs):
        calls.append(cmd)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "chunk_000.m4a").write_bytes(b"part0")
        (out_dir / "chunk_001.m4a").write_bytes(b"part1")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(cloud.subprocess, "run", fake_run)
    chunks = cloud.split_audio_chunks(audio, chunk_seconds=1200, work_dir=out_dir)

    assert [c.name for c in chunks] == ["chunk_000.m4a", "chunk_001.m4a"]
    assert "-segment_time" in calls[0] and "1200" in calls[0]


def test_gemini_transcribe_uses_verbatim_no_diarization_and_deletes_uploaded_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chunk0 = tmp_path / "chunk_000.m4a"
    chunk1 = tmp_path / "chunk_001.m4a"
    chunk0.write_bytes(b"a0")
    chunk1.write_bytes(b"a1")
    monkeypatch.setattr(cloud, "split_audio_chunks", lambda *args, **kwargs: [chunk0, chunk1])

    deleted: list[str] = []
    created_calls: list[dict[str, object]] = []
    counter = {"idx": 0}

    class FakeFiles:
        def upload(self, file: str):
            counter["idx"] += 1
            idx = counter["idx"]
            return SimpleNamespace(
                name=f"files/audio-{idx}",
                uri=f"https://example.invalid/files/audio-{idx}",
                mime_type="audio/m4a",
                state=SimpleNamespace(name="ACTIVE"),
            )

        def delete(self, name: str):
            deleted.append(name)

    class FakeInteractions:
        def create(self, **kwargs):
            created_calls.append(kwargs)
            idx = len(created_calls)
            return SimpleNamespace(
                output_text=f"第{idx}段转录文本。",
                usage=SimpleNamespace(total_input_tokens=100, total_output_tokens=20, total_tokens=120),
            )

    fake_client = SimpleNamespace(files=FakeFiles(), interactions=FakeInteractions())
    monkeypatch.setattr(cloud, "_ensure_gemini_client", lambda: fake_client)

    rows, provenance = cloud.transcribe_audio_cloud(
        chunk0, provider="gemini", model="gemini-3.5-transcribe", chunk_seconds=1200
    )

    assert [r["content"] for r in rows] == ["第1段转录文本。", "第2段转录文本。"]
    assert deleted == ["files/audio-1", "files/audio-2"]
    assert provenance["asr_engine"] == "cloud"
    assert provenance["asr_model"] == "gemini-3.5-transcribe"
    assert provenance["chunk_count"] == 2
    assert provenance["token_usage"] == {"input_tokens": 200, "output_tokens": 40, "total_tokens": 240}
    for call in created_calls:
        cfg = call["generation_config"]["transcription_config"]  # type: ignore[index]
        assert cfg["mode"] == {"type": "verbatim"}
        assert "diarization_mode" not in cfg["mode"]


def test_gemini_transcribe_deletes_file_even_on_api_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "sample.m4a"
    audio.write_bytes(b"audio")
    monkeypatch.setattr(cloud, "split_audio_chunks", lambda *args, **kwargs: [audio])

    deleted: list[str] = []

    class FakeFiles:
        def upload(self, file: str):
            return SimpleNamespace(name="files/to-clean", uri="https://invalid/f", mime_type="audio/m4a", state=None)

        def delete(self, name: str):
            deleted.append(name)

    class FailingInteractions:
        def create(self, **kwargs):
            raise RuntimeError("API quota error")

    monkeypatch.setattr(cloud, "_ensure_gemini_client", lambda: SimpleNamespace(files=FakeFiles(), interactions=FailingInteractions()))

    with pytest.raises(RuntimeError, match="API quota error"):
        cloud.transcribe_audio_cloud(audio, provider="gemini", model="gemini-3.8-flash")
    assert deleted == ["files/to-clean"]


def test_cloud_failure_does_not_fallback_to_local_mlx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    day = "20261111"
    day_dir = tmp_path / day
    day_dir.mkdir()
    (day_dir / "20261111_1000_watch.m4a").write_bytes(b"audio")

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(asr, "_transcribe_mlx", lambda *_: (_ for _ in ()).throw(AssertionError("must never fallback to mlx")))

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        asr.run_asr(tmp_path, day, engine="cloud")


def test_openai_provider_transcribe_and_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    audio = tmp_path / "sample.m4a"
    audio.write_bytes(b"audio")
    monkeypatch.setattr(cloud, "split_audio_chunks", lambda *args, **kwargs: [audio])

    captured: dict[str, object] = {}

    class FakeOpenAI:
        class audio:
            class transcriptions:
                @staticmethod
                def create(**kwargs):
                    captured["asr_kwargs"] = kwargs
                    return SimpleNamespace(text="OpenAI 转录文本。")

        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    captured["chat_kwargs"] = kwargs
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="前导说明。\n\n# OpenAI 报告\n正文。"))])

    monkeypatch.setattr(cloud, "_ensure_openai_client", lambda base_url=None: FakeOpenAI())

    rows, prov = cloud.transcribe_audio_cloud(audio, provider="openai", model="gpt-4o-transcribe")
    assert rows == [{"speaker": "", "content": "OpenAI 转录文本。"}]
    assert prov["cloud_provider"] == "openai"
    assert captured["asr_kwargs"]["model"] == "gpt-4o-transcribe"  # type: ignore[index]

    report = cloud.build_cloud_smart_report("OpenAI 转录文本。", "20261111", "# 模板", provider="openai", model="gpt-4o")
    assert report == "# OpenAI 报告\n正文。"


def test_host_agent_atomic_primitives_end_to_end(tmp_path: Path, capsys) -> None:
    data = tmp_path / "data"
    day = "20261111"
    day_dir = data / day
    day_dir.mkdir(parents=True)
    audio = day_dir / "20261111_0900_watch.m4a"
    audio.write_bytes(b"synthetic-m4a-bytes")

    txt_file = tmp_path / "raw_transcript.txt"
    txt_file.write_text("第一段宿主原生转写文本。\n\n第二段宿主原生转写文本。", encoding="utf-8")

    # Exercise split-audio CLI output on a short file.
    code0 = cli.main([
        "split-audio",
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--audio", str(audio),
        "--chunk-seconds", "900",
    ])
    assert code0 == 0
    split_payload = json.loads(capsys.readouterr().out)
    assert split_payload["command"] == "split-audio"
    assert split_payload["chunk_count"] == 1
    assert split_payload["chunks"] == [str(audio.resolve())]

    code1 = cli.main([
        "save-transcript",
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--date", day,
        "--audio", audio.name,
        "--text-file", str(txt_file),
        "--engine", "host-agent",
        "--model", "gemini-3.8-flash",
    ])
    assert code1 == 0
    tr_payload = json.loads(capsys.readouterr().out)
    record_id = tr_payload["record"]
    record_dir = day_dir / "records" / record_id
    source_meta = json.loads((record_dir / "source.json").read_text(encoding="utf-8"))
    assert source_meta["asr_engine"] == "host-agent"
    assert source_meta["asr_model"] == "gemini-3.8-flash"
    assert audio.exists()

    report_file = tmp_path / "draft_report.md"
    report_file.write_text("好的，以下是生成的报告：\n\n# 宿主模型实测分析\n*录音日期：2026-11-11*\n\n## 核心摘要\n测试成功。", encoding="utf-8")

    code2 = cli.main([
        "save-report",
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--date", day,
        "--record", record_id,
        "--report-file", str(report_file),
        "--engine", "host-agent",
        "--model", "sol",
    ])
    assert code2 == 0
    rp_payload = json.loads(capsys.readouterr().out)
    assert rp_payload["status"] == "saved"
    saved_report = (record_dir / "report.md").read_text(encoding="utf-8")
    assert saved_report.startswith("# 宿主模型实测分析")
    assert "好的，以下是生成的报告" not in saved_report

    updated_meta = json.loads((record_dir / "source.json").read_text(encoding="utf-8"))
    assert updated_meta["report_engine"] == "host-agent"
    assert updated_meta["report_model"] == "sol"

    # Transcript hashes must remain untouched so accept-transcript succeeds and deletes only the copy.
    code3 = cli.main([
        "accept-transcript",
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--date", day,
        "--record", record_id,
        "--reviewer", "user",
        "--note", "Verified host-agent outputs",
    ])
    assert code3 == 0
    _ = capsys.readouterr()
    assert not audio.exists()
    assert (record_dir / "transcript.md").exists()
    assert (record_dir / "report.md").exists()


def test_run_day_default_cloud_vs_explicit_local_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    source = tmp_path / "source"
    data = tmp_path / "data"
    source.mkdir()
    audio = source / "20261111_100000-ABC.m4a"
    audio.write_bytes(b"audio")

    seen_engines: list[str] = []

    def fake_transcribe_meta(path: Path, engine: str = "cloud", **kwargs):
        seen_engines.append(engine)
        return ([{"speaker": "", "content": f"transcribed by {engine}"}], {"asr_engine": engine, "asr_model": f"model-{engine}"})

    monkeypatch.setattr(asr, "transcribe_one_with_metadata", fake_transcribe_meta)
    monkeypatch.setattr(cloud, "build_cloud_smart_report", lambda *args, **kwargs: "# 云端报告\n完成。")

    # Default run-day (no --asr-engine) routes to cloud, and --asr-only skips Stage 2 cleanly without requiring codex.
    code_cloud = cli.main([
        "run-day",
        "--date", "20261111",
        "--source", str(source),
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--asr-only",
    ])
    assert code_cloud == 0
    cloud_out = json.loads(capsys.readouterr().out)
    assert cloud_out["asr_engine"] == "cloud"
    assert seen_engines == ["cloud"]

    # Explicit --local with new audio routes to mlx.
    audio2 = source / "20261111_110000-DEF.m4a"
    audio2.write_bytes(b"audio-local")
    code_local = cli.main([
        "run-day",
        "--date", "20261111",
        "--source", str(source),
        "--data-dir", str(data),
        "--repo-root", str(tmp_path),
        "--local",
        "--postprocess-engine", "cloud",
    ])
    assert code_local == 0
    local_out = json.loads(capsys.readouterr().out)
    assert local_out["asr_engine"] == "mlx"
    assert seen_engines == ["cloud", "mlx"]
