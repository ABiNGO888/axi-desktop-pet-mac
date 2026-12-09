"""Recognize names by sound, not the ASR engine's choice of characters."""
import re, unicodedata

# Common ASR spellings work even before the optional pronunciation lookup.
FIRST=set('阿啊呵吖錒锕')
SECOND=set('西蜥希夕兮吸溪汐熙曦晰昔惜析嘻嘻嬉稀膝犀悉息奚僖禧熹蹊皙淅硒唏欷浠栖棲樨蟋螅鼷郗羲翕歙醯穸粞矽锡錫席習习襲袭媳息洗喜戲戏細细係系繫')

def compact(text):
    return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',str(text)).casefold())

def _sound(ch,expected):
    if ch in (FIRST if expected=='a' else SECOND):return True
    try:
        from pypinyin import pinyin, Style
        return expected in pinyin(ch,style=Style.NORMAL,heteronym=True)[0]
    except (ImportError,IndexError,TypeError):return False

def name_count(text):
    """Accept one or two complete names, never arbitrary sentences containing 西."""
    s=compact(text)
    if s in ('axi','axiaxi'):return 2 if s=='axiaxi' else 1
    # English letter C / romanized xi are sometimes returned by mixed-language ASR.
    s=s.replace('asee','阿西').replace('asea','阿西').replace('asi','阿西').replace('axi','阿西').replace('ac','阿西').replace('see','西').replace('xi','西').replace('c','西')
    if len(s) not in (2,4):return 0
    return len(s)//2 if all(_sound(s[i],'a') and _sound(s[i+1],'xi') for i in range(0,len(s),2)) else 0

def fallback_count(text,keyword_hits):
    count=name_count(text)
    # SenseVoice sometimes appends words to the same breath. A complete leading
    # double name is enough; a lone name embedded in a sentence is not.
    if not count:
        s=compact(text)
        for n in range(4,min(12,len(s))+1):
            if name_count(s[:n])==2:
                count=2;break
    return count if count==2 or (count==1 and not keyword_hits) else 0

def strip_name(text):
    s=compact(text)
    for n in (4,2):
        if len(s)>n and name_count(s[:n])==n//2:return s[n:]
    return s

class WakeSequence:
    """One source of truth for the 3-second interval, using captured audio time."""
    def __init__(self,seconds=3.):self.seconds=seconds;self.first=None
    def reset(self):self.first=None
    def hit(self,count,at):
        if count>=2 or (self.first is not None and 0<=at-self.first<=self.seconds):
            self.reset();return 'double'
        self.first=at;return 'single'
