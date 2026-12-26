import json, sys, itertools
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from avatar_match import AvatarMatcher, imread_u8, circle_crop, feature, similarity, DISC_BOOL
ROOT = Path(__file__).resolve().parent.parent
matcher = AvatarMatcher()
gt = json.loads((ROOT/'tools'/'bp_eval_circles.json').read_text(encoding='utf-8'))
IMGDIR = Path('C:/Users/guhoo/AppData/Local/Temp/wb_idevice/web/bp_test')

USE_BLUR = False
def detect(img, vote_min, min_frac, max_frac, canny_low=15, canny_high=30):
    h,w = img.shape[:2]
    scale = min(1.0, 640.0/w)
    sm = cv2.resize(img, (max(1,int(round(w*scale))), max(1,int(round(h*scale)))), interpolation=cv2.INTER_AREA)
    sh,sw = sm.shape[:2]
    gray = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if USE_BLUR: gray = cv2.blur(gray, (3,3))
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx*gx+gy*gy); ang = np.arctan2(gy,gx)
    strong = mag >= canny_high; weak = (mag >= canny_low) & (mag < canny_high)
    keep = np.zeros_like(strong)
    for y in range(1, sh-1):
        for x in range(1, sw-1):
            if not (strong[y,x] or weak[y,x]): continue
            m = mag[y,x]; q = int(round(ang[y,x]/(np.pi/4))) % 4
            if q==0: n1,n2 = mag[y-1,x], mag[y+1,x]
            elif q==1: n1,n2 = mag[y-1,x+1], mag[y+1,x-1]
            elif q==2: n1,n2 = mag[y,x+1], mag[y,x-1]
            else: n1,n2 = mag[y-1,x-1], mag[y+1,x+1]
            if m < n1 or m < n2: continue
            keep[y,x] = True
    ys,xs = np.nonzero(keep)
    ca,sa = np.cos(ang[ys,xs]), np.sin(ang[ys,xs])
    rmin = max(6,int(min(sw,sh)*min_frac)); rmax = max(rmin+1,int(min(sw,sh)*max_frac))
    peaks=[]
    for r in range(rmin,rmax+1):
        acc = np.zeros((sh,sw),np.uint16)
        for sign in (1,-1):
            px=np.rint(xs+sign*r*ca).astype(int); py=np.rint(ys+sign*r*sa).astype(int)
            ok=(px>=0)&(px<sw)&(py>=0)&(py<sh)
            np.add.at(acc,(py[ok],px[ok]),1)
        c=acc[1:-1,1:-1]
        neigh=np.stack([acc[0:-2,0:-2],acc[0:-2,1:-1],acc[0:-2,2:],acc[1:-1,0:-2],acc[1:-1,2:],acc[2:,0:-2],acc[2:,1:-1],acc[2:,2:]])
        py,px=np.nonzero((c>=vote_min)&(c>=neigh.max(axis=0)))
        for yy,xx in zip(py+1,px+1): peaks.append((int(acc[yy,xx]),float(xx),float(yy),float(r)))
    peaks.sort(reverse=True)
    out=[]
    for v,x,y,r in peaks:
        if not (0.22*sw<=x<=0.78*sw and 0.10*sh<=y<=0.90*sh): continue
        lim=max(10.0,0.9*r)
        if any((x-o[0])**2+(y-o[1])**2<lim*lim for o in out): continue
        out.append((x,y,r))
    return sm,out

def match(crop):
    lab = cv2.cvtColor(crop,cv2.COLOR_BGR2LAB)
    if float(lab[:,:,0][DISC_BOOL].std()) < 30: return None
    f=feature(crop); scored=[]
    for lid,tf in matcher.features.items():
        s,*_=similarity(f,tf); scored.append((s,lid))
    scored.sort(reverse=True)
    if scored[0][0]<0.55 or scored[0][0]-scored[1][0]<0.08: return None
    return scored[0][0],scored[0][1]


def detect_union_blur(img,*a,**kw):
    global USE_BLUR
    USE_BLUR=True
    try: return detect(img,*a,**kw)
    finally: USE_BLUR=False

