"""Offline conversation backend. Local Ollama plus explicit daily lookups; no cloud AI fallback."""
import json, os, queue, re, threading, time, http.client
from pathlib import Path
from functools import lru_cache
import numpy as np
from quick_reply import reply_for
from daily_lookup import reply as daily_reply, general as web_reply
from voice_style import brighten
from caption_animation import sentences
from playback_sync import audio_cue
from language_policy import LanguageSession, valid_reply, localize, language_tag, strong_detection, explicit_target, confirmation

BASE=Path(__file__).resolve().parent
ASR_NAME='sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17'
# 非量化 fp32：同样的 SenseVoice 架构，中文错字率明显低于 int8（约 9% -> 6%），
# 代价是模型 ~900MB / 内存多一些。存在则优先用，缺失时自动回退 int8。
ASR_FP32_NAME='sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
TTS_NAME='vits-melo-tts-zh_en'
MODELS=('qwen2.5:0.5b','qwen2.5:1.5b')
PERSONA=(BASE/'axi_persona.txt').read_text(encoding='utf-8').strip()
CHAT_PROMPT='用户平时可能叫你阿蜥、阿西或阿C（都是称呼你本人，不是别的角色）。你说到自己时用「我」，也可以自然地说自己的名字（例如「阿蜥来啦」），但不要每句都重复名字，也不要像旁白一样一直第三人称叙述。你是主人的活泼绿蜥蜴桌宠，喜欢美食、旅行和陪伴。直接回答用户刚才的话，不要自说自话、编造事实或重复问题。你可以通过程序的联网检索模块查资料；没有检索结果时不要声称已经查过。没听清或用户只是沉默时不要追问「你想说什么」，轻声应一下或保持安静就好。只用系统指定的会话语言回答，不得根据输入自行切换。每次只说一两句简短自然的口语，不输出角色名、括号动作、Markdown或旁白。'

# 模型爱用第三人称自称（「嗖！阿蜥來啦！」），用户觉得奇怪，统一收成第一人称。
_SELF_OPEN=re.compile(r'^\s*(?:嗖[！!，,\s]*)?(?:阿蜥|阿西)\s*(?:來啦|来啦|在此|登場|登场|報到|报到)[！!。～~，,\s]*')
_SELF_LEAD=re.compile(r'^\s*(?:嗖[！!，,\s]*)?(?:阿蜥|阿西|阿C)\s*[：:]\s*')
_SELF_SUBJECT=re.compile(r'(?:阿蜥|阿西|本蜥)(?=(?:會|会|能|可以|就|來|来|幫|帮|覺得|觉得|認為|认为|最|也|先|現在|现在|已|一定|剛|刚|正|想|要|在|這|这))')
_SELF_TAIL=re.compile(r'[，,、；;]\s*(?:就)?(?:是)?(?:阿蜥|阿西|本蜥|小蜥蜴)\s*[！!。～~]?\s*$')
_SELF_CALLME=re.compile(r'叫我(?:阿蜥|阿西|本蜥)(?:就行|就可以了|都可以|都行)?')

def strip_self_name(text):
    """第三人称自称（阿蜥/阿西）已允许，不再改写；只挡掉「说完只有名字」这类空回复。"""
    t=str(text or '').strip()
    if not t:return t
    if re.fullmatch(r'(?:阿蜥|阿西|阿C|本蜥)\s*[！!。～~]*',t):return ''
    return t

# ASR 在噪声/静音上常见的幻觉词（SenseVoice 尤其爱吐这几句），不能当成用户说话。
_HALLUCINATION=re.compile(r'^(?:谢谢(?:观看|收看|大家)|感谢(?:观看|收看)|請?不吝|请?不吝|字幕(?:由|提供|组)?|明镜|點點欄目|点点栏目|小玲|中文字幕|字幕|訂閱|订阅|點贊|点赞|轉發|转发|打赏|打賞|amara|youtube|subtitle|thank(?:s|you)?forwatching)',re.I)
# 模型把「没内容」答成反问，这类回声不能播出来，直接回待机。
_IDLE_CHATTER=re.compile(r'不能(?:继续|繼續)(?:这个|這個)?对话|請告訴我你(?:想|要)|请告诉我你(?:想|要)|你想(?:说|說|聊)(?:些|点|點)?(?:什么|什麼)|(?:再|重新)(?:说|說|问|問)一次|what would you like to (?:say|talk about)|cannot continue (?:this|the) conversation|say that again',re.I)

