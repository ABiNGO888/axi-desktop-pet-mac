"""Offline interaction tests: no Qt, audio, credentials, global hooks or network.
Exercises actual mouse event methods from main.py with minimal test doubles.
"""
import ast
import math
import time
from pathlib import Path
from types import SimpleNamespace
from pet_interaction import WakeGate, VoiceSession
from sign_animation import SignCycle
from idle_animation import IdleCycle

# Exact deadline, expiry, reset, and independent sessions.
g=WakeGate(3)
assert g.click(10)=='attention' and g.pending(12.999)
assert g.click(13)=='start' and not g.pending(13)
assert g.click(20)=='attention' and not g.pending(23.001)
assert g.click(23.001)=='attention' and g.click(24)=='start'
g.click(30);g.reset();assert not g.pending(30.1)

# Voice lifecycle with explicit confirmation, mocked audio/network runner.
started=[]
def mock(key,persona,voice,seconds,stop,events):
    assert key=='TEST_ONLY' and seconds==60
    started.append(True);events.put(('status','正在聆聽（麥克風開啟）'))
    stop.wait(2)
    events.put(('finished',None))
session=VoiceSession(mock,'TEST_ONLY','test','test',60)
assert session.thread.is_alive()
session.cancel();session.thread.join(2)
assert not session.thread.is_alive() and started==[True]
assert [k for k,v in session.drain()]==['status','finished','worker_done']
def fail(*args): raise ValueError('SECRET_SHOULD_NOT_APPEAR')
session=VoiceSession(fail,'TEST_ONLY','test','test',60);session.thread.join(2)
result=list(session.drain());assert result[0][0]=='error' and 'SECRET' not in str(result) and result[-1][0]=='worker_done'

# Compile the actual GUI handlers, without importing the unavailable Qt package.
class Pt:
    def __init__(self,x,y):self.x=x;self.y=y
    def __sub__(self,o):return Pt(self.x-o.x,self.y-o.y)
    def toPoint(self):return self
    def manhattanLength(self):return abs(self.x)+abs(self.y)
class E:
    def __init__(self,x,y,button=1):self.pt=Pt(x,y);self.b=button
    def position(self):return self.pt
    def globalPosition(self):return self.pt
    def button(self):return self.b
    def buttons(self):return self.b
    def accept(self):pass
class Rect:
    def contains(self,p):return 10<=p.x<=100 and 100<=p.y<=120
class Pet:
    def __init__(self):
        self.keyboard_prop_rect=Rect();self._head_press=None;self.drag_pos=None;self._voice_session=None
        self._idle_cycle=IdleCycle();self.idle_action='rest';self._idle_gaze=(0.,0.);self.sign_state='hidden';self._sign_texture=True;self._sign_cycle=SignCycle();self._wake_gate=WakeGate(3)
        self._sentence_playback=SimpleNamespace(reset=lambda:None);self._playback=SimpleNamespace(reset=lambda:None);self.starts=0;self.moves=0;self._notice_until=0.;self.eye_blink_until=0.
    def _head_hit(self,p):return 10<=p.x<=100 and 10<=p.y<=60
    def _quiet_pose(self,now):pass
    def update(self):pass
    def _start_head_voice(self):self.starts+=1
    def _reset_voice_mouth(self):pass
    def frameGeometry(self):return SimpleNamespace(topLeft=lambda:Pt(0,0))
    def move(self,p):self.moves+=1
clock=[100.]
namespace={'time':SimpleNamespace(time=lambda:clock[0],monotonic=lambda:clock[0]),'Qt':SimpleNamespace(LeftButton=1,RightButton=2),'QApplication':SimpleNamespace(startDragDistance=lambda:10)}
tree=ast.parse(Path(__file__).with_name('main.py').read_text(encoding='utf-8'))
klass=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='PetWindow')
for f in klass.body:
    if isinstance(f,ast.FunctionDef) and f.name in {'mousePressEvent','mouseReleaseEvent','mouseDoubleClickEvent','mouseMoveEvent','_head_click','_trigger_sign_test'}:
        exec(compile(ast.Module(body=[f],type_ignores=[]),'main.py','exec'),namespace);setattr(Pet,f.name,namespace[f.name])
p=Pet();kb=E(40,110);head=E(40,40)
p.mousePressEvent(kb);p.mouseReleaseEvent(kb)
assert p.sign_state=='rise' and p._sign_cycle.start==100 and p.starts==0
clock[0]=100.1;p.mousePressEvent(kb);assert p._sign_cycle.start==100
p.mousePressEvent(head);p.mouseReleaseEvent(head);assert p.starts==0 and not p._wake_gate.pending(100.1)
p=Pet();clock[0]=200;p.mousePressEvent(head);p.mouseReleaseEvent(head);assert p.starts==0 and p._wake_gate.pending(200)
clock[0]=200.2;p.mouseDoubleClickEvent(head);p.mouseReleaseEvent(head);assert p.starts==1
p=Pet();clock[0]=300;p.mousePressEvent(head);p.mouseReleaseEvent(head)
clock[0]=303.01;p.mousePressEvent(head);p.mouseReleaseEvent(head);assert p.starts==0 and p._wake_gate.pending(clock[0])
clock[0]=304;p.mousePressEvent(head);p.mouseMoveEvent(E(70,45));p.mouseReleaseEvent(E(70,45));assert p.moves==1 and p.starts==0
# A keyboard click clears a pending head wake, and does not open voice.
p=Pet();clock[0]=400;p.mousePressEvent(head);p.mouseReleaseEvent(head);p.mousePressEvent(kb);assert not p._wake_gate.pending(400) and p.starts==0
# A head click while voice is already running stops it, not a second session.
p=Pet();cancel=[];p._voice_session=SimpleNamespace(cancel=lambda:cancel.append(True));p.mousePressEvent(head);p.mouseReleaseEvent(head);assert cancel==[True] and p.starts==0
print('PASS: single keyboard click, repeat prevention, fast double-click, 3-second deadline, expiry, drag, sign/voice exclusion, mock voice start/cancel/error cleanup.')
