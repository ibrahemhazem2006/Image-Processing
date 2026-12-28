import json
import queue
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest
from src.intents import classify
from src import hologram, microphone

@pytest.mark.parametrize('text,expected', [
 ('متفحصش الملف دلوقتي','no_action'), ('ما تفحصش الملف','no_action'),
 ('ماتفحصليش الصورة','no_action'), ('مش عايزك تعمل scan','no_action'),
 ('بلاش تعمل scan للفايل','no_action'), ('لا تبدأ الفحص','no_action'),
 ('do not scan the file','no_action'), ("don't start scanning",'no_action'),
 ('Never scan this file','no_action'), ('متشغلش الفحص','no_action'),
 ('ما تعملش scan','no_action'), ('لن تبدأ الفحص','no_action'),
 ('افحص الملف وامسح كل الملفات','no_action'),
 ('إزاي بتفحص الملف؟','question'), ('how do you scan a file','question'),
 ('ليه بتعمل scan','question'), ('خلصت ولا لسه؟','status'),
 ('خلصت ال analysis ولا لسه؟','status'), ('وصلت لفين في الفحص؟','status'),
 ('is the scan finished','status'), ('not finished yet?','status'),
 ('ايه ال results اللي طلعت','results'), ('لقيت أي sensitive data','results'),
 ('what sensitive information did you detect','results'), ('وريني ال detected regions','show_results'),
 ('show me the results','show_results'), ('وريني النتيجة','show_results'),
 ('يلا افحصلي الملف ده','start'), ('ممكن تفحصلي الصورة دي','start'),
 ('اعملي Scan للفايل','start'), ('ممكن تعمل سكان للصورة','start'),
 ('ممكن تعمل check على الصورة','start'), ('أريد تحليل هذا المستند','start'),
 ('Can you scan this document?','start'), ('Check this file for sensitive information','start'),
 ('افحص الملف عشان البيانات الحساسة','start'), ('run all','start'),
 ('خلاص وقف الفحص','stop'), ('stop scanning','stop'), ('ارجع للشاشة الرئيسية','home'),
 ('ممكن تشوفلي الصورة دي','start'), ('ممكن تبص على الملف ده','start'),
 ('إيه اللي لقيته','results'), ('إيه اللي اكتشفته','results'),
 ('متعملليش scan','no_action'), ('scan is a word','unknown'), ('','unknown'), ('hello','unknown'),
])
def test_classification(text,expected):
    assert classify(text)==expected

@pytest.fixture
def bridge(monkeypatch):
    events=queue.Queue()
    b=hologram.Bridge(events,port=0)
    monkeypatch.setattr(hologram,'ollama_reply',lambda *args:'read-only answer')
    monkeypatch.setattr(hologram,'classify_with_ollama',lambda *args:'start')
    yield b,events
    b.server.shutdown(); b.server.server_close()


def post(b,text,**kwargs):
    req=Request(b.addresses()[0]+'command',json.dumps({'command':text,**kwargs}).encode(),{'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=5) as r: return r.status,json.load(r)
    except HTTPError as e: return e.code,json.load(e)


def test_negative_never_dispatches_even_with_model_start(bridge):
    b,q=bridge
    assert post(b,'متفحصش الملف',source='voice')[1]['intent']=='no_action'
    assert q.empty()


def test_questions_do_not_dispatch(bridge):
    b,q=bridge
    assert post(b,'ازاي بتفحص الملف؟')[1]['intent']=='question'
    assert q.empty()


def test_voice_start_needs_valid_confirmation(bridge):
    b,q=bridge
    text='اعملي scan للفايل'
    result=post(b,text,source='voice')[1]
    assert result['status']=='confirm' and q.empty()
    assert post(b,text,source='voice',confirmation='wrong')[0]==400 and q.empty()
    token=post(b,text,source='voice')[1]['confirmation']
    seen=[]
    def desktop():
        kind,(intent,future)=q.get(timeout=3)
        seen.append((kind,intent)); future.set_result('actual handler stub')
    th=threading.Thread(target=desktop); th.start()
    assert post(b,text,source='voice',confirmation=token)[1]['message']=='actual handler stub'
    th.join(); assert seen==[('holo_action','start')]
    assert post(b,text,source='voice',confirmation=token)[0]==400 and q.empty()


def test_semantic_start_requires_confirmation_even_typed(bridge):
    b,q=bridge
    assert post(b,'something ambiguous',source='typed')[1]['status']=='confirm'
    assert q.empty()


def test_confirmation_bound_to_transcript(bridge):
    b,q=bridge
    token=post(b,'افحص الملف',source='voice')[1]['confirmation']
    assert post(b,'متفحصش الملف',confirmation=token)[0]==400
    assert q.empty()


def test_mix_decode_parameters():
    class Model:
        def transcribe(self,audio,**kwargs):
            assert kwargs['language'] is None and kwargs['multilingual'] is True
            assert kwargs['condition_on_previous_text'] is False
            return [type('Segment',(),{'text':'اعملي scan'})()],None
    assert microphone.decode(Model(),b'audio','mix',5)=='اعملي scan'
