from __future__ import annotations
import json
from pathlib import Path
from types import SimpleNamespace as NS
import pytest
from intake_skill import bailian, cloud, cli, config


class FakeClient:
    def __init__(self, fail_get=False, fail_delete=False, fail_submit=False, status='SUCCEEDED'):
        self.calls = []; self.fail_get=fail_get; self.fail_delete=fail_delete
        self.fail_submit=fail_submit; self.status=status
        self.files=NS(upload=self.upload, get=self.get, delete=self.delete)
        self.audio=NS(asr=NS(jobs=NS(create=self.create, fetch=self.fetch)))
    def upload(self, **kw):
        self.calls.append(('upload',kw)); return NS(file_id='file-test')
    def get(self, fid):
        self.calls.append(('get',fid))
        if self.fail_get: raise ConnectionError('secret-signed-url')
        return NS(url='https://example.invalid/audio')
    def delete(self, fid):
        self.calls.append(('delete',fid))
        if self.fail_delete: raise ConnectionError('secret-signed-url')
        return NS(deleted=True)
    def create(self, **kw):
        self.calls.append(('create',kw))
        if self.fail_submit: raise ConnectionError('secret-signed-url')
        return NS(task_id='task-test')
    def fetch(self, **kw):
        self.calls.append(('fetch',kw))
        return NS(status=self.status, output={'results':[{'subtask_status':'SUCCEEDED','transcription_url':'https://example.invalid/result'}]})
    def close(self): pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    audio=tmp_path/'sample.m4a'; audio.write_bytes(b'synthetic-test')
    monkeypatch.setattr(bailian,'_download',lambda _: {'transcripts':[{'text':'完整转录，保留 English。','sentences':[{'begin_time':100,'end_time':200,'text':'完整转录，保留 English。'}]}]})
    return audio,tmp_path/'checkpoint'


def test_no_diarization_and_raw_response_preserved_and_reused(setup):
    audio,folder=setup; client=FakeClient()
    text,state=bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,('zh','en'),1)
    assert text=='完整转录，保留 English。'
    assert state['cleanup_status']=='deleted'
    request=next(v for k,v in client.calls if k=='create')
    assert request['parameters']['diarization_enabled'] is False
    assert request['parameters']['keep_dialect'] is True
    assert request['parameters']['language_hints']==['zh','en']
    assert (folder/'response.json').exists()
    bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,('zh','en'),1)
    assert [k for k,v in client.calls].count('create')==1
    assert [k for k,v in client.calls].count('upload')==1


def test_get_url_failure_still_has_id_and_deletes(setup):
    audio,folder=setup; client=FakeClient(fail_get=True)
    with pytest.raises(RuntimeError,match='ConnectionError') as error:
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert 'secret-signed-url' not in str(error.value)
    assert ('delete','file-test') in client.calls
    assert json.loads((folder/'state.json').read_text())['file_id']=='file-test'


def test_cleanup_failure_does_not_discard_transcript(setup):
    audio,folder=setup; client=FakeClient(fail_delete=True)
    with pytest.warns(RuntimeWarning,match='cleanup pending'):
        text,state=bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert text and state['cleanup_status']=='pending'
    client.fail_delete=False
    bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert [k for k,v in client.calls].count('create')==1
    assert json.loads((folder/'state.json').read_text())['cleanup_status']=='deleted'


def test_poll_timeout_resumes_without_reupload_or_resubmit(setup):
    audio,folder=setup; client=FakeClient(status='RUNNING')
    with pytest.raises(RuntimeError,match='resume'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),0)
    assert not any(k=='delete' for k,v in client.calls)
    client.status='SUCCEEDED'
    bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert [k for k,v in client.calls].count('create')==1
    assert [k for k,v in client.calls].count('upload')==1


