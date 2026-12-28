"""Small, conservative Mandarin command vocabulary (Simplified Chinese UI).

Recognize common Traditional characters too, since Whisper may emit either script.
Unrecognized Chinese is never promoted to an executable intent by an LLM.
"""
import re


def contains_chinese(text):
    return bool(re.search(r'[\u3400-\u9fff\U00020000-\U0002fa1f]', text))


_TRAD = str.maketrans('掃描檔案開啟檢查這個圖處進顯結區數據隱讓請別暫停刪除謝還麼樣麼現簡體麼讀',
                     '扫描档案开启检查这个图处进显结区数据隐让请别暂停删除谢还么样么现简体么读')


def simplify_command(text):
    return text.translate(_TRAD)


def classify_chinese(text):
    t = re.sub(r'\s+', '', simplify_command(text))
    # Full utterance matching, not substring triggers. Do not execute compound,
    # ambiguous, destructive or negative requests, even if they mention scanning.
    if re.search(r'不要|别|不(?:要|用|许|想|能|可以|必|开始|扫描|检查|分析)|无需|禁止|拒绝|删除|清空|格式化|擦除|忽略|跳过|先不|取消扫描以外', t):
        return 'no_action'
    if re.search(r'怎么|如何|为什么|什么意思|原理|什么是|能不能|可不可以', t):
        return 'question'
    t = re.sub(r'^(?:你好|请问|请|帮我|麻烦你|麻烦|可以帮我|可以|能帮我|能否)+', '', t)
    t = re.sub(r'(?:一下|吧|好吗|可以吗|行吗)$', '', t)
    if re.fullmatch(r'(?:停止|暂停|取消|结束)(?:扫描|检查|分析|操作|任务)?', t):
        return 'stop'
    if re.fullmatch(r'(?:状态|当前状态|进度|扫描进度|检查进度|分析进度|扫描状态|现在在做什么|你在做什么|现在怎么样|完成了吗|结束了吗|好了吗|(?:扫描|检查|分析)(?:完成了吗|结束了吗|好了吗|完了吗|到哪了|到哪里了))', t):
        return 'status'
    if re.fullmatch(r'(?:显示|展示|查看|看看|打开|给我看)(?:扫描|检查|分析|检测)?(?:结果|检测区域|敏感区域|标记区域)', t):
        return 'show_results'
    if re.fullmatch(r'(?:结果|扫描结果|检查结果|分析结果|解释结果|解释一下结果|有什么结果|发现了什么|你发现了什么|检测到了什么|找到什么了|有没有敏感信息|有敏感信息吗|发现了敏感信息吗|多少个区域|有多少个区域|检测到多少个区域|检测结果)', t):
        return 'results'
    if re.fullmatch(r'(?:返回|回到|回)(?:首页|主页|主界面)?', t):
        return 'home'
    if re.fullmatch(r'(?:开始|启动)?(?:扫描|检查|分析|检测)(?:一下)?(?:这个|这份|这张|当前)?(?:文件|文档|图片|图像|档案|pdf)?(?:一下)?', t):
        return 'start'
    if t in ('你好', '您好', '嗨', '谢谢', '谢谢你', '再见') or text.strip() in ('你好', '您好', '嗨', '谢谢', '谢谢你', '再见'):
        return 'question'
    return 'unknown'


_ACTION_REPLIES = {
    'افتح صورة أو PDF الأول، وبعدها أقدر أبدأ الفحص.': '请先在电脑上打开图片或 PDF 文件。',
    'الفحص شغال بالفعل.': '正在扫描，请不要重复启动。',
    'تمام، بدأت فحص الملف فعلياً.': '好的，已开始扫描文件。',
    'المرحلة المطلوبة مكتملة بالفعل.': '所请求的阶段已经完成。',
    'مش متاح إيقاف آمن للعملية الحالية من الواجهة الصوتية؛ سيبها تخلص عشان نحافظ على سلامة الملف.': '目前不支持通过语音安全中止正在进行的扫描，请等待完成。',
    'مفيش عملية فحص شغالة حالياً.': '目前没有正在运行的扫描。',
    'عرضت أحدث مرحلة مكتملة في نافذة SafeShare على اللابتوب.': '已在电脑上的 SafeShare 窗口显示最近完成的阶段。',
    'الرجوع للشاشة الرئيسية متاح من نافذة SafeShare على اللابتوب.': '请在电脑上的 SafeShare 窗口返回主界面。',
    'الأمر غير مدعوم حالياً.': '目前不支持此命令。',
    'التطبيق مشغول أو لم يستجب. راجع نافذة SafeShare على اللابتوب.': '应用程序正忙或没有响应，请查看电脑上的 SafeShare 窗口。',
}


def action_reply(message):
    # Translate the *actual* desktop handler result, never infer action success.
    return _ACTION_REPLIES.get(message, '请在电脑上查看操作状态。原始消息：' + str(message))


def state_reply(intent, state):
    if not state.get('pages'):
        return '还没有打开文件。请先在电脑上打开图片或 PDF。'
    stage = state.get('stage', 0)
    status = '正在处理。' if state.get('busy') else '当前显示阶段：%s/4。' % stage
    if intent == 'results' and not stage and not state.get('regions'):
        return status + '当前尚无检测结果。'
    return (status + '页数：%s，当前标记区域：%s。' % (state.get('pages', 0), state.get('regions', 0))
            + (' 自动检测结果需要人工复核。' if intent == 'results' else ''))
