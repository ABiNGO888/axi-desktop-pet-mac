"""Click-through, non-activating comic bubble on a separate window."""
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QPainter,QPainterPath,QColor,QPen,QFont,QFontMetrics
from PySide6.QtWidgets import QWidget,QApplication
from caption_animation import place_face_caption
import numpy as np
import math
import time
from PySide6.QtGui import QImage

class CaptionWindow(QWidget):
    def __init__(self,pet):
        super().__init__(pet,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowDoesNotAcceptFocus|Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground);self.setAttribute(Qt.WA_ShowWithoutActivating);self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._last_layout=None;self._last_layout_at=0.
        self.pet=pet;self.text='';self._head_cache=None;self.side='left';self.fixed_lines=False;self.font=QFont('Microsoft YaHei UI');self.font.setPixelSize(17);self.font.setBold(True)
    def sync(self,text,single_line=False,fixed_lines=False):
        if not text or not self.pet.isVisible():self.hide();self._last_layout=None;return
        g=self.pet.frameGeometry();screen=QApplication.screenAt(g.center()) or self.pet.screen()
        if not screen:self.hide();return
        a=screen.availableGeometry()
        layout_key=(text,g.x(),g.y(),g.width(),g.height(),a.x(),a.y(),a.width(),a.height(),single_line,fixed_lines)
        now=time.monotonic()
        if self.isVisible() and self._last_layout==layout_key and now-self._last_layout_at<.25:return
        self._last_layout=layout_key;self._last_layout_at=now
        self.font.setPixelSize(max(13,min(24,round(self.pet._content_width()*.078))))
        fm=QFontMetrics(self.font)
        def measure(maxw):
            if fixed_lines:
                lines=text.split("\n")
                ideal=max(76,max(fm.horizontalAdvance(line) for line in lines)+36)
                # Preserve exactly two lines: reduce font if the available side is narrow.
                return min(maxw,ideal),max(42,len(lines)*fm.lineSpacing()+30)
            # Ordinary speech may wrap naturally.
            ideal=max(76,fm.horizontalAdvance(text)+36)
            w=min(maxw,ideal)
            r=fm.boundingRect(0,0,w-32,100000,Qt.TextFlag.TextWrapAnywhere.value,text)
            return w,max(42,r.height()+30)
        # Grab the painted pet (not the desktop) so the bubble can use its transparent margins.
        # This also keeps the head transform synchronized with the current painted frame.
        pm=self.pet.head_pm
        if pm is None or pm.isNull():self.hide();return
        key=pm.cacheKey()
        if self._head_cache is None or self._head_cache[0]!=key:
            arr,_=self.pet._texture(pm,'caption_head')
            yy,xx=np.nonzero(arr[:,:,3]>24)
            if not len(xx):self.hide();return
            self._head_cache=(key,(int(xx.min()),int(yy.min()),int(xx.max())+1,int(yy.max())+1))
        l,t,r,b=self._head_cache[1]
        # Repaint only for an active caption. The separate bubble is not a child in the grab.
        img=self.pet.grab().toImage().convertToFormat(QImage.Format_RGBA8888)
        if img.isNull():self.hide();return
        pixels=np.frombuffer(img.constBits(),dtype=np.uint8).reshape(img.height(),img.bytesPerLine())[:,:img.width()*4].reshape(img.height(),img.width(),4)
        mask=pixels[:,:,3]>24
        kx=img.width()/max(1,self.pet.width());ky=img.height()/max(1,self.pet.height())
        origin=self.pet.mapToGlobal(self.pet.rect().topLeft());ox,oy=origin.x(),origin.y()
        pts=[self.pet._scale_pt_win(*self.pet._head_map(x,y)[:2]) for x,y in ((l,t),(r,t),(l,b),(r,b))]
        x0=math.floor(min(x for x,y in pts));y0=math.floor(min(y for x,y in pts));x1=math.ceil(max(x for x,y in pts));y1=math.ceil(max(y for x,y in pts))
        face=(ox+x0,oy+y0,x1-x0,y1-y0)
        def blocked(rect):
            x,y,w,h=rect
            # 2px safety margin outside the entire comic window, including its pointer.
            L=max(0,math.floor((x-ox-2)*kx));T=max(0,math.floor((y-oy-2)*ky))
            R=min(img.width(),math.ceil((x+w-ox+2)*kx));B=min(img.height(),math.ceil((y+h-oy+2)*ky))
            return L<R and T<B and bool(mask[T:B,L:R].any())
        result=place_face_caption(face,(a.x(),a.y(),a.width(),a.height()),measure,blocked,max_width=420 if (single_line or fixed_lines) else 280)
        if not result:self.hide();return
        side,rect=result;changed=(text!=self.text or side!=self.side or fixed_lines!=self.fixed_lines);self.text=text;self.side=side;self.fixed_lines=fixed_lines
        if (self.x(),self.y(),self.width(),self.height())!=rect:self.setGeometry(*rect);changed=True
        if not self.isVisible():self.show();changed=True
        if changed:self.update()
    def paintEvent(self,event):
        # macOS 透明 Tool 窗口隐藏后，最后一帧气泡会残留在图层合成里
        # （Windows 无此问题），表现为尾巴旁一块米白描边“影子/残影”。
        # 整帧先画到全新透明画布，再用 Source 整体覆盖窗口，杜绝旧帧残留。
        buf=QImage(self.size(), QImage.Format_ARGB32_Premultiplied);buf.fill(0)
        p=QPainter(buf)
        p.setRenderHint(QPainter.Antialiasing);p.setFont(self.font)
        r=QRectF(9,9,self.width()-18,self.height()-18);l,t,rr,b=r.left(),r.top(),r.right(),r.bottom();cx,cy=r.center().x(),r.center().y()
        path=QPainterPath();path.moveTo(l,t)
        if self.side=='below':path.lineTo(cx-7,t);path.lineTo(cx,2);path.lineTo(cx+7,t)
        path.lineTo(rr,t)
        if self.side=='left':path.lineTo(rr,cy-7);path.lineTo(self.width()-2,cy);path.lineTo(rr,cy+7)
        path.lineTo(rr,b)
        if self.side=='above':path.lineTo(cx+7,b);path.lineTo(cx,self.height()-2);path.lineTo(cx-7,b)
        path.lineTo(l,b)
        if self.side=='right':path.lineTo(l,cy+7);path.lineTo(2,cy);path.lineTo(l,cy-7)
        path.closeSubpath();ink=QColor('#2E3827');p.setPen(QPen(ink,2));p.setBrush(QColor(255,255,249,252));p.drawPath(path)
        p.setPen(ink)
        area=r.adjusted(7,4,-7,-4)
        if self.fixed_lines:
            font=QFont(self.font);lines=self.text.split("\n")
            while font.pixelSize()>7 and max(QFontMetrics(font).horizontalAdvance(line) for line in lines)>area.width():
                font.setPixelSize(font.pixelSize()-1)
            p.setFont(font);step=QFontMetrics(font).lineSpacing();y=area.center().y()-len(lines)*step/2
            for line in lines:
                p.drawText(QRectF(area.x(),y,area.width(),step),Qt.AlignCenter,line);y+=step
        else:
            p.drawText(area,Qt.AlignCenter|Qt.TextWrapAnywhere,self.text)
        p.end()
        # 用 Source 一次性整体覆盖窗口，窗口像素每帧全新，不会残留旧气泡。
        w=QPainter(self);w.setCompositionMode(QPainter.CompositionMode_Source)
        w.drawImage(0,0,buf);w.end()
