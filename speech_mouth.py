"""Audio-driven upper-lip deformation of the original continuous head texture."""
import math
import cv2
import numpy as np

class MouthMotion:
    def __init__(self):
        self.reset()
    def reset(self):
        self.level=0.;self.last=-math.inf;self.opening=0.;self.phase=0.
    def feed(self,level,now):
        self.level=max(0.,min(1.,float(level))) if math.isfinite(float(level)) else 0.
        self.last=now
    def step(self,now,dt):
        target=0. if now-self.last>.13 else min(1.,max(0.,(self.level-.025)/.52))**.72
        rate=27. if target>self.opening else 19.
        self.opening+=(target-self.opening)*(1.-math.exp(-rate*max(0.,dt)))
        if target==0. and self.opening<.025:self.opening=0.
        # Continuous, gentle syllabic bob, amplitude proportional to real playback RMS.
        if self.opening>0.:
            self.phase=(self.phase+2*math.pi*(4.+2.*self.opening)*max(0.,dt))%(2*math.pi)
        else:self.phase=0.
        return self.opening

# Original head coordinates (886 x 1058), along the smile below the nostrils.
_MOUTH_X0=140.0
_MOUTH_X1=645.0
_MOUTH_MID=276.0
_MOUTH_BASE_Y=356.0

def _centerline_y(X):
    # True speech center is the small central notch in the upper lip,
    # not the geometric midpoint of the whole smile line.
    dx=(X-_MOUTH_MID)
    # Base smile seam with a distinct upward notch at the lip center.
    return (_MOUTH_BASE_Y
            + 7.0*((dx/240.0)**2)
            - 19.0*np.exp(-((dx/54.0)**2)))


def deform(src,opening,phase=0.):
    """Warp the original face texture around the upper lip.
    Deformation is centered on the mouth midline so left/right sides move together.
    """
    opening=max(0.,min(1.,float(opening)))
    if opening<.018:return src
    h,w=src.shape[:2];sx=w/886.;sy=h/1058.
    x0=max(0,int(115*sx));x1=min(w,int(math.ceil(670*sx)))
    y0=max(0,int(292*sy));y1=min(h,int(math.ceil(436*sy)))
    if x1<=x0 or y1<=y0:return src
    yy,xx=np.mgrid[y0:y1,x0:x1].astype(np.float32)
    X=xx/sx;Y=yy/sy
    center=_centerline_y(X).astype(np.float32)
    # Symmetric horizontal influence from the mouth center, preserving corners.
    u=np.clip(np.abs((X-_MOUTH_MID))/((_MOUTH_X1-_MOUTH_X0)*0.5),0.,1.)
    taper=(1.-u*u)
    taper=np.clip(taper,0.,1.)**1.35
    # Vertical compact-support window around upper lip area.
    d=Y-center
    window=np.clip(1.-(d/50.)**2,0.,1.)**2
    top=np.clip((Y-296.)/24.,0.,1.)
    bottom=np.clip((430.-Y)/28.,0.,1.)
    # Symmetric opening + subtle shared bob; corners still mostly pinned.
    bob=opening*(4.0+13.0*math.sin(phase))
    stretch=.32*opening
    delta=(bob+stretch*d)*window*taper*top*bottom
    opaque=(src[:,:,3]==255).astype(np.uint8)
    dist=cv2.distanceTransform(opaque,cv2.DIST_L2,5)[y0:y1,x0:x1]/max(1e-6,min(sx,sy))
    safe=np.clip((dist-14.)/28.,0.,1.);safe=safe*safe*(3.-2.*safe)
    mapy=(yy-delta*safe*sy).astype(np.float32)
    warped=cv2.remap(src,xx,mapy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    out=src.copy();region=out[y0:y1,x0:x1]
    mask=(safe>0)&(warped[:,:,3]==255)&(region[:,:,3]==255)
    region[mask,:3]=warped[mask,:3]
    return out
