"""Board-local geometry and measured wrapping, independent of Qt for unit tests.

Latin words are atomic wrapping units: names such as WorkBuddy, Claude Code,
Codex and identifiers are never split between letters. CJK text remains
character-wrapped. An unusually long single Latin token is horizontally
compressed as a whole rather than broken or clipped mid-word.
"""
import unicodedata


def rectangles(manifest,index):
    m=manifest; q=m['pixel_ratio']; s=m['board_width']/683; w=m['poses'][index]['wrist']; h=m['hand_scale']
    x=w[0]+(59.5-76)*h-m['board_width']/2;y=w[1]-193*h+.6-642*s
    def rect(a,b,c,d):return ((x+a*s)*q,(y+b*s)*q,(c-a)*s*q,(d-b)*s*q)
    return rect(31,30,651,611),rect(91,100,592,542),100*s*q


_WORD_JOINERS = {"'", "’", "-", "‐", "‑", "‒", "–", "—", ".", "/", "+", "_", "#"}
_CLOSING_PUNCTUATION = set(",，。！？!?、：:；;）)]}》」』〉”’…%％")
_OPENING_PUNCTUATION = set("（([{《「『〈“‘")


def _latin_word_char(ch):
    if not ch.isalnum():
        return False
    # ASCII alphanumerics and accented Latin letters belong to one word.
    return ch.isascii() or 'LATIN' in unicodedata.name(ch, '')


def _tokens(text):
    """Split text into atomic Latin words, whitespace, CJK chars and punctuation."""
    out=[];i=0;n=len(text)
    while i<n:
        ch=text[i]
        if ch.isspace():
            j=i+1
            while j<n and text[j].isspace():j+=1
            out.append(text[i:j]);i=j;continue
        if _latin_word_char(ch):
            j=i+1
            while j<n:
                if _latin_word_char(text[j]):
                    j+=1;continue
                # Keep apostrophes, hyphens, dots, slashes and similar joiners
                # inside a token only when another Latin/digit char follows.
                if text[j] in _WORD_JOINERS and j+1<n and _latin_word_char(text[j+1]):
                    j+=2
                    while j<n and _latin_word_char(text[j]):j+=1
                    continue
                break
            # Keep language/type suffixes such as C++, C# and F# attached.
            while j<n and text[j] in '+#' and (j+1==n or text[j+1] in '+#' or not _latin_word_char(text[j+1])):
                j+=1
            out.append(text[i:j]);i=j;continue
        # CJK ideographs/kana/hangul and punctuation are measured one glyph at a time.
        out.append(ch);i+=1
    return out


def wrap(text,width,measure):
    """Wrap by whole Latin words and individual non-Latin glyphs."""
    lines=[]
    for paragraph in str(text).split('\n'):
        line='';pending_space=''
        for token in _tokens(paragraph):
            if token.isspace():
                if line:pending_space+=token
                continue
            if token in _CLOSING_PUNCTUATION and line:
                line+=token;pending_space='';continue
            candidate=line+pending_space+token
            if not line or measure(candidate)<=width:
                line=candidate;pending_space='';continue
            # Never leave an opening bracket at the end of a line.
            if line and line[-1] in _OPENING_PUNCTUATION:
                line+=token;pending_space='';continue
            lines.append(line.rstrip())
            line=token.lstrip();pending_space=''
        lines.append(line.rstrip())
    return lines


def horizontal_scale(line,width,measure):
    """Scale a complete line to the safe width; never split an oversized word."""
    measured=max(1.0,float(measure(line)))
    return min(1.0,max(1.0,float(width))/measured)


