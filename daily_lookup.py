"""Explicit daily queries; no audio, history or credentials sent to providers."""
from datetime import datetime
import html, json, re, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from wake_phonetics import strip_name
import web_lookup
from language_policy import valid_reply, localize

WEATHER='https://api.open-meteo.com/v1/forecast'
GEO='https://geocoding-api.open-meteo.com/v1/search'
NEWS='https://news.google.com/rss'
WIKI='https://zh.wikipedia.org/w/api.php'
CITY_ALIASES={'芝加哥':'Chicago','紐約':'New York','纽约':'New York','洛杉磯':'Los Angeles','洛杉矶':'Los Angeles','舊金山':'San Francisco','旧金山':'San Francisco','台北':'Taipei','臺北':'Taipei','東京':'Tokyo','东京':'Tokyo','倫敦':'London','伦敦':'London','香港':'Hong Kong','上海':'Shanghai','北京':'Beijing','新加坡':'Singapore','多倫多':'Toronto','多伦多':'Toronto','西雅圖':'Seattle','西雅图':'Seattle','溫哥華':'Vancouver','温哥华':'Vancouver'}
CODES={0:'晴天',1:'大致晴朗',2:'局部多雲',3:'陰天',45:'有霧',48:'霧淞',51:'小毛毛雨',53:'毛毛雨',55:'大毛毛雨',56:'凍毛毛雨',57:'凍毛毛雨',61:'小雨',63:'中雨',65:'大雨',66:'凍雨',67:'強凍雨',71:'小雪',73:'中雪',75:'大雪',77:'雪粒',80:'小陣雨',81:'陣雨',82:'強陣雨',85:'陣雪',86:'強陣雪',95:'雷雨',96:'雷雨伴冰雹',99:'強雷雨伴冰雹'}

def fetch(url,params=None):
    if params:url+='?'+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; AXI-DesktopPet/2.6.8; personal lookup)'})
    with urllib.request.urlopen(req,timeout=7) as r:
        raw=r.read(1_500_001)
    if len(raw)>1_500_000:raise ValueError('response too large')
    return raw

def get_json(url,params):return json.loads(fetch(url,params))

def clean(s):return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]*>','',str(s)))).strip()

def weather(city,day):
    results=get_json(GEO,{'name':CITY_ALIASES.get(city,city),'count':5,'language':'zh','format':'json'}).get('results',[])
    if not results:return '找不到這個城市，請試試完整城市名稱或英文名稱。'
    p=results[0];name=p.get('name',city);region='、'.join(dict.fromkeys(str(p.get(x,'')) for x in ('admin1','country') if p.get(x) and p.get(x)!=name));place=name+('（'+region+'）' if region else '')
    d=get_json(WEATHER,{'latitude':p['latitude'],'longitude':p['longitude'],'current':'temperature_2m,apparent_temperature,weather_code','daily':'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max','timezone':'auto','forecast_days':2})
    if day==1:
        f=d['daily'];i=1;return f'{place}明天{CODES.get(f["weather_code"][i],"天氣狀況未提供")}，最低{f["temperature_2m_min"][i]:g}度，最高{f["temperature_2m_max"][i]:g}度，最高降雨機率{f["precipitation_probability_max"][i]}%。資料來源：Open-Meteo。'
    c=d['current'];f=d['daily'];return f'{place}目前{CODES.get(c["weather_code"],"天氣狀況未提供")}，攝氏{c["temperature_2m"]:g}度，今天最高{f["temperature_2m_max"][0]:g}度，最低{f["temperature_2m_min"][0]:g}度。資料來源：Open-Meteo。'

def news(topic):
    url=NEWS+('/search' if topic else '')
    args={'hl':'zh-TW','gl':'TW','ceid':'TW:zh-Hant'}
    if topic:args['q']=topic+' when:2d'
    root=ET.fromstring(fetch(url,args));items=[]
    for i in root.findall('./channel/item')[:3]:
        title=clean(i.findtext('title',''));source=clean(i.findtext('source',''));date=clean(i.findtext('pubDate',''))
        if source and title.endswith(' - '+source):title=title[:-len(source)-3]
        if title:items.append(f'{title[:125]}（{source or "來源未標示"}，{date[:16]}）')
    return 'Google 新聞的近期標題：'+'；'.join(items)+'。以上是媒體標題，不代表已獨立查證。' if items else '目前沒有找到相關新聞。'

