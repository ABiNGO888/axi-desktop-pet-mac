"""Offline GUI dispatch and file checks, without Qt, model, microphone or network."""
import ast, queue, tempfile
from pathlib import Path
from types import SimpleNamespace
from pet_interaction import WakeGate
from local_wake import model_files,STEM,LocalWake
with tempfile.TemporaryDirectory() as temp:
    r=Path(temp)
    try:model_files(r);assert False
    except FileNotFoundError:pass
    (r/'tokens.txt').write_text('ā 1\nx 2\nī 3\n',encoding='utf-8')
    for part in ('encoder','decoder','joiner'):(r/(part+'-'+STEM+'.int8.onnx')).touch()
    assert len(model_files(r))==4
    (r/'tokens.txt').write_text('x 1\n',encoding='utf-8')
    try:model_files(r);assert False
    except ValueError:pass
clock=[100.]
ns={'time':SimpleNamespace(monotonic=lambda:clock[0],time=lambda:clock[0]),'queue':queue}
cls=next(x for x in ast.parse(Path('main.py').read_text()).body if isinstance(x,ast.ClassDef) and x.name=='PetWindow')
fs=[x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name in ('_tick_local_wake','_interrupt_sign_for_voice')]
exec(compile(ast.Module(body=fs,type_ignores=[]),'main.py','exec'),ns)
class Pet:
    tick=ns['_tick_local_wake'];_interrupt_sign_for_voice=ns['_interrupt_sign_for_voice']
    def __init__(self):
        self.cfg={'local_wake':{'enabled':True,'single_phrase':False}};self._local_wake_failed=False;self._queued_wake=False;self._voice_session=None;self._ai_open=False;self.sign_state='hidden';self._wake_gate=WakeGate(3);self._local_wake_retry_at=0.;self.tray=None;self.starts=0;self._local_wake=SimpleNamespace(events=queue.Queue(),thread=SimpleNamespace(is_alive=lambda:True));self._sentence_playback=SimpleNamespace(reset=lambda:None);self._playback=SimpleNamespace(reset=lambda:None);self._task_paths=['pending.json'];self._task_active=True;self._sign_cycle=SimpleNamespace(interrupt=lambda:None)
    def _start_head_voice(self):self.starts+=1;self._voice_session=True
    def _quiet_pose(self,t):pass
    def update(self):pass
    def hit(self,kind,at):
        clock[0]=at;self._local_wake.events.put((kind,at));self.tick()
p=Pet();p.hit('single',100);assert p.starts==0 and p._wake_gate.pending(100);p.hit('double',103);assert p.starts==1
p=Pet();p.hit('double',110);assert p.starts==1
p=Pet();p.cfg['local_wake']['single_phrase']=True;p.hit('single',115);assert p.starts==1
p=Pet();p.cfg['local_wake']['single_phrase']=True;p.sign_state='hold';p.hit('single',116);assert p.starts==1 and p.sign_state=='hidden'
p=Pet();p.hit('single',120);p.hit('single',123.1);assert p.starts==0 and p._wake_gate.pending(123.1)
p=Pet();p.cfg['local_wake']['enabled']=False;p.hit('double',130);assert p.starts==0
p=Pet();p._ai_open=True;p.hit('double',140);assert p.starts==0
p=Pet();p._voice_session=True;p.hit('double',150);assert p.starts==0
p=Pet();p.sign_state='hold';p.hit('double',160);assert p.starts==1 and p.sign_state=='hidden' and not p._task_active and not p._queued_wake
# Two single UI events cannot bypass the audio worker's decision.
p=Pet();p.hit('single',161);p.hit('single',162);assert p.starts==0
p=Pet();p._notice_chat=lambda *args:None;p._local_wake.events.put(('error','test'));p.tick();assert p._local_wake_failed and p._local_wake_retry_at==182.
p._local_wake.thread=None;calls=[];p._local_wake.start=lambda:calls.append(1);clock[0]=181.;p.tick();assert not calls
clock[0]=182.;p.tick();assert calls==[1]
p._local_wake.events.put(('ready',None));p._local_wake.thread=SimpleNamespace(is_alive=lambda:True);p.tick();assert not p._local_wake_failed
# Worker missing assets fails safely, no mic or network import.
with tempfile.TemporaryDirectory() as d:
    worker=LocalWake(d);worker.start();worker.thread.join(2);assert worker.events.get_nowait()[0]=='error';assert worker.pause()
print('PASS local wake dispatch, 3-second edge, double phrase, disabled/busy, sign interrupted without acknowledgement, retry recovery, model file validation and missing-model fallback (mock)')
