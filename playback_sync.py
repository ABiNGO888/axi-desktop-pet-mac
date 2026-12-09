"""Audio-clocked cues: immutable envelope computed from the exact samples sent to output."""
from dataclasses import dataclass
import math
import numpy as np

@dataclass(frozen=True)
class SpeechCue:
    text: str
    start: float
    duration: float
    interval: float
    levels: tuple

    def level_at(self, now):
        elapsed=now-self.start
        if elapsed<0 or elapsed>=self.duration or not self.levels:return 0.
        idx=min(len(self.levels)-1,int(elapsed/self.interval))
        # Windowed RMS with peak-relative normalization so quiet voices still animate.
        return self.levels[idx]

def audio_cue(text,samples,rate,start):
    step=max(1,round(rate*.025)); interval=step/rate
    x=np.asarray(samples,dtype=np.float32).reshape(-1)
    rms=np.array([float(np.sqrt(np.mean(b*b))) for i in range(0,len(x),step) if len(b:=x[i:i+step])],dtype=float)
    reference=max(.018,float(np.percentile(rms,90))) if len(rms) else .018
    levels=tuple(float(v) for v in np.clip(rms/reference*.88,0.,1.))
    return SpeechCue(text,float(start),len(x)/rate,interval,levels)

class PlaybackState:
    def __init__(self):self.reset()
    def reset(self):self.cue=None;self.text='';self.until=0.
    def start(self,cue):self.cue=cue;self.text='';self.until=cue.start+cue.duration+1.25
    def finish(self,now,cancelled=False):
        if cancelled:self.reset();return
        if self.cue is not None and now>=self.cue.start:self.text=self.cue.text
        self.cue=None;self.until=now+1.25
    def sample(self,now):
        if self.cue is not None:
            if now<self.cue.start:return '',0.
            if now<self.cue.start+self.cue.duration:return self.cue.text,self.cue.level_at(now)
            self.text=self.cue.text
        return (self.text if now<self.until else ''),0.
