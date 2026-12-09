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
    for size in range(max_size,min_size-1,-1):
        measure,line_height=metrics(size);lines=wrap(text,width,measure)
        if len(lines)*line_height<=height and all(measure(x)<=width for x in lines):return size,lines,line_height
    measure,line_height=metrics(min_size);lines=wrap(text,width,measure);n=max(1,int(height//line_height))
    if len(lines)>n:
        lines=lines[:n]
        # Ellipsize after a complete wrapping unit; never cut an English token.
        last=lines[-1].rstrip()
        if last and not last.endswith('…'):last+='…'
        lines[-1]=last or '…'
    return min_size,lines,line_height


def render(base,manifest,index,text):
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
        size,lines,lh=fit(text,w-6,h-6,metrics);p.setFont(font(size));fm=QFontMetricsF(font(size));top=y+(h-len(lines)*lh)/2
        for j,line in enumerate(lines):
            line_width=max(1.0,fm.horizontalAdvance(line));sx=horizontal_scale(line,w-6,fm.horizontalAdvance)
            baseline=top+j*lh+(lh-fm.height())/2+fm.ascent()
            p.save();p.translate(x+w/2,0);p.scale(sx,1)
            p.drawText(QPointF(-line_width/2,baseline),line)
            p.restore()
    finally:p.end()
    return im
