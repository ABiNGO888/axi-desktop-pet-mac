"""Keyless public search adapters. Only the current query is transmitted."""
import re, html, urllib.parse, xml.etree.ElementTree as ET
from html.parser import HTMLParser
from dataclasses import dataclass

@dataclass(frozen=True)
class Hit:
    title:str
    snippet:str
    url:str

class SearchUnavailable(RuntimeError): pass

def clean(s):return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]*>','',s or ''))).strip()

def safe_url(s):
    s=html.unescape(s or '')
    if s.startswith('//'):s='https:'+s
    try:p=urllib.parse.urlsplit(s)
    except ValueError:return ''
    if p.hostname in ('duckduckgo.com','html.duckduckgo.com') and p.path.startswith('/l/'):
        s=urllib.parse.parse_qs(p.query).get('uddg',[''])[0];p=urllib.parse.urlsplit(s)
    if p.scheme in ('https','http') and p.hostname and not p.username and not p.password:return s
    return ''

class DDG(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.hits=[];self.current=None;self.part=None;self.tag=None;self.buf=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);classes=a.get('class','').split()
        if 'result__a' in classes:
            if self.current:self.finish_hit()
            self.current=['','',safe_url(a.get('href',''))];self.part=0;self.tag=tag;self.buf=[]
        elif 'result__snippet' in classes and self.current:
            self.part=1;self.tag=tag;self.buf=[]
    def handle_data(self,data):
        if self.part is not None:self.buf.append(data)
    def handle_endtag(self,tag):
        if self.part is not None and tag==self.tag:
            self.current[self.part]=clean(''.join(self.buf));self.part=None
            if self.current[1]:self.finish_hit()
    def finish_hit(self):
        if self.current and self.current[0] and self.current[2]:self.hits.append(Hit(*self.current))
        self.current=None;self.part=None

def ddg(fetch,query,locale):
    p=DDG();p.feed(fetch('https://html.duckduckgo.com/html/',{'q':query,'kl':'tw-tzh' if locale.endswith(('TW','HK')) else 'cn-zh' if locale.lower().startswith('zh') else 'us-en'}).decode('utf-8','replace'));p.finish_hit();return p.hits

def bing(fetch,query,locale):
    root=ET.fromstring(fetch('https://www.bing.com/search',{'q':query,'format':'rss','setlang':locale.replace('_','-')}));out=[]
    if root.tag!='rss':raise ValueError('invalid RSS')
    for i in root.findall('./channel/item'):
        url=safe_url(i.findtext('link',''));title=clean(i.findtext('title',''));snippet=clean(i.findtext('description',''))
        if url and title:out.append(Hit(title,snippet,url))
    return out

def search(fetch,query,locale='zh_CN'):
    for provider in (ddg,bing):
        try:
            hits=provider(fetch,query[:200],locale)
            if hits:return hits[:4]
        except (OSError,ValueError,ET.ParseError,UnicodeError):pass
    raise SearchUnavailable('public search unavailable or no results')

PREFIX=r'^(?:請|请|幫我|帮我|麻煩你|麻烦你|可以|能不能|你可以|please\s+|can you\s+)*\s*(?:[上聯联][網网](?:查[詢询]?|搜[尋寻索]?)|[網网][上路](?:查[詢询]?|搜[尋寻索]?)|搜[尋寻索](?:一下)?|查(?:一下|查|[詢询]|資料|资料)|查(?=.{1,})|search(?:\s+the\s+web)?(?:\s+for)?\b|look\s+up\b|find\s+online\b)\s*'
FRESH=r'現價|现价|實時|实时|今天|明天|最新|近期|最近|現在|现在|目前|今日|今天|即時|即时|現任|现任|股價|股价|匯率|汇率|比分|票價|票价|營業時間|营业时间|今年|\blatest\b|\bcurrent\b|\btoday\b|\bright now\b|\bthis year\b|\bexchange rate\b|\bstock price\b'

def query_for(text):
    # Preserve spaces in English, strip punctuation and leading wake name only.
    s=re.sub(r'^(?:阿[西蜥希溪熙Cc]|AXI)[，,：:\s]*','',text.strip(),flags=re.I).strip('？?。！! ')
    m=re.match(PREFIX,s,re.I)
    if m:return s[m.end():].strip() or s
    if re.search(FRESH,s,re.I) and (re.search(r'什[么麼]|多少|[誰谁]|哪|如何|怎[么麼]|是[否不]|[嗎吗]|[幾几]|[有没]有|[?？]|\b(?:who|what|when|where|how|is|are|price|score)\b',s,re.I) or re.search(r'股[價价]|[匯汇]率|比分|最新|latest',s,re.I)):
        return s
    return None
