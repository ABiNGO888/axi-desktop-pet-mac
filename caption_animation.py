"""Sentence-by-sentence transcript playback and non-overlapping screen placement."""
import re
from collections import deque

# Keep punctuation/closing quotation marks with the sentence; decimal dots are not breaks.
_END=re.compile(r'[。！？!?；;]+[”’」』】）)]*|\.(?!\d)|\n+')

def sentences(text, final=False):
    text=str(text).strip(); out=[]; start=0
    for m in _END.finditer(text):
        s=text[start:m.end()].strip()
        if s:out.append(s)
        start=m.end()
    rest=text[start:].strip()
    if final and rest:out.append(rest)
    return out

class SentencePlayback:
    def __init__(self):
        self.reset()
    def reset(self):
        self.speaker=None;self.buffer='';self.emitted=0;self.queue=deque();self.current='';self.until=0.;self.finished=False
    def feed(self,speaker,kind,text):
        text=str(text)
        if kind!='delta':text=text.strip()
        if not text and kind!='done':return
        if speaker!=self.speaker or (self.finished and kind!='done'):
            if self.speaker is not None and not self.finished:
                self.queue.extend(sentences(self.buffer,True)[self.emitted:])
            self.speaker=speaker;self.buffer='';self.emitted=0;self.finished=False
        if self.finished and kind=='done' and (not text or text==self.buffer):return
        if kind=='delta':self.buffer+=text
        elif text.strip():self.buffer=text.strip()
        items=sentences(self.buffer,kind=='done')
        for s in items[self.emitted:]:self.queue.append(s)
        self.emitted=max(self.emitted,len(items))
        if kind=='done':self.finished=True
    def sample(self,now):
        if now>=self.until:
            self.current=self.queue.popleft() if self.queue else ''
            self.until=now+max(2.,min(8.,.22*len(self.current)+.7)) if self.current else 0.
        return self.current

def place_caption(pet,screen,measure,gap=6):
    """Rectangles (x,y,w,h). Try sides then above/below, never intersect pet."""
    x,y,w,h=pet;sx,sy,sw,sh=screen
    right=sx+sw;bottom=sy+sh
    candidates=[('left',x-gap-sx,sh),('right',right-x-w-gap,sh),('above',sw,y-gap-sy),('below',sw,bottom-y-h-gap)]
    # Prefer the roomier horizontal side, then vertical alternatives.
    candidates[:2]=sorted(candidates[:2],key=lambda a:a[1],reverse=True)
    for side,mw,mh in candidates:
        if mw<76 or mh<42:continue
        bw,bh=measure(min(340,int(mw)))
        if bw>mw or bh>mh:continue
        if side in ('left','right'):
            bx=x-gap-bw if side=='left' else x+w+gap
            face_y=y+int(h*.22)
            by=max(sy,min(bottom-bh,face_y))
        else:
            bx=max(sx,min(right-bw,x+(w-bw)//2))
            by=y-gap-bh if side=='above' else y+h+gap
        if bx>=sx and by>=sy and bx+bw<=right and by+bh<=bottom:return side,(int(bx),int(by),int(bw),int(bh))
    return None


def place_face_caption(face,screen,measure,blocked,gap=3,max_width=280):
    """Anchor to the rendered head, not the transparent widget rectangle.
    Try the closest side first; avoid all visible pixels via blocked(rect).
    Only use short offsets when a neighboring prop blocks the bubble.
    """
    x,y,w,h=face; sx,sy,sw,sh=screen; right=sx+sw; bottom=sy+sh
    cy=y+h*.57
    sides=[('left',x-gap-sx),('right',right-x-w-gap)]
    sides.sort(key=lambda a:a[1],reverse=True)
    for extra in (0,4,8,12):
        for side,room in sides:
            if room-extra<76:continue
            bw,bh=measure(min(max_width,int(room-extra)))
            if bw>room-extra or bh>sh:continue
            bx=x-gap-extra-bw if side=='left' else x+w+gap+extra
            for dy in (0,-8,8,-16,16):
                by=max(sy,min(bottom-bh,round(cy-bh/2+dy)))
                rect=(int(bx),int(by),int(bw),int(bh))
                if not blocked(rect):return side,rect
    for side,room in [('above',y-gap-sy),('below',bottom-y-h-gap)]:
        if room<42:continue
        bw,bh=measure(min(max_width,sw))
        if bh>room or bw>sw:continue
        rect=(int(max(sx,min(right-bw,x+(w-bw)/2))),int(y-gap-bh if side=='above' else y+h+gap),int(bw),int(bh))
        if not blocked(rect):return side,rect
    return None

class ReplyCaption:
    """Display the latest spoken sentence immediately, not a delayed transcript queue."""
    def __init__(self):
        self.reset()
    def reset(self):
        self.buffer='';self.current='';self.until=0.;self.finished=False
    def feed(self,speaker,kind,text,now):
        if speaker!='阿蜥':return
        text=str(text)
        if kind=='delta':
            if self.finished:self.reset()
            self.buffer+=text
        elif kind in ('partial','done'):
            if text.strip():self.buffer=text.strip()
        else:return
        self.finished=kind=='done'
        parts=sentences(self.buffer,True)
        if parts:
            self.current=self.buffer
            self.until=now+max(3.,min(8.,.22*len(self.current)+.7))
    def sample(self,now,speaking=False):
        if speaking and self.current:
            self.until=max(self.until,now+1.2)
        if now>=self.until:
            self.current=''
        return self.current
