import json, sys, itertools
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from avatar_match import AvatarMatcher, imread_u8, circle_crop, feature, similarity, DISC_BOOL, DISC, LOW_DISC, SIZE, LOW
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


def swift_lab(im):
    b,g,r = im[:,:,0].astype(float)/255, im[:,:,1].astype(float)/255, im[:,:,2].astype(float)/255
    def lin(c): return np.where(c<=0.04045, c/12.92, ((c+0.055)/1.055)**2.4)
    rl,gl,bl=lin(r),lin(g),lin(b)
    X=rl*0.4124564+gl*0.3575761+bl*0.1804375
    Y=rl*0.2126729+gl*0.7151522+bl*0.0721750
    Z=rl*0.0193339+gl*0.1191920+bl*0.9503041
    def f(t): return np.where(t>0.008856, np.cbrt(t), 7.787*t+16/116)
    fx,fy,fz=f(X/0.95047),f(Y),f(Z/1.08883)
    return np.stack([116*fy-16, 500*(fx-fy)+128, 200*(fy-fz)+128],axis=2)
def swift_feature(im):
    lab=swift_lab(im)
    grid=np.empty(48,np.float32)
    for gy in range(4):
        for gx in range(4):
            cell=lab[gy*16:(gy+1)*16,gx*16:(gx+1)*16]
            m=DISC_BOOL[gy*16:(gy+1)*16,gx*16:(gx+1)*16]
            grid[(gy*4+gx)*3:(gy*4+gx)*3+3]=cell[m].mean(axis=0) if m.any() else 0
    hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)
    hist=cv2.calcHist([hsv],[0,1],DISC,[24,16],[0,180,0,256]); cv2.normalize(hist,hist)
    blur=cv2.GaussianBlur(lab,(0,0),2.2)
    low=cv2.resize(blur,(LOW,LOW),interpolation=cv2.INTER_AREA)
    vec=low[LOW_DISC].ravel(); vec=(vec-vec.mean())/(vec.std()+1e-5)
    return grid,hist.ravel(),vec
def swift_sim(a,b):
    h1,h2=a[1],b[1]; m1,m2=h1.mean(),h2.mean()
    hc=np.dot(h1-m1,h2-m2)/(np.linalg.norm(h1-m1)*np.linalg.norm(h2-m2)+1e-9)
    gs=np.clip(1-np.linalg.norm(a[0]-b[0])/np.sqrt(48)/42,-1,1)
    pc=np.mean(a[2]*b[2])
    return 0.45*hc+0.35*gs+0.20*pc
TFS={lid:swift_feature(cv2.resize(imread_u8(ROOT/meta['file']),(SIZE,SIZE),interpolation=cv2.INTER_AREA)) for lid,meta in matcher.index.items()}
def swift_match(crop):
    if float(swift_lab(crop)[:,:,0][DISC_BOOL].std()) < 11.8: return None
    f=swift_feature(crop)
    ss=sorted([(swift_sim(f,tf),lid) for lid,tf in TFS.items()],reverse=True)
    if ss[0][0]<0.55 or ss[0][0]-ss[1][0]<0.02: return None
    return ss[0][0],ss[0][1]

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
                        m=swift_match(circle_crop(sm1,cx+dx,cy+dy,r+dr,ratio=0.88))
                        if m and (best is None or m[0]>best[0]): best=m
            if best is None: continue
            idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=24*24),None)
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
                        m=swift_match(circle_crop(sm,cx+dx,cy+dy,r+dr,ratio=0.88))
                        if m and (best is None or m[0]>best[0]): best=m
            if best is None: continue
            idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=24*24),None)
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
                    m=swift_match(circle_crop(sm,cx+dx,cy+dy,r+dr,ratio=0.88))
                    if m and (best is None or m[0]>best[0]): best=m
        if best is None: continue
        idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=24*24),None)
        if idx is None: locs.append((cx,cy,best[0],best[1]))
        elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
    print(name[-30:],'cands',len(cands),'locs',len(locs))
    for g in circles:
        gx,gy=g['x']*sx,g['y']*sy
        near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
        d=((near[0]-gx)**2+(near[1]-gy)**2)**0.5 if near else 999
        ok=d<14 and matcher.index[near[3]]['name']==g['name']
        if not ok: print('  MISS',g['name'],f'({gx:.1f},{gy:.1f}) d={d:.1f} got',matcher.index[near[3]]['name'] if near else None)


