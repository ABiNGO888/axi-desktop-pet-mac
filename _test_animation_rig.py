"""Offline geometry regression. Run without Qt, global hooks, or Windows."""
import math,time,json
from pathlib import Path
import numpy as np
from PIL import Image
import animation_rig as r
ROOT=Path(__file__).resolve().parent

def texture(name,size=None):
    im=Image.open(ROOT/name).convert('RGBA')
    if size: im=im.resize(size,Image.Resampling.LANCZOS)
    return r.premultiply(np.array(im))

body=texture('assets/body/body_headless.png',(231,276))
for dx in (-19.,0.,19.):
    for dy in (-2.,0.,3.):
        out=r.warp_body(body,dx,dy)
        # All seated pixels must remain identical, including alpha.
        assert np.array_equal(out[math.ceil(276*.79)+1:],body[math.ceil(276*.79)+1:])
        assert r.body_point(100,250,276,dx,dy)==(100,250)
        assert np.allclose(r.body_point(100,100,276,dx,dy),(100+dx,100+dy))
        assert np.all(out[:,:,:3] <= out[:,:,3:4])
print('PASS torso: 9 poses, seated region identical, head anchor follows neck')

for side in ('left','right'):
    arm=texture(f'assets/props/arm_upper_{side}.png'); centers=r.row_centers(arm)
    for wrist in [(72,290),(83,303),(94,312)]:
        pts=r.quadratic_points((82,247),(77,275),wrist,26)
        assert np.allclose(pts[0],(82,247)) and np.allclose(pts[-1],wrist)
        out,rect=r.skin_arm(arm,centers,pts,.112)
        assert out[:,:,3].max()>180 and out.shape[0]==rect[3]*2
        assert np.all(out[:,:,:3]<=out[:,:,3:4])
        # Each of the central bone sections has visible texture.
        for x,y in pts[2:-2]:
            ix=int(round((x-rect[0])*2));iy=int(round((y-rect[1])*2))
            assert out[max(0,iy-3):iy+4,max(0,ix-3):ix+4,3].max()>60
    hand=texture(f'assets/props/hand_sprite_{side}.png');h,w=hand.shape[:2]
    centers=[w*.23,w*.50,w*.77]
    assert np.array_equal(r.flex_hand(hand,centers,[0,0,0]),hand)
    results=[r.flex_hand(hand,centers,p) for p in ([1,0,0],[0,1,0],[0,0,1])]
    for a in results:
        assert np.array_equal(a[:int(h*.5)],hand[:int(h*.5)])
        assert not np.array_equal(a,hand)
    assert not np.array_equal(results[0],results[1]) and not np.array_equal(results[1],results[2])
print('PASS arms: 6 chains, continuous texture, independent finger influences, wrist region fixed')

root=(104.,235.)
for phase in np.linspace(0,8,17):
    left=r.tail_chain(root,135,34,-1,phase);right=r.tail_chain(root,135,34,1,phase)
    assert left[0][:2]==right[0][:2]==root
    assert left[-1][0]<root[0]-55 and right[-1][0]>root[0]+55
    for side in np.linspace(-1,1,21):
        chain=r.tail_chain(root,135,34,side,phase)
        assert all(abs(math.dist(a[:2],b[:2])-135/34)<1e-8 for a,b in zip(chain,chain[1:]))
        assert max(p[1] for p in chain)<root[1]+12
print('PASS tail: fixed root, equal bone lengths, both sides, smooth direction sweep')

src=texture('assets/props/tongue_flat.png')
for length in [12.,30.,75.,150.]:
    t=r.tongue_texture(src,length,9.5)
    assert t.shape[1]==round(length*2) and t[:,:,3].max()>200
    assert np.all(t[:,:,:3]<=t[:,:,3:4])
print('PASS tongue: 4 extension lengths, continuous texture, no alpha fringes')
# Timing sample is informational only and excludes Qt/compositing/Windows.
start=time.perf_counter()
arm=texture('assets/props/arm_upper_left.png'); centers=r.row_centers(arm)
pts=r.quadratic_points((82,247),(77,275),(75,305),26)
for _ in range(20):
    r.warp_body(body,-15.,2.);r.skin_arm(arm,centers,pts,.112);r.skin_arm(arm,centers,pts,.112)
print('Offline torso + 2 arms mean: %.2f ms (not real FPS)'%((time.perf_counter()-start)*50))
