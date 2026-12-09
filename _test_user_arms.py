"""Regression of actual user arm texture, body anchors and live hand controller.
No Qt required. Synthetic input only; does not capture real keystrokes.
"""
import ast,json,math,random,time
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PIL import Image
import animation_rig as rig
import hand_animation as ha
ROOT=Path(__file__).resolve().parent
cfg=json.loads((ROOT/'config.json').read_text()); meta=json.loads((ROOT/'assets/props/arm_sprite.json').read_text())
# Execute actual methods from main.py, not a reimplementation of controller.
tree=ast.parse((ROOT/'main.py').read_text()); cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='PetWindow')
ns=dict(np=np,rig=rig,ha=ha,math=math,random=random,time=time)
names={'_content_width','_arm_body_anchor','_update_hand_targets','_is_left_key','_key_pos'}
node=ast.ClassDef(name='Probe',bases=[],keywords=[],body=[n for n in cls.body if (isinstance(n,ast.FunctionDef) and n.name in names) or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='KEY_ROWS' for t in n.targets))],decorator_list=[])
exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),'main.py:controller','exec'),ns)
P=ns['Probe']; w=P(); w.cfg=cfg;w.arm_cfg=cfg['arms'];w.props_cfg=cfg['props'];w.scale=1.;w.person_scale=.6;w.body_h=276;w.body_pm=SimpleNamespace(width=lambda:231);w.width=lambda:231;w.height=lambda:350;w.arm_sprite_info=meta;w.body_lean=0.;w._body_delta=lambda:(w.body_lean/.6,0.);w.hand_pos={'left':None,'right':None};w.hand_target={};w.hand_press={'left':0.,'right':0.};w.finger_press={'left':[0.]*4,'right':[0.]*4};w.auto_follow=True;w.dozing=False;w._rest_pose=0;w._next_rest_pose=1e12
kbtop=(cfg['props']['keyboard']['y']-cfg['props']['keyboard']['scale_h']/2)*w.height()
now=time.time()
def step(state,frame,dt,steps=1):
    global now
    for _ in range(steps):
        now+=dt;w._hand_clock=time.monotonic()-dt;w._update_hand_targets(state,frame,now)
step('idle',None,.033,40)
for side in ['left','right']:
    length=(meta[side]['h']-meta[side]['wrist_row'])*cfg['arms']['sprite_w']*cfg['arms']['hand_scale']; assert w.hand_pos[side]['y']*350+length<kbtop-5
step('type',{'keys':['KeyA'],'pulses':[]},.033,15)
assert max(w.finger_press['right'])>.9 and max(w.finger_press['left'])<.12
assert w.hand_pos['right']['y']*350>kbtop-18
step('type',{'keys':['KeyA','KeyL'],'pulses':[]},.033,15)
assert all(max(w.finger_press[s])>.9 for s in ['left','right'])
step('mouse',{'keys':[],'pulses':[],'buttons':['MouseLeft']},.033,50)
for s in ['left','right']:
    assert w.hand_pos[s]['y']*350+14<kbtop-5 and w.hand_press[s]==0
print('PASS controller: idle lap, independent keys, both hands, release while mouse active')
for lean in [-11.,0.,11.]:
    w.body_lean=lean; step('mouse',None,.033,50)
    for side in ['left','right']:
        m=meta[side]; sh=w._arm_body_anchor(side,'shoulder_uv'); wr=(w.hand_pos[side]['x']*231,w.hand_pos[side]['y']*350)
        src=rig.premultiply(np.array(Image.open(ROOT/m['file']))); centers=rig.row_centers(src)
        for presses in [[0]*4,[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]:
            out,rect=rig.skin_user_limb(src,centers,m,sh,wr,1 if side=='left' else -1,presses,.078,.93,1.1,0,2)
            assert out[:,:,3].max()>200 and np.all(out[:,:,:3]<=out[:,:,3:4]);
            pts,n=rig.limb_geometry(sh,wr,1 if side=='left' else -1,1.1,(m['h']-m['wrist_row']-1)*.078*.93)
            assert np.allclose(pts[0],sh) and np.allclose(pts[n],wr)
            for x,y in pts[3:n+2]:
                px,py=round((x-rect[0])*2),round((y-rect[1])*2)
                assert out[py-2:py+3,px-2:px+3,3].max()>80
        hand=src[m['wrist_row']:]; outputs=[rig.flex_hand(hand,m['finger_centers'],[float(i==j) for i in range(4)],.46,.22,5.) for j in range(4)]
        assert all(not np.array_equal(a,hand) for a in outputs)
        assert all(not np.array_equal(a,b) for i,a in enumerate(outputs) for b in outputs[i+1:])
print('PASS actual texture: 30 skinned combinations, fixed body shoulder / wrist, 4 independent digit influences')
# Short taps and same-hand bursts must reach their own targets before release.
ch=ha.HandChannel('right'); assert ch.select([(1,'KeyA'),(2,'KeyS')],set(),0,.23)=='KeyA'; assert ch.select([],set(),.5,.23)=='KeyA'; ch.contact(.5); assert ch.select([],set(),.6,.23)=='KeyS'
assert ha.hand_for('KeyA',cfg['props']['keyboard'])=='right' and ha.hand_for('KeyL',cfg['props']['keyboard'])=='left'
for code in ha.KEYS:
    side=ha.hand_for(code,cfg['props']['keyboard']); assert side in meta
    m=meta[side]; sh=w._arm_body_anchor(side,'shoulder_uv'); kp=w._key_pos(code); target=np.array([kp['x']*231,kp['y']*350]); fi=ha.finger_for(code,side)
    wr=ha.contact_wrist(m,fi,1.,sh,target,side,.078,.93,1.1)
    assert np.linalg.norm(np.array(wr)+ha.tip_offset(m,fi,1.,sh,wr,side,.078,.93,1.1,0.)-target)<.5
print('PASS short tap queue and all mapped key contact solver targets')
