"""Monotonic random idle choreography; no Qt dependency."""
import random
from sign_animation import smooth

class IdleCycle:
    def __init__(self, wait=(12.,25.), sleep=(12.,22.), look=5.6, rng=None, curious=6.4, allow_curious=True):
        self.wait=wait;self.sleep=sleep;self.look=look;self.curious=curious;self.allow_curious=allow_curious;self.rng=rng or random.Random()
        self.mode='rest';self.start=None;self.deadline=None;self.bag=[];self.last=None
    def reset(self, now):
        self.mode='rest';self.start=None;self.deadline=now+self.rng.uniform(*self.wait)
    def choose(self, available):
        self.bag=[x for x in self.bag if x in available]
        if not self.bag:
            self.bag=list(available);self.rng.shuffle(self.bag)
            if len(self.bag)>1 and self.bag[-1]==self.last:self.bag[0],self.bag[-1]=self.bag[-1],self.bag[0]
        self.last=self.bag.pop();return self.last
    def step(self, now, eligible, sign_active=False, allow_sign=True):
        if not eligible or sign_active:
            self.mode='rest';self.start=None;self.deadline=None;return 'rest'
        if self.deadline is None:self.reset(now)
        if now<self.deadline:return self.mode
        if self.mode!='rest':self.reset(now);return self.mode
        available=['sleep','look']+(['curious'] if self.allow_curious else [])+(['sign'] if allow_sign else [])
        self.mode=self.choose(available)
        self.start=now
        if self.mode=='sleep':self.deadline=now+self.rng.uniform(*self.sleep)
        elif self.mode=='look':self.deadline=now+self.look
        elif self.mode=='curious':self.deadline=now+self.curious
        else:self.reset(now);return 'sign'
        return self.mode
    def gaze(self, now):
        if self.mode not in ('look','curious') or self.start is None:return 0.,0.
        duration=self.curious if self.mode=='curious' else self.look
        t=max(0.,min(1.,(now-self.start)/duration));keys=[(0.,0.,0.),(.15,-.85,-.08),(.33,-.85,-.08),(.50,.85,-.12),(.69,.85,-.12),(.85,-.28,.04),(1.,0.,0.)]
        for (a,x,y),(b,xx,yy) in zip(keys,keys[1:]):
            if t<=b:
                u=smooth((t-a)/(b-a));return x+(xx-x)*u,y+(yy-y)*u
        return 0.,0.

    def curious_weight(self, now):
        if self.mode!='curious' or self.start is None:return 0.
        age=now-self.start
        if age<=1e-9 or age>=self.curious-1e-9:return 0.
        return smooth(min(age/.45,(self.curious-age)/.45))

def curious_wrist(side, shoulder, rest):
    """Pose in body-relative coordinates: left paw on hip, right paw opens outward.
    Fixed shoulder; no scale change to the original arm or fingers."""
    sx,sy=shoulder;rx,ry=rest
    length=max(1.,abs(ry-sy))
    return (sx-length*.36,sy+length*.72) if side=='left' else (sx+length*.67,sy+length*.40)
