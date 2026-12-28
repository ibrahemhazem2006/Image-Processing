import numpy as np
from src import pipeline
from src.sensitive_detector import detect_sensitive
from src.text_detection import _combine


def entry(text, box, confidence=.98):
    return {'text':text, 'box':box, 'confidence':confidence}


def test_stage_execution_and_cache(monkeypatch):
    img=np.full((80,240,3), 255, np.uint8)
    calls=[]
    monkeypatch.setattr(pipeline,'preprocess_image',lambda a: (calls.append('aya') or a.copy()))
    monkeypatch.setattr(pipeline,'detect_text',lambda a: (calls.append('hoor') or [entry('Ahmed',[8,10,60,30]),entry('٠١٢',[95,10,140,30])]))
    base=pipeline.new_page(img)
    first=pipeline.advance_page(base,1)
    assert calls==['aya'] and first['completed']==1 and not first['ocr']
    second=pipeline.advance_page(first,2)
    assert calls==['aya','hoor','hoor'] and len(second['ocr'])==2 and not second['items']
    third=pipeline.advance_page(second,3)
    assert len(third['items'])==1 and third['items'][0]['on']
    final=pipeline.advance_page(third,4)
    assert np.all(final['masked'][13:27,100:135]==0)
    assert np.all(final['masked'][10:30,8:60]==255)
    assert np.all(img==255)
    assert calls==['aya','hoor','hoor']
    assert pipeline.advance_page(final,1)['completed']==4
    assert calls==['aya','hoor','hoor']


def test_run_all_and_stepwise_identical(monkeypatch):
    img=np.full((80,240,3),255,np.uint8)
    monkeypatch.setattr(pipeline,'detect_text',lambda a:[entry('9',[90,8,105,24]),entry('اسم',[10,35,45,60]),entry('۱۲',[170,35,200,60])])
    all_at_once=pipeline.advance_page(pipeline.new_page(img),4)
    page=pipeline.new_page(img)
    for step in range(1,5): page=pipeline.advance_page(page,step)
    assert np.array_equal(page['masked'],all_at_once['masked'])
    assert len(page['items'])==2
    assert all(d['on'] for d in page['items'])


def test_accepted_short_digits_auto_and_email_off():
    entries=[entry('7',[0,0,12,18]),entry('٤٢',[20,0,42,18]),entry('۱۲۳',[50,0,90,18]),entry('name@example.com',[0,25,180,45]),entry('محمد',[0,50,60,70])]
    results=detect_sensitive(entries,mask_emails=False,automatic=True)
    assert [r['text'] for r in results if r['sensitive']]==['7','٤٢','۱۲۳']
    assert not any(r['review_required'] for r in results)


def test_mixed_text_approximation_enabled_and_flagged():
    results=detect_sensitive([entry('Ahmed 7',[0,0,70,20])],mask_emails=False,automatic=True)
    number=next(r for r in results if r['sensitive'])
    assert number['text']=='7' and number['box'][0]>=53
    assert number['review_required']
    assert any(r['text']=='Ahmed' and not r['sensitive'] for r in results)


def test_ocr_numeric_pass_never_replaces_name_or_mixed_line():
    normal=[entry('Ahmed',[0,0,100,20],.5),entry('Phone 123',[0,30,100,50],.75)]
    guessed=[entry('12345',[0,0,100,20]),entry('123',[0,30,100,50])]
    result = _combine(normal,guessed)
    assert {'Ahmed','Phone 123'} <= {x['text'] for x in result}
    assert all(not x.get('auto_eligible', True) for x in result if x['text']=='12345')


def test_native_text_entries_include_raster_ocr(monkeypatch):
    img=np.full((80,240,3),255,np.uint8)
    monkeypatch.setattr(pipeline,'detect_text',lambda a:[entry('999',[150,10,200,30])])
    page=pipeline.advance_page(pipeline.new_page(img,[entry('2026',[60,10,120,30])]),4)
    assert len(page['items'])==2 and np.all(page['masked'][12:28,65:115]==0)
    assert np.all(page['masked'][12:28,155:195]==0)


def test_rescale_boxes_separate_xy(monkeypatch):
    img=np.full((1001,1703,3),255,np.uint8)
    monkeypatch.setattr(pipeline,'preprocess_image',lambda a:a.copy())
    monkeypatch.setattr(pipeline,'detect_text',lambda a:[entry('123',[0,0,a.shape[1],a.shape[0]])])
    page=pipeline.advance_page(pipeline.new_page(img),2)
    assert page['ocr'][0]['box']==[0,0,1703,1001]
