import json
import pytest
from intake_skill.retention import archive_recording, accept_transcript, finalize_after_report, group_recordings
from intake_skill import postprocess


def sample(tmp_path, name='one.m4a'):
    day=tmp_path/'20260912';day.mkdir(exist_ok=True)
    audio=day/name;audio.write_bytes(name.encode())
    return audio


def test_accept_keeps_transcript_deletes_only_copy(tmp_path):
    audio=sample(tmp_path); other=audio.parent/'notes.txt';other.write_text('keep')
    record=archive_recording(audio,lambda:[{'speaker':'','content':'完整内容'}])
    assert audio.exists()
    result=accept_transcript(tmp_path,'20260912',record.name,'user','Reviewed content')
    assert not audio.exists() and other.exists()
    assert (record/'transcript.md').exists() and result['status']=='accepted'
    accept_transcript(tmp_path,'20260912',record.name,'user','Retry')


def test_corrupt_transcript_prevents_cleanup(tmp_path):
    audio=sample(tmp_path);record=archive_recording(audio,lambda:[{'content':'original'}])
    (record/'transcript.md').write_text('edited')
    with pytest.raises(ValueError):accept_transcript(tmp_path,'20260912',record.name,'agent','checked')
    assert audio.exists()


def test_empty_and_asr_failure_preserve_audio(tmp_path):
    audio=sample(tmp_path)
    with pytest.raises(ValueError):archive_recording(audio,lambda:[])
    assert audio.exists()


def test_report_failure_retains_transcript_and_reuses_it(tmp_path,monkeypatch):
    audio=sample(tmp_path)
    monkeypatch.setattr(postprocess.shutil,'which',lambda _: '/mock/codex')
    def fail(*args):raise RuntimeError('report failed')
    monkeypatch.setattr(postprocess,'_build_smart_report',fail)
    with pytest.raises(RuntimeError):postprocess.run_smart_per_file(tmp_path,'20260912','mock','Keep this')
    assert len(list(audio.parent.glob('records/*/transcript.json')))==1
    assert audio.exists()
    monkeypatch.setattr(postprocess,'_build_smart_report',lambda *args:'# 报告\n内容')
    result=postprocess.run_smart_per_file(tmp_path,'20260912','mock','should not replace')
    assert 'Keep this' in open(result['transcripts'][0]).read()
    assert not audio.exists()


def test_finalize_requires_report_and_deletes_only_matching_copy(tmp_path):
    audio=sample(tmp_path); other=audio.parent/'notes.txt'; other.write_text('keep')
    record=archive_recording(audio,lambda:[{'content':'source'}])
    with pytest.raises(ValueError): finalize_after_report(audio,record)
    assert audio.exists()
    (record/'report.md').write_text('# 分析稿\n内容')
    result=finalize_after_report(audio,record)
    assert result['status']=='complete' and not audio.exists() and other.exists()
    assert (record/'transcript.md').exists()


def test_smart_success_deletes_copy_and_keeps_transcript(tmp_path,monkeypatch):
    audio=sample(tmp_path)
    monkeypatch.setattr(postprocess.shutil,'which',lambda _: '/mock/codex')
    monkeypatch.setattr(postprocess,'_build_smart_report',lambda *args:'# 报告\n内容')
    result=postprocess.run_smart_per_file(tmp_path,'20260912','mock','full source')
    assert not audio.exists()
    assert 'full source' in open(result['transcripts'][0]).read()
    assert result['audio_cleanup']=='deleted after transcript and report validation'


def test_group_preserves_order_and_requires_explicit_records(tmp_path):
    a=archive_recording(sample(tmp_path,'a.m4a'),lambda:[{'content':'first'}])
    b=archive_recording(sample(tmp_path,'b.m4a'),lambda:[{'content':'second'}])
    result=group_recordings(tmp_path,'20260912','同一演讲',[b.name,a.name])
    text=open(result['transcript']).read();assert text.index('second')<text.index('first')
    with pytest.raises(ValueError):group_recordings(tmp_path,'20260912','same',[a.name,a.name])


def test_audio_replaced_prevents_deletion(tmp_path):
    audio=sample(tmp_path);record=archive_recording(audio,lambda:[{'content':'words'}])
    audio.write_bytes(b'new recording')
    with pytest.raises(ValueError):accept_transcript(tmp_path,'20260912',record.name,'user','reviewed')
    assert audio.exists()
