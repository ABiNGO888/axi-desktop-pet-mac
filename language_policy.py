"""Session-scoped language selection. Recognition hints never authorize switching."""
import os
import re
import locale
from functools import lru_cache

SUPPORTED={'zh','en'}  # Installed SenseVoice + MeloTTS end-to-end intersection.
NAMES={'zh':'中文','en':'英文','ja':'日文','ko':'韓文','yue':'粵語','fr':'法文','es':'西班牙文','de':'德文'}
EN_NAMES={'zh':'Chinese','en':'English','ja':'Japanese','ko':'Korean','yue':'Cantonese','fr':'French','es':'Spanish','de':'German'}
ALIASES={'zh':r'中文|普通話|普通话|國語|国语|mandarin|chinese','en':r'英文|英語|英语|english','ja':r'日文|日語|日语|Japanese','ko':r'韓文|韩文|韓語|韩语|Korean','yue':r'粵語|粤语|廣東話|广东话|Cantonese','fr':r'法文|法語|法语|French','es':r'西班牙文|西班牙語|西班牙语|Spanish','de':r'德文|德語|德语|German'}
HAN=re.compile(r'[\u3400-\u9fff]'); KANA=re.compile(r'[\u3040-\u30ff\uff66-\uff9f]'); HANGUL=re.compile(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')

def system_locale():
    # Windows: read the real OS locale first. Qt's QLocale.system() follows the
    # LANG env var, which terminals often set to en_US.UTF-8 even on a zh-CN
    # machine — that made "follow system language" wrongly resolve to English.
    if os.name=='nt':
        try:
            import ctypes
            buf=ctypes.create_unicode_buffer(85)
            # GetUserDefaultLocaleName returns e.g. zh-CN / en-US / zh-TW.
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf,len(buf)):
                return buf.value.replace('-','_')
        except (AttributeError,OSError,ValueError):
            pass
    try:
        from PySide6.QtCore import QLocale
        return QLocale.system().name()
    except (ImportError,RuntimeError):
        return locale.getlocale()[0] or 'zh_CN'

def preferred_locale(cfg=None):
    setting=(cfg or {}).get('local_ai',{}).get('language','system')
    return system_locale() if setting=='system' else setting

def base_language(tag):
    tag=str(tag or '').lower().replace('-','_'); base=tag.split('_')[0]
    return base if base in SUPPORTED else 'zh'

def traditional(tag):
    return any(x in str(tag).lower().replace('-','_').split('_') for x in ('tw','hk','mo','hant'))

@lru_cache(maxsize=2)
def converter(style):
    from opencc import OpenCC
    return OpenCC(style)

def localize(text,lang,tag):
    if lang!='zh':return text
    try:return converter('s2t' if traditional(tag) else 't2s').convert(text)
    except ImportError:return text  # Legacy environments; installer adds OpenCC.

def language_tag(tag):
    return str(tag or '').strip().lower().replace('<|','').replace('|>','').replace('_','-').split('-')[0]

def explicit_target(text):
    # Require a switch/speaking intent, not merely discussing a language.
    for lang,aliases in ALIASES.items():
        name='(?:'+aliases+')'
        if re.search(r'(?:切換|切换|改用|換成|换成|換個|换个|用|講|讲|說|说|聊|switch\s+to\s+|speak\s+|talk\s+in\s+|respond\s+in\s+)\s*'+name+r'(?:\b|(?=[\u3400-\u9fff])|$)',text,re.I) or re.search(name+r'\s*(?:聊天|對話|对话|回答|交流)',text,re.I):
            return lang
    return None

def strong_detection(text,tag):
    if tag=='en':return len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?",text))>=3 and not HAN.search(text)
    if tag=='ja':return len(KANA.findall(text))>=4
    if tag=='ko':return len(HANGUL.findall(text))>=4
    return False

def valid_reply(text,lang):
    if KANA.search(text) or HANGUL.search(text):return False
    if lang=='en':return not HAN.search(text) and bool(re.search('[A-Za-z]',text))
    return bool(HAN.search(text))  # Chinese with Latin names/terms is fine.

def confirmation(text):
    t=re.sub(r'[\s。！!，,？?、.]+','',text).lower()
    if t in ('好','好的','是','是的','對','对','對的','对的','可以','好啊','確認','确认','同意','沒問題','没问题','yes','yeah','yep','sure','ok','okay','please do'.replace(' ',''),'yesplease','correct'):return True
    if t in ('不','不是','不用','不要','不必','取消','算了','否','no','nope','cancel','notnow','no thanks'.replace(' ','')):return False
    return None

class LanguageSession:
    def __init__(self,tag='zh_CN'):
        self.locale=tag;self.active=base_language(tag);self.pending=None
    def phrase(self,zh,en):return localize(zh if self.active=='zh' else en,self.active,self.locale)
    def prompt(self,target):
        return self.phrase('你想改用'+NAMES[target]+'聊天嗎？請說確認或取消。','Do you want to switch to '+EN_NAMES[target]+'? Please say yes or no.')
    def handle(self,text,detected=''):
        """Return a local spoken response, or None to pass text to the LLM."""
        target=explicit_target(text)
        if self.pending:
            decision=confirmation(text)
            if decision is True:
                target=self.pending;self.pending=None
                if target not in SUPPORTED:return self.phrase('目前離線語音只支援中文和英文，我們先保持原語言吧。','Offline speech currently supports only Chinese and English. Let us keep our current language.')
                self.active=target
                return self.phrase('好呀，我們現在用中文聊天！','Sure! Let us chat in English now.')
            if decision is False:
                self.pending=None;return self.phrase('好的，我們繼續用原來的語言。','Okay, let us keep our current language.')
            # Unrelated speech cancels the proposal, not the current language.
            # An explicit different request may replace it; otherwise ask again only for foreign speech.
            old=self.pending;self.pending=None
            if target is None and strong_detection(text,detected) and detected!=self.active:
                self.pending=old;return self.prompt(old)
        if target is None and detected!=self.active and strong_detection(text,detected):target=detected
        if target in NAMES and target!=self.active:
            self.pending=target;return self.prompt(target)
        return None
