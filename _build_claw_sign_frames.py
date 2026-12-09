"""37 planar two-bone poses. Upright rigid hand/board; fixed shoulder; no rotation of sign or projection."""
from pathlib import Path
import json,math
import numpy as np
from PIL import Image,ImageDraw
R=Path(__file__).resolve().parent; D=R/'assets/props/claw_sign';D.mkdir(exist_ok=True)
W,H,Q,N=280,350,3,37
PIVOT=np.array([130.746,226.94]); BOARD_WIDTH=124.2
L1,L2=42.,42.
# Slimmer continuous arm; smaller hand kept readable. Board remains unchanged.
HAND_SCALE=.195; BOARD_SCALE=BOARD_WIDTH/683
src=Image.open(R/'reference/approved_claw_sign.png').convert('RGBA')
board=src.crop((183,152,866,794));d=ImageDraw.Draw(board)
d.rounded_rectangle((31,30,651,611),radius=100,fill=(255,255,255,255))
qr=Image.open(R/'reference/小程序二维码-圆形.png').convert('RGBA');qr=qr.crop(qr.getbbox()).resize((550,550),Image.Resampling.LANCZOS)
board.alpha_composite(qr,((board.width-550)//2,(board.height-550)//2))
# The approved grip includes the pole segment above the fingers; trim the lower
# edge along the wrist so the new arm connects beneath the original hand.
hand=src.crop((494,794,635,1002)); mask=Image.new('L',hand.size);ImageDraw.Draw(mask).polygon([(0,0),(141,0),(141,190),(111,195),(77,205),(42,198),(0,197)],fill=255)
from PIL import ImageChops
hand.putalpha(ImageChops.multiply(hand.getchannel('A'),mask))
ref=src.copy();ref.alpha_composite(board,(183,152));ref.crop(ref.getbbox()).save(R/'reference/claw_sign_extracted.png')
# Original arm colours, sampled from the approved sprite. The shoulder root is
# immutable; a single quadratic skin curve replaces the visible elbow hinge.
def smooth(t):t=max(0.,min(1.,float(t)));return t*t*(3.-2.*t)
def mix(a,b,u):return np.array(a)*(1-u)+np.array(b)*u
# Wrist coordinates are relative to the fixed shoulder: behind -> right -> up.
# Single cubic trajectory: move out and up continuously, with easing only at endpoints.
PATH=np.array([[-8.,23.],[38.,30.],[65.,-3.],[39.,-38.]])
def pose(t):
 u=smooth(t);v=1-u
 delta=v**3*PATH[0]+3*v*v*u*PATH[1]+3*v*u*u*PATH[2]+u**3*PATH[3]
 wrist=PIVOT+delta
 # Control point stays near the shoulder and bows gently outward. No discrete
 # elbow pivot is rendered, so the limb reads as one continuous piece.
 control=PIVOT+np.array([max(-4.,delta[0]*.72),delta[1]*.30-1.5])
 return control,wrist
hi=6
# Board remains upright and centered on its pole; extra transparent right margin.
def put(im,piece,xy,scale):
 tile=piece.resize((round(piece.width*scale*hi),round(piece.height*scale*hi)),Image.Resampling.LANCZOS)
 im.alpha_composite(tile,tuple(round(x*hi) for x in xy))
def render(t):
 out=Image.new('RGBA',(W*hi,H*hi));front=out.copy()
 control,wrist=pose(t)
 # One continuous shoulder-to-wrist quadratic curve; no elbow dot, hinge or roll.
 ts=np.linspace(0,1,110)
 pts=(1-ts[:,None])**2*PIVOT+2*ts[:,None]*(1-ts[:,None])*control+ts[:,None]**2*wrist
 for _ in range(4):pts[1:-1]=(pts[:-2]+2*pts[1:-1]+pts[2:])/4
 draw=ImageDraw.Draw(out)
 tangent=np.gradient(pts,axis=0);tangent/=np.maximum(np.linalg.norm(tangent,axis=1)[:,None],1e-8)
 normal=np.column_stack([-tangent[:,1],tangent[:,0]])
 for width,col,shift in [(13.0,(24,44,23,255),0),(10.0,(106,180,75,255),0),(7.4,(132,204,107,255),-.4)]:
  center=pts+np.array([shift,0]);r=width/2
  outline=np.vstack([center+normal*r,(center-normal*r)[::-1]])
  draw.polygon([tuple(v*hi) for v in outline],fill=col)
  for x,y in (center[0]*hi,center[-1]*hi):
   rr=r*hi;draw.ellipse((x-rr,y-rr,x+rr,y+rr),fill=col)
 # Source grip's wrist at (76,193), pole at x59. Keep its orientation and scale.
 hand_xy=wrist-np.array([76.,193.])*HAND_SCALE
 pole_x=hand_xy[0]+59.5*HAND_SCALE
 # Preserve previous board height by extending only the handle above the smaller grip.
 joint_y=wrist[1]-193*HAND_SCALE+.6
 bx=pole_x-BOARD_WIDTH/2; by=joint_y-board.height*BOARD_SCALE
 pole=src.crop((529,794,579,850))
 pole=pole.resize((round(50*HAND_SCALE*hi),round((hand_xy[1]-joint_y+2)*hi)),Image.Resampling.LANCZOS)
 out.alpha_composite(pole,(round((pole_x-25*HAND_SCALE)*hi),round(joint_y*hi)))
 put(out,board,(bx,by),BOARD_SCALE)
 put(out,hand,hand_xy,HAND_SCALE)
 put(front,hand,hand_xy,HAND_SCALE)
 ImageDraw.Draw(front).rectangle((0,0,round(158*hi),H*hi),fill=(0,0,0,0))
 # Early frames are occluded behind the torso; slide into view at its right edge.
 # This is an XY reveal mask, not depth squash, and is removed before the lift.
 reveal=smooth(t/.55);clip_x=151*(1-reveal)-30*reveal
 if clip_x>0:
  for img in (out,front):ImageDraw.Draw(img).rectangle((0,0,round(clip_x*hi),H*hi),fill=(0,0,0,0))
 if t<=.001:out=Image.new('RGBA',out.size);front=Image.new('RGBA',front.size)
 # Fade the prop in only while hidden at the back. The full-size hand never rolls.
 if 0<t<.22:
  for img in (out,front):img.putalpha(img.getchannel('A').point(lambda a:round(a*smooth(t/.22))))
 return out.resize((W*Q,H*Q),Image.Resampling.LANCZOS),front.resize((W*Q,H*Q),Image.Resampling.LANCZOS)
frames=[];fronts=[];poses=[]
for i in range(N):
 t=i/(N-1);a,b=render(t);name=f'frame_{i:02d}.png';fn=f'grip_{i:02d}.png';a.save(D/name,optimize=True);b.save(D/fn,optimize=True);frames.append(name);fronts.append(fn);e,w=pose(t);poses.append({'root':PIVOT.tolist(),'control':e.tolist(),'wrist':w.tolist()})
(D/'manifest.json').write_text(json.dumps(dict(version=8,board_mount_u=.5,content_width=231,animation='xy_fixed_shoulder_bezier_no_joint_no_roll',board_scale_multiplier=1.15,board_width=BOARD_WIDTH,hand_scale=HAND_SCALE,pivot=PIVOT.tolist(),root_anchor='arms.shoulder_uv.right',reference_body_height=276,reference_person_scale=.6,canvas=[W,H],pixel_ratio=Q,frames=frames,grip_frames=fronts,poses=poses,rise_seconds=.78,hold_seconds=7.,fall_seconds=.85,side='right',source='reference/approved_claw_sign.png',qr_source='reference/小程序二维码-圆形.png'),ensure_ascii=False,indent=2),encoding='utf-8')
