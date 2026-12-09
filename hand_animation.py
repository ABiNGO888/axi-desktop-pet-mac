"""Independent hand channels and keycap coordinates for the existing reversed keyboard.
Side names describe the VIEWER, not the character. No real input injection.
"""
from dataclasses import dataclass
import math
import numpy as np
import animation_rig as rig

# Centers measured on the 197x40 source, expressed in 5x enlarged pixels.
# The source is ALREADY reversed. Do not rotate these twice.
_ROWS = [
    (14, [('ControlRight',100),('MetaRight',150),('AltRight',205),('Space',550),('AltLeft',750),('MetaLeft',815),('ControlLeft',885)]),
    (41, list(zip(['ShiftRight','Slash','Period','Comma','KeyM','KeyN','KeyB','KeyV','KeyC','KeyX','KeyZ','ShiftLeft'],[140,246,307,365,423,481,539,598,656,714,773,867]))),
    (70, list(zip(['Enter','Quote','Semicolon','KeyL','KeyK','KeyJ','KeyH','KeyG','KeyF','KeyD','KeyS','KeyA','CapsLock'],[116,205,267,328,388,449,508,569,629,690,748,808,879]))),
    (97, list(zip(['Backslash','BracketRight','BracketLeft','KeyP','KeyO','KeyI','KeyU','KeyY','KeyT','KeyR','KeyE','KeyW','KeyQ','Tab'],[90,166,233,296,361,425,487,551,614,676,738,802,858,916]))),
    (130, list(zip(['Backspace','Equal','Minus','Digit0','Digit9','Digit8','Digit7','Digit6','Digit5','Digit4','Digit3','Digit2','Digit1','Backquote'],[90,178,239,302,365,427,492,555,617,681,742,805,868,928]))),
]
KEYS={code:(x/985,y/200) for y,row in _ROWS for code,x in row}
ALIASES={'Shift':'ShiftLeft'}
LEFT_GROUPS=[{'Space'},set('RTFGVB'),set('EDC'),set('WSX'),set('QAZ')]

def canonical(code): return ALIASES.get(code,code)

def key_uv(code, kb):
    code=canonical(code); uv=kb.get('key_centers',KEYS).get(code)
    if uv is None: return None
    x,y=uv
    if kb.get('flip_v',False): x,y=1-x,1-y
    return x,y

def hand_for(code,kb):
    uv=key_uv(code,kb)
    if uv is None: return None
    # Physical keycap location, not the user's keyboard orientation.
    if canonical(code)=='Space': return 'left' if kb.get('flip_v',False) else 'right'
    return 'left' if uv[0]<.5 else 'right'

def finger_for(code,side):
    code=canonical(code); c=code[-1]
    # Four visible digits in supplied art: outer, middle, inner, short lateral.
    if code=='Space': return 0 if side=='right' else 3
    if side=='right':
        if c in 'RTFGVB45' and code.startswith(('Key','Digit')): return 1
        if c in 'EDC3' and code.startswith(('Key','Digit')): return 2
        if c in 'WSX2' and code.startswith(('Key','Digit')): return 2
        return 3
    if c in 'YUHJNM67' and code.startswith(('Key','Digit')): return 2
    if c in 'IK8' and code.startswith(('Key','Digit')): return 1
    if c in 'OL9' and code.startswith(('Key','Digit')): return 1
    return 0

@dataclass
class HandChannel:
    side: str
    code: str | None = None
    until: float = 0.
    last_id: int = -1
    queue: list = __import__('dataclasses').field(default_factory=list)
    contacted: bool = False
    def select(self,events,held,now,hold):
        for eid,code in sorted(events):
            if eid>self.last_id:
                self.queue.append(code); self.last_id=eid
        # Bound visual latency during very fast typing. Never invent a key.
        self.queue=self.queue[-6:]
        if self.code is not None and self.contacted and now>=self.until:
            if self.queue or self.code not in held:
                self.code=None
        if self.code is None:
            self.code=self.queue.pop(0) if self.queue else (sorted(held)[0] if held else None)
            self.contacted=False
            self.until=now+hold
        return self.code
    def contact(self,now):
        if not self.contacted:
            self.contacted=True; self.until=now+.075

def tip_offset(meta, digit, press, shoulder, wrist, side, kx, hand_scale,bend,angle):
    """Forward point on the same continuous texture skin used to draw the paw."""
    cut=meta['wrist_row']; h=meta['h']; hk=kx*hand_scale
    x,y=meta['digit_tips'][digit]
    # Inverse of vertical finger flex (approximate weighted blend at its tip).
    y0=(y-cut); root=.46*(h-cut)
    y=cut+root+(y0-root)/(1+.22*press) if y0>root else y
    pts,n=rig.limb_geometry(shoulder,wrist,1 if side=='left' else -1,bend,(h-1-cut)*hk,angle)
    t=np.clip((y-cut)/max(1,h-1-cut),0,1)*8; i=min(7,int(t)); f=t-i
    a,b=pts[n+i],pts[n+i+1]; v=b-a; v/=max(1e-6,np.linalg.norm(v)); normal=np.array([v[1],-v[0]])
    scale=kx*(1-.13*math.exp(-((y-cut)/65.)**2)); blend=float(rig.smoothstep((y-cut)/45.)); scale=scale*(1-blend)+hk*blend
    pt=a+(b-a)*f+normal*(x-meta['wrist_center'])*scale
    return pt-np.asarray(wrist)

def contact_wrist(meta,digit,press,shoulder,target,side,kx,hand_scale,bend,angle=0.):
    wrist=np.array(target,dtype=float)-[0,(meta['h']-meta['wrist_row'])*kx*hand_scale*.8]
    for _ in range(5):
        wrist=np.asarray(target)-tip_offset(meta,digit,press,shoulder,wrist,side,kx,hand_scale,bend,angle)
    return tuple(wrist)