def fit(text,width,height,metrics,min_size=14,max_size=78):
    """Largest size that fits, preferring wraps that do not leave a widow."""
    def search(strict):
        for size in range(max_size,min_size-1,-1):
            measure,line_height=metrics(size);lines=wrap(text,width,measure)
            if len(lines)*line_height<=height and all(measure(x)<=width for x in lines):
                # 「牌面改成四／行」这种只剩一两个字的尾巴很丑，先试不带孤行的字号。
                if strict and len(lines)>1 and measure(lines[-1])<width*0.22:continue
                return size,lines,line_height
        return None
    got=search(True) or search(False)
    if got:return got
    measure,line_height=metrics(min_size);lines=wrap(text,width,measure);n=max(1,int(height//line_height))
    if len(lines)>n:
        lines=lines[:n]
        # Ellipsize after a complete wrapping unit; never cut an English token.
        last=lines[-1].rstrip()
        if last and not last.endswith('…'):last+='…'
        lines[-1]=last or '…'
    return min_size,lines,line_height


def render(base,manifest,index,text,sub=None,head=None):
    """Draw the board text.

    text: headline (the reminder / task itself), auto-fitted to the board.
    head: optional small print ABOVE the headline, one line per '\\n'
          (task sign uses it for 「Agent 名」+「任務已完成！」).
    sub : optional small print BELOW the headline, one line per '\\n'.
          Small lines are horizontally squeezed to the safe width instead of
          wrapping, so the block always keeps exactly the lines it was given.
    """
    from PySide6.QtCore import QRectF,Qt,QPointF
    from PySide6.QtGui import QPainter,QFont,QFontMetricsF,QColor
    im=base.copy();face,safe,radius=rectangles(manifest,index);p=QPainter(im)
    try:
        p.setRenderHint(QPainter.Antialiasing,True);p.setRenderHint(QPainter.TextAntialiasing,True)
        # Preserve every pixel of the source alpha, including early-frame reveal mask.
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.setPen(Qt.NoPen);p.setBrush(QColor('white'));p.drawRoundedRect(QRectF(*face),radius,radius)
        x,y,w,h=safe;p.setClipRect(QRectF(*safe));p.setPen(QColor('#293a24'))
        def font(size):
            f=QFont();f.setBold(True);f.setPixelSize(size);return f
        def metrics(size):
            fm=QFontMetricsF(font(size));return fm.horizontalAdvance,fm.height()+2
        inner_w=w-6
        head_lines=[s.strip() for s in str(head).split('\n') if s.strip()] if head else []
        sub_lines=[s.strip() for s in str(sub).split('\n') if s.strip()] if sub else []
        head_font=0
        if head_lines and not sub_lines:
            # 任务牌：软件名 + 完成的事，两行都用大字，整体居中。
            gap=max(12.,h*0.07);avail=h-6-gap;cap=72
            for _ in range(3):
                hs,hwrapped,hlh=fit('\n'.join(head_lines),inner_w,avail*0.34,metrics,min_size=16,max_size=cap)
                hh=len(hwrapped)*hlh
                size,lines,lh=fit(text,inner_w,avail-hh,metrics,min_size=14,max_size=108)
                newcap=max(18,int(size*1.25))
                if hs<=newcap or cap<=newcap:break
                cap=newcap
            head_lines=hwrapped;head_font=hs;sfm=QFontMetricsF(font(hs));slh=hlh
            total=hh+gap+len(lines)*lh
            top=y+max(0.,(h-total)/2.)
        elif head_lines or sub_lines:
            # 闹钟牌：事项大字 + 下方小提示。
            size,lines,lh=fit(text,inner_w,(h-6)*0.52,metrics,min_size=14,max_size=108)
            ssize=max(15,min(40,int(round(size*0.46))))
            sfm=QFontMetricsF(font(ssize));slh=sfm.height()+2
            gap=max(10.,h*0.055)
            total=len(lines)*lh+(len(head_lines)*slh+gap if head_lines else 0)+(len(sub_lines)*slh+gap if sub_lines else 0)
            top=y+max(0.,(h-total)/2.)
        else:
            size,lines,lh=fit(text,inner_w,h-6,metrics);top=y+(h-len(lines)*lh)/2
        head_h=0.
        if head_lines:
            p.setFont(font(head_font or ssize));p.setPen(QColor('#33462d' if head_font else '#4f6247'))
            for j,line in enumerate(head_lines):
                line_width=max(1.0,sfm.horizontalAdvance(line));sx=horizontal_scale(line,inner_w,sfm.horizontalAdvance)
                baseline=top+j*slh+(slh-sfm.height())/2+sfm.ascent()
                p.save();p.translate(x+w/2,0);p.scale(sx,1)
                p.drawText(QPointF(-line_width/2,baseline),line)
                p.restore()
            head_h=len(head_lines)*slh+gap
        p.setFont(font(size));fm=QFontMetricsF(font(size));p.setPen(QColor('#293a24'))
        body_top=top+head_h
        for j,line in enumerate(lines):
            line_width=max(1.0,fm.horizontalAdvance(line));sx=horizontal_scale(line,inner_w,fm.horizontalAdvance)
            baseline=body_top+j*lh+(lh-fm.height())/2+fm.ascent()
            p.save();p.translate(x+w/2,0);p.scale(sx,1)
            p.drawText(QPointF(-line_width/2,baseline),line)
            p.restore()
        if sub_lines:
            p.setFont(font(ssize));p.setPen(QColor('#41503a'))
            sub_top=body_top+len(lines)*lh+gap
            for j,line in enumerate(sub_lines):
                line_width=max(1.0,sfm.horizontalAdvance(line));sx=horizontal_scale(line,inner_w,sfm.horizontalAdvance)
                baseline=sub_top+j*slh+(slh-sfm.height())/2+sfm.ascent()
                p.save();p.translate(x+w/2,0);p.scale(sx,1)
                p.drawText(QPointF(-line_width/2,baseline),line)
                p.restore()
    finally:p.end()
    return im
