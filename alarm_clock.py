"""语音闹钟 / 定时提醒（纯 Python，可单测）。

流程：语音对话里说「帮我定下午三点的闹钟，提醒我收衣服」→ 解析时间与事项 →
到点举牌 + 语音循环提醒（措辞由本地 LLM 每次随机生成，失败用模板兜底）→
点击牌子或叫「阿西阿西」关闭；10 次循环未关闭则每 5 分钟继续提醒。
"""
import json, random, re, threading, time
from datetime import datetime, timedelta
from pathlib import Path

CN_DIGIT = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
            '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
PERIOD_DAY = {'今天': 0, '今日': 0, '明天': 1, '明日': 1, '后天': 2, '後天': 2, '大后天': 3, '大後天': 3}
PERIOD_CLOCK = ('凌晨', '清晨', '早上', '早晨', '上午', '中午', '下午', '傍晚', '晚上', '夜里', '夜间')

DEFAULTS = {
    'enabled': True,
    'max_loops': 10,       # 连续循环提醒次数
    'loop_seconds': 8.0,   # 每次循环间隔（秒）
    'snooze_seconds': 300.0,  # 10 次后每隔多久再提醒
    'use_llm': True,       # 措辞用本地 LLM 生成
}


# ---------- 中文数字 ----------
def cn_number(text):
    """一 / 十一 / 二十 / 二十三 / 15 → int；失败返回 None。"""
    text = str(text).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text in CN_DIGIT:
        return CN_DIGIT[text]
    if '十' in text:
        left, _, right = text.partition('十')
        tens = CN_DIGIT.get(left, 1) if left else 1
        ones = CN_DIGIT.get(right, 0) if right else 0
        if left and left not in CN_DIGIT:
            return None
        if right and right not in CN_DIGIT:
            return None
        return tens * 10 + ones
    return None


# ---------- 时间解析 ----------
_NUM = r'(?:\d{1,2}|[零〇一二两三四五六七八九十]{1,3})'
_TIME = re.compile(
    r'(?P<day>今天|今日|明天|明日|后天|後天|大后天|大後天)?\s*'
    r'(?P<period>凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|夜间)?\s*'
    r'(?P<hour>' + _NUM + r')\s*(?:点|點|时|時|[:：])\s*'
    r'(?P<minute>半|' + _NUM + r')?\s*分?'
)
_CLOCK = re.compile(r'(?P<hour>\d{1,2})[:：](?P<minute>\d{2})')
_RELATIVE = re.compile(
    r'(?P<num>半|\d{1,3}|[零〇一二两三四五六七八九十]{1,3})\s*个?\s*'
    r'(?P<unit>分钟|分鐘|分|小时|小時|钟头|鐘頭)\s*(?:后|後|以后|以後|之后|之後)?'
)


def _apply_period(hour, period):
    if not period:
        return hour
    if period in ('下午', '傍晚', '晚上', '夜里', '夜间'):
        return hour + 12 if hour < 12 else hour
    if period == '中午':
        return 12 if hour == 12 else (hour if hour > 12 else 12)
    if period == '凌晨':
        return 0 if hour == 12 else hour
    return hour  # 清晨/早上/早晨/上午


def parse_time(text, now=None):
    """返回 (datetime, matched_text) 或 (None, '')。"""
    now = now or datetime.now()
    raw = str(text or '')
    # 1) 相对时间：N 分钟后 / 半小时后 / 两小时后
    m = _RELATIVE.search(raw)
    if m and re.search(r'后|後|以后|以後|之后|之後', raw):
        num = 0.5 if m.group('num') == '半' else cn_number(m.group('num'))
        if num is not None and num > 0:
            if m.group('unit') in ('分钟', '分鐘', '分'):
                at = now + timedelta(minutes=num)
            else:
                at = now + timedelta(hours=num)
            return at.replace(second=0, microsecond=0), m.group(0)
    # 2) 15:30
    m = _CLOCK.search(raw)
    if m:
        hour, minute = int(m.group('hour')), int(m.group('minute'))
        if hour < 24 and minute < 60:
            at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if at <= now + timedelta(seconds=30):
                at += timedelta(days=1)
            return at, m.group(0)
    # 3) 下午三点 / 3点半 / 明天早上七点十分
    m = _TIME.search(raw)
    if m:
        hour = cn_number(m.group('hour'))
        minute_raw = m.group('minute')
        minute = 0 if minute_raw in (None, '') else (30 if minute_raw == '半' else cn_number(minute_raw))
        if hour is None or minute is None or hour > 23 or minute > 59:
            return None, ''
        hour = _apply_period(hour, m.group('period'))
        if hour > 23:
            return None, ''
        at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        day = m.group('day')
        if day:
            at += timedelta(days=PERIOD_DAY.get(day, 0))
            if at <= now:
                return None, ''
        elif at <= now + timedelta(seconds=30):
            at += timedelta(days=1)
        return at, m.group(0)
    # 4) 只说「中午」「晚上」这种整点提示
    for word, hour in (('中午', 12), ('下午', 15), ('晚上', 20), ('早上', 8), ('明天', 9)):
        if word in raw and not re.search(r'\d', raw):
            at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
            if ('明天' in raw) or at <= now:
                at += timedelta(days=1)
            return at, word
    return None, ''


