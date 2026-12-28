import numpy as np
import pytest
import pymupdf as pdf
from src import image_preprocessing as aya, text_detection as hoor, pipeline
from src.sensitive_detector import detect_sensitive, normalize_digits
from src.privacy_masking import mask_image
from src.pdf_processor import native_text_entries, redact_pdf, render_page, page_has_text, verify_no_text


def e(text, box, confidence=.95, **kw):
    return dict(text=text, box=box, confidence=confidence, **kw)


def test_uint16_conversion():
    a = np.full((20, 20, 3), 32768, np.uint16)
    assert np.all(aya._validate(a) == 128)
    assert np.all(a == 32768)


def test_float64_bgra_conversion_before_cvtcolor():
    a = np.full((20,20,4), .5, np.float64)
    assert np.all(aya._validate(a) == 128)
    assert aya.preprocess_image(a).shape == (20,20,3)


def test_weak_digits_preserved_and_name_not_flagged():
    found = detect_sensitive([e('١٢٣٤',[0,0,30,20],.19),e('اسم',[40,0,80,20],.12)],automatic=True,mask_emails=False)
    assert found[0]['sensitive'] and found[0]['review_required'] and not found[0]['auto_eligible']
    assert not found[1]['sensitive'] and not found[1]['review_required']


def test_unicode_numbers():
    assert normalize_digits('١٢۳۴5') == '12345'
    result = detect_sensitive([e('٧',[0,0,12,20])], automatic=True, mask_emails=False)
    assert result[0]['sensitive']


@pytest.mark.parametrize('number,kind', [('4111111111111111','PAYMENT_CARD'),('378282246310005','PAYMENT_CARD'),('5555555555554444','PAYMENT_CARD'),('00201012345678','PHONE'),('201012345678','PHONE')])
def test_classification_order(number,kind):
    assert detect_sensitive([e(number,[0,0,200,30])],automatic=True)[0]['type']==kind


def test_nested_numeric_box_not_removed():
    result = hoor._deduplicate([e('Phone 1234',[0,0,100,20]), e('1234',[60,0,100,20],.85)])
    assert len(result)==2


def test_unmatched_numeric_pass_not_silently_dropped():
    r=hoor._combine([], [e('١٢٣٤',[10,10,70,30],.85)])
    assert r[0]['normalized_text']=='1234' and r[0]['review_required'] and not r[0]['auto_eligible']


def test_forced_digits_cannot_overwrite_confident_name():
    r=hoor._combine([e('محمد',[10,10,70,30],.95)], [e('١٢٣٤',[10,10,70,30],.99)])
    assert len(r)==1 and r[0]['text']=='محمد'


def test_rotated_mapping(monkeypatch):
    a=np.zeros((30,70,3),np.uint8)
    monkeypatch.setattr(hoor,'_detect_upright',lambda x: [] if x.shape==a.shape else [e('1234',[3,5,13,20])])
    assert hoor.detect_text(a)[0]['box']==[50,3,65,13]


def test_invalid_box_fails_loudly():
    with pytest.raises(ValueError):
        detect_sensitive([e('123',[1,2,3])])
    with pytest.raises(ValueError):
        mask_image(np.zeros((10,10,3),np.uint8),[[1,2,3]])


def test_opaque_alpha_and_margin_alias():
    a=np.full((20,20,4),100,np.uint8)
    b=mask_image(a,[[5,5,10,10]],margin=1)
    assert np.all(b[4:11,4:11,:3]==0) and np.all(b[4:11,4:11,3]==255)
    assert np.all(a==100)
    assert np.array_equal(b,mask_image(a,[[5,5,10,10]],pad=1))


def test_native_exact_character_geometry_and_crop(tmp_path):
    source=tmp_path/'in.pdf'; out=tmp_path/'out.pdf'
    d=pdf.open(); p=d.new_page(width=420,height=300)
    p.insert_text((80,110),'Name: ABC123XYZ',fontsize=18)
    p.set_cropbox(pdf.Rect(40,50,380,260)); p.set_rotation(90); d.save(source); d.close()
    assert page_has_text(source,0)
    results=detect_sensitive(native_text_entries(source,0),automatic=True,mask_emails=False)
    target=[x for x in results if x['sensitive']]
    assert target[0]['text']=='123' and not target[0]['review_required']
    redact_pdf(source,out,{0:[x['box'] for x in target]},pad_px=0)
    assert verify_no_text(out,['123'])==[]
    with pdf.open(out) as doc:
        text=doc[0].get_text()
        assert 'Name:' in text and 'ABC' in text and 'XYZ' in text


