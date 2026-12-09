"""Extract approved bent arms and right tongue, no generated replacement pixels."""
from PIL import Image, ImageDraw
from pathlib import Path
import numpy as np,json
R=Path(__file__).resolve().parent
src=Image.open(R/'reference/idle_pose_approved.png').convert('RGBA')
# Coordinates on the half-resolution visual reference; mask at native resolution.
shapes={
'left': ([(294,385),(308,397),(303,410),(296,436),(308,438),(319,433),(332,434),(343,440),(350,449),(354,460),(352,466),(346,468),(340,466),(339,476),(333,479),(326,473),(322,481),(316,484),(308,478),(301,467),(291,468),(279,469),(270,465),(265,461),(263,451),(266,436),(276,410),(287,390)],(294,392)),
'right': ([(457,383),(467,407),(472,431),(473,448),(469,466),(463,473),(454,475),(441,471),(429,467),(423,472),(418,481),(412,484),(406,481),(403,473),(397,478),(391,477),(387,472),(388,465),(382,468),(377,463),(378,455),(385,445),(395,438),(406,434),(419,436),(441,442),(443,430),(443,405),(448,396)],(455,392)),
'right_tongue': ([(443,312),(455,309),(470,306),(480,302),(484,308),(489,316),(493,328),(491,331),(478,326),(474,342),(471,345),(467,340),(459,329)],None)
}
meta={}
for key,(poly,root) in shapes.items():
 mask=Image.new('L',src.size);ImageDraw.Draw(mask).polygon([(int(x*2),int(y*2)) for x,y in poly],fill=255)
 a=np.array(mask,dtype=float)
 if root:
  # Fade only the internal shoulder cut into the existing green torso.
  y=np.arange(src.height)[:,None]/2
  a*=np.clip((y-(root[1]-9))/17,0,1)
 mask=Image.fromarray(a.astype('uint8'));im=src.copy();im.putalpha(mask);box=mask.getbbox();im=im.crop(box)
 name='idle_pose_'+key+'.png';im.save(R/'assets/props'/name)
 meta[key]={'file':'assets/props/'+name,'root':[root[0]*2-box[0],root[1]*2-box[1]] if root else None,'size':list(im.size)}
(R/'assets/props/idle_pose.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
