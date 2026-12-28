import json
import queue
import threading
import wave
import io
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import numpy as np
import pytest
from src.phone_voice import PhoneVoice
from src.desktop_voice import Utterance, WakeSession, DesktopVoice, END_SILENCE_SECONDS, FOLLOWUP_SECONDS
from src.hologram import Bridge


def test_speech_waits_for_capture_and_blocks_rearm():
    p=PhoneVoice(); assert not p.begin_capture()
    assert p.poll('phone',True)['active']
    assert p.begin_capture()
    p.enqueue('hello','en')
    assert p.interrupted()
    assert p.poll('phone',True)['speech'] is None
    p.end_capture()
    item=p.poll('phone',True)['speech']
    assert item['text']=='hello' and not p.begin_capture()
    assert not p.poll('other',True)['active']
    assert p.poll('phone',True,ack=item['id'])['speech'] is None
    assert not p.begin_capture() # echo guard
    p.resume_at=0
    assert p.begin_capture()


def test_phone_failure_disarms():
    p=PhoneVoice(); p.poll('phone',True); p.enqueue('hi','en')
    item=p.poll('phone',True)['speech']
    assert p.poll('phone',True,item['id'],True)['sound_failed']
    assert not p.begin_capture()
    assert p.poll('phone',True)['active']


def test_silence_and_preroll():
    rate=16000; frames=960; u=Utterance(rate,frames)
    silent=np.zeros(frames,dtype='<i2').tobytes()
    loud=np.full(frames,1500,dtype='<i2').tobytes()
    for _ in range(70): assert not u.feed(silent)
    assert not u.heard and u.wav(rate) is None
    for _ in range(6): assert not u.feed(loud)
    assert u.heard
    for _ in range(12): assert not u.feed(silent)
    assert u.feed(silent)
    with wave.open(io.BytesIO(u.wav(rate)),'rb') as f:
        assert f.getframerate()==rate and f.getnchannels()==1
        assert f.getnframes()>=19*frames


def test_projector_routes_and_real_dispatch():
    q=queue.Queue(); b=Bridge(q,port=0,projector_only=True); base=b.addresses()[0]
    try:
        with urlopen(base) as r: assert b'Enable sound' in r.read()
        with urlopen(base+'projector.js') as r: assert b'.getUserMedia(' not in r.read()
        for path in ['transcribe','command']:
            with pytest.raises(HTTPError) as exc:
                urlopen(Request(base+path,b'{}',{'Content-Type':'application/json'}))
            assert exc.value.code==404
        def app():
            k,(intent,future)=q.get(timeout=3); assert intent=='start'; future.set_result('تمام، بدأت فحص الملف فعلياً.')
        t=threading.Thread(target=app);t.start()
        result=b.desktop_command('start scanning'); t.join()
        assert result['scan_started']
        assert b.desktop_command("don't scan the file")['intent']=='no_action' and q.empty()
        b.phone.poll('phone',True); b.notify_scan('completed')
        assert b.phone.poll('phone',True)['speech']['animation']=='success'
    finally:
        b.server.shutdown();b.server.server_close()


@pytest.mark.parametrize('phrase', ['Hi Safe Share', 'hi safeshare!', 'Hi, Safe Share', 'Hey SafeShare', 'هاي سيف شير'])
def test_siri_wake_only(phrase):
    s=WakeSession()
    assert s.route('start scanning') == ('ignore','')
    assert s.route(phrase) == ('activated','')
    assert s.awaiting
    assert s.route('start scanning') == ('command','start scanning')
    assert not s.awaiting
    assert s.route('start scanning') == ('ignore','')

@pytest.mark.parametrize('text,cmd', [('Hi Safe Share, start scanning','start scanning'), ('Hi Safe Share, متفحصش الملف','متفحصش الملف'), ('Hi Safe Share, 开始扫描','开始扫描')])
def test_siri_continuous(text,cmd):
    s=WakeSession()
    assert s.route(text) == ('command',cmd)
    assert not s.awaiting


def test_siri_followup_timeout_and_optional_wake():
    s=WakeSession(); s.route('Hi SafeShare'); s.reset()
    assert s.route('start scanning') == ('ignore','')
    assert WakeSession(False).route('start scanning') == ('command','start scanning')


def test_pause_inside_sentence_does_not_end():
    u=Utterance(16000,960)
    quiet=np.zeros(960,dtype='<i2').tobytes()
    speech=np.full(960,1500,dtype='<i2').tobytes()
    for _ in range(8): assert not u.feed(speech)
    for _ in range(10): assert not u.feed(quiet)  # 600ms pause
    assert not u.feed(speech)
    for _ in range(12): assert not u.feed(quiet)
    assert u.feed(quiet)  # 780ms after last speech
    assert END_SILENCE_SECONDS == .78


def test_siri_worker_two_styles_and_no_tap(monkeypatch):
    from types import SimpleNamespace
    from src import desktop_voice as dv
    voice=DesktopVoice.__new__(DesktopVoice)
    voice.stop=threading.Event()
    voice.app=SimpleNamespace(events=queue.Queue())
    p=PhoneVoice(); p.poll('phone', True); voice.phone=p
    spoken=[]; commands=[]; phases=[]
    def enqueue(text, language, animation='responding'):
        spoken.append(text)  # simulated instant phone playback
    monkeypatch.setattr(p,'enqueue',enqueue)
    def dispatch(cmd):
        commands.append(cmd); return {'message':'reply '+cmd,'language':'en'}
    voice.bridge=SimpleNamespace(desktop_command=dispatch)
    transcripts=iter(['start scanning','Hi Safe Share','show results','start scanning','Hi Safe Share, start scanning',None,'Hi Safe Share',None,'start scanning'])
    def capture(stop,phone,phase,limit=None):
        phases.append((phase,limit))
        try: text=next(transcripts)
        except StopIteration: stop.set(); return None
        return text.encode() if text else None
    monkeypatch.setattr(dv,'capture_wav',capture)
    monkeypatch.setattr(dv.microphone, 'prepare_model', lambda: None)
    monkeypatch.setattr(dv.microphone,'transcribe',lambda wav,lang:wav.decode())
    voice.run('auto',True)
    assert commands == ['show results','start scanning']
    assert spoken == ['reply show results','reply start scanning'] # no spoken wake greeting
    assert phases[2] == ('listening',FOLLOWUP_SECONDS)
    assert phases[7] == ('listening',FOLLOWUP_SECONDS)
    assert phases[8] == ('idle',None)