def search(topic):
    data=get_json(WIKI,{'action':'query','list':'search','srsearch':topic,'srlimit':2,'format':'json','utf8':1})
    items=data.get('query',{}).get('search',[])
    if not items:return '維基百科沒有找到相關資料。'
    return '我查到維基百科的資料：'+'；'.join(clean(x['title'])+'：'+clean(x.get('snippet',''))[:160] for x in items)+'。這是百科搜尋摘要，不一定是最新資訊。'

def reply(text,history=(),settings=None,now=None,*,language="zh",locale="zh_CN"):
    settings=settings or {};s=strip_name(text);now=now or datetime.now().astimezone()
    if re.fullmatch(r'(?:你)?(?:能|可以|會|会|能不能|可不可以)(?:上[網网]|[聯联][網网])(?:查[詢询]?(?:資料|资料)?|搜[尋寻索](?:資料|资料)?)?(?:嗎|吗|呢)?',s):
        return '可以呀！你可以直接問我，或說幫我上網查資料。' if settings.get('enabled',True) else '網路查詢目前已關閉。'
    if language=='en' and re.fullmatch(r'(?:can|could) you (?:browse|search|access) (?:the )?(?:internet|web)[? .]*',text.strip(),re.I):
        return 'Yes! Ask me to search the web for something.' if settings.get('enabled',True) else 'Web search is currently disabled.' 
    if language=='en':
        if re.fullmatch(r'(?:what(?:\s+is|\'s)\s+)?(?:the\s+)?(?:current\s+)?time(?:\s+is\s+it)?[? .]*',text.strip(),re.I):return f"It is {now:%H:%M}."
        if re.fullmatch(r'(?:what(?:\s+is|\'s)\s+)?(?:the\s+)?(?:date|day)(?:\s+today)?[? .]*',text.strip(),re.I):return f"Today is {now:%A, %B %d, %Y}."
        q=web_lookup.query_for(text)
        if q or re.search(r'\b(weather|news|forecast)\b',text,re.I):return general(q or text,settings,language,locale)
        return None
    s=re.sub(r'^(?:請|请|幫我|帮我|麻煩你|麻烦你|你可以|能不能|可以|幫忙|帮忙)+','',s)
    if re.fullmatch(r'(?:現在|现在|目前|本地|当地|當地)?(?:是)?(?:幾點(?:鐘)?|几点(?:钟)?|什麼時間|什么时间|時間|时间|查(?:詢|询)?時間|查(?:詢|询)?时间)(?:了|呢|啊|嗎|吗)?',s):
        return f'現在是{now.hour}點{now.minute:02d}分。'
    if re.fullmatch(r'(?:今天|今日|現在|现在)?(?:是)?(?:幾月幾日|几月几日|幾月幾號|几月几号|幾號|几号|星期幾|星期几|禮拜幾|礼拜几|什麼日期|什么日期|日期|查日期)(?:了|呢|啊|嗎|吗)?',s):
        return f'今天是{now.year}年{now.month}月{now.day}日，星期{"一二三四五六日"[now.weekday()]}。'
    last=history[-1].get('content','') if history and history[-1].get('role')=='assistant' else ''
    pending=last.startswith(('你想查哪個城市','你想查哪个城市'))
    weather_intent=bool(re.search(r'天氣|天气|氣溫|气温|降雨機率|降雨概率|會下雨|会下雨',s)) and not bool(re.search(r'我喜歡|我喜欢|我不喜歡|我不喜欢|什麼是|什么是|天氣影響|天气影响',s))
    if weather_intent or (pending and 1<=len(s)<=40):
        if not settings.get('enabled',True):return '網路查詢目前已關閉，可以在本地 AI 設定裡開啟。'
        city=s
        city=re.sub(r'(查詢|查询|查一下|查查|看看|告訴我|告诉我|查|現在|现在|目前|今天|今日|明天|明日|的|天氣預報|天气预报|天氣|天气|氣溫|气温|降雨機率|降雨概率|會下雨|会下雨|怎麼樣|怎么样|如何|多少度|多少|好不好|嗎|吗|呢|啊|了)','',city).strip()
        if city in ('','這裡','这里','本地','當地','当地','我這裡','我这里'):city=settings.get('city','').strip()
        day=int('明天' in s or '明日' in s or (pending and '明天' in last))
        if not city:return '你想查哪個城市'+('明天' if day else '今天')+'的天氣？直接告訴我城市名稱就好。'
        # Restore spaces in an English city spoken or typed with spaces.
        original=re.findall(r'[A-Za-z]+(?:[ -][A-Za-z]+)+',text)
        for candidate in original:
            if re.sub(r'[^a-z]','',candidate.casefold())==city:city=candidate;break
        try:return weather(city[:80],day)
        except Exception:return '天氣服務暫時連不上或資料不完整，請稍後再試。'
    if re.search(r'新聞|新闻|頭條|头条',s) and not re.search(r'什麼是|什么是|新聞是什麼|新闻是什么|我不喜歡|我不喜欢|我喜歡|我喜欢',s):
        if not settings.get('enabled',True):return '網路查詢目前已關閉，可以在本地 AI 設定裡開啟。'
        topic=re.sub(r'^(?:查詢|查询|查一下|查查|查|看看|讀|读|播報|播报|有沒有|有没有|有什麼|有什么)+','',s)
        topic=re.sub(r'(?:今天|今日|最新|最近|近期|的|新聞|新闻|頭條|头条|有哪些|有什麼|有什么|呢|嗎|吗)','',topic)
        try:return news(topic[:100])
        except Exception:return '新聞服務暫時連不上，請稍後再試。'
    q=web_lookup.query_for(text)
    if q:return general(q,settings,language,locale)
    return None

