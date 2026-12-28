"""Conservative multilingual router. Never interpret a lone scan keyword as permission."""
import re
import unicodedata
from .chinese import contains_chinese, classify_chinese


def normalize(text):
    t = unicodedata.normalize('NFKC', text).casefold().replace('’', "'")
    t = ''.join(c for c in t if unicodedata.category(c) not in ('Mn', 'Cf') and c != 'ـ')
    t = t.translate(str.maketrans('أإآٱىةؤئ', 'اااايهوي'))
    # Preserve apostrophes in English negation until after matching.
    return ' '.join(re.sub(r"[^\w\s']", ' ', t).split())


def has(pattern, t):
    return bool(re.search(pattern, t))


SCAN = r'(?:scan(?:ning)?|analy[sz](?:e|ing|is)|check|فحص|افحص(?:لي|لنا)?|حلل(?:لي|لنا)?|تحليل|اسكان|سكان|سكين|تشيك|كشف|run all)'
NEG = r"\b(?:not|never|no|don't|dont|do not|cannot|can't|cant|won't|wont|without|avoid|لا|لن|ليس|مش|موش|ماتعملش|بلاش|بدون|ممنوع|مشعايز|مشعاوزه|ماتبدأش|ماتبدئش|متبداش|متعملش|متفحصش|ماتفحصش|متشغلش|ماتشغلش|متحللش|ماتحللش|ما تفحصش|ما تعملش|ما تشغلش|ما تحللش|ما تبداش|ما تبدأش|ما تفحص|ما تعمل|ما تشغل|ما تحلل|ما تبدا|ما تبدأ|ماتعملليش|متعملليش|متعمل|ماتعمل|متفحص|ماتفحص)\b"
STOP = r'\b(?:stop|cancel|abort|وقف|اوقف|توقف|الغ|الغي|كنسل|كانسل|استني|استنى)\b'
STATUS = r'\b(?:status|progress|finished|finish|done|happening|how far|how long|what are you doing|is (?:the )?(?:scan|analysis)|وصلت|خلصت(?:ه|ها)?|خلص|انتهيت|انتهي|انتهى|لسه|حاله|الحاله|بتعمل ايه|بتعمل اي|شغال ولا|فاضل|كام مرحله|ستاتس)\b'
RESULTS = r'\b(?:results?|findings|detected|detect|sensitive|what did you find|what did you|regions|نتايج|نتائج|النتايج|النتائج|النتيجه|نتيجه|لقيت(?:ه|ها|هم)?|اكتشفت(?:ه|ها|هم)?|اكتشاف|حساسه|شخصيه|طلع معاك|طلعلك|طلعت|طلعتلك|ريزلت|ريزالت|ريزالتس|ريزلتس|سينسيتف)\b'
HOW = r'^(?:ازاي|كيف|ليه|لماذا|اشرح(?:لي)?|قول(?:لي)?|قولي|عرفني|ممكن (?:تشرح|تقول|تفهمني)|how|why|what is|what does|explain|tell me|describe|هل (?:يمكن|تستطيع|تقدر|الفحص)|ماذا|ما هو|ما هي)\b'
SHOW = r'\b(?:show|display|open|اعرض|وريني|ورينى|طلعلي|افتح|خليني اشوف)\b'
FILLERS = r'(?:(?:يلا|يالا|طيب|طب|لو سمحت|من فضلك|ممكن|ممكن انك|عايز|عايزه|عاوز|عاوزه|عاوزك|عايزك|اريد|اريد منك|ارجو|هل يمكنك|can you|could you|would you|please|i want you to|i want to|let us|let\'s|hey safeshare)\s+)'
START = r'^(?:' + FILLERS + r')*(?:ابد[اي](?:ي|لي)?|ابدا|ابتدي|شغل(?:ي|لي)?|افحص(?:ي|لي|لنا)?|تفحص(?:ي|لي|لنا)?|فحصلي|حلل(?:ي|لي|لنا)?|تحلل(?:ي|لي)?|افحصلي|(?:ت?بص)(?:ي)? علي|ت?شوف(?:ي|لي)?|تشيك|تشيكلي|اعمل(?:ي|لي)?|اعملي|تعمل(?:ي|لي)?|سوي|نفذ|run|start|begin|scan|analy[sz]e|check|process|do|perform|inspect|take a look at)\b'
OBJECT = r'\b(?:file|document|image|picture|pdf|(?:[لب]?(?:ال)?)(?:ملف|صوره|مستند|ورقه|صفحه|داتا|فايل)|data|البي دي اف|بي دي اف|الفحص|فحص|التحليل|تحليل|اسكان|سكان|scan|scanning|analysis|run all)\b'


def classify(text):
    t = normalize(text)
    if not t: return 'unknown'
    if contains_chinese(t):
        return classify_chinese(t)
    # Negation is intentionally conservative. A negated request never starts a scan.
    if has(NEG, t) or has(r'\b(?:مات|مت|ما ت)\w*(?:فحص|حلل|شغل|عمل|بدا)\w*ش\b', t):
        # "خلصت ولا لسه" is not negation; neither is "not finished?" a start.
        if has(STATUS, t): return 'status'
        return 'no_action'
    if has(r'\b(?:delete|erase|wipe|format|remove all|[وف]?(?:امسح|احذف|حذف|فرمت|امحي))\b', t): return 'no_action'
    if has(STOP, t): return 'stop'
    if has(STATUS, t): return 'status'
    # Asking to scan FOR sensitive data is a start, not a results question.
    start_match = re.match(START, t)
    tail = t[start_match.end():].strip() if start_match else ""
    explicit_scan = bool(start_match and (has(OBJECT, tail) or has(SCAN, tail) or has(r"^(?:it|this|that|ده|دي|دا)$", tail)))
    purpose = has(r'\b(?:for|علشان|عشان|بحثا عن|عن|لو فيه|اذا كان|اذا فيه)\b', t)
    if has(RESULTS, t) and not (explicit_scan and purpose and not has(HOW, t) and not has(SHOW, t)):
        return 'show_results' if has(SHOW, t) and not has(HOW, t) else 'results'
    if has(r'\b(?:ارجع|الرئيسيه|go back|back to home|main screen)\b', t): return 'home'
    if has(HOW, t) or has(r'\b(?:بتفحص|بتحلل|تقدر تفحص|ازاي|كيف|طريقة|طريقه|كيفيه|how to|how do|how does)\b', t): return 'question'
    if t in ('run all','start scan','start scanning','scan','ابدأ الفحص','ابدا الفحص','شغل الفحص','افحص','افحصلي','حلل','ابدء الفحص','ابدئي الفحص'):
        return 'start'
    if has(r'^(?:اريد|عايز|عاوز|عاوزه|عايزه|ارجو) (?:تحليل|فحص|كشف)\b', t): return 'start'
    if explicit_scan:
        return 'start'
    return 'unknown'


def classify_handsfree(text):
    """Extra conservative policy for unconfirmed voice operations."""
    t = normalize(text)
    if not t:
        return 'unknown'
    if contains_chinese(t) and has(NEG, t):
        return 'no_action'
    intent = classify(text)
    if intent == 'start':
        if has(r"\b(?:then|after that|shut down|restart|execute|command|وبعدين|بعدها|اقفل الجهاز)\b", t):
            return 'unknown'
        if has(r"\b(?:whether|wonder|if i|if you|what happens|can (?:it|this)|should (?:i|we)|لو|اذا)\b", t):
            return 'question'
        if has(r"^(?:do you|does|did|is|are|هل (?!يمكنك\b))\b", t):
            return 'question'
    return intent