def _idle_cfg():
    """待机策略：连续几次没内容就退出聆听，不反复追问。"""
    try:
        c=json.loads((BASE/'config.json').read_text(encoding='utf-8')).get('local_ai',{})
    except Exception:
        c={}
    try:misses=int(c.get('idle_exit_misses',2))
    except Exception:misses=2
    return max(1,min(5,misses)),bool(c.get('idle_say_bye',False))

def meaningful_text(text):
    """是否存在实质内容：过滤空串、单字、叠字和 ASR 幻觉短语。"""
    t=re.sub(r'[^0-9a-zA-Z\u4e00-\u9fff]+','',str(text or ''))
    if len(t)<2:return False
    if _HALLUCINATION.match(t):return False
    if len(set(t))<=1:return False
    return bool(re.search(r'[\u4e00-\u9fffa-zA-Z]',t))

def idle_chatter(reply):
    """模型在空输入上生成的追问式回声。"""
    return bool(_IDLE_CHATTER.search(str(reply or '')))

class LocalError(RuntimeError): pass

def request(path, payload=None, timeout=120):
    # http.client never uses environment proxies or follows redirects.
    conn=http.client.HTTPConnection('127.0.0.1',11434,timeout=timeout)
    try:
        conn.request('POST' if payload is not None else 'GET',path,body=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None,headers={'Content-Type':'application/json'})
        res=conn.getresponse(); raw=res.read(2_000_000)
        if res.status!=200: raise LocalError('本地 Ollama 返回错误，请确认已安装选定模型。')
        return json.loads(raw)
    except (OSError,ValueError,http.client.HTTPException) as e:
        raise LocalError('本地 Ollama 未就绪或响应超时，请启动 Ollama 并检查模型。') from e
    finally: conn.close()

def model_name(cfg):
    value=cfg.get('local_ai',{}).get('model',MODELS[0]); return value if value in MODELS else MODELS[0]

def installed_models():
    return {m.get('name') for m in request('/api/tags',timeout=3).get('models',[])}

