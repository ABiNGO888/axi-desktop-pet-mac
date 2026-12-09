"""Offline regression: original texture, two contact coordinates and continuous shaft."""
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.ndimage import label
import animation_rig as r
s=r.premultiply(np.array(Image.open(Path(__file__).parent/'assets/props/tongue_flat.png')))
for root in [(85,234),(100,232),(75,230)]:
    for pos in [(16,310),(25,317),(39,332)]:
        for tt in [.08,.2,.5,1]:
            target=np.array(r.mouse_contacts(pos,(31,28),0,((.23,.69),(.63,.66))))
            m=np.array(root); target=m+(target-m)*tt; d=target.mean(axis=0)-m
            rr=m-d/np.linalg.norm(d)*2
            out,rect=r.tongue_contact_texture(s,rr,target,9.5,2,tt)
            assert np.all(out[:,:,:3]<=out[:,:,3:4])
            for p in target:
                x,y=np.round((p-np.array(rect[:2]))*2).astype(int)
                assert out[max(0,y-2):y+3,max(0,x-2):x+3,3].max()>100
            if tt==1:
                labels,n=label(out[:,:,3]>128); counts=np.bincount(labels.ravel())[1:]
                assert max(counts)/sum(counts)>.97
print('PASS: 36 synthetic tongue poses, both contact targets, connected full extension')
# Reported screenshot-like angle; the shaft centre must not kink as the fork fans.
import cv2
cv2.setNumThreads(1)
for root in [(103.,71.),(116.,60.),(95.,80.)]:
    for pos in [(40.,201.),(55.,190.),(20.,220.)]:
        for scale in [.65,1.,1.8]:
            targets=np.asarray(r.mouse_contacts(pos,(31*scale,28*scale),0,((.23,.69),(.63,.66))))
            out,rect=r.tongue_contact_texture(s,root,targets,9.5*scale,2,scale)
            axis=targets.mean(axis=0)-root; length=np.linalg.norm(axis);axis/=length;normal=np.array([-axis[1],axis[0]])
            for fraction in [.15,.3,.45,.6,.7]:
                offsets=np.linspace(-12*scale,12*scale,97)
                coords=np.asarray(root)+axis*length*fraction+offsets[:,None]*normal
                coords=(coords-np.array(rect[:2]))*2
                alpha=cv2.remap(out[:,:,3],coords[:,0].astype('float32')[None,:],coords[:,1].astype('float32')[None,:],cv2.INTER_LINEAR)[0]
                assert alpha.max()>128
                valid=offsets[alpha>128]; assert abs((valid[0]+valid[-1])/2)<1.2*scale,(root,pos,scale,fraction)
print('PASS: 27 screenshot-like pose/scale combinations; shaft cross-sections stay centred')