def test_hybrid_pdf_image_region_redaction(tmp_path,monkeypatch):
    from PIL import Image, ImageDraw
    from io import BytesIO
    image=Image.new('RGB',(300,100),'white'); draw=ImageDraw.Draw(image); draw.text((20,30),'12345678',fill='black')
    buf=BytesIO(); image.save(buf,format='PNG')
    source=tmp_path/'hybrid.pdf'; out=tmp_path/'redacted.pdf'
    d=pdf.open(); p=d.new_page(width=300,height=300); p.insert_text((20,30),'Name: Ahmed'); p.insert_image(pdf.Rect(20,100,280,200),stream=buf.getvalue()); d.save(source); d.close()
    img=render_page(source,0,dpi=72)
    native=native_text_entries(source,0,dpi=72)
    monkeypatch.setattr(pipeline,'detect_text',lambda a:[e('12345678',[35,125,150,150])])
    result=pipeline.advance_page(pipeline.new_page(img,native),4)
    redact_pdf(source,out,{0:pipeline.active_boxes(result)},dpi=72,pad_px=0)
    final=render_page(out,0,dpi=72)
    assert np.all(final[130:145,45:140]==0)
    with pdf.open(out) as doc:
        assert 'Ahmed' in doc[0].get_text()


def test_invalid_dpi_and_encrypted_pdf(tmp_path):
    source=tmp_path/'locked.pdf'; d=pdf.open();d.new_page(); d.save(source,encryption=pdf.PDF_ENCRYPT_AES_256,user_pw='test',owner_pw='owner');d.close()
    with pytest.raises(ValueError,match='Password'):
        render_page(source,0)
    with pytest.raises(ValueError,match='DPI'):
        render_page(source,0,dpi=0)


def test_manual_regions_survive_classification(monkeypatch):
    img=np.full((50,80,3),255,np.uint8)
    p=pipeline.new_page(img); p.update(completed=2,ocr=[e('123',[5,5,20,20])],items=[dict(box=[40,10,60,20],source='MANUAL',on=True)])
    r=pipeline.advance_page(p,3)
    assert len(r['items'])==2 and any(x['source']=='MANUAL' for x in r['items'])


def test_prefer_number_localized_over_estimated_span():
    entries=[e('Ahmed 1234',[0,0,100,20]),e('1234',[62,0,100,20])]
    found=pipeline._prefer_localized_numbers(detect_sensitive(entries,automatic=True,mask_emails=False))
    assert [x['box'] for x in found if x['sensitive']]==[[62,0,100,20]]


def test_weak_number_is_promoted_by_unrestricted_agreement(monkeypatch):
    img=np.full((40,100,3),255,np.uint8)
    reads=iter([[e('١٢٣٤',[5,5,40,25],.30,ocr_source='text',auto_eligible=False)],
                [e('1234',[5,5,40,25],.32,ocr_source='text',auto_eligible=False)]])
    monkeypatch.setattr(pipeline,'detect_text',lambda a:next(reads))
    page=pipeline.advance_page(pipeline.new_page(img),4)
    assert len(page['items'])==1 and page['items'][0]['on']


def test_optional_post_export_audit(tmp_path,monkeypatch):
    from src.pdf_processor import verify_visible_numbers
    source=tmp_path/'numbers.pdf'; out=tmp_path/'redacted.pdf'
    d=pdf.open(); p=d.new_page(width=250,height=120); p.insert_text((20,40),'Name 1234'); d.save(source); d.close()
    monkeypatch.setattr(hoor,'detect_text',lambda a:[])
    assert verify_visible_numbers(source)[0]['text']=='1234'
    entries=detect_sensitive(native_text_entries(source,0),automatic=True)
    redact_pdf(source,out,{0:[x['box'] for x in entries if x['sensitive']]})
    assert verify_visible_numbers(out)==[]
