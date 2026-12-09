import random
from idle_animation import IdleCycle,curious_wrist
c=IdleCycle((1,1),(2,2),5.6,random.Random(42));seen=[];now=0
assert c.step(now,True)=='rest'
for i in range(8):
    now=c.deadline;mode=c.step(now,True);seen.append(mode)
    if mode in ('look','curious'):
        dur=c.curious if mode=='curious' else c.look
        assert c.gaze(now+.25*dur)[0]<-.8 and c.gaze(now+.60*dur)[0]>.8
        assert c.gaze(now+dur)==(0.,0.)
        if mode=='curious':
            assert c.curious_weight(now)==0 and c.curious_weight(now+1)==1 and c.curious_weight(now+dur)==0
    if mode=='sign':
        assert c.step(now+.1,True,True)=='rest'
        assert c.step(now+7.4,True,False)=='rest' and c.deadline>now+7.4
    else:
        now=c.deadline;assert c.step(now,True)=='rest'
assert set(seen[:4])==set(seen[4:])=={'sleep','sign','look','curious'} and all(a!=b for a,b in zip(seen,seen[1:]))
assert c.step(now+.1,False)=='rest' and c.gaze(now+.1)==(0.,0.) and c.curious_weight(now+.1)==0
assert c.step(now+.2,True,True)=='rest'
c=IdleCycle((1,1),(1,1),1,random.Random(4),allow_curious=False);c.step(0,True,allow_sign=False);seen=[]
for i in range(4):
    seen.append(c.step(c.deadline,True,allow_sign=False));c.step(c.deadline,True,allow_sign=False)
assert set(seen)=={'sleep','look'}
c=IdleCycle((1,1),(1,1),1,random.Random(4));c.step(0,True,allow_sign=False);seen=[]
for i in range(6):
    seen.append(c.step(c.deadline,True,allow_sign=False));c.step(c.deadline,True,allow_sign=False)
assert set(seen)=={'sleep','look','curious'}
for side in ('left','right'):
    sh=(60,100);rest=(60,150);w=curious_wrist(side,sh,rest)
    assert w[1]<rest[1] and (w[0]<sh[0] if side=='left' else w[0]>sh[0])
    assert curious_wrist(side,(63,107),(63,157))==(w[0]+3,w[1]+7)
print('PASS: four random idle modes, both gaze sweeps, curious pose envelope, fixed body-relative shoulder, activity/sign cancellation and feature fallback.')

from pathlib import Path
from PIL import Image
import json
root=Path(__file__).resolve().parent
meta=json.loads((root/'assets/props/idle_pose.json').read_text())
cfg=json.loads((root/'config.json').read_text())
assert set(meta)=={'left','right','right_tongue'}
for side in ('left','right','right_tongue'):
    im=Image.open(root/meta[side]['file']);assert im.mode=='RGBA' and im.getbbox()
    assert list(im.size)==meta[side]['size']
assert cfg['idle_actions']['tongue_tip_file']==meta['right_tongue']['file']
assert cfg['idle_actions']['tongue_right_uv'][0]>.5
source=(root/'main.py').read_text()
assert 'self._idle_pose_meta[side]["root"]' in source and 'self._idle_pose_pm[side]' in source
print('PASS: extracted left/right reference arms and right mouth tongue wired to original body/head anchors.')