def eval_union(vote_min,min_frac,max_frac):
    tot=0; hits=0
    for name,circles in gt.items():
        img=imread_u8(IMGDIR/name)
        sm1,c1=detect(img,vote_min,min_frac,max_frac)
        sm2,c2=detect_union_blur(img,vote_min,min_frac,max_frac)
        sx,sy=sm1.shape[1]/img.shape[1],sm1.shape[0]/img.shape[0]
        cand=c1+c2
        locs=[]
        for cx,cy,r in cand:
            best=None
            for dy in [-3,0,3]:
                for dx in [-3,0,3]:
                    for dr in [-2,0,2]:
                        m=match(circle_crop(sm1,cx+dx,cy+dy,r+dr,ratio=0.88))
                        if m and (best is None or m[0]>best[0]): best=m
            if best is None: continue
            idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=121),None)
            if idx is None: locs.append((cx,cy,best[0],best[1]))
            elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
        for g in circles:
            tot+=1
            gx,gy=g['x']*sx,g['y']*sy
            near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
            if near and ((near[0]-gx)**2+(near[1]-gy)**2)<14**2 and matcher.index[near[3]]['name']==g['name']:
                hits+=1
    return hits,tot

def eval_params(vote_min,min_frac,max_frac,refine=False):
    tot=0; hits=0
    for name,circles in gt.items():
        img=imread_u8(IMGDIR/name)
        sm,cands=detect(img,vote_min,min_frac,max_frac)
        sx,sy=sm.shape[1]/img.shape[1],sm.shape[0]/img.shape[0]
        locs=[]
        for cx,cy,r in cands:
            best=None
            for dy in ([0] if not refine else [-3,0,3]):
                for dx in ([0] if not refine else [-3,0,3]):
                    for dr in ([0] if not refine else [-2,0,2]):
                        m=match(circle_crop(sm,cx+dx,cy+dy,r+dr,ratio=0.88))
                        if m and (best is None or m[0]>best[0]): best=m
            if best is None: continue
            idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=121),None)
            if idx is None: locs.append((cx,cy,best[0],best[1]))
            elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
        for g in circles:
            tot+=1
            gx,gy=g['x']*sx,g['y']*sy
            near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
            if near and ((near[0]-gx)**2+(near[1]-gy)**2)<14**2 and matcher.index[near[3]]['name']==g['name']:
                hits+=1
    return hits,tot

for v in [4,5,6,7]:
    for lo,hi in [(0.045,0.105),(0.045,0.12),(0.04,0.12),(0.05,0.115)]:
        h,t=eval_params(v,lo,hi)
        print(f'vote={v} r=[{lo},{hi}] -> {h}/{t}',flush=True)

print("--- diagnostics vote=5 ---")
for name,circles in gt.items():
    img=imread_u8(IMGDIR/name); sm,cands=detect(img,5,0.045,0.105)
    sx,sy=sm.shape[1]/img.shape[1],sm.shape[0]/img.shape[0]
    locs=[]
    for cx,cy,r in cands:
        best=None
        for dy in [-3,0,3]:
            for dx in [-3,0,3]:
                for dr in [-2,0,2]:
                    m=match(circle_crop(sm,cx+dx,cy+dy,r+dr,ratio=0.88))
                    if m and (best is None or m[0]>best[0]): best=m
        if best is None: continue
        idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=121),None)
        if idx is None: locs.append((cx,cy,best[0],best[1]))
        elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
    print(name[-30:],'cands',len(cands),'locs',len(locs))
    for g in circles:
        gx,gy=g['x']*sx,g['y']*sy
        near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
        d=((near[0]-gx)**2+(near[1]-gy)**2)**0.5 if near else 999
        ok=d<14 and matcher.index[near[3]]['name']==g['name']
        if not ok: print('  MISS',g['name'],f'({gx:.1f},{gy:.1f}) d={d:.1f} got',matcher.index[near[3]]['name'] if near else None)

print("UNION", eval_union(5,0.045,0.105))
