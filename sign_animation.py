"""Claw sign sprite playback, independent of Qt and normal tail animation."""
def smooth(t):
    t=min(1.,max(0.,float(t)));return t*t*(3.-2.*t)

def frame_index(progress,count):
    if count<1:raise ValueError("empty frame sequence")
    return min(count-1,max(0,round(float(progress)*(count-1))))

def normal_arm_opacity(progress):
    # The caller returns 1 only while hidden; every active frame hides the original arm.
    return 0.

class SignCycle:
    def __init__(self,rise=.85,hold=7.,fall=.85):
        self.rise=rise;self.hold=7.0;self.fall=fall;self.start=None;self.persistent=False;self.released=None
    def trigger(self,now,persistent=False):
        if self.start is not None:return False
        self.start=now;self.persistent=persistent;self.released=None;return True
    def interrupt(self):
        self.start=None;self.released=None;self.persistent=False
    def release(self,now):
        if self.start is None or not self.persistent:return False
        self.released=(now,min(1.,max(0.,(now-self.start)/self.rise)));return True
    def sample(self,now):
        if self.start is None:return 'hidden',0.
        if self.released is not None:
            at,progress=self.released;value=progress-(now-at)/self.fall
            if value>0:return 'fall',value
            self.start=None;self.released=None;self.persistent=False;return 'hidden',0.
        age=max(0.,now-self.start)
        if age<self.rise:return 'rise',age/self.rise
        if self.persistent:return 'hold',1.
        if age<self.rise+self.hold:return 'hold',1.
        if age<self.rise+self.hold+self.fall:return 'fall',1.-(age-self.rise-self.hold)/self.fall
        self.start=None;return 'hidden',0.


DEFAULT_SIGN_CAPTION = "无聊可以扫码\n玩玩我的小游戏"

def sign_caption(state, config):
    """Local caption only during the full sign hold; never calls a model."""
    return str(config.get("caption", DEFAULT_SIGN_CAPTION)).replace("/", "\n").strip() if state == "hold" else ""


def squint_weight(state, progress):
    return smooth(progress/.35) if state != "hidden" else 0.0