# ---------- 事项提取 ----------
_LEAD = re.compile(r'^(?:阿西|阿蜥|阿C|你|請|请|幫我|帮我|帮忙|給我|给我|麻烦|麻煩|我想要|我要|我想|能不能|可以|拜託|拜托)+')
_FILLER = re.compile(r'^(?:我说|我說|我说过|然後|然后|那个|那個|就是|我想说|我想說|嗯+|呃+)')
# 「开/加」只有带宾语（闹钟/提醒）时才算动词，否则会误删「开会」的「开」。
_VERB = re.compile(r'^(?:定|訂|设置|設置|设|設|安排|添加|创建|建立|弄)(?:一个|一個|个|個|下)?(?:闹钟|鬧鐘|提醒|定时|定時)?')
_VERB_OBJ = re.compile(r'^(?:开|開|加|打开|打開)(?:一个|一個|个|個|下)?(?:闹钟|鬧鐘|提醒|定时|定時)')
_REMIND = re.compile(r'^(?:提醒我|提醒|叫我|通知我|通知|告诉我|告訴我)')
_TAIL = re.compile(r'(?:的)?(?:闹钟|鬧鐘|提醒|一下|一聲|一声|吧|呀|啊|哦|喔|呢|喔呦|啦)+$')
_ANY = re.compile(r'(?:的)?(?:闹钟|鬧鐘)|(?:提醒我|提醒|叫我|通知我)')
_PUNCT = '，。！？!?、；;：:, .~～「」“”'


def clean_label(rest):
    text = str(rest or '').strip(_PUNCT + ' \t\r\n')
    for _ in range(5):
        before = text
        text = _FILLER.sub('', text)
        text = _LEAD.sub('', text)
        text = _VERB.sub('', text)
        text = _VERB_OBJ.sub('', text)
        text = _REMIND.sub('', text)
        text = text.strip(_PUNCT + ' \t\r\n')
        text = re.sub(r'^的', '', text)
        text = _TAIL.sub('', text)
        text = re.sub(r'^[在到]', '', text)
        text = text.strip(_PUNCT + ' \t\r\n')
        if text == before:
            break
    # 句中残留的「闹钟 / 提醒我」也要去掉（替掉时间后常出现在句首之外）
    text = _ANY.sub('', text)
    text = text.strip(_PUNCT + ' \t\r\n')
    return text


def parse_request(text, now=None, cfg=None):
    """把一句话解析成闹钟 dict；不是建闹钟意图返回 None。"""
    raw = str(text or '').strip()
    if not raw:
        return None
    has_intent = bool(re.search(r'闹钟|鬧鐘|提醒|叫我|定时|定時|记得|記得', raw))
    if not has_intent:
        return None
    now = now or datetime.now()
    at, matched = parse_time(raw, now)
    if at is None:
        return None
    label = clean_label(raw.replace(matched, ' ')) if matched else clean_label(raw)
    label = re.sub(r'\s+', '', label)
    if not label:
        label = '提醒你一下'
    if len(label) > 24:
        label = label[:24]
    if not (now + timedelta(seconds=10) <= at <= now + timedelta(days=30)):
        return None
    return {'at': at.timestamp(), 'label': label, 'at_text': at.strftime('%m-%d %H:%M')}


