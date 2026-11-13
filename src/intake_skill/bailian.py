"""Resumable Bailian ASR. No local inference, diarization or implicit model fallback."""
from __future__ import annotations

import fcntl
import importlib
import json
import os
import time
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

from .retention import atomic_write, digest

DEFAULT_MODEL = 'qwen-audio-3.1-asr-flash-filetrans'
MAX_UPLOAD_BYTES = 140 * 1024 * 1024  # managed Files API has a lower limit than ASR


def credential() -> str:
    key = (os.environ.get('DASHSCOPE_API_KEY') or '').strip()
    if not key and os.environ.get('INTAKE_BAILIAN_KEY_FILE'):
        import shlex
        field = os.environ.get('INTAKE_BAILIAN_KEY_NAME', 'BaiLianAPI')
        for line in Path(os.environ['INTAKE_BAILIAN_KEY_FILE']).expanduser().read_text().splitlines():
            name, sep, value = line.strip().removeprefix('export ').partition('=')
            if sep and name.strip() == field:
                parts = shlex.split(value, comments=True)
                key = parts[0] if len(parts) == 1 else ''
                break
    if not key:
        raise RuntimeError('Bailian requires DASHSCOPE_API_KEY; configure it locally, never in chat')
    return key


def make_client() -> Any:
    try:
        sdk = importlib.import_module('dashscope')
    except ImportError as exc:
        raise RuntimeError("Bailian requires the optional dependency: uv pip install -e '.[bailian]'") from exc
    if not hasattr(sdk, 'Client'):
        raise RuntimeError('Bailian requires DashScope SDK 2.x')
    return sdk.Client(
        api_key=credential(), region=os.environ.get('INTAKE_BAILIAN_REGION', 'cn-beijing'),
        workspace=os.environ.get('INTAKE_BAILIAN_WORKSPACE') or None,
        timeout=60, max_retries=0,
    )


def _error(exc: Exception) -> str:
    # SDK exception strings can contain signed URLs or request contents.
    code = str(getattr(exc, 'code', '') or '')
    safe_code = code if code.replace('.', '').replace('_', '').replace('-', '').isalnum() else ''
    return f'{type(exc).__name__}' + (f' ({safe_code})' if safe_code else '')


def _save(path: Path, state: dict[str, Any]) -> None:
    atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2))
    path.chmod(0o600)


def _download(url: str) -> dict[str, Any]:
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise RuntimeError('Bailian result URL must be HTTPS')
    # Signed result downloads never receive the API credential.
    with urlopen(url, timeout=60) as response:
        return json.load(response)


def _cleanup(client: Any, state: dict[str, Any], state_path: Path) -> None:
    fid = state.get('file_id')
    if not fid or state.get('cleanup_status') == 'deleted':
        return
    try:
        result = client.files.delete(fid)
        if not getattr(result, 'deleted', False):
            raise RuntimeError('Deletion not acknowledged')
        state['cleanup_status'] = 'deleted'
        state.pop('cleanup_error', None)
    except Exception as exc:
        if type(exc).__name__ == 'NotFoundError':
            state['cleanup_status'] = 'deleted'
            state.pop('cleanup_error', None)
        else:
            state['cleanup_status'] = 'pending'
            state['cleanup_error'] = _error(exc)
            warnings.warn('Bailian cloud file cleanup pending; use bailian-cleanup', RuntimeWarning)
    _save(state_path, state)


