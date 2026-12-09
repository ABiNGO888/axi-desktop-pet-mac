"""Repaint only the QR inset of the existing sign frames, retaining original alpha and arm."""
from pathlib import Path
import json
from PIL import Image, ImageDraw, ImageFont
import numpy as np
R=Path(__file__).resolve().parent; src=R/'assets/props/claw_sign'; dest=R/'assets/props/task_sign';dest.mkdir(exist_ok=True)
m=json.loads((src/'manifest.json').read_text()); q=m['pixel_ratio']; scale=m['board_width']/683
# Same white inset and QR placement as original source. QR artwork is confined to 550x550.
face=Image.new('RGBA',(683,642));d=ImageDraw.Draw(face);d.rounded_rectangle((31,30,651,611),radius=100,fill='white')
font=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',116,index=3)
d.text((341,242),'任務已',font=font,anchor='mm',fill=(41,58,36,255));d.text((341,392),'完成！',font=font,anchor='mm',fill=(41,58,36,255))
for i,n in enumerate(m['frames']):
    original=Image.open(src/n).convert('RGBA'); w=m['poses'][i]['wrist']; hand_scale=m['hand_scale']; bx=w[0]+(59.5-76)*hand_scale-m['board_width']/2; by=w[1]-193*hand_scale+.6-642*scale
    patch=face.resize((round(683*scale*q),round(642*scale*q)),Image.Resampling.LANCZOS)
    layer=Image.new('RGBA',original.size);layer.paste(patch,(round(bx*q),round(by*q)))
    a=np.array(original);b=np.array(layer); mask=(b[:,:,3]>0)&(a[:,:,3]>0)
    weight=b[:,:,3:4].astype(float)/255; a[:,:,:3]=np.where(mask[:,:,None],np.round(b[:,:,:3]*weight+a[:,:,:3]*(1-weight)),a[:,:,:3]).astype('uint8')
    Image.fromarray(a).save(dest/n,optimize=True)
print('task frames:',len(m['frames']))