def describe_time(at, now=None):
    now = now or datetime.now()
    at = at if isinstance(at, datetime) else datetime.fromtimestamp(at)
    days = (at.date() - now.date()).days
    day = {0: '今天', 1: '明天', 2: '后天'}.get(days, at.strftime('%m月%d日'))
    minute = '' if at.minute == 0 else '%d分' % at.minute
    if at.hour < 6:
        period = '凌晨'
    elif at.hour < 12:
        period = '上午'
    elif at.hour == 12:
        period = '中午'
    elif at.hour < 18:
        period = '下午'
    else:
        period = '晚上'
    return '%s%s%d点%s' % (day, period, at.hour % 12 or 12, minute)


# ---------- 提醒措辞 ----------
_FALLBACK = (
    '哈喽哈喽，该{label}了！',
    '时间到啦，{label}咯～',
    '叮咚！提醒你{label}，别忘了呀。',
    '喂喂，{label}的时间到了！',
    '时间到啦，{label}咯，现在就去吧！',
    '嗨呀，{label}的时间到喽！',
    '哎呀，{label}还没做吧？快去快去！',
    '时间到啦，{label}要记得哦。',
)
_PROMPT = ('现在要提醒主人一件事。设定的事项是「{label}」。'
           '用一句 8~20 字的中文口语提醒，可以自然变化说法（例如哈喽哈喽、时间到了、该…了、别忘啦），'
           '不要自称名字（不要说阿蜥、阿西、本蜥），不要固定模板、不要英文、不要引号、不要解释，只输出这一句话。')


def fallback_phrase(label, attempt=1, last=''):
    choices = [t.format(label=label) for t in _FALLBACK]
    if last:
        choices = [c for c in choices if c != last] or choices
    return choices[(attempt - 1) % len(choices)]


def phrase(label, attempt=1, cfg=None, model='qwen2.5:0.5b', last=''):
    """生成一句提醒语；LLM 不可用或不合格时回退模板。"""
    settings = dict(DEFAULTS)
    settings.update((cfg or {}).get('alarm_clock', {}) if isinstance(cfg, dict) else {})
    if not settings.get('use_llm', True):
        return fallback_phrase(label, attempt, last)
    try:
        import local_ai
        prompt = _PROMPT.format(label=label)
        data = local_ai.request('/api/chat', {
            'model': model,
            'messages': [{'role': 'system', 'content': prompt},
                         {'role': 'user', 'content': '第%d次提醒，换一种说法。' % attempt}],
            'stream': False, 'keep_alive': '2m',
            'options': {'num_ctx': 512, 'num_predict': 40, 'num_thread': 2,
                        'temperature': 0.95, 'top_p': 0.92, 'repeat_penalty': 1.15},
        }, timeout=30)
        text = str(data.get('message', {}).get('content', '')).strip()
        text = re.sub(r'^["“”\'「」\s]+|["“”\'「」\s]+$', '', text)
        text = re.sub(r'^(?:阿蜥|阿西|提醒)\s*[:：]\s*', '', text)
        text = text.split('\n')[0].strip()
        if not text or len(text) > 26:
            raise ValueError('bad length')
        if not re.search(r'[\u4e00-\u9fff]', text) or re.search(r'[a-zA-Z]{4,}', text):
            raise ValueError('bad content')
        # 小模型容易跑成「建议/请注意…」的说教句，这类一律退回自然模板。
        if re.search(r'建议|建議|务必|務必|控制|摄入|攝入|阶段|階段|健康|安全|适度|適度|好不好|请注意您', text):
            raise ValueError('preachy')
        # 小模型偶尔对着自己喊「阿蜥？」，直接退回模板。
        if '阿蜥' in text or '阿西' in text:
            raise ValueError('self address')
        # 必须围绕这件事：整句要含事项原文，避免小模型跑题。
        if label not in text:
            raise ValueError('off topic')
        # 不能说教（「喝咖啡请控制摄入量」）——必须是提醒口吻。
        if not any(k in text for k in ('提醒', '时间', '時間', '该', '該', '记得', '記得',
                                       '别忘', '別忘', '哈喽', '哈囉', '叮咚', '喂', '快去', '到')):
            raise ValueError('not a reminder')
        # 事项直接粘一句问候很生硬（「喝咖啡哈喽哈喽」），换成模板更自然。
        if text.startswith(label):
            rest = text[len(label):]
            if rest and rest[0] not in '，。,！!～~ 时時到该該的啦吧咯了':
                raise ValueError('glued label')
        if text == last:
            raise ValueError('repeat')
        return text
    except Exception:
        return fallback_phrase(label, attempt, last)


