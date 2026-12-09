"""Wake, handoff and task restoration regressions. No hardware/models/Qt."""
import ast, tempfile, unittest, queue, threading, sys
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from functools import partial
import numpy as np
import local_wake,local_ai,task_notify,sign_animation
from wake_phonetics import name_count, fallback_count, WakeSequence
from pet_interaction import WakeGate

class Tests(unittest.TestCase):
    def test_homophones(self):
        for t in ('阿西阿西','阿希阿C','啊溪啊熙','阿see阿錫','ＡＣ ＡＣ','a xi a xi','阿吸阿兮','阿席阿席'):
            self.assertEqual(name_count(t),2,t)
        self.assertEqual(fallback_count('阿希阿C你好',1),2)
        self.assertEqual(fallback_count('阿西',1),0)
        self.assertEqual(name_count('東西東西'),0)
        self.assertEqual(name_count('阿西你好'),0)
        for n in ('阿西','阿希','阿C','阿see','AXI'):
            self.assertEqual(name_count(n),1)
    def test_variants(self):
        v=local_wake.keyword_variants({'ā','á','x','ī','í'})
        self.assertIn('á x í @阿西',v['single.txt'])
        self.assertIn('ā x ī á x í @阿西阿西',v['double.txt'])
        self.assertNotIn('à x ī @阿西',v['single.txt'])
    def test_mock_microphone_paths(self):
        # Callback stamps are monotonic capture time, not GUI time. Simulate
        # 40 ms frames, two utterances separated by silence, and ASR/KWS overlap.
        for mode,expected in [('single_kws',['ready','single','double']),('double_kws',['ready','double']),('asr_only',['ready','single','double']),('mixed',['ready','single','double'])]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                class Spot:
                    def __init__(self,**kw):self.single='single.txt' in kw['keywords_file']
                    def create_stream(self):
                        s=SimpleNamespace(n=0,ready=False)
                        def accept(*args):s.n+=1;s.ready=True
                        s.accept_waveform=accept;return s
                    def is_ready(self,s):return s.ready
                    def decode_stream(self,s):s.ready=False
                    def get_result(self,s):
                        if mode=='double_kws' and not self.single and s.n==10:return '阿西阿西'
                        if self.single and (mode=='single_kws' and s.n in (5,35) or mode=='mixed' and s.n==5):return '阿西'
                        return ''
                    def reset_stream(self,s):pass
                class Stream:
                    def __init__(self,**kw):self.cb=kw['callback']
                    def __enter__(self):
                        for level in ([.02]*20+[0.]*10+[.02]*20+[0.]*10):self.cb(np.full((640,1),level,np.float32),640,None,None)
                        return self
                    def __exit__(self,*args):pass
                sd=SimpleNamespace(InputStream=Stream,check_input_settings=lambda **k:None,query_devices=lambda **k:{'name':'mock'})
                token=Path(temp)/'tokens.txt';token.write_text('ā 1\nx 2\nī 3\n',encoding='utf-8')
                texts=['阿西','阿C'] if mode in ('asr_only','mixed') else ['','']
                with patch.object(local_wake,'model_files',return_value=(token,Path('e'),Path('d'),Path('j'))),patch.dict(sys.modules,{'sounddevice':sd,'sherpa_onnx':SimpleNamespace(KeywordSpotter=Spot)}),patch.object(local_ai,'recognizer'),patch.object(local_ai,'transcribe',side_effect=texts):
                    # Simulate callback capture timestamps while keeping real thread joins.
                    clock=[100.]
                    original=local_wake.time.monotonic
                    # Only the callback uses the synthetic clock; consumer uses real clock.
                    def stamp():
                        import inspect
                        if inspect.currentframe().f_back.f_code.co_name=='callback':clock[0]+=.04;return clock[0]
                        return original()
                    with patch.object(local_wake.time,'monotonic',new=stamp):
                        w=local_wake.LocalWake(temp);w.start();w.thread.join(2)
                    self.assertFalse(w.thread.is_alive(),w.diagnostic)
                    self.assertEqual([k for k,v in list(w.events.queue)],expected)
    def test_gui_handoff(self):
        tree=ast.parse(Path('main.py').read_text());c=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='PetWindow')
        names={'_start_head_voice','_tick_local_wake','_sync_chat_caption','_interrupt_sign_for_voice','_tick_sign','_chat_focus'}
        ns={'time':SimpleNamespace(monotonic=lambda:100.,time=lambda:100.),'queue':queue,'partial':partial,'choose_greeting':lambda old:'我在呀！','VoiceSession':lambda *a:SimpleNamespace(args=a),'task_notify':task_notify,'sr':sign_animation,'VERSION_LABEL':'test'}
        exec(compile(ast.Module(body=[n for n in c.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[]),'main.py','exec'),ns)
        class Pet:pass
        for n in names:setattr(Pet,n,ns[n])
        p=Pet();p._voice_session=None;p._ai_open=False;p._queued_wake=False;p.cfg={'local_wake':{'enabled':True},'local_ai':{'language':'zh_CN'}};p.tray=None;p._wake_gate=WakeGate();p._local_wake_retry_at=0.;p._local_wake_failed=False
        p._local_wake=SimpleNamespace(events=queue.Queue(),pause=lambda timeout:False,thread=SimpleNamespace(is_alive=lambda:True));p._local_wake.events.put(('double',99.));p._sign_cycle=sign_animation.SignCycle();p._sign_cycle.trigger(90.,persistent=True);p.sign_state='hold';p.sign_t=1.;p._task_active=True;p._task_paths=['never delete'];p._task_pixmap=None;p._task_index=0;p._sign_texture=True;p._task_poll_at=0.
        p._quiet_pose=lambda *a:None;p.update=lambda:None;p._reset_voice_mouth=lambda:None;p._sentence_playback=SimpleNamespace(reset=lambda:None,sample=lambda *a:'');p._playback=SimpleNamespace(reset=lambda:None,sample=lambda *a:('',0.),cue=None);p._ai_voice_level=0.;p.auto_follow=True;p.toggle_follow=lambda x:setattr(p,'auto_follow',x)
        captions=[];p._caption_window=SimpleNamespace(sync=lambda text,**kwargs:captions.append(text))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);task_notify.publish(root);pending=task_notify.pending(root)
            with patch.object(task_notify,'pending',return_value=pending):
                p._tick_local_wake();self.assertTrue(p._queued_wake);self.assertIsNone(p._voice_session);self.assertEqual(p.sign_state,'hidden');p._sync_chat_caption();self.assertEqual(captions[-1],'我在！')
                p._local_wake.pause=lambda timeout:True;p._tick_local_wake();self.assertIsNotNone(p._voice_session);self.assertFalse(p._queued_wake);p._sync_chat_caption();self.assertEqual(captions[-1],'我在呀！');self.assertTrue(p.auto_follow)
                p._tick_sign(100.);self.assertFalse(p._task_active);p._voice_session=None;p._task_poll_at=0.;p._tick_sign(100.);self.assertTrue(p._task_active);self.assertEqual(p._task_paths,pending)
            self.assertEqual(task_notify.pending(root),pending)
    def test_interval_and_no_double_count(self):
        s=WakeSequence(3.);self.assertEqual(s.hit(1,10),'single');self.assertEqual(s.hit(1,13),'double');self.assertEqual(s.hit(1,20),'single');self.assertEqual(s.hit(1,23.01),'single');self.assertEqual(s.hit(1,24),'double')
        self.assertEqual(fallback_count('阿C',1),0)

if __name__=='__main__':unittest.main(verbosity=2)
