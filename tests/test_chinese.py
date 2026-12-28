import json
import queue
import threading
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import pytest
from src import hologram, microphone
from src.intents import classify
from src.chinese import action_reply, state_reply


@pytest.mark.parametrize('text,intent', [
    ('开始扫描', 'start'), ('扫描文件', 'start'), ('请扫描这个文件。', 'start'),
    ('请检查这张图片', 'start'), ('分析文档', 'start'), ('開始掃描', 'start'),
    ('請掃描這個檔案', 'start'), ('请扫描一下文件', 'start'),
    ('不要扫描', 'no_action'), ('别扫描文件', 'no_action'), ('不要开始扫描', 'no_action'),
    ('不扫描文件', 'no_action'), ('不開始掃描', 'no_action'), ('不用扫描', 'no_action'),
    ('不要扫描文件，显示结果', 'no_action'), ('扫描文件并删除文件', 'no_action'),
    ('掃描並刪除檔案', 'no_action'), ('先不扫描', 'no_action'),
    ('扫描进度', 'status'), ('完成了吗？', 'status'), ('扫描完成了吗', 'status'),
    ('显示结果', 'show_results'), ('查看检测区域', 'show_results'),
    ('解释结果', 'results'), ('发现了什么', 'results'), ('有敏感信息吗', 'results'),
    ('有多少个区域', 'results'), ('停止扫描', 'stop'), ('返回主页', 'home'),
    ('如何扫描文件', 'question'), ('你好', 'question'), ('谢谢', 'question'),
    ('扫描文件然后重启电脑', 'unknown'), ('扫描是一个词', 'unknown'),
    ('我今天很开心', 'unknown'), ('do not 扫描', 'unknown'),
])
def test_classify_chinese(text, intent):
    assert classify(text) == intent


@pytest.fixture
def bridge(monkeypatch):
    q = queue.Queue()
    b = hologram.Bridge(q, port=0)
    monkeypatch.setattr(hologram, 'classify_with_ollama', lambda *_: 'start')
    monkeypatch.setattr(hologram, 'ollama_reply', lambda *_: '只读回答')
    yield b, q
    b.server.shutdown()
    b.server.server_close()


def post(b, command, **kwargs):
    req = Request(b.addresses()[0]+'command', json.dumps({'command': command, **kwargs}).encode(),
                  {'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        return e.code, json.load(e)


def test_voice_chinese_http_language(bridge, monkeypatch):
    b, q = bridge
    def transcribe(audio, lang):
        assert audio == b'fake audio' and lang == 'zh'
        return '开始扫描'
    monkeypatch.setattr(hologram, 'transcribe', transcribe)
    req = Request(b.addresses()[0]+'transcribe', b'fake audio', {'X-Speech-Language':'zh'})
    with urlopen(req, timeout=5) as r:
        assert json.load(r)['text'] == '开始扫描'
    assert q.empty()


def test_chinese_whisper_decode():
    class Model:
        def transcribe(self, audio, **kwargs):
            assert kwargs['language'] == 'zh'
            assert kwargs['beam_size'] == 5
            return [type('Segment', (), {'text':'开始扫描'})()], None
    assert microphone.decode(Model(), b'audio', 'zh', 5) == '开始扫描'


def test_chinese_confirm_then_actual_event(bridge):
    b, q = bridge
    text = '开始扫描'
    result = post(b, text, source='voice')[1]
    assert result['status'] == 'confirm' and '扫描' in result['message'] and q.empty()
    assert post(b, '不要扫描', confirmation=result['confirmation'])[0] == 400
    assert q.empty()
    token = post(b, text, source='voice')[1]['confirmation']
    seen = []
    def desktop():
        kind, (intent, future) = q.get(timeout=3)
        seen.append((kind, intent))
        future.set_result('تمام، بدأت فحص الملف فعلياً.')
    t = threading.Thread(target=desktop); t.start()
    assert post(b, text, source='voice', confirmation=token)[1]['message'] == '好的，已开始扫描文件。'
    t.join()
    assert seen == [('holo_action', 'start')]
    assert post(b, text, confirmation=token)[0] == 400 and q.empty()


@pytest.mark.parametrize('text', ['不要扫描', '别扫描文件', '扫描是一个词', '扫描文件然后重启电脑', '怎么扫描文件'])
def test_no_chinese_action_from_negative_unknown_or_question(bridge, text):
    b, q = bridge
    assert post(b, text)[1]['status'] == 'completed'
    assert q.empty()


def test_state_replies_use_live_data(bridge):
    b, q = bridge
    assert '还没有打开文件' in post(b, '扫描进度')[1]['message']
    b.update({'pages':2, 'stage':3, 'regions':7, 'busy':False})
    result = post(b, '解释结果')[1]['message']
    assert '3/4' in result and '页数：2' in result and '标记区域：7' in result
    assert q.empty()


def test_action_no_false_completion():
    assert action_reply('افتح صورة أو PDF الأول، وبعدها أقدر أبدأ الفحص.') == '请先在电脑上打开图片或 PDF 文件。'
    assert '不支持' in action_reply('مش متاح إيقاف آمن للعملية الحالية من الواجهة الصوتية؛ سيبها تخلص عشان نحافظ على سلامة الملف.')
    assert '当前尚无检测结果' in state_reply('results', {'pages':1,'stage':0,'regions':0,'busy':False})
