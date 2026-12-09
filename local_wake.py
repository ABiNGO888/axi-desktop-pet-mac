"""Opt-in, offline keyword spotting. No network, audio file or credential access."""
import queue
import threading
import time
import tempfile
import itertools
from pathlib import Path
from collections import deque
from wake_phonetics import fallback_count, WakeSequence

MODEL_NAME='sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01'
STEM='epoch-12-avg-2-chunk-16-left-64'
SINGLE='ā x ī'
DOUBLE=SINGLE+' '+SINGLE

def model_files(root):
    root=Path(root)
    tokens=root/'tokens.txt'
    for suffix in ('.int8.onnx','.onnx'):
        paths=[root/(part+'-'+STEM+suffix) for part in ('encoder','decoder','joiner')]
        if tokens.is_file() and all(p.is_file() for p in paths):
            symbols={line.split()[0] for line in tokens.read_text(encoding='utf-8-sig').splitlines() if line.strip()}
            if not set(SINGLE.split())<=symbols:raise ValueError('模型词表不匹配')
            return tokens,*paths
    raise FileNotFoundError('缺少离线唤醒模型，请重新运行启动脚本')

def keyword_variants(symbols):
    names=[SINGLE]
    for a,i in itertools.product(('ā','á','ǎ','à','a'),('ī','í','ǐ','ì','i')):
        name=f'{a} x {i}'
        if name!=SINGLE and set(name.split())<=symbols:names.append(name)
    # A canonical pair and mixed-tone pairs; two noncanonical hits also
    # wake through the independent single stream (avoids a quadratic KWS graph).
    pairs=[DOUBLE]
    for name in names[1:]:pairs.extend((name+' '+name,SINGLE+' '+name,name+' '+SINGLE))
    return {'single.txt':[n+' @阿西' for n in names], 'double.txt':[n+' @阿西阿西' for n in pairs]}