# ---------- 闹钟仓库 + 循环状态机 ----------
class AlarmClock:
    def __init__(self, root, cfg=None):
        self.root = Path(root)
        self.path = self.root / 'alarms.json'
        self.cfg = cfg if isinstance(cfg, dict) else {}
        self.alarms = self._load()
        self.ring = None            # {'id','label','spoken','next_at'}
        self._lock = threading.Lock()

    # --- 配置 ---
    @property
    def settings(self):
        s = dict(DEFAULTS)
        s.update(self.cfg.get('alarm_clock', {}) if isinstance(self.cfg, dict) else {})
        return s

    # --- 持久化 ---
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            items = data.get('alarms', []) if isinstance(data, dict) else []
            return [a for a in items if isinstance(a, dict) and 'at' in a and 'label' in a]
        except Exception:
            return []

    def save(self):
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'alarms': self.alarms}, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(self.path)
        except Exception:
            pass

    # --- 增删查 ---
    def add(self, at, label, source='voice'):
        item = {'id': 'al%08x' % random.getrandbits(32), 'at': float(at),
                'label': str(label)[:24], 'source': source, 'created': time.time()}
        self.alarms.append(item)
        self.alarms.sort(key=lambda a: a['at'])
        self.save()
        return item

    def pending(self):
        return sorted(self.alarms, key=lambda a: a['at'])

    def match(self, text=''):
        """按关键词找出要取消的提醒（只查不删），用于先复述再确认。"""
        raw = str(text or '')
        if re.search(r'全部|所有|都|全删|全刪|每個|每个', raw):
            return list(self.alarms)
        key = re.sub(r'取消|刪除|删除|不要了|不用了|拿掉|關掉|关掉|停止|闹钟|鬧鐘|提醒事项|提醒事項|提醒|'
                     r'那个|那個|这个|這個|刚才|剛才|刚刚|剛剛|之前|先前|定的|設的|设的|'
                     r'我的|我|你|帮|幫|的|吧|呢|啊|了|嘛|呀|事项|事項|\s', '', raw)
        if key:
            return [a for a in self.alarms if key in a['label'] or a['label'] in key]
        return list(self.alarms)

    def cancel_ids(self, ids):
        """按 id 精确取消（用户口头确认后调用）。返回被取消的列表。"""
        wanted = set(ids or ())
        with self._lock:
            hit = [a for a in self.alarms if a['id'] in wanted]
            self.alarms = [a for a in self.alarms if a['id'] not in wanted]
            if self.ring and self.ring['id'] in wanted:
                self.ring = None
            self.save()
        return hit

    def cancel(self, text=''):
        """取消：带关键词则模糊匹配事项，否则清空全部。返回被取消的列表。"""
        return self.cancel_ids([a['id'] for a in self.match(text)])

    # --- 提醒循环 ---
    @property
    def ringing(self):
        return self.ring is not None

    @property
    def ringing_label(self):
        return self.ring['label'] if self.ring else ''

    def _due(self, now):
        return next((a for a in self.alarms if a['at'] <= now), None)

    def tick(self, now=None):
        """到点则返回本次提醒 {'label','spoken','snooze'}，否则 None。只推进状态，不发声。"""
        now = time.time() if now is None else float(now)
        s = self.settings
        if not s.get('enabled', True):
            return None
        with self._lock:
            if self.ring is None:
                alarm = self._due(now)
                if alarm is None:
                    return None
                self.ring = {'id': alarm['id'], 'label': alarm['label'],
                             'spoken': 0, 'next_at': now}
            if now < self.ring['next_at']:
                return None
            self.ring['spoken'] += 1
            spoken = self.ring['spoken']
            max_loops = max(1, int(s.get('max_loops', 10)))
            snooze = spoken > max_loops
            gap = float(s.get('snooze_seconds', 300) if spoken >= max_loops else s.get('loop_seconds', 8))
            self.ring['next_at'] = now + max(1.0, gap)
            return {'label': self.ring['label'], 'spoken': spoken, 'snooze': snooze}

    def dismiss(self, reason='click'):
        """关闭当前提醒（一次性闹钟直接移除）。返回事项名或 ''。"""
        with self._lock:
            if not self.ring:
                return ''
            label = self.ring['label']
            alarm_id = self.ring['id']
            self.ring = None
            self.alarms = [a for a in self.alarms if a['id'] != alarm_id]
            self.save()
        return label

    def next_at(self):
        items = self.pending()
        return items[0] if items else None
