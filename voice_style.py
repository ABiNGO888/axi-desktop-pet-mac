"""Bounded streaming pitch effect, output only; sample count stays unchanged.
Two overlapping delay taps with Hann crossfades. No recording, no network.
This is a stylized pitch effect, not a trained child voice or formant model.
"""
import math
import numpy as np

DEFAULT_PITCH = 0.0


def clamp_pitch(value):
    try: n=float(value)
    except (ValueError,TypeError): return DEFAULT_PITCH
    return max(0.,min(2.,n)) if math.isfinite(n) else DEFAULT_PITCH


class PitchEffect:
    def __init__(self, semitones=DEFAULT_PITCH, rate=48000):
        self.semitones=clamp_pitch(semitones)
        self.window=max(2,round(rate*.032))
        self.ratio=2**(self.semitones/12.)
        self.history=np.zeros(self.window+2,dtype=np.float32)
        self.phase=0.
        self.max_delay_seconds=self.window/rate if self.semitones else 0.

    def reset(self):
        self.history.fill(0.); self.phase=0.

    def process(self, pcm):
        if not self.semitones or not pcm: return pcm
        x=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
        n=len(x); h=len(self.history)
        signal=np.concatenate((self.history,x))
        t=np.arange(n,dtype=np.float64)
        phase=(self.phase+t*(self.ratio-1.)/self.window)%1.
        other=(phase+.5)%1.
        a=h+t-self.window*(1.-phase)
        b=h+t-self.window*(1.-other)
        def tap(index):
            left=index.astype(np.int64); frac=index-left
            return signal[left]*(1.-frac)+signal[np.minimum(left+1,len(signal)-1)]*frac
        weight=np.sin(np.pi*phase)**2
        y=tap(a)*weight+tap(b)*(1.-weight)
        self.history=signal[-h:].copy()
        self.phase=(self.phase+n*(self.ratio-1.)/self.window)%1.
        return np.rint(np.clip(y,-32768,32767)).astype('<i2').tobytes()


def brighten(samples, rate, semitones=2.0):
    """Offline lively preset: modest pitch lift by resampling, presence EQ,
    conservative loudness normalization. The returned sample count is the actual
    playback duration; callers compute lips/subtitles after this processing.
    This is not a trained child speaker model.
    """
    from scipy.signal import resample_poly, lfilter
    from fractions import Fraction
    x=np.asarray(samples,dtype=np.float32).reshape(-1)
    if not len(x):return x
    x=np.nan_to_num(x,nan=0.,posinf=0.,neginf=0.)
    f=Fraction(2**(-clamp_pitch(semitones)/12.)).limit_denominator(128)
    y=resample_poly(x,f.numerator,f.denominator).astype(np.float32)
    # A gentle high shelf around 1.6 kHz, no long echo/delay or bass boost.
    a=math.exp(-2*math.pi*1600/rate)
    low=lfilter([1-a],[1,-a],y).astype(np.float32)
    y=y+.30*(y-low)
    peak=float(np.max(np.abs(y)))
    rms=float(np.sqrt(np.mean(y*y)))
    if peak>1e-6 and rms>1e-6:y*=min(2.0,.85/peak,.12/rms)
    return np.clip(y,-.85,.85).astype(np.float32)