def test_ambiguous_submission_never_automatically_resubmitted(setup):
    audio,folder=setup; client=FakeClient(fail_submit=True)
    with pytest.raises(RuntimeError):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    client.fail_submit=False
    with pytest.raises(RuntimeError,match='uncertain'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert [k for k,v in client.calls].count('create')==1


def test_failed_task_not_automatically_resubmitted(setup):
    audio,folder=setup; client=FakeClient(status='FAILED')
    with pytest.raises(RuntimeError,match='FAILED'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    with pytest.raises(RuntimeError,match='Previous cloud task failed'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert [k for k,v in client.calls].count('create')==1
    assert ('delete','file-test') in client.calls


def test_empty_transcript_rejected(setup,monkeypatch):
    audio,folder=setup
    monkeypatch.setattr(bailian,'_download',lambda _: {'transcripts':[]})
    with pytest.raises(RuntimeError,match='empty transcript'):
        bailian._one(FakeClient(),audio,folder,bailian.DEFAULT_MODEL,(),1)
    assert audio.exists()


def test_changed_raw_response_rejected(setup):
    audio,folder=setup; client=FakeClient()
    bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    (folder/'response.json').write_text('{"transcripts":[]}')
    with pytest.raises(RuntimeError,match='raw response changed'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)


def test_key_file_reads_only_named_field(tmp_path,monkeypatch):
    p=tmp_path/'.env.local';p.write_text('OTHER=unrelated\nBaiLianAPI="test-key" # comment\n')
    monkeypatch.delenv('DASHSCOPE_API_KEY',raising=False)
    monkeypatch.setenv('INTAKE_BAILIAN_KEY_FILE',str(p))
    assert bailian.credential()=='test-key'
    assert 'OTHER' not in __import__('os').environ


def test_config_separates_asr_and_report_and_legacy_models(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'package_root',lambda:tmp_path)
    monkeypatch.setenv('INTAKE_CLOUD_PROVIDER','gemini')
    monkeypatch.setenv('INTAKE_CLOUD_ASR_MODEL','old-asr')
    monkeypatch.setenv('INTAKE_CLOUD_REPORT_MODEL','old-report')
    monkeypatch.setenv('INTAKE_ASR_PROVIDER','bailian')
    cfg=config.load_config(repo_root=tmp_path)
    assert cfg.cloud_asr_provider=='bailian'
    assert cfg.cloud_asr_model==bailian.DEFAULT_MODEL
    assert cfg.cloud_report_provider=='gemini'
    assert cfg.cloud_report_model=='old-report'


def test_short_m4a_not_split_or_reencoded(setup,monkeypatch):
    audio,_=setup; client=FakeClient()
    monkeypatch.setattr(bailian,'make_client',lambda:client)
    monkeypatch.setattr(cloud,'probe_audio_duration',lambda _:10)
    rows,metadata=cloud.transcribe_audio_cloud(audio,provider='bailian')
    assert rows and all(r['speaker']=='' for r in rows)
    assert metadata['chunk_count']==1
    assert Path(next(v['file_path'] for k,v in client.calls if k=='upload'))==audio


def test_cli_cleanup_only_deletes_completed_file(setup,monkeypatch):
    audio,_=setup; client=FakeClient(fail_delete=True)
    monkeypatch.setattr(bailian,'make_client',lambda:client)
    monkeypatch.setattr(cloud,'probe_audio_duration',lambda _:10)
    with pytest.warns(RuntimeWarning):
        _,meta=bailian.transcribe(audio)
    client.fail_delete=False
    # Simulate a dated intake directory as used by cleanup_day.
    # Cleanup itself is covered below using a valid dated record directory.
    import shutil
    dated=audio.parent/'data'/'20261112'/'records';dated.mkdir(parents=True)
    source=audio.parent/'records'
    shutil.copytree(source,dated,dirs_exist_ok=True)
    result=bailian.cleanup_day(audio.parent/'data','20261112')
    assert result['files'][0]['status']=='deleted'
    assert [k for k,v in client.calls].count('create')==1


def test_run_day_routes_report_separately(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'package_root',lambda:tmp_path)
    monkeypatch.setenv('INTAKE_ASR_PROVIDER','bailian')
    monkeypatch.setenv('INTAKE_REPORT_PROVIDER','openai')
    monkeypatch.setenv('INTAKE_REPORT_MODEL','test-report')
    monkeypatch.setattr(cli,'sync_voice_memos',lambda *a,**k:{})
    captured={}
    def fake(*a,**kw): captured.update(kw); return {}
    monkeypatch.setattr(cli,'run_smart_per_file',fake)
    cli.run(cli.build_parser().parse_args(['run-day','--date','20261112','--source',str(tmp_path),'--data-dir',str(tmp_path),'--repo-root',str(tmp_path),'--postprocess-engine','cloud']))
    assert captured['cloud_provider']=='bailian'
    assert captured['report_provider']=='openai'
    assert captured['cloud_report_model']=='test-report'


def test_raw_response_tampering_blocks_acceptance(setup, monkeypatch):
    from intake_skill.retention import archive_recording, accept_transcript
    audio,_=setup; client=FakeClient()
    monkeypatch.setattr(bailian,'make_client',lambda:client)
    monkeypatch.setattr(cloud,'probe_audio_duration',lambda _:10)
    day='20261112'; data=audio.parent/'data'; day_dir=data/day; day_dir.mkdir(parents=True)
    dated=day_dir/audio.name; dated.write_bytes(audio.read_bytes())
    rows,meta=bailian.transcribe(dated)
    folder=archive_recording(dated,lambda:rows,metadata_extra=meta)
    Path(meta['bailian_responses'][0]['path']).write_text('{}')
    with pytest.raises(ValueError,match='raw response changed'):
        accept_transcript(data,day,folder.name,'agent','Synthetic integrity check')
    assert dated.exists()


def test_sdk_terminal_failure_exception_still_cleans_upload(setup):
    audio,folder=setup; client=FakeClient()
    class SDKError(Exception):
        body={'output': {'task_status':'FAILED'}}
        code='Model.Failed'
    def fetch(**kw): raise SDKError('secret-signed-url')
    client.audio.asr.jobs.fetch=fetch
    with pytest.raises(RuntimeError,match='SDKError'):
        bailian._one(client,audio,folder,bailian.DEFAULT_MODEL,(),1)
    state=json.loads((folder/'state.json').read_text())
    assert state['phase']=='failed'
    assert state['cleanup_status']=='deleted'


def test_legacy_run_day_uses_asr_endpoint(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'package_root',lambda:tmp_path)
    monkeypatch.setenv('INTAKE_CLOUD_BASE_URL','https://report.invalid/v1')
    monkeypatch.setenv('INTAKE_ASR_BASE_URL','https://asr.invalid/v1')
    monkeypatch.setattr(cli,'sync_voice_memos',lambda *a,**k:{})
    captured={}
    def fake(*a,**kw):captured.update(kw);return {}
    monkeypatch.setattr(cli,'run_asr',fake)
    cli.run(cli.build_parser().parse_args(['run-day','--date','20261112','--source',str(tmp_path),'--data-dir',str(tmp_path),'--repo-root',str(tmp_path),'--postprocess-engine','mock','--asr-only']))
    assert captured['base_url']=='https://asr.invalid/v1'


def test_record_lock_blocks_concurrent_archive(setup):
    import fcntl
    from intake_skill.retention import digest, archive_recording
    audio,_=setup
    folder=audio.parent/'records'/digest(audio);folder.mkdir(parents=True)
    with (folder/'.archive.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(RuntimeError,match='Another process'):
            archive_recording(audio,lambda:[{'speaker':'','content':'test'}])
