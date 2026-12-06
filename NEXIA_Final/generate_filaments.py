from PIL import Image
import numpy as np, cv2
from scipy.interpolate import splprep,splev
from scipy.spatial import cKDTree
from pathlib import Path
base=Path(__file__).resolve().parent/'assets'
im=np.array(Image.open(base/'idle.png').convert('RGB')); h,w=im.shape[:2]
# Coordinates traced directly over the original artwork, in a 778 x 600 reference view.
paths=[
# outer left shoulder and upper arm
[(378,341),(355,337),(325,335),(291,332),(259,335),(231,345),(211,361),(200,385),(197,415),(199,446),(195,480),(184,520),(174,552),(164,583),(158,599)],
# outer right shoulder and arm
[(412,341),(439,337),(469,334),(505,332),(540,336),(565,346),(584,366),(596,393),(597,422),(600,452),(607,485),(615,520),(625,560),(638,599)],
# left inner arm boundary
[(280,374),(267,396),(253,428),(244,460),(229,493),(216,526),(203,553),(189,575),(176,599)],
# right inner arm boundary
[(510,375),(525,398),(536,427),(548,459),(561,493),(573,525),(590,554),(606,576),(624,599)],
# left chest contour: curved rim below galaxy
[(289,387),(282,407),(274,431),(270,453),(275,475),(288,491),(307,500),(327,505),(347,517),(368,535),(382,558),(397,586)],
# right chest contour
[(491,383),(504,407),(514,431),(521,451),(519,475),(506,493),(487,503),(468,509),(445,523),(423,542),(410,563),(397,586)],
# left lower torso silhouette
[(274,472),(285,501),(296,530),(305,556),(312,580),(318,599)],
# right lower torso silhouette
[(519,476),(508,501),(499,530),(490,555),(484,579),(478,599)],
# inner left and right V filaments
[(310,509),(332,518),(353,532),(373,552),(387,576),(397,599)],
[(484,509),(460,520),(440,534),(421,553),(408,577),(397,599)],
]
# Each path gets a physical-distance phase. Separate strength and phase in opaque RGB,
# avoiding alpha-premultiplication destruction of the data texture.
scale=np.array([w/778,h/600]); yy,xx=np.mgrid[0:h,0:w]; grid=np.column_stack([xx.ravel(),yy.ravel()]); best=np.zeros(h*w,np.float32); phase=np.zeros(h*w,np.float32)
# arc length measured in reference pixels, equal speed regardless of path length
for k,pts in enumerate(paths):
 if k in (2,3): continue # only outer body contours and chest/waist curves
 p=np.array(pts,float)*scale; tck,u=splprep(p.T,s=0,k=3); curve=np.array(splev(np.linspace(0,1,1000),tck)).T
 # Snap gently to nearby emissive ridges, with a distance penalty and smooth offset.
 from scipy.ndimage import map_coordinates, gaussian_filter1d
 tangent=np.gradient(curve,axis=0); tangent/=np.maximum(np.linalg.norm(tangent,axis=1,keepdims=True),.001); normal=np.column_stack([-tangent[:,1],tangent[:,0]])
 offsets=np.arange(-11,12,dtype=float); candidates=curve[:,None,:]+normal[:,None,:]*offsets[None,:,None]; luminance=im.max(axis=2).astype(float)/255
 values=map_coordinates(luminance,[candidates[:,:,1],candidates[:,:,0]],order=1,mode='nearest'); score=values-.0028*offsets[None,:]**2
 selected=offsets[np.argmax(score,axis=1)]; selected=gaussian_filter1d(selected,12);curve+=normal*selected[:,None]
 lens=np.r_[0,np.cumsum(np.linalg.norm(np.diff(curve,axis=0),axis=1))];
 # local nearest curve and smooth fade near endpoints, use 6-7px halo at actual resolution
 x0=max(0,int(curve[:,0].min()-16));x1=min(w,int(curve[:,0].max()+17)); y0=max(0,int(curve[:,1].min()-16));y1=min(h,int(curve[:,1].max()+17));
 y,x=np.mgrid[y0:y1,x0:x1]; pos=np.column_stack([x.ravel(),y.ravel()]); dist,idx=cKDTree(curve).query(pos); arcl=lens[idx];
 strength=np.exp(-.5*(dist/4.3)**2)*np.minimum(1,np.minimum((arcl+4)/12,(lens[-1]-arcl+4)/12)); strength[dist>13]=0
 flat=y.ravel()*w+x.ravel(); valid=strength>best[flat]; flat=flat[valid];best[flat]=strength[valid];phase[flat]=arcl[valid]/(190*scale[0])*2*np.pi+ k*1.71
# Set R/G phase even outside trace to neutral. Image is fully opaque.
arr=np.zeros((h*w,3),np.uint8);arr[:,0]=np.round(127.5+127.5*np.cos(phase)).astype('uint8');arr[:,1]=np.round(127.5+127.5*np.sin(phase)).astype('uint8');arr[:,2]=np.round(best*255).astype('uint8');Image.fromarray(arr.reshape(h,w,3)).save(base/'filaments.png')
# Diagnostic overlay: where the animated energy will travel, no hair.
mask=best.reshape(h,w); out=im.astype(float)*(1-mask[...,None]*.5)+np.array([255,240,110])*mask[...,None]*.65; Image.fromarray(np.uint8(np.clip(out,0,255))).save(base.parent/'filament_path_debug.png')
print('trace pixels',np.count_nonzero(best>.01),'strong pixels',np.count_nonzero(best>.8))