def chat(history,text,model=MODELS[0],lookup_settings=None,*,language="zh",language_locale="zh_CN"):
    if model not in MODELS: raise LocalError('仅允许内置本地模型。')
    quick=daily_reply(text,history,lookup_settings,language=language,locale=language_locale)
    if quick is None and language=="zh":quick=reply_for(text)
    if quick and valid_reply(quick,language):
        quick=strip_self_name(localize(quick,language,language_locale)) or quick
        history.extend([{'role':'user','content':text[:500]},{'role':'assistant','content':quick}]);del history[:-6]
        return quick
    instruction='只用中文回答。不要使用日文假名、韩文或整句英文。' if language=='zh' else 'Respond only in natural English. Never switch languages yourself.'
    messages=[{'role':'system','content':CHAT_PROMPT+' '+instruction}]+history[-6:]+[{'role':'user','content':text[:500]}]
    data=request('/api/chat',{'model':model,'messages':messages,'stream':False,'keep_alive':'2m','options':{'num_ctx':1024,'num_predict':64,'num_thread':max(1,min(4,(os.cpu_count() or 2)//2)),'num_gpu':0,'temperature':0.35,'repeat_penalty':1.12}},timeout=45)
    reply=data.get('message',{}).get('content','').strip()
    reply=re.sub(r'^(?:阿蜥|阿西|助手|Assistant)\s*[:：]\s*','',reply)
    reply=re.sub(r'[（(][^）)\n]{1,40}[）)]','',reply).strip()
    reply=''.join(sentences(reply,True)[:2]).strip()
    if not reply: raise LocalError('本地模型没有返回文字，请重试。')
    # Older small models may refuse factual queries with a generic internet disclaimer.
    # Route that specific refusal to real search, not back into the same model.
    if re.search(r'(?:無法|无法|不能|沒有能力|没有能力|不具備|不具备|無權|无权).{0,24}(?:互聯網|互联网|網路|网络|上網|上网|實時|实时|即時|即时|查詢|查询)|(?:cannot|can not|can.t|unable to|no access to).{0,45}(?:internet|web|real.time|live data)',reply,re.I) and not re.search(r'你能上[網网]|你[會会]上[網网]|你可以上[網网]|can you (?:browse|access the internet)',text,re.I):
        reply=web_reply(text,lookup_settings or {},language,language_locale)
    if not valid_reply(reply,language):
        # Fail closed: never synthesize an unexpected language.
        reply='抱歉，我刚才没说清楚，你再问一次好吗？' if language=='zh' else 'Sorry, could you ask me that again?'
    reply=localize(reply,language,language_locale)
    reply=strip_self_name(reply) or ('我是你的桌面小伙伴呀。' if language=='zh' else 'I am your desktop buddy.')
    history.extend([{'role':'user','content':text[:500]},{'role':'assistant','content':reply}]); del history[:-6]
    return reply

def _asr_pref():
    """从 config.json 读取用户偏好（auto=优先高精度 / int8=省内存）。"""
    try:
        return json.loads((BASE/'config.json').read_text(encoding='utf-8')).get('local_ai',{}).get('asr_model','auto')
    except Exception:
        return 'auto'

def _asr_choice(cfg=None):
    """返回 (目录, 模型文件名, 标识)；fp32 优先，缺失/加载失败回退 int8。"""
    pref=(cfg or {}).get('local_ai',{}).get('asr_model',_asr_pref()) if isinstance(cfg,dict) else _asr_pref()
    fp=BASE/'models'/ASR_FP32_NAME
    int8=BASE/'models'/ASR_NAME
    fp_ok=all((fp/n).is_file() for n in ('model.onnx','tokens.txt'))
    i8_ok=all((int8/n).is_file() for n in ('model.int8.onnx','tokens.txt'))
    if pref=='int8' and i8_ok:return int8,'model.int8.onnx','int8'
    if pref!='int8' and fp_ok:return fp,'model.onnx','fp32'
    if i8_ok:return int8,'model.int8.onnx','int8'
    raise LocalError('缺少本地语音识别模型，请退出后运行新版启动脚本。')

def asr_label():
    try:return _asr_choice()[2]
    except Exception:return 'none'

@lru_cache(maxsize=4)
def recognizer(language="zh",_variant='auto',_fallback=False):
    import sherpa_onnx as so
    p,model_file,label=_asr_choice() if _variant=='auto' else (BASE/'models'/(ASR_FP32_NAME if _variant=='fp32' else ASR_NAME),('model.onnx' if _variant=='fp32' else 'model.int8.onnx'),_variant)
    if not (p/model_file).is_file():
        if not _fallback:raise LocalError('缺少本地语音识别模型，请退出后运行新版启动脚本。')
        p=BASE/'models'/ASR_NAME;model_file='model.int8.onnx';label='int8'
    try:
        return so.OfflineRecognizer.from_sense_voice(model=str(p/model_file),tokens=str(p/'tokens.txt'),language=language,use_itn=True,num_threads=2,provider='cpu')
    except Exception as e:
        if not _fallback and label=='fp32':
            # 非量化模型加载失败（例如内存不足）时静默回退，保证可用性。
            q=BASE/'models'/ASR_NAME
            if all((q/n).is_file() for n in ('model.int8.onnx','tokens.txt')):
                return recognizer(language,'int8',True)
        raise LocalError('本地语音识别模型加载失败（'+type(e).__name__+'），请检查安装。') from e

@lru_cache(maxsize=1)
def synthesizer():
    import sherpa_onnx as so
    p=BASE/'models'/TTS_NAME
    if not all((p/n).is_file() for n in ('model.onnx','tokens.txt','lexicon.txt')):raise LocalError('缺少本地语音合成模型，请退出后运行新版启动脚本。')
    fsts=','.join(str(p/n) for n in ('phone.fst','date.fst','number.fst','new_heteronym.fst') if (p/n).is_file())
    vits=so.OfflineTtsVitsModelConfig(model=str(p/'model.onnx'),lexicon=str(p/'lexicon.txt'),tokens=str(p/'tokens.txt'),dict_dir=str(p/'dict') if (p/'dict').is_dir() else '')
    cfg=so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(vits=vits,num_threads=2,provider='cpu'),rule_fsts=fsts,max_num_sentences=1)
    if not cfg.validate(): raise LocalError('本地音色模型配置无效，请重新运行安装脚本。')
    return so.OfflineTts(cfg)

def condition_audio(audio,rate=16000):
    """录音预处理：去直流 + 高通去低频噪声 + 峰值归一化 + 首尾静音裁剪。
    麦克风音量偏小是SenseVoice识别变差的首要原因，统一归一到 0.9 峰值。"""
    import math
    from scipy.signal import resample_poly, butter, sosfiltfilt
    a=np.asarray(audio,dtype=np.float32)
    if rate!=16000:
        d=math.gcd(rate,16000); a=resample_poly(a,16000//d,rate//d).astype(np.float32)
    if a.size<800:return a
    # 80Hz 高通：去掉直流偏移、空调/电流/桌面震动等低频噪声（人声基频 >80Hz）。
    sos=butter(4,80,'highpass',fs=16000,output='sos')
    try:a=sosfiltfilt(sos,a).astype(np.float32)
    except Exception:pass
    peak=float(np.max(np.abs(a))) if a.size else 0.
    if peak<=1e-6:return a
    if peak<0.95:a=a*(0.9/peak)          # 无论说得多小声，都拉到统一幅度
    # 首尾静音裁剪：保留核心话段，减少静音引入的幻觉文本。
    win=320                              # 20ms
    frames=[float(np.sqrt(np.mean(a[i:i+win]**2))) for i in range(0,len(a)-win+1,win)]
    gate=max(0.008,max(frames)*0.10) if frames else 0.
    idx=[i for i,v in enumerate(frames) if v>=gate]
    if idx:
        lo=max(0,(idx[0]*win)-320);hi=min(len(a),(idx[-1]+1)*win+320)
        if hi-lo>=1600:a=a[lo:hi]
    return np.clip(a,-1.,1.).astype(np.float32)

def transcribe(audio,rate,language="zh",with_language=False,variant='auto'):
    a=condition_audio(audio,rate)
    r=recognizer(language,variant); s=r.create_stream(); s.accept_waveform(16000,a); r.decode_stream(s)
    raw=s.result.text
    tag=language_tag(getattr(s.result,'lang',''))
    if not tag:
        m=re.search(r'<\|(zh|en|ja|ko|yue)\|>',raw);tag=m.group(1) if m else ''
    text=re.sub(r'<\|[^|]*\|>','',raw).strip()
    return (text,tag) if with_language else text

def capture(stop,wait=15,max_phrase=12,threshold=.006):
    """Energy endpoint, pre-roll, bounded memory; mic closed during inference/playback.
    门控：噪声底用中位数估计，门限 = max(配置下限, 噪声*3)，低音量说话仍灵敏；
    连续 2 块超门限才起音，避免单个键盘/咳嗽声被当语音。"""
    import sounddevice as sd
    from collections import deque
    try: sd.check_input_settings(channels=1,dtype='float32',samplerate=16000); rate=16000
    except Exception: rate=int(sd.query_devices(kind='input')['default_samplerate'])
    q=queue.Queue(maxsize=40); pre=deque(maxlen=9); chunks=[]; onset=None; last=None; quiet=deque(maxlen=60); loud_blocks=0
    def callback(data,frames,timing,status):
        try:q.put_nowait(data[:,0].copy())
        except queue.Full: pass
    start=time.monotonic(); floor=max(.002,float(threshold))
    with sd.InputStream(samplerate=rate,channels=1,dtype='float32',blocksize=int(rate*.05),callback=callback):
        while not stop.is_set():
            now=time.monotonic()
            if onset is None and now-start>=wait: break
            if onset is not None and (now-onset>=max_phrase or now-last>=.70): break
            try: x=q.get(timeout=.1)
            except queue.Empty: continue
            rms=float(np.sqrt(np.mean(x*x)))
            noise=float(np.median(quiet)) if len(quiet)>=8 else 0.
            gate=max(floor,noise*3.0)
            loud=rms>=gate
            if onset is None:
                pre.append(x)
                if not loud:quiet.append(rms);loud_blocks=0
                else:loud_blocks+=1
                if loud_blocks>=2: onset=last=now;chunks.extend(pre)
            else:
                chunks.append(x)
                if loud:last=now
    if stop.is_set() or onset is None:return None,rate
    return np.concatenate(chunks),rate

@lru_cache(maxsize=24)
def short_audio(text):
    audio=synthesizer().generate(text=localize(text,"zh","zh_CN"),sid=0,speed=1.06)
    return brighten(audio.samples,int(audio.sample_rate)),int(audio.sample_rate)

def _play_segment(text,samples,rate,stop,events):
    """Schedule the cue at the actual DAC time, not inference or write time."""
    import sounddevice as sd
    from scipy.signal import resample_poly
    import math
    if stop.is_set():return
    if not len(samples):raise LocalError('本地语音合成没有返回音频，请检查语音模型。')
    try:sd.check_output_settings(channels=1,dtype='float32',samplerate=rate)
    except Exception:
        dest=int(sd.query_devices(kind='output')['default_samplerate']);d=math.gcd(rate,dest);samples=resample_poly(samples,dest//d,rate//d).astype(np.float32);rate=dest
    # Compute the envelope outside the real-time callback.
    cue=audio_cue(text,samples,rate,0.)
    from dataclasses import replace
    finished=threading.Event();pos=0;started=False
    def callback(outdata,frames,timing,status):
        nonlocal pos,started
        outdata.fill(0)
        if stop.is_set():raise sd.CallbackAbort
        n=min(frames,len(samples)-pos)
        if n:
            if not started:
                delay=max(0.,float(timing.outputBufferDacTime-timing.currentTime))
                events.put(('speech_start',replace(cue,start=time.monotonic()+delay)));started=True
            outdata[:n,0]=samples[pos:pos+n];pos+=n
        if pos>=len(samples):raise sd.CallbackStop
    try:
        with sd.OutputStream(samplerate=rate,channels=1,dtype='float32',blocksize=0,latency='low',callback=callback,finished_callback=finished.set) as stream:
            deadline=time.monotonic()+cue.duration+15.
            while not finished.wait(.025):
                if stop.is_set():stream.abort();break
                if time.monotonic()>deadline:stream.abort();raise LocalError('本地语音播放超时，请检查扬声器。')
    finally:
        if started:events.put(('speech_end',stop.is_set() or not finished.is_set()))

def speak(text,stop,events):
    # Each displayed sentence is exactly the sentence sent to the synthesizer.
    for segment in sentences(text,True):
        if stop.is_set():return
        if len(segment)<=32:samples,rate=short_audio(segment)
        else:
            audio=synthesizer().generate(text=localize(segment,"zh","zh_CN"),sid=0,speed=1.06)
            rate=int(audio.sample_rate);samples=brighten(audio.samples,rate)
        _play_segment(segment,samples,rate,stop,events)

def live_run(key,persona,voice,seconds,stop,events,*,model=MODELS[0],idle_seconds=20,greeting='我在呀！',threshold=.006,lookup_settings=None,language_locale='zh_CN',action_callback=None,intent_callback=None,accept_short=None):
    def emit(k,v):events.put((k,v))
    history=[]
    lookup_settings=dict(lookup_settings or {})
    lookup_settings["sources_callback"]=lambda hits:emit("web_sources",hits)
    lookup_settings["sources_clear"]=lambda:emit("web_clear",None)
    policy=LanguageSession(language_locale)
    idle_misses,idle_bye=_idle_cfg()
    misses=0
    try:
        emit('status','正在准备本地 AI…')
        emit('status','正在加载本地语音合成模型…');synthesizer()
        if stop.is_set():return
        emit('status','正在播放本地招呼…');speak(greeting,stop,events)
        if stop.is_set():return
        emit('status','正在加载本地语音识别模型…');recognizer(policy.active);deadline=time.monotonic()+seconds
        while not stop.is_set() and time.monotonic()<deadline:
            emit('status','正在聆听…')
            audio,rate=capture(stop,wait=min(idle_seconds,max(.1,deadline-time.monotonic())),threshold=threshold)
            if stop.is_set():break
            # 这一轮没人说话：静默待机，不追问。
            if audio is None:
                emit('status','我先待機，需要時叫我。');break
            emit('status','正在识别…')
            # Auto mode is evidence only. Weak/missing language hints are decoded
            # again with the active language; never let a hint choose reply/TTS.
            probe=transcribe(audio,rate,language='auto',with_language=True)
            text,detected=probe if isinstance(probe,tuple) else (probe,policy.active)
            if detected!=policy.active and not (explicit_target(text) or (policy.pending and confirmation(text) is not None) or strong_detection(text,detected)):
                text=transcribe(audio,rate,language=policy.active);detected=policy.active
            elif detected not in ('zh','en','ja','ko','yue'):
                text=transcribe(audio,rate,language=policy.active);detected=policy.active
            # 響鈴/取消確認等場景允許「對」「不」這類單字短答（正常對話仍舊過濾）。
            short_ok=False
            if text and accept_short is not None:
                try:short_ok=bool(accept_short(text))
                except Exception:short_ok=False
            if not text or (not meaningful_text(text) and not short_ok):
                # 噪声/语气词/ASR 幻觉：不当成用户说话，也不追问。
                misses+=1
                if misses>=idle_misses:
                    emit('status','我先待機，需要時叫我。');break
                emit('status','正在聆听…');continue
            misses=0
            if stop.is_set():break
            # 退下类指令：通知界面隐藏到后台并关闭监听，然后结束本轮对话。
            _bare=text.strip('。！!，, . ，！!~～').lower()
            if _bare in ('退下','拜拜','再见','关闭','关掉','下去吧','退下吧','结束对话','停止对话','关闭对话','再見','關閉','結束對話','bye','goodbye','end conversation','stop conversation'):
                emit('dismiss',text)
                break
            emit('reply_clear',None);emit('line',('你',text))
            # 闹钟等确定性意图先于 LLM：命中就直接用一句口语确认并结束本轮。
            if intent_callback is not None:
                try:intent_reply=intent_callback(text)
                except Exception:intent_reply=None
                if intent_reply:
                    if stop.is_set():break
                    emit('reply_clear',None);emit('line',('我',intent_reply))
                    speak(intent_reply,stop,events);continue
            # 本机操作（打开网页/程序）先于 AI 回答执行，避免答非所问。
            if action_callback is not None:
                try:action_result=action_callback(text)
                except Exception:action_result=None
                if action_result:
                    ok,message=action_result
                    emit('voice_action',(bool(ok),str(message or ''),text))
                    if message:continue
            emit('status','正在處理問題…')
            previous=policy.active
            reply=policy.handle(text,detected)
            if policy.active!=previous:history.clear()
            if reply is None:
                try:reply=chat(history,text,model,lookup_settings,language=policy.active,language_locale=policy.locale)
                except LocalError:
                    reply=policy.phrase('这个我还不太懂呀，换个话题陪我玩吧！','I am not sure about that. Can we talk about something else?')
            emit('language', (policy.active,policy.pending))
            if stop.is_set():break
            # 模型在空内容上爱反问「你想说什么」：不播，直接回待机。
            if idle_chatter(reply):
                if idle_bye:speak('嗯，我先待著，需要時叫我。',stop,events)
                emit('status','我先待機，需要時叫我。');break
            emit('status','正在回答…');speak(reply,stop,events)
    except LocalError as e:emit('error',str(e))
    except Exception as e:
        if type(e).__name__=='PortAudioError':emit('error','本地音频设备无法打开，请检查默认麦克风、扬声器和权限。')
        elif isinstance(e,ImportError):emit('error','本地语音依赖缺失，请退出并运行新版启动脚本。')
        else:emit('error','本地语音失败：'+type(e).__name__+'；请检查模型及麦克风/扬声器。')
    finally:
        emit('level',0.)
        # Keep speech engines warm between sessions; no LLM is loaded by quick replies.
