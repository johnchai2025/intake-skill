from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest


cli = importlib.import_module("intake_skill.cli")
config_mod = importlib.import_module("intake_skill.config")


def test_parser_accepts_required_commands() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["doctor"]).command == "doctor"
    sync_args = parser.parse_args(["sync", "--dry-run", "--date", "20260512"])
    assert sync_args.dry_run is True
    assert sync_args.date == "20260512"

    asr_args = parser.parse_args(["asr", "--engine", "mock", "--mock-text", "installer text"])
    assert asr_args.engine == "mock"
    assert asr_args.mock_text == "installer text"
    assert parser.parse_args(["asr"]).engine is None
    assert parser.parse_args(["asr", "--local"]).local is True

    assert parser.parse_args(["postprocess", "--engine", "codex"]).engine == "codex"
    assert parser.parse_args(["postprocess", "--engine", "cloud"]).engine == "cloud"
    assert parser.parse_args(["postprocess"]).engine == "smart"

    assert parser.parse_args(["run-day", "--asr-engine", "mock", "--postprocess-engine", "mock"]).command == "run-day"
    run_day_defaults = parser.parse_args(["run-day"])
    assert run_day_defaults.asr_engine is None
    assert run_day_defaults.local is False
    assert run_day_defaults.asr_only is False
    assert run_day_defaults.postprocess_engine == "smart"

    run_day_local = parser.parse_args(["run-day", "--local", "--asr-only"])
    assert run_day_local.local is True
    assert run_day_local.asr_only is True

    split_args = parser.parse_args(["split-audio", "--audio", "a.m4a", "--chunk-seconds", "600"])
    assert split_args.audio == "a.m4a"
    assert split_args.chunk_seconds == 600

    save_tr = parser.parse_args(["save-transcript", "--date", "20261111", "--audio", "a.m4a", "--stdin", "--model", "gemini-3.8-flash"])
    assert save_tr.stdin is True
    assert save_tr.model == "gemini-3.8-flash"

    save_rp = parser.parse_args(["save-report", "--date", "20261111", "--record", "0" * 64, "--report-file", "r.md", "--model", "sol"])
    assert save_rp.report_file == "r.md"
    assert save_rp.model == "sol"

    assert parser.parse_args(["install-cron", "--dry-run"]).dry_run is True
    dashboard_args = parser.parse_args(["dashboard", "--port", "8766"])
    assert dashboard_args.command == "dashboard"
    assert dashboard_args.port == 8766
    assert parser.parse_args(["make-sample-audio", "--seconds", "1"]).seconds == 1


def test_resolve_asr_engine_defaults_to_cloud_unless_local_requested(tmp_path: Path) -> None:
    cfg_cloud = config_mod.IntakeConfig(source_dir=tmp_path, data_dir=tmp_path, repo_root=tmp_path, runtime_mode="cloud")
    assert cli._resolve_asr_engine(None, False, cfg_cloud) == "cloud"
    assert cli._resolve_asr_engine(None, True, cfg_cloud) == "mlx"
    assert cli._resolve_asr_engine("mlx", True, cfg_cloud) == "mlx"
    assert cli._resolve_asr_engine("mock", False, cfg_cloud) == "mock"

    cfg_local = config_mod.IntakeConfig(source_dir=tmp_path, data_dir=tmp_path, repo_root=tmp_path, runtime_mode="local")
    assert cli._resolve_asr_engine(None, False, cfg_local) == "mlx"
    assert cli._resolve_asr_engine("cloud", False, cfg_local) == "cloud"

    with pytest.raises(ValueError, match="conflicts"):
        cli._resolve_asr_engine("cloud", True, cfg_cloud)


def test_doctor_cli_outputs_json_without_leaking_keys(tmp_path: Path, capsys, monkeypatch) -> None:
    assert cli._module_available("nonexistent_pkg_xyz.submod") is False
    monkeypatch.setenv("GEMINI_API_KEY", "secret-should-not-appear")
    code = cli.main(["doctor", "--source", str(tmp_path), "--data-dir", str(tmp_path / "data"), "--repo-root", str(tmp_path)])
    assert code == 0
    raw_out = capsys.readouterr().out
    assert "secret-should-not-appear" not in raw_out
    payload = json.loads(raw_out)
    assert payload["command"] == "doctor"
    assert payload["checks"]["source_exists"] is True
    assert payload["checks"]["gemini_api_key_configured"] is True
    assert payload["runtime_config"]["default_runtime_mode"] == "cloud"
    assert payload["data_dir"] == str(tmp_path / "data")