print("UNION swift-scale", eval_union(5,0.045,0.105))
for name,circles in gt.items():
    img=imread_u8(IMGDIR/name); sm1,c1=detect(img,5,0.045,0.105); sm2,c2=detect_union_blur(img,5,0.045,0.105)
    sx=sm1.shape[1]/img.shape[1]; sy=sm1.shape[0]/img.shape[0]
    locs=[]
    for cx,cy,r in c1+c2:
        best=None
        for dy in [-3,0,3]:
            for dx in [-3,0,3]:
                for dr in [-2,0,2]:
                    m=swift_match(circle_crop(sm1,cx+dx,cy+dy,r+dr,ratio=0.88))
                    if m and (best is None or m[0]>best[0]): best=m
        if best is None: continue
        idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=24*24),None)
        if idx is None: locs.append((cx,cy,best[0],best[1]))
        elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
    hits=0
    for g in circles:
        gx,gy=g['x']*sx,g['y']*sy
        near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
        ok=near and (near[0]-gx)**2+(near[1]-gy)**2<14**2 and matcher.index[near[3]]['name']==g['name']
        hits+=bool(ok)
        if not ok: print(' MISS',g['name'],'got',matcher.index[near[3]]['name'] if near else None)
    print(name[-15:],'locs',len(locs),'gt',len(circles),'hit',hits)
    for o in locs:
        nx,ny=o[0]/sm1.shape[1],o[1]/sm1.shape[0]
        inb=0.22<=nx<=0.80 and 0.25<=ny<=0.87
        d=min((((o[0]-g['x']*sx)**2+(o[1]-g['y']*sy)**2)**0.5) for g in circles)
        if d>14: print('  EXTRA',matcher.index[o[3]]['name'],round(o[2],3),'norm',round(nx,3),round(ny,3),'inBanned',inb,'d',round(d,1))


print("--- CANNY SWEEP ---")
for cl,ch in [(15,30),(25,50),(35,70),(45,90),(60,120)]:
    for v in [4,5,6,7,8]:
        tot=0; hit=0; locn=0
        for name,circles in gt.items():
            img=imread_u8(IMGDIR/name)
            USE_BLUR=False; sm1,c1=detect(img,v,0.045,0.105,cl,ch)
            USE_BLUR=True; sm2,c2=detect(img,v,0.045,0.105,cl,ch)
            USE_BLUR=False
            sx,sy=sm1.shape[1]/img.shape[1],sm1.shape[0]/img.shape[0]
            locs=[]
            for cx,cy,r in c1+c2:
                best=None
                for dy in [-3,0,3]:
                    for dx in [-3,0,3]:
                        for dr in [-2,0,2]:
                            m=swift_match(circle_crop(sm1,cx+dx,cy+dy,r+dr,ratio=0.88))
                            if m and (best is None or m[0]>best[0]): best=m
                if best is None: continue
                idx=next((i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=24*24),None)
                if idx is None: locs.append((cx,cy,best[0],best[1]))
                elif best[0]>locs[idx][2]: locs[idx]=(cx,cy,best[0],best[1])
            for g in circles:
                tot+=1
                gx,gy=g['x']*sx,g['y']*sy
                near=min(locs,key=lambda o:(o[0]-gx)**2+(o[1]-gy)**2) if locs else None
                if near and (near[0]-gx)**2+(near[1]-gy)**2<16**2 and matcher.index[near[3]]['name']==g['name']: hit+=1
            locn+=len(locs)
        print(f'canny={cl}/{ch} vote={v} hit={hit}/{tot} locs={locn}',flush=True)
