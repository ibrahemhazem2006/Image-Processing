"""Bridge unit/integration tests; audio decoder and desktop worker are test doubles."""
import json
import queue
import threading
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from src import hologram, microphone
from src.intents import classify_handsfree


@pytest.mark.parametrize('text,wake,cmd', [
    ('Hey SafeShare, start scanning', True, 'start scanning'),
    ('Hey Safe Share!', True, ''),
    ('هاي سيف شير، اعملي Scan للفايل', True, 'اعملي Scan للفايل'),
    ('你好 SafeShare，开始扫描', True, '开始扫描'),
    ('I said hey SafeShare', False, 'I said hey SafeShare'),
    ('SafeShareable', False, 'SafeShareable'),
    ('scan the file', False, 'scan the file'),
    ("Hey SafeShare, don't scan", True, "don't scan"),
])
def test_wake(text,wake,cmd):
    assert hologram.split_wake(text)==(wake,cmd)


@pytest.mark.parametrize('text,intent', [
    ('اعملي Scan للفايل ده','start'), ('ممكن تعمل Check على الصورة','start'),
    ('خلصت الـ Analysis ولا لسه','status'), ('إيه الـ Results اللي طلعت','results'),
    ('لقيت أي Sensitive Data','results'), ("Don't تعمل Scan دلوقتي",'no_action'),
    ('متفحصش الملف','no_action'), ('بلاش تعمل Scan','no_action'),
    ('مش عايزك تفحص الصورة','no_action'), ('Do not start scanning','no_action'),
    ('How does scanning work','question'), ('إنت بتفحص الملفات إزاي','question'),
    ('不要扫描','no_action'), ('do not 扫描','no_action'), ('開始掃描','start'),
    ('扫描进度','status'), ('显示结果','show_results'), ('有敏感信息吗','results'),
    ('do you scan the file','question'), ('scan the file then restart','unknown'),
])
def test_intents(text,intent):
    assert classify_handsfree(text)==intent


@pytest.fixture
def setup(monkeypatch):
    q=queue.Queue(); b=hologram.Bridge(q,port=0)
    monkeypatch.setattr(hologram,'classify_with_ollama',lambda *_: pytest.fail('hands-free must not call action classifier'))
    monkeypatch.setattr(hologram,'ollama_reply',lambda *_: 'Read-only answer')
    yield b,q
    b.server.shutdown();b.server.server_close()


def post(b,endpoint,body,headers):
    try:
        with urlopen(Request(b.addresses()[0]+endpoint,body,headers),timeout=5) as r:
            return r.status,json.load(r)
    except HTTPError as e: return e.code,json.load(e)


def decode(b, monkeypatch, text, phase='wake', confident=True):
    monkeypatch.setattr(hologram,'transcribe_handsfree',lambda *a: {'text':text,'confident':confident,'language':'en','decode_ms':1})
    return post(b,'transcribe',b'fixture',{'X-Speech-Language':'auto','X-Voice-Phase':phase})[1]


def command(b,data,**changes):
    payload={'source':'handsfree','command':data['command'],'ticket':data['ticket'],**changes}
    return post(b,'command',json.dumps(payload).encode(),{'Content-Type':'application/json'})


def test_one_shot_and_real_bridge_dispatch(setup,monkeypatch):
    b,q=setup
    data=decode(b,monkeypatch,'Hey SafeShare, start scanning')
    assert data['ticket'] and data['wake']
    seen=[]
    def desktop():
        kind,(intent,future)=q.get(timeout=3);seen.append((kind,intent));future.set_result('تمام، بدأت فحص الملف فعلياً.')
    t=threading.Thread(target=desktop);t.start()
    code,result=command(b,data);t.join()
    assert code==200 and result['scan_started'] and result['language']=='en'
    assert seen==[('holo_action','start')]
    assert command(b,data)[0]==400 and q.empty()


def test_separate_and_confidence(setup,monkeypatch):
    b,q=setup
    assert decode(b,monkeypatch,'Hey SafeShare')['ticket'] is None
    assert decode(b,monkeypatch,'start scanning')['ticket'] is None
    assert decode(b,monkeypatch,'Hey SafeShare, start scanning',confident=False)['ticket'] is None
    data=decode(b,monkeypatch,'不要扫描',phase='command')
    assert command(b,data)[1]['intent']=='no_action' and q.empty()
    data=decode(b,monkeypatch,'start scanning',phase='command')
    assert command(b,data,command='scan other file')[0]==400 and q.empty()


def test_unknown_and_question_read_only(setup,monkeypatch):
    b,q=setup
    for text in ('something ambiguous','How does scanning work?', 'do you scan the file'):
        data=decode(b,monkeypatch,text,phase='command')
        assert command(b,data)[0]==200 and q.empty()


def test_scan_event_and_static_asset(setup):
    b,q=setup
    for n,kind in enumerate(('started','completed','error'),1):
        b.notify_scan(kind)
        with urlopen(b.addresses()[0]+'health') as r: assert json.load(r)['scan_event']=={'id':n,'kind':kind}
    with urlopen(b.addresses()[0]+'voice.js') as r: assert b'MediaRecorder' in r.read()


def test_decode_single_pass_auto_and_confidence(monkeypatch):
    calls=[]
    class Seg:
        text='开始扫描'; avg_logprob=-.4; no_speech_prob=.1; compression_ratio=1.1
    class Model:
        def transcribe(self,audio,**kwargs):
            calls.append(kwargs)
            return [Seg()], type('Info',(),{'language':'zh','language_probability':.8})()
    monkeypatch.setattr(microphone,'_get_model',lambda:Model())
    result=microphone.transcribe_handsfree(b'fixture','auto','command')
    assert result['confident'] and result['language']=='zh' and len(calls)==1
    assert calls[0]['language'] is None and calls[0]['multilingual'] and calls[0]['vad_filter']
    Seg.avg_logprob=-1.3
    assert not microphone.transcribe_handsfree(b'fixture','auto','wake')['confident']