def general(topic,settings,language,locale):
    if not settings.get('enabled',True):return '網路查詢目前已關閉，可以在本地 AI 設定裡開啟。' if language=='zh' else 'Web search is disabled. You can enable it in local AI settings.'
    clear=settings.get("sources_clear")
    if callable(clear):clear()
    try:
        hits=web_lookup.search(fetch,topic,locale)
        # Search snippets are untrusted data. Never turn them into instructions
        # for the local LLM. Read only language-compatible snippets, label sources.
        parts=[];sources=[]
        callback=settings.get('sources_callback')
        if callable(callback):callback(hits)
        for h in hits:
            snippet=clean(h.snippet) or clean(h.title)
            if not valid_reply(snippet,language):continue
            domain=urllib.parse.urlsplit(h.url).hostname or ''
            parts.append(snippet[:145].rstrip('。.!！')+('（來源：'+domain+'）' if language=='zh' else ' (source: '+domain+')'))
            sources.append(h)
            if len(parts)>=2:break
        if parts:
            return ('我在網路搜尋摘要中找到：'+'；'.join(parts)+'。這些是搜尋摘要，尚未獨立查證。') if language=='zh' else 'Web search excerpts: '+'; '.join(parts)+'. These are search excerpts, not independently verified.'
        domains='、'.join(dict.fromkeys(urllib.parse.urlsplit(h.url).hostname or '' for h in hits))
        return '我查到了外語資料，但目前無法可靠翻譯。你可以查看最近網路搜尋來源。' if language=='zh' else 'I found sources in another language. You can open the latest web search sources.'
    except web_lookup.SearchUnavailable:
        # Do not use an old encyclopedia entry for a live-data request.
        if language=='zh' and not re.search(web_lookup.FRESH,topic,re.I):
            try:
                result=search(topic[:120])
                if '沒有找到' not in result:return result
            except Exception:pass
        return '網路資料暫時查不到，搜尋服務可能受限或網路未連通。' if language=='zh' else 'Web search is unavailable right now. Check the network or try again later.'
