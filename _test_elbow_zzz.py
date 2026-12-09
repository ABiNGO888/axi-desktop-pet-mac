"""Offline regression of typing elbow and compact sleep glyph positions."""
import math, json
from pathlib import Path
import numpy as np
from PIL import Image
import animation_rig as rig
import hand_animation as ha
ROOT=Path(__file__).resolve().parent
cfg=json.loads((ROOT/'config.json').read_text()); meta=json.loads((ROOT/'assets/props/arm_sprite.json').read_text())
ac=cfg['arms']; kb=cfg['props']['keyboard']; rc=cfg['rig']; kx=ac['sprite_w']; hs=ac['hand_scale']; bend=-ac['typing_elbow_out_px']
count=0; maxerr=0.; minbulge=100.
for lean in (-11,0,11):
    for code in ha.KEYS:
        side=ha.hand_for(code,kb); m=meta[side]; sign=1 if side=='left' else -1
        uv=ha.key_uv(code,kb); target=np.array([(kb['x']+(uv[0]-.5)*kb['scale_w'])*231,(kb['y']+(uv[1]-.5)*kb['scale_h'])*350])
        sh=rig.anchor_on_body(ac['shoulder_uv'][side]['x'],ac['shoulder_uv'][side]['y'],231,350,231,276,.6,lean/.6,0.,rc['neck_y'],rc['seat_y'])
        fi=ha.finger_for(code,side); angle=float(np.clip((target[0]-sh[0])*.18,-8,8)); wr=ha.contact_wrist(m,fi,1.,sh,target,side,kx,hs,bend,angle)
        err=np.linalg.norm(np.array(wr)+ha.tip_offset(m,fi,1.,sh,wr,side,kx,hs,bend,angle)-target); maxerr=max(maxerr,err); assert err<.5,(code,err)
        pts,n=rig.limb_geometry(sh,wr,sign,(bend),(m['h']-m['wrist_row']-1)*kx*hs,angle)
        assert np.allclose(pts[0],sh) and np.allclose(pts[n],wr)
        mid=pts[n//2]; line=np.array(sh)+(np.array(wr)-sh)*((mid[1]-sh[1])/(wr[1]-sh[1])); bulge=-sign*(mid[0]-line[0]); minbulge=min(minbulge,bulge); assert bulge>3.,(code,bulge)
        count+=1
print(f'PASS: {count} typing elbow/key poses, min outward bulge {minbulge:.2f}px, max numeric contact error {maxerr:.3f}px')
# Render real full-arm texture for representative bent poses, check continuity.
for side in ('left','right'):
    m=meta[side]; sign=1 if side=='left' else -1; sh=(88.,260.) if side=='left' else (132.,260.)
    for wr in ([(77,302),(102,300)] if side=='left' else [(143,302),(118,300)]):
        src=rig.premultiply(np.array(Image.open(ROOT/m['file']).convert('RGBA'))); centers=rig.row_centers(src)
        out,rect=rig.skin_user_limb(src,centers,m,sh,wr,sign,[0,1,0,0],kx,hs,bend,0,2)
        pts,n=rig.limb_geometry(sh,wr,sign,bend,(m['h']-m['wrist_row']-1)*kx*hs)
        for x,y in pts[3:n+2]:
            px,py=round((x-rect[0])*2),round((y-rect[1])*2)
            assert out[py-2:py+3,px-2:px+3,3].max()>60
        # No mode discontinuity at zero bend.
        a,_=rig.limb_geometry(sh,wr,sign,-.0001,10.); b,_=rig.limb_geometry(sh,wr,sign,0.,10.); assert np.max(np.abs(a-b))<.001
print('PASS: 4 actual-texture bent arm poses, shared shoulder/wrist and neutral continuity')
zc=cfg['zzz']; n=0
for sc in (.6,1.,1.5,2.):
    for offset in (-11.,0.,11.):
        anchor=((155+offset)*sc,90*sc); w,h=231*sc,350*sc
        for t in np.linspace(0,5,51):
            for x,y,ww,hh,size,a in rig.sleep_z_layout(anchor,(w,h),sc,t,zc):
                assert 0<=x<=w-ww+1e-6 and 0<=y<=h-hh+1e-6 and 0<=a<=1
                assert abs(y+hh/2-anchor[1])<=12*sc and abs(x-anchor[0])<=17*sc
                n+=1
print(f'PASS: {n} compact head-side Z glyph positions, 4 scales; GUI glyph appearance untested')
