"""Import the supplied original two-arm PNG without drawing new art.
The shoulder white halo is excluded; RGB in retained art is unchanged.
Coordinates calibrated to this exact 1774x887 reference.
"""
from pathlib import Path
import sys,json
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parent; P=ROOT/'assets/props'
source=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'reference/双手素材_用户原图.png'
im=Image.open(source).convert('RGBA'); assert im.size==(1774,887),'Different source: recalibrate before importing'
meta={}; joints={}
for side,box in [('left',(445,100,730,805)),('right',(1045,100,1325,805))]:
    arr=np.array(im.crop(box)); rgb=arr[:,:,:3].astype(float); a=arr[:,:,3].astype(float)
    # Suppress neutral white/gray fringe; preserve original green/black outline.
    chroma=np.minimum(rgb[:,:,1]-rgb[:,:,0],rgb[:,:,1]-rgb[:,:,2]); mask=np.clip((chroma-3)/12,0,1)
    a*=mask; a[a<8]=0; arr[:,:,3]=a.astype('uint8')
    nz=np.where(arr[:,:,3]>35); x0,x1=max(0,nz[1].min()-2),min(arr.shape[1],nz[1].max()+3); y1=min(arr.shape[0],nz[0].max()+3)
    arr=arr[:y1,x0:x1].copy(); H,W=arr.shape[:2]; wrist=525 # source y=625, before palm flare
    # Very short alpha feather at the real shoulder, not a painted joint.
    arr[:24,:,3]=(arr[:24,:,3]*np.linspace(0,1,24)[:,None]).astype('uint8')
    def save(name,data):
        p=P/name; Image.fromarray(data).save(p,optimize=True); return 'assets/props/'+name
    def center(row):
        xs=np.flatnonzero(arr[row,:,3]>55); return float((xs[0]+xs[-1])/2)
    cx=center(wrist); hand=arr[wrist:].copy(); hh,hw=hand.shape[:2]
    # Measured digit center columns for this exact source. The short lateral
    # digit is not a local maximum of the bottom silhouette, so mark separately.
    peaks=([28,95,176,221] if side=='left' else [20,66,146,210])
    # Derived compatibility crops are not used by continuous runtime skinning.
    upper=arr[:wrist+8].copy(); palm=hand[:max(1,int(hh*.63))].copy()
    item={'file':save(f'arm_sprite_{side}.png',arr),'w':W,'h':H,'top_x':center(30)/W,'mid_x':center(H//2)/W,'bottom_x':cx/W,'top_w':int((arr[30,:,3]>55).sum()),'bottom_w':int((arr[wrist,:,3]>55).sum()),'upper_file':save(f'arm_upper_{side}.png',upper),'upper_w':W,'upper_h':len(upper),'hand_file':save(f'hand_sprite_{side}.png',hand),'hand_w':W,'hand_h':hh,'hand_top_x':cx/W,'hand_cut':wrist,'wrist_row':wrist,'wrist_center':cx,'finger_centers':peaks,'source_box':[box[0]+int(x0),box[1],box[0]+int(x1),box[1]+int(y1)]}
    fingers=[]; bounds=[0]+[(a+b)//2 for a,b in zip(peaks,peaks[1:])]+[W]; cut=int(hh*.46)
    for i,(a,b) in enumerate(zip(bounds,bounds[1:])):
        piece=hand[cut:,a:b].copy(); fingers.append({'file':save(f'finger_{side}_{i}.png',piece),'x':a,'y':cut,'w':b-a,'h':hh-cut,'amp':1.0})
    joints[side]={'palm':save(f'palm_{side}.png',palm),'palm_w':W,'palm_h':len(palm),'fingers':fingers}
    meta[side]=item; print(side,arr.shape,'wrist',wrist,cx,'tips',peaks)
for name,data in [('arm_sprite.json',meta),('hand_joints.json',joints)]: (P/name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
