"""Audio splitting and multi-provider cloud model integration (Gemini & OpenAI-compatible)."""
from __future__ import annotations

import importlib
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .retention import strip_report_preamble


AUDIO_MIME_TYPES = {
    ".m4a": "audio/m4a",
    ".mp3": "audio/mp3",
    ".wav": "audio/wav",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
    ".aiff": "audio/aiff",
}

OPENAI_MAX_CHUNK_BYTES = 24 * 1024 * 1024  # 24 MiB safety ceiling under 25 MiB limit
SENTENCE_BREAK_RE = re.compile(r"(?<=[。！？!?\.])\s*")

VERBATIM_MULTIMODAL_PROMPT = "\n".join([
    "请将这段音频中的全部口语内容逐字完整转写为纯文本（保留中文与夹杂的英文术语原貌）。",
    "要求：",
    "1. 只输出转写文本本身，不要添加开场白、总结、标题或分段说明。",
    "2. 不要标注或猜测说话人身份，不要添加时间戳。",
    "3. 完整保留原话，不要改写或省略。",
])


def mime_type_for(path: Path) -> str:
    return AUDIO_MIME_TYPES.get(path.suffix.lower(), "audio/m4a")


def probe_audio_duration(path: Path) -> float | None:
    """Return audio duration in seconds via ffprobe, or None when unavailable."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not path.exists():
        return None
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    try:
        value = float(result.stdout.strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _run_ffmpeg_segment(path: Path, chunk_seconds: int, work_dir: Path, reencode: bool) -> list[Path]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Splitting long audio requires ffmpeg in PATH")
    work_dir.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower() or ".m4a"
    out_suffix = ".m4a" if reencode else suffix
    pattern = work_dir / f"chunk_%03d{out_suffix}"
    codec_args = ["-c:a", "aac"] if reencode else ["-c", "copy"]
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(path),
        "-f",
        "segment",
        "-segment_time",
        str(chunk_seconds),
        "-reset_timestamps",
        "1",
        *codec_args,
        str(pattern),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to split audio ({path.name}): {result.stderr[:400]}")
    return sorted(p for p in work_dir.glob("chunk_*") if p.is_file() and p.stat().st_size > 0)


def split_audio_chunks(
    path: Path,
    chunk_seconds: int = 1200,
    work_dir: Path | None = None,
    max_bytes: int | None = None,
) -> list[Path]:
    """Split audio into bounded duration/size chunks when needed; return original path if already within limits."""
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    if chunk_seconds < 1:
        raise ValueError("chunk_seconds must be >= 1")

    duration = probe_audio_duration(path)
    file_size = path.stat().st_size
    size_ok = max_bytes is None or file_size <= max_bytes

    if duration is not None and duration <= chunk_seconds and size_ok:
        return [path]
    if duration is None and file_size <= 5 * 1024 * 1024 and size_ok:
        return [path]

    effective_chunk = chunk_seconds
    if max_bytes is not None and file_size > max_bytes:
        if duration is not None and duration > 0:
            parts_by_size = math.ceil(file_size / (max_bytes * 0.85))
            effective_chunk = min(effective_chunk, max(30, int(duration // max(1, parts_by_size))))
        else:
            effective_chunk = min(effective_chunk, 600)

    target_dir = work_dir
    if target_dir is None:
        raise ValueError("work_dir is required when audio needs splitting")

    try:
        chunks = _run_ffmpeg_segment(path, effective_chunk, target_dir, reencode=False)
    except RuntimeError:
        for leftover in target_dir.glob("chunk_*"):
            leftover.unlink(missing_ok=True)
        chunks = _run_ffmpeg_segment(path, effective_chunk, target_dir, reencode=True)

    if not chunks:
        raise RuntimeError(f"ffmpeg produced no audio chunks for {path.name}")
    return chunks


def segment_transcript_text(raw_text: str, target_chars: int = 220, max_chars: int = 300) -> list[dict[str, str]]:
    """Split continuous transcript text into non-empty speaker-blank segment rows for S001..Sxxx anchoring."""
    cleaned = raw_text.strip()
    if not cleaned:
        return []

    segments: list[str] = []
    for paragraph in re.split(r"\n+", cleaned):
        para = paragraph.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            segments.append(para)
            continue
        sentences = [part.strip() for part in SENTENCE_BREAK_RE.split(para) if part.strip()]
        buffer = ""
        for sentence in sentences:
            if len(sentence) > max_chars:
                if buffer:
                    segments.append(buffer)
                    buffer = ""
                for start in range(0, len(sentence), target_chars):
                    piece = sentence[start : start + target_chars].strip()
                    if piece:
                        segments.append(piece)
                continue
            candidate = f"{buffer} {sentence}".strip() if buffer else sentence
            if len(candidate) <= target_chars:
                buffer = candidate
            else:
                if buffer:
                    segments.append(buffer)
                buffer = sentence
        if buffer:
            segments.append(buffer)

    return [{"speaker": "", "content": seg} for seg in segments if seg]


def _ensure_gemini_client() -> Any:
    api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError(
            "Gemini cloud mode requires GEMINI_API_KEY or GOOGLE_API_KEY in environment or .env"
        )
    try:
        genai = importlib.import_module("google.genai")
    except ImportError as exc:
        raise RuntimeError(
            "Gemini cloud mode requires google-genai; install with: uv pip install -e '.[cloud]'"
        ) from exc
    return genai.Client(api_key=api_key)


def _ensure_openai_client(base_url: str | None = None) -> Any:
    api_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("OpenAI cloud mode requires OPENAI_API_KEY in environment or .env")
    try:
        openai_mod = importlib.import_module("openai")
    except ImportError as exc:
        raise RuntimeError(
            "OpenAI cloud mode requires openai; install with: uv pip install -e '.[cloud]'"
        ) from exc
    kwargs: dict[str, Any] = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    return openai_mod.OpenAI(**kwargs)


def _wait_gemini_file_active(client: Any, uploaded: Any, timeout_seconds: float = 120.0) -> Any:
    deadline = time.monotonic() + timeout_seconds
    current = uploaded
    while True:
        state_obj = getattr(current, "state", None)
        state_name = getattr(state_obj, "name", state_obj)
        if state_name is None or str(state_name).upper() == "ACTIVE":
            return current
        if str(state_name).upper() == "FAILED":
            raise RuntimeError(f"Gemini File API failed processing uploaded audio: {getattr(current, 'name', '')}")
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for uploaded audio to become ACTIVE in Gemini File API")
        time.sleep(2.0)
        current = client.files.get(name=current.name)


def _delete_gemini_file_quietly(client: Any, file_name: str | None) -> None:
    if not file_name:
        return
    try:
        client.files.delete(name=file_name)
    except Exception:
        pass


def _extract_usage(usage_obj: Any) -> dict[str, int]:
    if usage_obj is None:
        return {}
    mapping = {
        "input_tokens": ("total_input_tokens", "prompt_tokens", "input_tokens"),
        "output_tokens": ("total_output_tokens", "completion_tokens", "output_tokens"),
        "total_tokens": ("total_tokens",),
    }
    extracted: dict[str, int] = {}
    for target, candidates in mapping.items():
        for attr in candidates:
            value = usage_obj.get(attr) if isinstance(usage_obj, dict) else getattr(usage_obj, attr, None)
            if isinstance(value, int):
                extracted[target] = value
                break
    return extracted


def _merge_usage(acc: dict[str, int], delta: dict[str, int]) -> None:
    for key, value in delta.items():
        acc[key] = acc.get(key, 0) + value


def _is_gemini_stt_model(model: str) -> bool:
    return "transcribe" in model.lower()


def _transcribe_chunk_gemini(
    client: Any,
    chunk_path: Path,
    model: str,
    language_codes: tuple[str, ...],
) -> tuple[str, dict[str, int]]:
    uploaded = client.files.upload(file=str(chunk_path))
    file_name = getattr(uploaded, "name", None)
    try:
        ready = _wait_gemini_file_active(client, uploaded)
        audio_part = {
            "type": "audio",
            "uri": ready.uri,
            "mime_type": getattr(ready, "mime_type", None) or mime_type_for(chunk_path),
        }
        if _is_gemini_stt_model(model):
            transcription_cfg: dict[str, Any] = {
                "mode": {"type": "verbatim"},
            }
            if language_codes:
                transcription_cfg["language_codes"] = list(language_codes)
            response = client.interactions.create(
                model=model,
                input=[audio_part],
                generation_config={"transcription_config": transcription_cfg},
            )
        else:
            response = client.interactions.create(
                model=model,
                input=[{"type": "text", "text": VERBATIM_MULTIMODAL_PROMPT}, audio_part],
            )
        text = (getattr(response, "output_text", None) or "").strip()
        usage = _extract_usage(getattr(response, "usage", None))
        return text, usage
    finally:
        _delete_gemini_file_quietly(client, file_name)


def _openai_language_hint(language_codes: tuple[str, ...]) -> str | None:
    if len(language_codes) != 1:
        return None
    primary = language_codes[0].split("-")[0].lower()
    if primary == "cmn":
        return "zh"
    return primary or None


def _transcribe_chunk_openai(
    client: Any,
    chunk_path: Path,
    model: str,
    language_codes: tuple[str, ...],
) -> tuple[str, dict[str, int]]:
    with chunk_path.open("rb") as handle:
        kwargs: dict[str, Any] = {"model": model, "file": handle}
        lang = _openai_language_hint(language_codes)
        if lang:
            kwargs["language"] = lang
        response = client.audio.transcriptions.create(**kwargs)
    text = (getattr(response, "text", None) or "").strip()
    usage = _extract_usage(getattr(response, "usage", None))
    return text, usage


def transcribe_audio_cloud(
    path: Path,
    provider: str = "gemini",
    model: str | None = None,
    chunk_seconds: int = 1200,
    language_codes: tuple[str, ...] = (),
    base_url: str | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Transcribe an audio file via the selected cloud provider and return normalized rows + provenance."""
    norm_provider = provider.strip().lower()
    if norm_provider == "bailian":
        from .bailian import transcribe
        return transcribe(path, model=model, language_codes=language_codes)
    if norm_provider == "gemini":
        selected_model = model or "gemini-3.8-flash"
        client = _ensure_gemini_client()
        max_bytes: int | None = None
        transcribe_chunk = _transcribe_chunk_gemini
    elif norm_provider == "openai":
        selected_model = model or "gpt-4o-transcribe"
        client = _ensure_openai_client(base_url=base_url)
        max_bytes = OPENAI_MAX_CHUNK_BYTES
        transcribe_chunk = _transcribe_chunk_openai
    else:
        raise ValueError(f"Unsupported cloud provider: {provider!r}")

    usage_totals: dict[str, int] = {}
    all_rows: list[dict[str, str]] = []
    chunk_count = 0

    with tempfile.TemporaryDirectory(prefix="intake-cloud-chunks-") as tmp_dir:
        chunks = split_audio_chunks(
            path,
            chunk_seconds=chunk_seconds,
            work_dir=Path(tmp_dir),
            max_bytes=max_bytes,
        )
        chunk_count = len(chunks)
        for chunk in chunks:
            text, usage = transcribe_chunk(client, chunk, selected_model, language_codes)
            _merge_usage(usage_totals, usage)
            all_rows.extend(segment_transcript_text(text))

    if not all_rows:
        raise RuntimeError(f"Cloud ASR ({norm_provider}/{selected_model}) returned empty transcript for {path.name}")

    provenance: dict[str, Any] = {
        "asr_engine": "cloud",
        "cloud_provider": norm_provider,
        "asr_model": selected_model,
        "chunk_count": chunk_count,
        "token_usage": usage_totals or None,
    }
    return all_rows, provenance


