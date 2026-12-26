#!/usr/bin/env python3
"""Swift HeroAvatarMatcher 等价霍夫圆检测仿真，验证自适应半径修复。"""
import json, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from avatar_match import AvatarMatcher, imread_u8, circle_crop, feature, similarity, SIZE, DISC_BOOL

ROOT = Path(__file__).resolve().parent.parent
matcher = AvatarMatcher()
gt = json.loads((ROOT / 'tools' / 'bp_eval_circles.json').read_text(encoding='utf-8'))
IMGDIR = ROOT.parent / 'wb' if False else Path('C:/Users/guhoo/AppData/Local/Temp/wb_idevice/web/bp_test')

def swift_detect(img, vote_min=7, min_frac=0.045, max_frac=0.105):
    h, w = img.shape[:2]
    scale = min(1.0, 640.0 / w)
    sm = cv2.resize(img, (max(1,int(round(w*scale))), max(1,int(round(h*scale)))), interpolation=cv2.INTER_AREA)
    sh, sw = sm.shape[:2]
    gray = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx*gx + gy*gy)
    ang = np.arctan2(gy, gx)
    strong = mag >= 30
    weak = (mag >= 15) & (mag < 30)
    # NMS
    keep = np.zeros_like(strong)
    for y in range(1, sh-1):
        for x in range(1, sw-1):
            if not (strong[y,x] or weak[y,x]): continue
            m = mag[y,x]
            a = ang[y,x]
            q = int(round(a/(np.pi/4))) % 4
            if q == 0: n1,n2 = mag[y-1,x], mag[y+1,x]
            elif q == 1: n1,n2 = mag[y-1,x+1], mag[y+1,x-1]
            elif q == 2: n1,n2 = mag[y,x+1], mag[y,x-1]
            else: n1,n2 = mag[y-1,x-1], mag[y+1,x+1]
            if m < n1 or m < n2: continue
            keep[y,x] = True
    edges = np.argwhere(keep)
    rmin = max(6, int(min(sw,sh)*min_frac))
    rmax = max(rmin+1, int(min(sw,sh)*max_frac))
    peaks = []
    ys, xs = np.nonzero(keep)
    for r in range(rmin, rmax+1):
        acc = np.zeros((sh, sw), np.uint16)
        ca, sa = np.cos(ang[ys,xs]), np.sin(ang[ys,xs])
        for sign in (1,-1):
            px = np.rint(xs + sign*r*ca).astype(int)
            py = np.rint(ys + sign*r*sa).astype(int)
            ok = (px>=0)&(px<sw)&(py>=0)&(py<sh)
            np.add.at(acc, (py[ok], px[ok]), 1)
        # 3x3 NMS
        c = acc[1:-1,1:-1]
        neigh = np.stack([acc[0:-2,0:-2],acc[0:-2,1:-1],acc[0:-2,2:],
                          acc[1:-1,0:-2],acc[1:-1,2:],
                          acc[2:,0:-2],acc[2:,1:-1],acc[2:,2:]])
        ismax = (c >= vote_min) & (c >= neigh.max(axis=0))
        py, px = np.nonzero(ismax)
        for yy, xx in zip(py+1, px+1):
            peaks.append((int(acc[yy,xx]), float(xx), float(yy), float(r)))
    peaks.sort(reverse=True)
    out = []
    for v,x,y,r in peaks:
        if not (0.22*sw <= x <= 0.78*sw and 0.10*sh <= y <= 0.90*sh): continue
        lim = max(10.0, 0.9*r)
        if any((x-o[0])**2+(y-o[1])**2 < lim*lim for o in out): continue
        out.append((x,y,r))
    return sm, out

def match_crop(crop):
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    lstd = float(lab[:,:,0][DISC_BOOL].std())
    if lstd < 30: return None
    f = feature(crop)
    scored = []
    for lid, tf in matcher.features.items():
        total,*_ = similarity(f, tf)
        scored.append((total, lid))
    scored.sort(reverse=True)
    if scored[0][0] < 0.55 or scored[0][0]-scored[1][0] < 0.08: return None
    return scored[0][1], scored[0][0]

for name, circles in gt.items():
    p = IMGDIR / name
    img = imread_u8(p)
    sm, cands = swift_detect(img)
    sx = sm.shape[1]/img.shape[1]
    sy = sm.shape[0]/img.shape[0]
    locs = []
    for cx,cy,r in cands:
        half = r*0.88
        crop = circle_crop(sm, cx, cy, r, ratio=0.88)
        m = match_crop(crop)
        if m is None: continue
        lid, score = m
        if any((cx-o[0])**2+(cy-o[1])**2 <= 11*11 for o in locs):
            if score > locs[[i for i,o in enumerate(locs) if (cx-o[0])**2+(cy-o[1])**2<=121][0]][2]:
                pass
            continue
        locs.append((cx,cy,score,lid))
    # 与真值圆匹配（距离 < 14px 缩放后）
    tps = []
    for g in circles:
        gx, gy = g['x']*sx, g['y']*sy
        near = min(locs, key=lambda o: (o[0]-gx)**2+(o[1]-gy)**2) if locs else None
        d = ((near[0]-gx)**2+(near[1]-gy)**2)**0.5 if near else 999
        ok = d < 14
        name_hit = matcher.index[near[3]]['name'] if ok else '?'
        tps.append(ok and name_hit == g['name'])
        print(f"  {name[:25]} {g['name']} -> {name_hit} d={d:.1f} {'OK' if ok and name_hit==g['name'] else 'MISS'}")
    print(f"{name}: cands={len(cands)} matched={len(locs)} top1={sum(tps)}/{len(circles)}")
