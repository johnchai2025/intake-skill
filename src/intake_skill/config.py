from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


DEFAULT_SOURCE_DIR = "~/Library/Group Containers/group.com.apple.VoiceMemos.shared/Recordings/"
VALID_RUNTIME_MODES = ("cloud", "local")
VALID_CLOUD_PROVIDERS = ("gemini", "openai")
VALID_ASR_PROVIDERS = (*VALID_CLOUD_PROVIDERS, "bailian")
DEFAULT_CLOUD_ASR_MODELS = {
    "bailian": "qwen-audio-3.1-asr-flash-filetrans",
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-4o-transcribe",
}
DEFAULT_CLOUD_REPORT_MODELS = {
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-4o",
}
DEFAULT_CLOUD_CHUNK_SECONDS = 1200
MAX_CLOUD_CHUNK_SECONDS = 3000


@dataclass(frozen=True)
class IntakeConfig:
    source_dir: Path
    data_dir: Path
    repo_root: Path
    runtime_mode: str = "cloud"
    cloud_provider: str = "gemini"
    cloud_asr_model: str = "gemini-3.8-flash"
    cloud_report_model: str = "gemini-3.8-flash"
    cloud_base_url: str | None = None
    cloud_chunk_seconds: int = DEFAULT_CLOUD_CHUNK_SECONDS
    cloud_language_codes: tuple[str, ...] = ()
    cloud_asr_provider: str = "gemini"
    cloud_report_provider: str = "gemini"
    cloud_asr_base_url: str | None = None


def package_root() -> Path:
    return Path(__file__).resolve().parents[2]


def expand_path(value: str | Path) -> Path:
    return Path(value).expanduser().resolve()


def _load_dotenv(path: Path) -> None:
    """Load KEY=VALUE pairs from .env file without overriding existing env vars."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_chunk_seconds(raw: str | None) -> int:
    if not raw or not raw.strip():
        return DEFAULT_CLOUD_CHUNK_SECONDS
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"INTAKE_CLOUD_CHUNK_SECONDS must be an integer, got: {raw!r}") from exc
    if value < 1 or value > MAX_CLOUD_CHUNK_SECONDS:
        raise ValueError(
            f"INTAKE_CLOUD_CHUNK_SECONDS must be between 1 and {MAX_CLOUD_CHUNK_SECONDS}, got: {value}"
        )
    return value


def _parse_language_codes(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def load_config(
    source_dir: str | Path | None = None,
    data_dir: str | Path | None = None,
    repo_root: str | Path | None = None,
) -> IntakeConfig:
    _load_dotenv(package_root() / ".env")
    root = expand_path(repo_root or os.environ.get("INTAKE_REPO_ROOT") or package_root())
    source = expand_path(source_dir or os.environ.get("INTAKE_SOURCE_DIR") or DEFAULT_SOURCE_DIR)
    data = expand_path(data_dir or os.environ.get("INTAKE_DATA_DIR") or root / "data")

    runtime_mode = (os.environ.get("INTAKE_RUNTIME_MODE") or "cloud").strip().lower()
    if runtime_mode not in VALID_RUNTIME_MODES:
        raise ValueError(f"INTAKE_RUNTIME_MODE must be one of {VALID_RUNTIME_MODES}, got: {runtime_mode!r}")

    cloud_provider = (os.environ.get("INTAKE_CLOUD_PROVIDER") or "gemini").strip().lower()
    if cloud_provider not in VALID_CLOUD_PROVIDERS:
        raise ValueError(f"INTAKE_CLOUD_PROVIDER must be one of {VALID_CLOUD_PROVIDERS}, got: {cloud_provider!r}")

    asr_provider = (os.environ.get("INTAKE_ASR_PROVIDER") or cloud_provider).strip().lower()
    report_provider = (os.environ.get("INTAKE_REPORT_PROVIDER") or cloud_provider).strip().lower()
    if asr_provider not in VALID_ASR_PROVIDERS:
        raise ValueError(f"Unsupported ASR provider: {asr_provider}")
    if report_provider not in VALID_CLOUD_PROVIDERS:
        raise ValueError(f"Unsupported report provider: {report_provider}")
    legacy_asr_model = os.environ.get("INTAKE_CLOUD_ASR_MODEL") if asr_provider == cloud_provider else None
    cloud_asr_model = (os.environ.get("INTAKE_ASR_MODEL") or legacy_asr_model or "").strip() or DEFAULT_CLOUD_ASR_MODELS[asr_provider]
    cloud_report_model = (os.environ.get("INTAKE_REPORT_MODEL") or (os.environ.get("INTAKE_CLOUD_REPORT_MODEL") if report_provider == cloud_provider else None) or "").strip() or DEFAULT_CLOUD_REPORT_MODELS[report_provider]
    cloud_base_url = (os.environ.get("INTAKE_CLOUD_BASE_URL") or "").strip() or None
    chunk_seconds = _parse_chunk_seconds(os.environ.get("INTAKE_CLOUD_CHUNK_SECONDS"))
    language_codes = _parse_language_codes(os.environ.get("INTAKE_CLOUD_LANGUAGE_CODES"))

    return IntakeConfig(
        source_dir=source,
        data_dir=data,
        repo_root=root,
        runtime_mode=runtime_mode,
        cloud_provider=cloud_provider,
        cloud_asr_provider=asr_provider,
        cloud_report_provider=report_provider,
        cloud_asr_base_url=(os.environ.get("INTAKE_ASR_BASE_URL") or "").strip() or cloud_base_url,
        cloud_asr_model=cloud_asr_model,
        cloud_report_model=cloud_report_model,
        cloud_base_url=cloud_base_url,
        cloud_chunk_seconds=chunk_seconds,
        cloud_language_codes=language_codes,
    )