class LocalWake:
    def __init__(self,root,threshold=.16,seconds=3.,energy_floor=.0025):
        self.root=Path(root);self.threshold=max(.10,min(.85,float(threshold)))
        self.seconds=max(1.,min(10.,float(seconds)));self.energy_floor=max(.0005,min(.02,float(energy_floor)))
        self.events=queue.Queue(maxsize=32);self.stop=threading.Event();self.thread=None
        self.status="未启动";self.level=0.;self.peak=0.;self.last_hit="无";self.device_name="未知";self._spotters=None;self.diagnostic="尚未识别";self.fallback_status="未加载";self.last_source="无"
    def _emit(self,kind,value):
        try:self.events.put_nowait((kind,value))
        except queue.Full:pass
    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop.clear();self.clear();self.status="正在加载模型";self.level=0.;self.peak=0.
        self.diagnostic="等待语音";self.fallback_status="加载中"
        self.thread=threading.Thread(target=self._run,daemon=True,name='axi-offline-wake');self.thread.start()
    def clear(self):
        while True:
            try:self.events.get_nowait()
            except queue.Empty:return
    def pause(self,timeout=2.):
        self.stop.set()
        if self.thread:self.thread.join(timeout)
        if self.thread and self.thread.is_alive():
            self.status="正在释放麦克风";return False
        self.clear();self.level=0.;self.status="已暂停"
        return True
    def _run(self):
        try:
            tokens,enc,dec,joi=model_files(self.root)
            import sherpa_onnx as so
            import sounddevice as sd
            import numpy as np
            # Some Windows devices reject 16 kHz. Sherpa accepts the actual input rate.
            try:
                sd.check_input_settings(channels=1,dtype="float32",samplerate=16000)
                rate=16000
            except Exception:
                rate=int(sd.query_devices(kind="input")["default_samplerate"])
                sd.check_input_settings(channels=1,dtype="float32",samplerate=rate)
            # Separate streams prevent a short detection from swallowing the second syllable.
            def make(keyword, directory):
                return so.KeywordSpotter(tokens=str(tokens),encoder=str(enc),decoder=str(dec),joiner=str(joi),keywords_file=str(directory/keyword),num_threads=1,provider='cpu',keywords_threshold=self.threshold,num_trailing_blanks=1,max_active_paths=16)
            if self._spotters is None:
                # Add tone variants only if the installed model actually has those tokens.
                symbols={line.split()[0] for line in tokens.read_text(encoding='utf-8-sig').splitlines() if line.strip()}
                with tempfile.TemporaryDirectory(prefix='axi-kws-') as tmp:
                    directory=Path(tmp)
                    for filename,lines in keyword_variants(symbols).items():
                        (directory/filename).write_text('\n'.join(lines)+'\n',encoding='utf-8')
                    self._spotters=(make('single.txt',directory),make('double.txt',directory))
            singles,doubles=self._spotters;ss=singles.create_stream();ds=doubles.create_stream()
            # ASR is a supplemental path, never a prerequisite for KWS.
            fallback=None
            try:
                from local_ai import recognizer, transcribe
                self.status='正在加载本地同音识别模型';recognizer("zh");fallback=transcribe
                self.fallback_status='可用'
            except Exception as e:
                self.fallback_status='不可用：'+type(e).__name__
            audio=queue.Queue(maxsize=150);overflow=threading.Event()
            def callback(indata,frames,timing,status):
                if self.stop.is_set():return
                chunk=indata[:,0].copy()
                self.level=float(np.sqrt(np.mean(chunk*chunk)))
                self.peak=max(self.peak,self.level)
                try:audio.put_nowait((time.monotonic(),chunk))
                except queue.Full:overflow.set()
            if self.stop.is_set():return
            with sd.InputStream(samplerate=rate,channels=1,dtype='float32',blocksize=max(1,int(rate*.04)),callback=callback):
                self.device_name=str(sd.query_devices(kind="input").get("name","默认麦克风"))
                self.status="监听中（离线）";self._emit('ready',None)
                sequence=WakeSequence(self.seconds);last_audio=time.monotonic()
                pre=deque(maxlen=8);phrase=[];quiet=0;voiced=0;phrase_hits=0;last_loud=None
                last_single=None
                def publish(count,at,source):
                    kind=sequence.hit(count,at)
                    self.last_hit='阿西阿西' if kind=='double' else '阿西'
                    self.last_source=source;self.diagnostic=source+' → '+kind
                    self.status='识别到两次阿西，准备对话' if kind=='double' else '识别到一次阿西'
                    self._emit(kind,at)
                    return kind=='double'
                while not self.stop.is_set():
                    try:at,chunk=audio.get(timeout=.1)
                    except queue.Empty:
                        if time.monotonic()-last_audio>5.:raise RuntimeError("no microphone frames")
                        continue
                    last_audio=time.monotonic()
                    if overflow.is_set():
                        overflow.clear();singles.reset_stream(ss);doubles.reset_stream(ds);sequence.reset()
                        pre.clear();phrase=[];quiet=voiced=phrase_hits=0;last_loud=last_single=None
                        self.diagnostic='音频积压，已重新监听'
                        while True:
                            try:audio.get_nowait()
                            except queue.Empty:break
                        continue
                    # Do not reset the double decoder on expiry of the previous
                    # single: it may already contain the beginning of a new pair.
                    rms=float(np.sqrt(np.mean(chunk*chunk)))
                    loud=rms>=self.energy_floor
                    if not phrase:
                        pre.append(chunk)
                        if loud:phrase=list(pre);voiced=1;quiet=0;phrase_hits=0;last_loud=at
                    else:
                        phrase.append(chunk)
                        if loud:voiced+=1;quiet=0;last_loud=at
                        else:quiet+=1
                    hits=[]
                    for kws,stream in ((doubles,ds),(singles,ss)):
                        stream.accept_waveform(rate,chunk)
                        while kws.is_ready(stream):
                            kws.decode_stream(stream)
                            hit=kws.get_result(stream)
                            if hit:
                                hits.append(hit);kws.reset_stream(stream);break
                    if '阿西阿西' in hits:
                        publish(2,at,'双词 KWS');break
                    if '阿西' in hits and (last_single is None or at-last_single>=.24):
                        last_single=at;phrase_hits+=1
                        if publish(1,at,'单词 KWS'):break
                    # Close short phrases sooner, and inspect bounded long phrases
                    # rather than silently discarding them in background noise.
                    if phrase and (quiet>=8 or len(phrase)>=100):
                        asr_checked=False
                        if fallback is not None and voiced>=3:
                            try:
                                samples=np.concatenate(phrase)
                                peak=float(np.max(np.abs(samples)))
                                if 0<peak<.12:samples=samples*min(8.,.12/peak)
                                text=fallback(samples,rate)
                                asr_checked=True
                                count=fallback_count(text,phrase_hits)
                                self.fallback_status='可用；最近转写匹配 '+str(count)+' 次（已去重）'
                                self.diagnostic='同音 ASR：'+('匹配' if count else '未新增命中')
                                if self.stop.is_set():break
                                if count and publish(count,max(last_loud or at,last_single or 0.),'同音 ASR'):break
                            except Exception as e:
                                self.fallback_status='识别失败：'+type(e).__name__
                        # Both decoders have consumed this phrase. Reset at this
                        # boundary so a delayed KWS cannot recount an ASR hit.
                        if asr_checked:
                            singles.reset_stream(ss);doubles.reset_stream(ds)
                        pre.clear();phrase=[];quiet=voiced=phrase_hits=0;last_loud=None

        except Exception as e:
            if not self.stop.is_set():
                if isinstance(e,FileNotFoundError): reason='缺少模型，请重新运行启动脚本'
                elif isinstance(e,ImportError): reason='缺少依赖，请重新运行启动脚本'
                elif type(e).__name__=='PortAudioError': reason='无法打开麦克风，请检查 系统麦克风权限及默认输入设备'
                elif isinstance(e,ValueError): reason='模型词表或配置不匹配，请重新安装模型'
                elif isinstance(e,RuntimeError) and str(e)=='no microphone frames':reason='麦克风5秒未返回音频，将自动重试'
                else: reason='初始化失败（'+type(e).__name__+'）'
                self.status='不可用：'+reason;self._emit('error',self.status+'。鼠标唤醒仍可使用。')
        finally:
            self.level=0.