def _one(client: Any, audio: Path, folder: Path, model: str,
         language_codes: tuple[str, ...], wait_seconds: float) -> tuple[str, dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    state_path = folder / 'state.json'
    result_path = folder / 'response.json'
    with (folder / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('Another Bailian task is using this recording') from exc
        state = json.loads(state_path.read_text()) if state_path.exists() else {
            'model': model, 'audio_sha256': digest(audio), 'phase': 'new',
            'region': os.environ.get('INTAKE_BAILIAN_REGION', 'cn-beijing'),
            'workspace': os.environ.get('INTAKE_BAILIAN_WORKSPACE', ''),
        }
        expected = (model, digest(audio), os.environ.get('INTAKE_BAILIAN_REGION', 'cn-beijing'),
                    os.environ.get('INTAKE_BAILIAN_WORKSPACE', ''))
        if (state['model'], state['audio_sha256'], state['region'], state['workspace']) != expected:
            raise RuntimeError('Bailian checkpoint configuration changed; preserve it and review before retrying')
        try:
            if result_path.exists():
                document = json.loads(result_path.read_text())
            else:
                if state.get('phase') in ('uploading', 'submitting'):
                    raise RuntimeError('Previous request outcome is uncertain; inspect cloud tasks before retrying')
                if state.get('phase') == 'failed':
                    raise RuntimeError('Previous cloud task failed; inspect checkpoint before paid resubmission')
                if not state.get('task_id'):
                    if not state.get('file_id') or state.get('cleanup_status') == 'deleted':
                        state['phase'] = 'uploading'
                        _save(state_path, state)
                        uploaded = client.files.upload(file_path=str(audio), purpose='inference', timeout=600)
                        if not uploaded.file_id:
                            raise RuntimeError('Upload returned no file ID; inspect cloud files before retrying')
                        state.update(file_id=uploaded.file_id, phase='uploaded', cleanup_status='retained')
                        _save(state_path, state)  # retain ID before obtaining the download URL
                    info = client.files.get(state['file_id'])
                    url = getattr(info, 'url', None)
                    if not url or urlsplit(url).scheme not in ('http', 'https'):
                        raise RuntimeError('Uploaded file has no usable download URL')
                    params: dict[str, Any] = {'diarization_enabled': False}
                    if model == DEFAULT_MODEL:
                        params['keep_dialect'] = True
                    if language_codes:
                        params['language_hints'] = [c.split('-')[0].replace('cmn', 'zh') for c in language_codes]
                    state['phase'] = 'submitting'
                    _save(state_path, state)
                    job = client.audio.asr.jobs.create(model=model, file_urls=[url], parameters=params)
                    if not job.task_id:
                        raise RuntimeError('Submission returned no task ID; inspect cloud tasks before retrying')
                    state.update(task_id=job.task_id, phase='pending')
                    _save(state_path, state)
                deadline = time.monotonic() + wait_seconds
                while True:
                    try:
                        job = client.audio.asr.jobs.fetch(task_id=state['task_id'])
                    except Exception as exc:
                        body = getattr(exc, 'body', None)
                        output = body.get('output', {}) if isinstance(body, dict) else {}
                        if isinstance(output, dict) and output.get('task_status') == 'FAILED':
                            # DashScope 2.x raises for failed jobs by default.
                            state.update(phase='failed', task_status='FAILED', task_error=_error(exc))
                            _save(state_path, state)
                        raise
                    status = job.status
                    if status == 'SUCCEEDED':
                        state['phase'] = 'succeeded'
                        _save(state_path, state)
                        output = job.output or {}
                        results = output.get('results') or []
                        if len(results) != 1 or results[0].get('subtask_status') != 'SUCCEEDED':
                            raise RuntimeError('Bailian returned missing or failed per-file results')
                        document = _download(results[0]['transcription_url'])
                        _save(result_path, document)
                        state['response_sha256'] = digest(result_path)
                        _save(state_path, state)
                        break
                    if status not in ('PENDING', 'RUNNING'):
                        state.update(phase='failed', task_status=str(status))
                        _save(state_path, state)
                        raise RuntimeError(f'Bailian task ended with status {status}; no automatic resubmission')
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Bailian wait timed out; rerun to resume the saved task, not resubmit')
                    time.sleep(3)
            if state.get('response_sha256') and digest(result_path) != state['response_sha256']:
                raise RuntimeError('Bailian raw response changed; review before reuse')
            texts = []
            for tr in document.get('transcripts', []):
                text = tr.get('text')
                if text is None:
                    text = ''.join(s.get('text', '') for s in tr.get('sentences', []))
                if isinstance(text, str) and text.strip():
                    texts.append(text.strip())
            text = '\n'.join(texts)
            if not text:
                raise RuntimeError('Bailian returned an empty transcript; audio retained')
            return text, state
        except Exception as exc:
            # Preserve actionable state, but never print provider exception strings.
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(f'Bailian request failed: {_error(exc)}; checkpoint retained') from None
        finally:
            # Keep pending inputs available until a job finishes. A cancelled client
            # is not proof that its remote task was cancelled.
            if state.get('phase') in ('uploaded', 'succeeded', 'failed') or result_path.exists():
                _cleanup(client, state, state_path)


def transcribe(path: Path, model: str | None = None,
               language_codes: tuple[str, ...] = ()) -> tuple[list[dict[str, str]], dict[str, Any]]:
    from .cloud import probe_audio_duration, segment_transcript_text, split_audio_chunks
    import tempfile
    selected = model or DEFAULT_MODEL
    if selected not in (DEFAULT_MODEL, 'paraformer-v2', 'fun-asr', 'qwen3-asr-flash-filetrans'):
        raise ValueError('Unsupported Bailian file-transcription model; choose an explicit supported model')
    duration = probe_audio_duration(path)
    if duration is None:
        raise RuntimeError('Cannot determine audio duration; check ffprobe before uploading')
    root = path.parent / 'records' / digest(path) / 'bailian'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    settings = json.dumps([selected, os.environ.get('INTAKE_BAILIAN_REGION', 'cn-beijing'),
                           os.environ.get('INTAKE_BAILIAN_WORKSPACE', ''), language_codes])
    import hashlib
    root = root / hashlib.sha256(settings.encode()).hexdigest()[:16]
    rows: list[dict[str, str]] = []
    checkpoints = []
    client = make_client()
    try:
        with tempfile.TemporaryDirectory(prefix='intake-bailian-') as tmp:
            # Avoid transcoding or splitting normal M4A files. File storage has a
            # stricter byte ceiling than the ASR model itself.
            chunks = split_audio_chunks(path, chunk_seconds=43100, work_dir=Path(tmp), max_bytes=MAX_UPLOAD_BYTES)
            if any(c.stat().st_size > MAX_UPLOAD_BYTES for c in chunks):
                raise RuntimeError('Audio chunk exceeds managed upload limit; no files uploaded')
            for index, chunk in enumerate(chunks):
                text, state = _one(client, chunk, root / f'{index:04d}', selected, language_codes, 3600)
                rows.extend(segment_transcript_text(text))
                checkpoints.append(str(root / f'{index:04d}' / 'state.json'))
    finally:
        client.close()
    return rows, {'asr_engine': 'cloud', 'cloud_provider': 'bailian', 'asr_model': selected,
                  'chunk_count': len(checkpoints), 'bailian_checkpoints': checkpoints,
                  'bailian_responses': [{'path': str(Path(p).with_name('response.json')), 'sha256': digest(Path(p).with_name('response.json'))} for p in checkpoints],
                  'diarization_enabled': False}


def cleanup_day(data_dir: Path, day: str) -> dict[str, Any]:
    import re
    if not re.fullmatch(r'\d{8}', day):
        raise ValueError('Invalid day')
    client = make_client()
    results = []
    try:
        for p in sorted((data_dir / day / 'records').glob('*/bailian/*/*/state.json')):
            if p.is_symlink() or p.resolve().is_relative_to((data_dir / day / 'records').resolve()) is False:
                raise ValueError('Unsafe cleanup checkpoint')
            with (p.parent / '.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    results.append({'checkpoint': str(p), 'status': 'busy'})
                    continue
                state = json.loads(p.read_text())
                if state['region'] != os.environ.get('INTAKE_BAILIAN_REGION', 'cn-beijing') or state['workspace'] != os.environ.get('INTAKE_BAILIAN_WORKSPACE', ''):
                    raise RuntimeError('Cleanup region/workspace differs from the original upload')
                if state.get('phase') in ('succeeded', 'failed', 'uploaded'):
                    _cleanup(client, state, p)
                results.append({'checkpoint': str(p), 'status': state.get('cleanup_status', 'retained')})
    finally:
        client.close()
    return {'command': 'bailian-cleanup', 'files': results}
