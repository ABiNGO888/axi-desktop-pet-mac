"""QPainter-only props, no changes to existing artwork."""
from PySide6.QtCore import Qt,QPointF,QRectF
from PySide6.QtGui import QColor,QPen,QBrush,QPolygonF,QPainterPath,QTransform

def draw(p,pose,w,h):
    if pose is None:return
    p.save();p.setTransform(QTransform(),False)
    # Black wire-mesh bin with visible open rim; clipped lattice inside silhouette.
    cx=.94*w;top=.78*h;bw=.18*w;bh=.17*h
    rim=QRectF(cx-bw/2,top-bh*.12,bw,bh*.24)
    body=QPainterPath();body.moveTo(cx-bw/2,top);body.lineTo(cx-bw*.36,top+bh);body.quadTo(cx,top+bh*1.12,cx+bw*.36,top+bh);body.lineTo(cx+bw/2,top);body.closeSubpath()
    p.setOpacity(pose['bin_alpha']);p.setPen(QPen(QColor('#232629'),max(1.,w*.009)));p.setBrush(QColor(40,44,47,105));p.drawPath(body)
    p.save();p.setClipPath(body);p.setPen(QPen(QColor(25,28,31,215),max(.7,w*.004)))
    for i in range(-8,9):
        x=cx+i*bw/9;p.drawLine(QPointF(x-bh*.45,top),QPointF(x+bh*.45,top+bh*1.1));p.drawLine(QPointF(x+bh*.45,top),QPointF(x-bh*.45,top+bh*1.1))
    p.restore();p.setBrush(QColor(20,23,25,180));p.drawEllipse(rim);p.setBrush(Qt.NoBrush);p.drawEllipse(rim)
    p.setOpacity(1.)
    if pose['paper_visible']:
        x,y=pose['paper'];r=max(5.,w*.045);p.translate(x*w,y*h);p.rotate(pose['rotation'])
        points=[(-.85,-.25),(-.62,-.8),(-.12,-.65),(.31,-.96),(.76,-.53),(.9,.02),(.66,.75),(.03,.9),(-.65,.69),(-.94,.3)]
        p.setPen(QPen(QColor('#68676a'),max(.7,w*.006)));p.setBrush(QColor('#f4f0e9'));p.drawPolygon(QPolygonF([QPointF(a*r,b*r) for a,b in points]));p.setPen(QPen(QColor('#a8a3a0'),max(.65,w*.003)))
        for a,b,c,d in [(-.62,-.8,-.1,.1),(-.1,.1,.76,-.53),(-.1,.1,.03,.9),(-.85,-.25,.2,.35),(.2,.35,.66,.75)]:p.drawLine(QPointF(a*r,b*r),QPointF(c*r,d*r))
    p.restore()
