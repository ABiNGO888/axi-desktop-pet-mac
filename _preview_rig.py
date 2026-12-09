"""Windows/Qt offline storyboard. No global hooks started; synthetic inputs only.
Writes preview_rig/ PNGs. The original assets and configuration are not changed.
"""
import os,sys,time
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
import main as M

ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
OUT=ROOT/'preview_rig'; OUT.mkdir(exist_ok=True)
cfg=M.load_config();cfg['auto_follow']=False;cfg['debug']=False
app=QApplication(sys.argv);w=M.PetWindow(cfg)
w.fx_timer.stop();w.poll_timer.stop()
w.show();app.processEvents()

def snap(name):
    w.repaint();app.processEvents()
    pm=QPixmap(w.size());pm.fill(Qt.transparent);w.render(pm)
    assert pm.save(str(OUT/(name+'.png'))),name
    print(name,pm.width(),pm.height())

def rest():
    w.current='idle';w._typing_active=False;w.body_lean=0.;w.body_bob=0.;w.tongue_t=0.
    w.hand_pos={'left':None,'right':None};w.hand_press={'left':0.,'right':0.};w.finger_press={'left':[0.]*3,'right':[0.]*3};w.frame_data=None

rest();snap('01_idle')
for i,(name,keys) in enumerate([('02_typing_A',{'KeyA'}),('03_typing_L',{'KeyL'}),('04_two_hands',{'KeyA','KeyL'})]):
    rest();w.current='type';w._typing_active=True
    now=time.time();frame={'keys':keys,'pulses':[{'id':j+1,'code':k,'atMs':now*1000} for j,k in enumerate(sorted(keys))], 'buttons':set(),'cursor':{'x':100,'y':100}}
    w.frame_data=frame
    for _ in range(20):
        w._hand_clock=time.monotonic()-.033;w._update_hand_targets('type',frame,now)
    snap(name)
for i,lean in enumerate([0,-5.5,-11.]):
    rest();w.current='mouse';w.body_lean=lean;w.tongue_t=1.;w.mouse_prop_pos={'x':.10,'y':.905}
    snap(f'0{5+i}_mouse_bend_{i}')
for i,flip in enumerate([0.,.25,.5,.75,1.]):
    rest();w.tail_flip=flip;w.tail_phase=1.25;snap(f'tail_{i}')
rest();w.dozing=True;w.eye_mode='doze';w.body_bob=2.
w._update_hand_targets('idle',None,time.time());snap('rest_doze')
w.close();print('Preview folder:',OUT)
