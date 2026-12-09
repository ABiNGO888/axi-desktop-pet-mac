"""Offline tests of the claw sign frame assets, elapsed-time playback and wiring."""
from pathlib import Path
import ast,json
import numpy as np
from PIL import Image
import sign_animation as s
root=Path(__file__).resolve().parent
cfg=json.loads((root/'config.json').read_text()); mf=root/cfg['sign']['manifest']; m=json.loads(mf.read_text())
frames=[np.asarray(Image.open(mf.parent/n).convert('RGBA')) for n in m['frames']]
assert len(frames)==37 and all(f.shape==(1050,840,4) for f in frames)
assert not frames[0][:,:,3].any() and frames[-1][:,:,3].max()==255
grips=[np.asarray(Image.open(mf.parent/n).convert('RGBA')) for n in m['grip_frames']]
assert len(grips)==37 and not grips[0][:,:,3].any() and grips[-1][:,:,3].max()==255
assert [s.frame_index(i/36,37) for i in range(37)]==list(range(37))
assert s.frame_index(-1,37)==0 and s.frame_index(2,37)==36
assert m['board_scale_multiplier']==1.15 and m['animation']=='xy_fixed_shoulder_bezier_no_joint_no_roll'
pivot=np.asarray(m['pivot']);poses=m['poses'];roots=np.asarray([p['root'] for p in poses]);controls=np.asarray([p['control'] for p in poses]);wrists=np.asarray([p['wrist'] for p in poses])
assert np.allclose(roots,pivot[None,:]) and np.all(np.isfinite(controls))
assert wrists[19,0]>wrists[0,0]+35 and wrists[-1,1]<wrists[19,1]-30
# No pause around the old right-extension / lift keyframe.
speeds=np.linalg.norm(np.diff(wrists,axis=0),axis=1)
assert speeds[6:-6].min()>1.0, speeds
assert m["rise_seconds"]==cfg["sign"]["rise_seconds"]==.78
assert m["fall_seconds"]==cfg["sign"]["fall_seconds"]==.85
assert m['hand_scale']==.195 and m['board_mount_u']==.5 and m['hold_seconds']==cfg['sign']['hold_seconds']==7.
assert all(s.normal_arm_opacity(i/36)==0 for i in range(37))
assert all(not f[0,:,3].any() and not f[-1,:,3].any() and not f[:,0,3].any() and not f[:,-1,3].any() for f in frames[20:])
# Raster-level check: visible board and handle share the same centerline.
for i in range(20,37):
    f=frames[i]; wrist=wrists[i]; joint_y=wrist[1]-193*m['hand_scale']+.6
    board_y=joint_y-642*m['board_width']/683
    def center_at(y):
        xs=np.flatnonzero(f[round(y*3),:,3]>200)
        assert len(xs)>0
        return (xs[0]+xs[-1])/6
    assert abs(center_at(board_y+50)-center_at(joint_y+4))<.5
# Verify the code is composited from the original, not regenerated.
art=Image.open(root/'reference/claw_sign_extracted.png').convert('RGBA')
qr=Image.open(root/'reference/小程序二维码-圆形.png').convert('RGBA');qr=qr.crop(qr.getbbox()).resize((550,550),Image.Resampling.LANCZOS)
# Source artwork bounding box and QR position are fixed by the extraction script.
import cv2
source=np.array(Image.open(root/'reference/approved_claw_sign.png'))
# Match the opaque center of the source QR directly in the extracted sprite.
q=np.array(qr);t=q[190:360,190:360,:3];out=cv2.matchTemplate(np.array(art)[:,:,:3].copy(),t.copy(),cv2.TM_SQDIFF_NORMED)
assert cv2.minMaxLoc(out)[0]<1e-5
cy=s.SignCycle(1.2,7.,1.2);assert cy.trigger(100.) and not cy.trigger(100.1)
assert cy.sample(100.)==('rise',0.)
assert cy.sample(101.201)==('hold',1.) and cy.sample(108.199)==('hold',1.)
assert cy.sample(108.201)[0]=='fall' and cy.sample(109.401)==('hidden',0.)
assert cy.trigger(110.)
source=(root/'main.py').read_text();tree=ast.parse(source)
klass=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='PetWindow')
methods={f.name:ast.get_source_segment(source,f) for f in klass.body if isinstance(f,ast.FunctionDef)}
assert 'sign_state' not in methods['_draw_tail']
assert 'self._arm_body_anchor("right","shoulder_uv")' in methods['_draw_claw_sign']
assert 'self._draw_claw_sign(p)' in methods['_paint_axi_scene'] and '_draw_tail_sign' not in source
assert '_sign_arm_opacity' in methods['_draw_skinned_arms']
assert 'self._sign_texture' in methods['_trigger_sign_test']
assert 'sign_tail' not in cfg['tail']
print('PASS: 37 RGBA frames, 7-second hold, reverse playback, source QR pixels, normal tail retained, right arm handoff and trigger guard.')

assert s.SignCycle(.78,1,.85).hold==7.0
assert s.squint_weight('hidden',1)==0 and s.squint_weight('rise',0)==0
assert 0<s.squint_weight('rise',.17)<1
assert s.squint_weight('hold',1)==1 and s.squint_weight('fall',1)==1
assert s.squint_weight('fall',0)==0
assert 'eye_mode = "squint" if signing else self.eye_mode' in methods['_draw_eyes']
assert 'squint_top' in methods['_draw_eyes'] and 'squint_bot' in methods['_draw_eyes']