def build_cloud_smart_report(
    transcript_text: str,
    day: str,
    template_text: str,
    provider: str = "gemini",
    model: str | None = None,
    base_url: str | None = None,
) -> str:
    """Generate the Chinese analytical report via the selected cloud provider and strip preamble."""
    prompt = "\n".join([
        template_text.strip(),
        "",
        "## 执行指令",
        f"日期：{day}",
        "只输出 Markdown 正文，第一行为内容标题（# 开头），不要额外说明。",
        "",
        "## 转录文本（每行一个片段，仅 content 列）",
        transcript_text or "(空转录)",
    ])
    norm_provider = provider.strip().lower()
    if norm_provider == "gemini":
        selected_model = model or "gemini-3.8-flash"
        client = _ensure_gemini_client()
        response = client.interactions.create(model=selected_model, input=prompt)
        raw = (getattr(response, "output_text", None) or "").strip()
    elif norm_provider == "openai":
        selected_model = model or "gpt-4o"
        client = _ensure_openai_client(base_url=base_url)
        response = client.chat.completions.create(
            model=selected_model,
            messages=[{"role": "user", "content": prompt}],
        )
        choices = getattr(response, "choices", None) or []
        raw = (getattr(getattr(choices[0], "message", None), "content", None) or "").strip() if choices else ""
    else:
        raise ValueError(f"Unsupported cloud provider: {provider!r}")

    return strip_report_preamble(raw)
