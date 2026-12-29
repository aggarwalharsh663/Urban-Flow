# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Builds every road vehicle of the VIT simulation in Blender and exports them for the browser.
   blender -b --factory-startup -P build_vehicles.py -- <out.bin> [preview_dir] [only,names]
Writes vehicles.blend next to this file so the models can be opened and edited."""
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, numpy as np
from mesh_kit import *

BLACK, TRIM, DARK, RUB = 0x0b0c0e, 0x1a1c1f, 0x101214, 0x17181a
CHROME, ALLOY, STEEL, GUN = 0xe6e9ec, 0xb9bec4, 0x7c8288, 0x3a3e44
SKIN, HAIR, PANTS, SHOE, PLATE, YPLATE, AMBER = 0x8a5a3c, 0x14110f, 0x2a3446, 0x2a1d14, 0xefefe8, 0xf2c230, 0xff8a1a

lerp = lambda a, b, t: a + (b - a) * t
def smooth(a, b, x): t = min(1, max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t)
def interp(x, pts): return float(np.interp(x, [p[0] for p in pts], [p[1] for p in pts]))

# ------------------------------------------------------------------ wheels
def wheel(k, x, y, z, r, w, style='alloy', seg=24):
    sx = 1 if x > 0 else -1; h = w / 2; ri = r * .66
    k.lathe_x('tyre', [(-h * .8, ri), (-h, r * .8), (-h * .92, r * .95), (-h * .6, r), (h * .6, r), (h * .92, r * .95), (h, r * .8), (h * .86, ri)], (x, y, z), 0xffffff, seg, sx, True)
    col = {'alloy': ALLOY, 'steel': 0x8d9298, 'black': 0x24272b, 'bicolor': 0xd4d8dc}[style]
    k.lathe_x('metal', [(h * .86, ri * 1.01), (h * .8, ri * .93), (-h * .5, ri * .9)], (x, y, z), col, seg, sx)
    k.lathe_x('mat', [(-h * .1, ri * .92), (-h * .1, .01)], (x, y, z), 0x0d0e10, 12, sx)
    k.lathe_x('metal', [(-h * .02, r * .44), (-h * .02, .02)], (x, y, z), 0x54585d, 14, sx)
    if style == 'steel':
        k.lathe_x('metal', [(h * .62, ri * .94), (h * .5, ri * .6), (h * .74, ri * .42), (h * .74, .004)], (x, y, z), col, seg, sx)
    else:
        n = 5; X = lambda o: x + sx * o
        for i in range(n):
            a = i * 2 * PI / n
            for da in (-.17, .17):
                c = lambda rr, aa, o: (X(o), y + math.cos(aa) * rr, z + math.sin(aa) * rr)
                a0, a1 = a + da * .6, a + da * 1.25; b0, b1 = .24, .1
                P = [[c(r * .1, a0 - b0, h * .72), c(ri * .96, a1 - b1, h * .82)], [c(r * .1, a0 + b0, h * .72), c(ri * .96, a1 + b1, h * .82)]]
                k.grid('metal', P, col, flip=sx > 0)
                for j in (0, 1):
                    e = P[j]; k.grid('metal', [[e[0], e[1]], [(X(h * .3), *e[0][1:]), (X(h * .45), *e[1][1:])]], 0x55595e, flip=(j == 0) == (sx > 0))
        k.lathe_x('metal', [(h * .6, r * .15), (h * .8, r * .13), (h * .84, .004)], (x, y, z), col, 12, sx)

def moto_wheel(k, y, z, R, t, style):
    n = 22; P = []; UV = []
    for i in range(8):
        a = i * 2 * PI / 7; rr = R + t * math.cos(a); P.append([(t * 1.05 * math.sin(a), y + rr * math.cos(q * 2 * PI / n), z + rr * math.sin(q * 2 * PI / n)) for q in range(n + 1)]); UV += [(q / n, i / 7) for q in range(n + 1)]
    k.grid('tyre', P, uv=UV, ang=180, flip=True)
    for sx in (-1, 1):
        k.lathe_x('metal', [(.03, R - t * .75), (.034, R - t * 1.35), (.0, R - t * 1.5)], (0, y, z), CHROME if style == 'spoke' else 0x2b2e33, n, sx)
    m = 9 if style == 'spoke' else 5
    for i in range(m):
        a = i * 2 * PI / m; rr = R - t * 1.2
        k.tube('metal', [(0, y, z), (0, y + math.cos(a) * rr, z + math.sin(a) * rr)], .006 if style == 'spoke' else .024, STEEL if style == 'spoke' else 0x2f3338, 4, False)
    k.lathe_x('metal', [(-.06, .05), (.06, .05), (.06, .004)], (0, y, z), STEEL, 10)
    k.lathe_x('metal', [(.07, R * .55), (.075, R * .55), (.075, R * .3)], (0, y, z), 0x9aa0a6, 16)

# ------------------------------------------------------------------ people
def person(k, hip, lean, hands, knees, feet, helmet=True, live='live', hz=0.0, s=1.0, hair=HAIR, top='shirt'):
    """seated figure with rounded torso, limbs, neck and head"""
    hx, hy, z0 = hip; up = np.array((0, math.cos(lean), math.sin(lean))); H = np.array(hip, float); at = lambda d: tuple(H + up * d * s)
    k.tube(top, [at(-.06), at(.03), at(.17), at(.32), at(.44), at(.5), at(.535)], [(.13, .1), (.165, .125), (.155, .115), (.185, .13), (.2, .115), (.15, .085), (.07, .06)], 0xffffff, 12)
    neck = H + up * .53 * s; hd = neck + np.array((0, .15, .035 + hz))
    k.tube(live, [tuple(neck - up * .03), tuple(neck + np.array((0, .08, .01)))], .052, SKIN, 8, False)
    if helmet:
        k.ball('helm', hd + (0, .02, 0), (.128, .145, .155), seg=16, rows=10)
        k.ball('dglass', hd + (0, .0, .022), (.122, .075, .145), 0x0b0e12, seg=12, rows=6)
    else:
        k.ball(live, hd, (.082, .115, .098), SKIN, 12, 8); k.ball(live, hd + (0, .03, -.018), (.09, .102, .1), hair, 12, 6, y1=PI * .62, rx=-.35)
    for sx in (-1, 1):
        sh = at(.44); sh = np.array((hx + sx * .2 * s, sh[1], sh[2])); g = np.array((hx + sx * hands[0], hands[1], hands[2])); el = (sh + g) / 2 + np.array((sx * .06, -.09, -.02))
        k.tube(top, [tuple(sh + (-sx * .045, .02, 0)), tuple(sh + (sx * .015, -.015, 0)), tuple((sh + el) / 2), tuple(el)], [.05, .062, .052, .046], 0xffffff, 8)
        k.tube(live, [tuple(el), tuple(lerp(el, g, .5)), tuple(g)], [.043, .038, .03], SKIN, 8); k.ball(live, g, (.04, .035, .045), SKIN, 8, 5)
        hp = np.array((hx + sx * .09 * s, hy, z0)); kn = np.array((hx + sx * knees[0], knees[1], knees[2])); ft = np.array((hx + sx * feet[0], feet[1], feet[2]))
        k.tube(live, [tuple(hp), tuple(lerp(hp, kn, .5)), tuple(kn)], [.095, .083, .064], PANTS, 9); k.ball(live, kn, .064, PANTS, 9, 6)
        k.tube(live, [tuple(kn), tuple(lerp(kn, ft, .45)), tuple(ft)], [.062, .058, .045], PANTS, 8, False); k.ball(live, ft + (0, -.035, .07), (.048, .042, .13), SHOE, 9, 6)

# ------------------------------------------------------------------ cars
SPEC = dict(
 hatchback=dict(L=3.85, W=1.73, H=1.52, r=.3, wb=2.45, fo=.7, nose=.84, belt=.98, br=1.05, ws=.72, rf=-.12, rr=-1.45, re=-1.78, vtl=1, front='bar'),
 sedan=dict(L=4.4, W=1.74, H=1.47, r=.31, wb=2.6, fo=.86, nose=.8, belt=.96, br=1.0, ws=.95, rf=.1, rr=-.85, re=-1.5, deck=1.02, front='bar'),
 suv=dict(L=4.3, W=1.8, H=1.66, r=.345, wb=2.61, fo=.84, nose=.98, belt=1.08, br=1.14, ws=.88, rf=.1, rr=-1.75, re=-2.02, vtl=1, rails=1, clad=1, front='slim', rim='bicolor'),
 muv=dict(L=4.6, W=1.82, H=1.78, r=.33, wb=2.75, fo=.9, nose=.96, belt=1.05, br=1.1, ws=1.08, rf=.25, rr=-2.0, re=-2.2, vtl=1, front='chrome'),
 tallboy=dict(L=3.65, W=1.62, H=1.68, r=.28, wb=2.43, fo=.6, nose=.86, belt=.98, br=1.0, ws=.9, rf=.2, rr=-1.5, re=-1.72, vtl=1, front='bar', rim='steel'),
 xuv700=dict(L=4.7, W=1.89, H=1.76, r=.37, wb=2.75, fo=.9, nose=1.02, belt=1.12, br=1.18, ws=.98, rf=.15, rr=-1.95, re=-2.25, vtl=1, rails=1, clad=1, front='slats', rim='bicolor'),
 fortuner=dict(L=4.8, W=1.86, H=1.84, r=.38, wb=2.75, fo=.95, nose=1.08, belt=1.17, br=1.22, ws=1.0, rf=.18, rr=-2.0, re=-2.32, vtl=1, rails=1, clad=1, front='slim', rim='bicolor'),
 luxury_sedan=dict(L=4.9, W=1.86, H=1.46, r=.34, wb=2.94, fo=.9, nose=.8, belt=.95, br=1.0, ws=1.05, rf=.12, rr=-1.0, re=-1.75, deck=1.03, front='chrome', rim='bicolor'),
 mg_cyberster=dict(L=4.53, W=1.92, H=1.3, r=.35, wb=2.69, fo=.92, nose=.7, belt=.86, br=.93, ws=.75, rf=-.1, rr=-.75, re=-1.7, deck=.92, front='slim', rim='bicolor', two=1),
 bmw_m5=dict(L=4.96, W=1.88, H=1.47, r=.35, wb=2.98, fo=.9, nose=.81, belt=.95, br=1.0, ws=1.05, rf=.12, rr=-1.05, re=-1.75, deck=1.03, front='kidney', rim='black'),
 bmw_x5=dict(L=4.92, W=2.0, H=1.75, r=.39, wb=2.98, fo=.95, nose=1.04, belt=1.14, br=1.2, ws=1.0, rf=.2, rr=-1.95, re=-2.32, vtl=1, rails=1, front='kidney', rim='bicolor'),
 gt_coupe=dict(L=4.52, W=1.86, H=1.3, r=.35, wb=2.45, fo=.95, nose=.74, belt=.86, br=.94, ws=.8, rf=-.08, rr=-.85, re=-1.85, deck=.9, front='slim', rim='black', two=1),
 g_wagon=dict(L=4.7, W=1.93, H=1.95, r=.4, wb=2.85, fo=.78, nose=1.14, belt=1.22, br=1.23, ws=.98, rf=.68, rr=-2.12, re=-2.24, vtl=1, clad=1, front='slats', rim='black', boxy=1, spare=1),
 black_scorpio_n=dict(L=4.66, W=1.92, H=1.87, r=.38, wb=2.75, fo=.85, nose=1.1, belt=1.2, br=1.24, ws=1.02, rf=.4, rr=-2.0, re=-2.22, vtl=1, rails=1, clad=1, front='slats', rim='bicolor'),
 defender=dict(L=4.7, W=1.98, H=1.95, r=.4, wb=2.95, fo=.8, nose=1.12, belt=1.19, br=1.22, ws=1.02, rf=.68, rr=-2.12, re=-2.22, vtl=1, clad=1, front='slim', rim='black', boxy=1, spare=1, roof=BLACK),
 thar=dict(L=3.98, W=1.82, H=1.84, r=.4, wb=2.45, fo=.72, nose=1.07, belt=1.19, br=1.22, ws=.82, rf=.5, rr=-1.7, re=-1.84, vtl=1, clad=1, front='slats',rim='black', boxy=1, spare=1, roof=BLACK, two=1),
 compact_suv=dict(L=3.99, W=1.79, H=1.62, r=.335, wb=2.5, fo=.78, nose=.96, belt=1.06, br=1.13, ws=.8, rf=.05, rr=-1.45, re=-1.86, vtl=1, rails=1, clad=1, front='slim', rim='bicolor', roof=BLACK),
 ev_hatch=dict(L=3.77, W=1.74, H=1.57, r=.31, wb=2.4, fo=.7, nose=.88, belt=1.0, br=1.08, ws=.86, rf=.08, rr=-1.38, re=-1.76, vtl=1, front='slim', rim='bicolor'),
 compact_sedan=dict(L=3.99, W=1.73, H=1.5, r=.3, wb=2.45, fo=.76, nose=.84, belt=.98, br=1.03, ws=.88, rf=.06, rr=-.95, re=-1.42, deck=1.05, front='chrome'),
 estate=dict(L=4.6, W=1.8, H=1.49, r=.33, wb=2.7, fo=.88, nose=.8, belt=.95, br=1.02, ws=.95, rf=.08, rr=-1.75, re=-2.12, vtl=1, rails=1, front='slim', rim='bicolor'),
 family_van=dict(L=4.4, W=1.74, H=1.9, r=.31, wb=2.68, fo=.72, nose=1.02, belt=1.1, br=1.12, ws=1.42, rf=.86, rr=-1.98, re=-2.12, vtl=1, front='bar', rim='steel', boxy=1),
 pickup=dict(L=4.95, W=1.86, H=1.8, r=.38, wb=3.0, fo=.92, nose=1.06, belt=1.14, br=1.17, ws=1.18, rf=.42, rr=-.42, re=-.7, deck=1.16, clad=1, front='slats', rim='black', bed=1),
 taxi=dict(L=3.99, W=1.73, H=1.5, r=.3, wb=2.45, fo=.76, nose=.84, belt=.98, br=1.03, ws=.88, rf=.06, rr=-.95, re=-1.42, deck=1.05, front='bar', rim='steel', roof=0xf0b414, sign=1))

def car(k, s):
    L2, W, H, r = s['L'] / 2, s['W'], s['H'], s['r']; gy = r * .62; boxy = s.get('boxy', 0)
    zf = L2 - s['fo']; zr = zf - s['wb']; belt, br, ws, re_ = s['belt'], s['br'], s['ws'], s['re']; nose = s['nose']; deck = s.get('deck'); tail = deck or br
    beltY = lambda z: lerp(br, belt, min(1, max(0, (z - re_) / (ws - re_))))
    def top(z):
        if z > ws: t = (z - ws) / (L2 - ws); return lerp(belt - .015, nose, t ** (2.6 if boxy else 1.7)) - (.13 if boxy else .2) * smooth(.9, 1.0, t) * (1 if t < 1 else 1)
        if z < re_: t = (re_ - z) / max(.05, L2 + re_); return lerp(br, tail, smooth(0, .5, t)) - .1 * smooth(.8, 1, t)
        return beltY(z)
    def half(z):
        a = z / L2; d = L2 - abs(z); round_ = (.16 if boxy else .3) * W / 2 * max(0, 1 - d / (.26 if boxy else .62)) ** 2.3
        fl = .028 * (math.exp(-((z - zf) / .5) ** 2) + math.exp(-((z - zr) / .52) ** 2))
        return W / 2 * (1 - (.0 if boxy else .035) * a * a) - round_ + fl - .022
    # lower body: cross-sections swept nose to tail, then smoothed by subdivision
    Z = sorted({-L2, -L2 + .05, -L2 + .16, -L2 + .36, zr - r - .1, zr - r * .5, zr, zr + r * .5, zr + r + .1, lerp(zr, zf, .38), lerp(zr, zf, .62), zf - r - .1, zf - r * .5, zf, zf + r * .5, L2 - .4, L2 - .2, L2 - .07, L2, ws + .05, ws - .1, re_, re_ - .08} - set())
    Z = [z for i, z in enumerate(Z) if i == 0 or z - Z[i - 1] > .035 or z == L2]
    P = []
    for z in Z:
        w = half(z); yt = top(z); d = L2 - abs(z); lo = gy + .12 * max(0, 1 - d / .3) ** 2; m = lo + (yt - lo) * .58; cr = .035 if z > ws else .02; sq = .97 if boxy else .93
        row = [(0, lo), (w * .7, lo), (w * .93, lo + .015), (w * .975, lo + .09), (w * .985, lerp(lo, yt, .34)), (w * 1.0, m), (w * 1.0, m + .035), (w * .972, yt - .12), (w * sq, yt - .035), (w * (sq - .09), yt - .003), (w * .5, yt + cr * .7), (0, yt + cr)]
        P.append([(x, y, z) for x, y in row] + [(-x, y, z) for x, y in row[-2:0:-1]])
    n, m = len(P), len(P[0]); V = [p for q in P for p in q]; F = []
    for i in range(n - 1):
        for j in range(m): a, b = i * m + j, i * m + (j + 1) % m; F.append((a, b, b + m, a + m))
    for i, base in ((0, 0), (n - 1, (n - 1) * m)):   # nose and tail caps as quads across the car
        for j in range(m // 2 - 0):
            a, b, c, d = j, j + 1, (m - j - 1) % m, (m - j) % m
            q = [base + t for t in dict.fromkeys((a, b, c, d))]
            if len(q) > 2: F.append(tuple(q))
    ra = r + (.075 if s.get('clad') else .05)
    cuts = [(sx * (W / 2 - .27) if sx > 0 else -W, W if sx > 0 else -(W / 2 - .27), r + .01, zz, ra) for sx in (1, -1) for zz in (zf, zr)]
    BV, BF = solidify_mesh(V, F, 2, cuts); A = []; Bk = []   # two smoothing steps: no visible edges in the reflections
    for f in BF:
        c = BV[list(f)].mean(0); inside = any(math.hypot(c[1] - r - .01, c[2] - zz) < ra + .004 for zz in (zf, zr)) and abs(c[0]) > W / 2 - .3
        (Bk if inside or c[1] < gy + .012 else A).append(f)
    def sub(FF):
        ids = sorted({i for f in FF for i in f}); mp = {a: b for b, a in enumerate(ids)}; return BV[ids], [tuple(mp[i] for i in f) for f in FF]
    body = k.add('paint', *sub(A), ang=40)
    if Bk: k.add('mat', *sub(Bk), 0x0a0b0c)
    # greenhouse: glass, pillars and roof as one curved shell
    gb = W * (.455 if boxy else .44); gt = W * (.425 if boxy else .355); rf, rr = s['rf'], s['rr']
    two = s.get('two'); zb = lerp(ws, re_, .5 if not two else .62)
    side = [('A', 0, .045), ('G', .045, .33 if not two else .62), ('G', 0, 0), ('B', .33 if not two else .62, .375 if not two else .67), ('G', .375 if not two else .67, .72 if not two else .9), ('B', .72 if not two else .9, .75 if not two else .92), ('G', .75 if not two else .92, .93 if not two else .94), ('C', .93 if not two else .94, 1)]
    if deck or two: side = side[:5] + [('C', .72 if not two else .9, 1)]
    cols = []; kinds = []; front_n = 5
    for i in range(front_n): cols.append(('f', i / front_n * .93)); kinds.append('W' if i < front_n - 1 else 'W')
    cols.append(('f', .93)); kinds.append('A')
    side = [q for q in side if q[2] > q[1]]
    for t, a, b in side:
        ns = max(1, round((b - a) / .16))
        for i in range(ns): cols.append(('s', lerp(a, b, i / ns))); kinds.append(t)
    cols.append(('s', 1)); kinds.append('C'); cols.append(('r', .9)); kinds.append('R')
    for i in range(1, 5): cols.append(('r', .9 * (1 - i / 4))); kinds.append('R')
    kinds = kinds[:len(cols)]
    hs = [-.12, .04, .1, .32, .54, .74, .885, .95, 1.0]; rows = []
    roofY = H - .045
    def pt(c, h):
        t, q = c; hh = max(0, h); w = lerp(gb, gt, hh ** 1.15) + (.018 if not boxy else .004) * math.sin(PI * min(1, hh)); f = lerp(ws, rf, hh ** (1.08 if boxy else .96)); b = lerp(re_, rr, hh ** (1.0 if vert else 1.0))
        bow = (.05 if boxy else .17) * (1 - .35 * hh); bowr = .03 if boxy else .1
        if t == 'f': x = w * q; z = f + bow * (1 - q * q) - .01
        elif t == 'r': x = w * q; z = b - bowr * (1 - q * q) + .01
        else: x = w * (1 - .07 * (max(0, 1 - q / .05) if q < .05 else max(0, (q - .95) / .05))); z = lerp(f + bow * (1 - .93 ** 2) - .01, b - bowr * (1 - .9 ** 2) + .01, q)
        y0 = beltY(min(ws, max(re_, z))) if not (deck and z < re_) else br
        ry = roofY - (0 if boxy else .06) * max(0, (rf - z) / max(.2, rf - rr) - .35) ** 2 - .02 * (x / w) ** 2 * hh
        return (x, lerp(y0, ry, h), z)
    vert = s.get('vtl')
    for h in hs: rows.append([pt(c, h) for c in cols])
    edge = rows[-1]
    for q, rise in ((.93, .018), (.75, .032), (.45, .043), (.15, .047)):
        rows.append([(x * q, y + rise, lerp(lerp(rf, rr, .5), z, 1 - (1 - q) * .1)) for x, y, z in edge])
    full = [row + [(-x, y, z) for x, y, z in row[-2:0:-1]] for row in rows]; kf = kinds[:-1]; kf = kf + kf[::-1]; mm = len(full[0]); V = [p for q in full for p in q]; FS = {}
    for i in range(len(full) - 1):
        for j in range(mm):
            a, b = i * mm + j, i * mm + (j + 1) % mm; t = kf[j % len(kf)]; g = 1 <= i <= 5
            if i >= 6: slot = 'roof'
            elif t in 'GWR' and g and not (t in 'WR' and i == 1 and False): slot = 'glass'
            elif t == 'B' and i <= 5: slot = 'black'
            elif t == 'G' and i == 0: slot = 'black'
            else: slot = 'paint'
            FS.setdefault(slot, []).append((a, b, b + mm, a + mm))
    last = (len(full) - 1) * mm; hf = mm // 2
    for j in range(hf): FS['roof'].append((last + j, last + j + 1, last + (mm - j - 1) % mm, last + (mm - j) % mm) if j else (last, last + 1, last + mm - 1))
    Vn = np.array(V); gh = []
    for slot, FF in FS.items():
        FF = [tuple(dict.fromkeys(f)) for f in FF]; ids = sorted({i for f in FF for i in f}); mp = {a: b for b, a in enumerate(ids)}; f2 = [tuple(mp[i] for i in f) for f in FF if len(set(f)) > 2]
        rc = s.get('roof'); sl, co = {'glass': ('dglass', 0x10161c), 'black': ('mat', BLACK), 'paint': ('paint', 0xffffff), 'roof': ('mat', rc) if rc is not None else ('paint', 0xffffff)}[slot]
        gh.append(k.add(sl, Vn[ids], f2, co, ang=38))
    sk = Skin(k, [body]); sg = Skin(k, gh); yb = lambda z: beltY(z)
    # panel gaps, handles, trim
    d0 = ws - .12; dB = lerp(ws, re_, .36 if not two else .645); d2 = lerp(ws, re_, .74)
    def side_detail(f, sx):
        lo = gy + .13
        for zz in ([d0, dB] if two else [d0, dB, max(d2, zr + ra * .5)]):
            y0 = lo if zz > zr + ra + .05 else r + ra + .02; sk.line(f, [(zz, y0), (zz + .015, beltY(zz) - .05)], .011)
        sk.line(f, [(d0, lo), (dB if two else max(dB - .4, zr + ra + .05), lo)], .01)
        for zz in ([dB + .22] if two else [dB + .22, max(d2, zr + ra * .5) + .2]):
            h = sk.hit(f, zz, beltY(zz) - .13)
            if h: k.box('paint', .03, .03, .19, h[0][0] + sx * .014, h[0][1], h[0][2], bev=.012)
        for zz in np.linspace(zf - ra - .06, zr + ra + .06, 2)[:1]:
            sk.patch('mat', f, [(zf - ra - .02, gy + .005), (zr + ra + .02, gy + .005), (zr + ra + .02, gy + (.15 if s.get('clad') else .07)), (zf - ra - .02, gy + (.15 if s.get('clad') else .07))], TRIM, .008, 8, 2)
        for zz in (zf, zr):   # wheel-arch lips
            wd = .055 if s.get('clad') else .018; N = 16
            for i in range(N):
                a0, a1 = [lerp(-.12, PI + .12, q / N) for q in (i, i + 1)]; q = lambda R, a: (zz + math.cos(a) * R, r + .01 + math.sin(a) * R)
                sk.patch('mat' if s.get('clad') else 'paint', f, [q(ra, a0), q(ra + wd, a0), q(ra + wd, a1), q(ra, a1)], TRIM if s.get('clad') else 0xb8b8b8, .009, 1, 1)
        hm = sg.hit(f, ws - .26, beltY(ws - .26) + .1)
        mx = sx * (W / 2 + .07); my = beltY(ws) + .1; mz = ws - .24
        k.ball('paint', (mx, my, mz), (.11, .07, .065), seg=12, rows=7); k.tube('mat', [(sx * W * .435, my - .06, mz + .01), (mx - sx * .03, my - .03, mz)], .022, TRIM, 6); k.ball('metal', (mx, my, mz - .012), (.092, .055, .06), 0x8fa3b2, 10, 5)
        if s.get('rails'): k.tube('metal', [(sx * gt * .86, H - .06, rf - .12), (sx * gt * .86, H + .012, rf - .22), (sx * gt * .86, H + .012, rr + .25), (sx * gt * .86, H - .06, rr + .12)], .016, 0xb5babf, 6)
        wheel(k, sx * (W / 2 - .115), r, zf, r, .215, s.get('rim', 'alloy')); wheel(k, sx * (W / 2 - .115), r, zr, r, .215, s.get('rim', 'alloy'))
    sk.mirror(side_detail)
    # hood shut line
    for sx in (-1, 1): sk.line('top', [(sx * W * .37, ws + .06), (sx * W * .35, L2 - .22)], .01)
    # face
    w = W / 2; fr = s['front']; ny = nose
    lh = .13 if fr != 'slim' else .075; y1 = ny - .1; y0 = y1 - lh; rn = boxy and fr != 'slim'
    for sx in (-1, 1):
        a, b = sx * w * .5, sx * w * .93
        if rn: c = sk.hit('front', sx * w * .66, ny - .2); k.ball('mat', c[0] + Vector((0, 0, -.03)), (.125, .125, .06), BLACK, 16, 8); k.ball('hl', c[0] + Vector((0, 0, -.005)), (.1, .1, .05), seg=16, rows=8)
        else:
            q = [(a, y0 - .012), (b, y0 + .035), (b, y1 + .035), (a, y1 + .0)]; sk.patch('mat', 'front', q, BLACK, .004, 8, 3); g = .016
            sk.patch('hl', 'front', [(a + sx * g, y0 + .004), (b - sx * g, y0 + .047), (b - sx * g, y1 + .02), (a + sx * g, y1 - .015)], 0xffffff, .009, 8, 3)
        sk.patch('mat', 'front', [(sx * w * .62, gy + .13), (sx * w * .86, gy + .16), (sx * w * .86, gy + .27), (sx * w * .66, gy + .25)], BLACK, .005, 4, 2); sk.patch('glow', 'front', [(sx * w * .7, gy + .17), (sx * w * .78, gy + .18), (sx * w * .78, gy + .225), (sx * w * .7, gy + .22)], 0x9a9c94, .01, 2, 1, rnd=.6)
        if s.get('vtl'):
            x0, x1, a, b = sx * w * .66, sx * w * .86, tail - .44, tail - .1; sk.patch('mat', 'rear', [(x0, a), (x1, a), (x1, b), (x0, b)], BLACK, .004, 4, 5); sk.patch('tl', 'rear', [(x0 + sx * .012, a + .012), (x1 - sx * .012, a + .012), (x1 - sx * .012, b - .012), (x0 + sx * .012, b - .012)], 0xffffff, .009, 4, 5)
        else:
            x0, x1, a, b = sx * w * .46, sx * w * .86, tail - .25, tail - .12; sk.patch('mat', 'rear', [(x0, a), (x1, a), (x1, b), (x0, b)], BLACK, .004, 7, 3); sk.patch('tl', 'rear', [(x0 + sx * .012, a + .012), (x1 - sx * .012, a + .012), (x1 - sx * .012, b - .012), (x0 + sx * .012, b - .012)], 0xffffff, .009, 7, 3)
    gx = w * .47; g0, g1 = y0 - .02, y1 + .01
    if fr == 'kidney':
        for sx in (-1, 1): sk.patch('metal', 'front', [(sx * .025, y0 - .06), (sx * .3, y0 - .04), (sx * .28, y1 + .02), (sx * .025, y1 + .02)], CHROME, .006, 5, 4, rnd=.3); sk.patch('mat', 'front', [(sx * .045, y0 - .04), (sx * .28, y0 - .025), (sx * .262, y1), (sx * .045, y1)], BLACK, .012, 5, 4, rnd=.3)
    elif fr in ('chrome', 'slats', 'slim'):
        g0 = y0 - (.2 if fr != 'slim' else .13); sk.patch('mat', 'front', [(-gx * .8, g0), (gx * .8, g0), (gx, g1), (-gx, g1)], BLACK, .009, 16, 7)
        if fr == 'slats':
            for i in range(-3, 4): x = i * gx * .25; sk.patch('metal', 'front', [(x - .016, g0 + .025), (x + .016, g0 + .025), (x + .018, g1 - .02), (x - .018, g1 - .02)], CHROME, .014, 1, 4)
        else:
            for i in range(3 if fr == 'chrome' else 2): y = lerp(g1 - .015, g0 + .03, i / (2 if fr == 'chrome' else 1)); sk.patch('metal', 'front', [(-gx * .86, y - .009), (gx * .86, y - .009), (gx * .86, y + .009), (-gx * .86, y + .009)], CHROME, .014, 10, 1)
    else: sk.patch('mat', 'front', [(-gx, g0 + .035), (gx, g0 + .035), (gx, g1 - .03), (-gx, g1 - .03)], BLACK, .009, 16, 7); sk.patch('metal', 'front', [(-gx, g1 - .05), (gx, g1 - .05), (gx, g1 - .034), (-gx, g1 - .034)], CHROME, .012, 10, 1)
    sk.patch('mat', 'front', [(-w * .5, gy + .1), (w * .5, gy + .1), (w * .56, gy + .27), (-w * .56, gy + .27)], BLACK, .009, 16, 7)
    sk.patch('mat', 'rear', [(-w * .78, gy + .06), (w * .78, gy + .06), (w * .84, gy + .2), (-w * .84, gy + .2)], TRIM, .006, 12, 3)
    if s.get('clad'): sk.patch('metal', 'front', [(-w * .4, gy + .05), (w * .4, gy + .05), (w * .44, gy + .11), (-w * .44, gy + .11)], 0x9ba0a5, .012, 8, 2)
    tg = tail - (.5 if s.get('vtl') else .3)
    sk.line('rear', [(-w * .84, gy + .32), (w * .84, gy + .32)], .012)
    for face, y, off in (('front', gy + .3, .02), ('rear', max(gy + .4, tg - .04), .018)):
        sk.patch('mat', face, [(-.26, y - .06), (.26, y - .06), (.26, y + .06), (-.26, y + .06)], PLATE, off, 1, 1); q = -.21
        for ww in (.03, .03, 0, .03, .03, 0, .03, .03, 0, .03, .03, .03, .03):
            if ww: sk.patch('mat', face, [(q, y - .035), (q + ww * .72, y - .035), (q + ww * .72, y + .035), (q, y + .035)], 0x1c1d1f, off + .003, 1, 1)
            q += ww or .022
    # wipers + rear details
    if s.get('vtl') and not s.get('spare'): sg.line('rear', [(-.02, lerp(br, H, .2)), (.24, lerp(br, H, .3))], .016, off=.012); k.box('paint' if s.get('roof') is None else 'mat', gt * 1.62, .026, .17, 0, H - .062, rr - .0, 0xffffff if s.get('roof') is None else BLACK, rx=-.08, bev=.012)
    sg.patch('tl', 'rear', [(-.13, H - .125), (.13, H - .125), (.13, H - .105), (-.13, H - .105)], 0xffffff, .012, 3, 1)
    for x in (-.32, .2): sg.line('front', [(x, belt + .03), (x + .42, belt + .07)], .016, off=.014)
    if s.get('spare'):
        y = lerp(gy, br, .66); P = [(.0, r * .6), (.02, r * .82), (.06, r * .97), (.16, r), (.22, r * .95)]; k.grid('mat', [[(math.cos(a) * pr, y + math.sin(a) * pr, -L2 - .22 + px) for a in np.linspace(0, 2 * PI, 25)] for px, pr in [(0, .001)] + P], TRIM, ang=40)
    if s.get('sign'): k.box('glow', .42, .11, .13, 0, H + .055, lerp(rf, rr, .35), 0xf4e6a0, bev=.02); k.box('mat', .46, .03, .16, 0, H - .005, lerp(rf, rr, .35), BLACK, bev=.01)
    if s.get('bed'):   # soft cover over the load bed, with its frame and tailgate edge
        zb0, zb1 = re_ - .22, -L2 + .16; sk.patch('mat', 'top', [(-W * .4, zb1), (W * .4, zb1), (W * .4, zb0), (-W * .4, zb0)], 0x15171a, .02, 10, 14, rnd=.04)
        for q in np.linspace(zb1 + .3, zb0 - .3, 4): sk.line('top', [(-W * .39, q), (W * .39, q)], .02, 0x24272b, off=.028)
        k.tube('mat', [(-W * .36, H - .3, rr - .1), (-W * .34, H + .02, rr + .02), (W * .34, H + .02, rr + .02), (W * .36, H - .3, rr - .1)], .03, BLACK, 8)
    if s['front'] == 'kidney' or two:
        for sx in (-1, 1): k.tube('metal', [(sx * w * .55, gy + .07, -L2 + .1), (sx * w * .55, gy + .07, -L2 - .03)], .042, CHROME, 10)
    return dict(L=s['L'], W=W, belt=belt, r=r, zf=round(zf, 4), zr=round(zr, 4))

# ------------------------------------------------------------------ box-section vehicles
def shell(stations, ny=2, exp=5.0, seg=28):
    """superellipse sections: (z, half width, y0, y1[, exp])"""
    P = []
    for q in stations:
        z, w, y0, y1 = q[:4]; e = q[4] if len(q) > 4 else exp; ring = []
        for i in range(seg):
            a = (i + .5) * 2 * PI / seg; c, s_ = math.cos(a), math.sin(a); f = (abs(c) ** e + abs(s_) ** e) ** (-1 / e); ring.append((w * c * f, (y0 + y1) / 2 + (y1 - y0) / 2 * s_ * f, z))
        P.append(ring)
    m = seg; V = [p for r_ in P for p in r_]; F = [(i * m + j, i * m + (j + 1) % m, (i + 1) * m + (j + 1) % m, (i + 1) * m + j) for i in range(len(P) - 1) for j in range(m)]
    F.append(tuple(reversed(range(m)))); F.append(tuple(range((len(P) - 1) * m, len(P) * m))); return V, F

def cut_shell(k, V, F, axles, r, W, slot='paint', col=0xffffff, gy=.3, inset=.32):
    ra = r + .07; cuts = [((W / 2 - inset) if sx > 0 else -W, W if sx > 0 else -(W / 2 - inset), r, z, ra) for sx in (1, -1) for z in axles]
    BV, BF = solidify_mesh(V, F, 0, cuts); A = []; B = []
    for f in BF:
        c = BV[list(f)].mean(0); (B if any(math.hypot(c[1] - r, c[2] - z) < ra + .003 for z in axles) and abs(c[0]) > W / 2 - inset - .02 else A).append(f)
    def sub(FF): ids = sorted({i for f in FF for i in f}); mp = {a: b for b, a in enumerate(ids)}; return BV[ids], [tuple(mp[i] for i in f) for f in FF]
    p = k.add(slot, *sub(A), col, ang=30)
    if B: k.add('mat', *sub(B), 0x0a0b0c)
    return p

def plate(sk, face, y, col=PLATE, off=.02, w=.25):
    k = sk; k.patch('mat', face, [(-w, y - .06), (w, y - .06), (w, y + .06), (-w, y + .06)], col, off, 1, 1)
    for i in range(8): x = -w * .82 + i * w * .21; k.patch('mat', face, [(x, y - .035), (x + .026, y - .035), (x + .026, y + .035), (x, y + .035)], 0x1c1d1f, off + .003, 1, 1)

def ambulance(k):
    L2, W, r = 2.55, 1.96, .35; zf, zr = 1.62, -1.5
    V, F = shell([(-L2, .9, .42, 2.36, 9), (-L2 + .05, .965, .36, 2.42, 9), (-L2 + .3, .98, .34, 2.45, 8), (0, .98, .34, 2.46, 8), (.85, .98, .34, 2.44, 8), (1.12, .975, .34, 2.34, 7), (1.35, .97, .34, 2.02, 7), (1.6, .965, .34, 1.64, 7), (1.82, .955, .34, 1.32, 7), (2.1, .94, .34, 1.22, 6), (2.36, .9, .35, 1.1, 6), (2.5, .83, .38, .98, 6), (2.55, .74, .45, .86, 5)], seg=48)
    b = cut_shell(k, V, F, (zf, zr), r, W); sk = Skin(k, [b])
    sk.patch('dglass', 'front', [(-.8, 1.36), (.8, 1.36), (.74, 2.2), (-.74, 2.2)], 0x10161c, .01, 12, 8, rnd=.15)
    def sd(f, sx):
        sk.patch('dglass', f, [(1.5, 1.38), (.62, 1.38), (.62, 2.1), (1.12, 2.1)], 0x10161c, .008, 6, 4); sk.patch('dglass', f, [(.35, 1.48), (-.82, 1.48), (-.82, 2.1), (.35, 2.1)], 0x1a232b, .008, 6, 2)
        for q in ([(-1.49, 1.5), (-1.67, 1.5), (-1.67, 2.12), (-1.49, 2.12)], [(-1.27, 1.72), (-1.89, 1.72), (-1.89, 1.9), (-1.27, 1.9)]): sk.patch('mat', f, q, 0xc4161c, .009, 3, 3)   # red cross
        sk.patch('ambS', f, [(.38 if sx < 0 else -2.2, 1.04), (-2.2 if sx < 0 else .38, 1.04), (-2.2 if sx < 0 else .38, 1.42), (.38 if sx < 0 else -2.2, 1.42)], 0xffffff, .016, 10, 2)
        sk.patch('mat', f, [(2.2, .83), (-2.48, .83), (-2.48, .96), (2.2, .96)], 0xc4161c, .007, 30, 1); sk.patch('mat', f, [(1.05, .62), (-.95, .62), (-.95, .84), (1.05, .84)], 0xc4161c, .012, 14, 6); sk.patch('mat', f, [(-2.05, .62), (-2.48, .62), (-2.48, .84), (-2.05, .84)], 0xc4161c, .012, 5, 6); sk.patch('mat', f, [(1.95, .985), (-2.48, .985), (-2.48, 1.015), (1.95, 1.015)], 0xc4161c, .007, 26, 1)
        sk.patch('mat', f, [(.8, 2.2), (-2.45, 2.2), (-2.45, 2.3), (.8, 2.3)], 0xc4161c, .012, 18, 5)
        for z in (1.02, .48, -.75): sk.line(f, [(z, .5), (z, 2.2)], .013)
        sk.patch('mat', f, [(1.1, .37), (-1.0, .37), (-1.0, .5), (1.1, .5)], TRIM, .008, 8, 1)
        k.box('mat', .1, .3, .14, sx * 1.12, 1.62, 1.5, TRIM, bev=.03); k.tube('mat', [(sx * .95, 1.5, 1.45), (sx * 1.1, 1.6, 1.5)], .02, TRIM, 6)
        for z in (zf, zr): wheel(k, sx * (W / 2 - .13), r, z, r, .23, 'steel')
        q = [(sx * .52, .86), (sx * .86, .88), (sx * .86, 1.06), (sx * .52, 1.02)]; sk.patch('mat', 'front', q, BLACK, .005, 5, 3); sk.patch('hl', 'front', [(sx * .535, .875), (sx * .845, .893), (sx * .845, 1.045), (sx * .535, 1.007)], 0xffffff, .01, 5, 3)
        sk.patch('tl', 'rear', [(sx * .78, .85), (sx * .89, .85), (sx * .89, 1.35), (sx * .78, 1.35)], 0xffffff, .01, 2, 4); sk.patch('dglass', 'rear', [(sx * .06, 1.45), (sx * .72, 1.45), (sx * .7, 2.1), (sx * .06, 2.1)], 0x1a232b, .008, 4, 2)
    sk.mirror(sd); sk.patch('mat', 'front', [(-.46, .84), (.46, .84), (.5, 1.0), (-.5, 1.0)], BLACK, .005, 8, 2); sk.patch('ambF', 'front', [(-.42, 1.06), (.42, 1.06), (.42, 1.19), (-.42, 1.19)], 0xffffff, .02, 8, 1)
    sk.patch('mat', 'front', [(-.7, .43), (.7, .43), (.7, .61), (-.7, .61)], TRIM, .014, 14, 4); sk.patch('mat', 'rear', [(-.86, .4), (.86, .4), (.88, .6), (-.88, .6)], TRIM, .02, 8, 1); sk.line('rear', [(0, .62), (0, 2.25)], .014); sk.patch('mat', 'rear', [(-.9, .66), (.9, .66), (.9, .83), (-.9, .83)], 0xc4161c, .007, 8, 1)
    sk.patch('ambS', 'rear', [(-.72, 1.02), (.72, 1.02), (.72, 1.31), (-.72, 1.31)], 0xffffff, .018, 8, 1); sk.patch('mat', 'rear', [(-.72, 2.19), (.72, 2.19), (.7, 2.29), (-.7, 2.29)], 0xc4161c, .008, 8, 1)
    sk.patch('mat', 'front', [(-.7, .67), (.7, .67), (.7, .79), (-.7, .79)], 0xc4161c, .012, 14, 1); sk.patch('mat', 'front', [(-.66, 2.27), (.66, 2.27), (.62, 2.37), (-.62, 2.37)], 0xc4161c, .01, 10, 2)
    plate(sk, 'front', .56, off=.03); plate(sk, 'rear', .55, off=.035)
    k.box('mat', 1.35, .06, .3, 0, 2.47, .72, TRIM, bev=.02)
    k.box('mat', .16, .11, .22, 0, 2.55, .72, 0xf2f2f2, bev=.03)
    for sx, sl in ((-1, 'beaconA'), (1, 'beaconB')): k.box(sl, .5, .12, .24, sx * .34, 2.55, .72, bev=.04)
    return dict(L=5.1, W=W, belt=1.3)

def bus(k):
    L2, W, r = 3.3, 2.05, .4; zf, zr = 2.05, -1.9
    V, F = shell([(-L2, .9, .5, 2.55, 9), (-L2 + .06, .985, .42, 2.66, 9), (-L2 + .3, 1.02, .38, 2.72, 9), (0, 1.025, .38, 2.73, 9), (2.6, 1.02, .38, 2.72, 9), (3.05, 1.0, .39, 2.64, 8), (3.22, .97, .42, 2.52, 8), (3.3, .9, .5, 2.4, 7)], seg=48)
    b = cut_shell(k, V, F, (zf, zr), r, W); sk = Skin(k, [b])
    sk.patch('dglass', 'front', [(-.88, 1.22), (.88, 1.22), (.86, 2.2), (-.86, 2.2)], 0x10161c, .01, 12, 6, rnd=.12); sk.patch('led', 'front', [(-.6, 2.28), (.6, 2.28), (.6, 2.48), (-.6, 2.48)], 0xffffff, .012, 6, 2)
    def sd(f, sx):
        n = 5
        for i in range(n):
            a, c = lerp(2.45 if sx > 0 else 2.0, -3.05, i / n) - .035, lerp(2.45 if sx > 0 else 2.0, -3.05, (i + 1) / n) + .035
            sk.patch('dglass', f, [(a, 1.38), (c, 1.38), (c, 2.22), (a, 2.22)], 0x141c23, .008, 3, 2, rnd=.08); sk.line(f, [((a + c) / 2, 1.4), ((a + c) / 2, 2.2)], .022, off=.012)
        if sx < 0: sk.patch('dglass', f, [(2.85, .62), (2.12, .62), (2.12, 2.22), (2.85, 2.22)], 0x141c23, .008, 3, 5); sk.line(f, [(2.485, .6), (2.485, 2.24)], .03, off=.012)
        sk.patch('livY', f, [(1.45 if sx < 0 else -1.35, .74), (-1.35 if sx < 0 else 1.45, .74), (-1.35 if sx < 0 else 1.45, 1.2), (1.45 if sx < 0 else -1.35, 1.2)], 0xffffff, .01, 8, 1)
        sk.patch('mat', f, [(1.5, .41), (-1.35, .41), (-1.35, .56), (1.5, .56)], TRIM, .008, 8, 1); sk.line(f, [(3.0, 2.38), (-3.15, 2.38)], .03, 0x14306e)
        k.box('mat', .1, .36, .16, sx * 1.2, 1.95, 3.2, TRIM, bev=.03); k.tube('mat', [(sx * .95, 2.3, 3.1), (sx * 1.17, 2.18, 3.2)], .02, TRIM, 6)
        for z in (zf, zr): wheel(k, sx * (W / 2 - .15), r, z, r, .25, 'steel')
        sk.patch('mat', 'front', [(sx * .5, .78), (sx * .87, .8), (sx * .87, 1.02), (sx * .5, 1.0)], BLACK, .005, 5, 3); sk.patch('hl', 'front', [(sx * .515, .795), (sx * .855, .815), (sx * .855, 1.005), (sx * .515, .985)], 0xffffff, .01, 5, 3)
        sk.patch('tl', 'rear', [(sx * .76, .85), (sx * .89, .85), (sx * .89, 1.25), (sx * .76, 1.25)], 0xffffff, .01, 2, 3)
    sk.mirror(sd); sk.patch('dglass', 'rear', [(-.78, 1.5), (.78, 1.5), (.75, 2.25), (-.75, 2.25)], 0x141c23, .008, 8, 3, rnd=.12); sk.patch('rearY', 'rear', [(.4, .85), (-.4, .85), (-.4, 1.25), (.4, 1.25)], 0xffffff, .01, 4, 1)
    for f in ('front', 'rear'): sk.patch('mat', f, [(-.86, .5), (.86, .5), (.88, .7), (-.88, .7)], TRIM, .014, 10, 2); plate(sk, f, .6, YPLATE, .03)
    sk.patch('mat', 'front', [(-.4, .8), (.4, .8), (.4, .98), (-.4, .98)], BLACK, .005, 6, 1); k.box('paint', 1.3, .16, 1.5, 0, 2.77, -.9, bev=.05); k.box('mat', 1.0, .02, 1.1, 0, 2.855, -.9, 0x2c2f33)
    return dict(L=6.6, W=W, belt=1.35)

def auto(k):
    """three-wheeler: rounded front cowl, open sides, black canopy, driver and rear bench"""
    Y = 0xffffff
    V, F = shell([(.42, .56, .36, .62, 5), (.62, .56, .36, 1.05, 5), (.8, .54, .37, 1.14, 5), (1.05, .5, .4, 1.13, 4), (1.25, .42, .46, 1.05, 3.4), (1.38, .31, .54, .94, 3), (1.44, .18, .62, .84, 2.6)], seg=28); c = k.add('paint', V, F, Y, ang=50)
    V, F = shell([(-1.42, .56, .46, .98, 6), (-1.36, .65, .38, 1.06, 6), (-1.1, .68, .36, 1.08, 6), (-.32, .68, .36, 1.06, 6), (-.2, .67, .37, .6, 6), (.45, .62, .37, .55, 6)], seg=28); b = cut_shell(k, V, F, (-.88,), .23, 1.36, gy=.36, inset=.2)
    # canopy
    P = []
    for z, w, y in ((-1.43, .6, 1.62), (-1.36, .66, 1.76), (-1.1, .68, 1.83), (-.3, .68, 1.86), (.45, .66, 1.84), (.78, .62, 1.78), (.84, .6, 1.72)):
        P.append([(w * math.copysign(abs(math.cos(a)) ** .35, math.cos(a)), y - .24 + .24 * math.sin(a) ** .7 if 0 < a < PI else y - .24, z) for a in np.linspace(0, PI, 15)])
    k.grid('matD', P, 0x15161a, ang=50); k.grid('matD', [[(x, y, -1.43) for x, y, z in P[0]], [(x * 1.02, 1.0, -1.4) for x, y, z in P[0]]], 0x15161a)
    k.box('dglass', .7, .24, .015, 0, 1.4, -1.445, 0x1c262e)
    for sx in (-1, 1):
        k.grid('matD', [[(sx * .665, 1.62, -1.4), (sx * .665, 1.62, -.75)], [(sx * .665, 1.02, -1.4), (sx * .665, 1.02, -.98)]], 0x15161a, flip=sx > 0)
        k.tube('mat', [(sx * .5, 1.08, .93), (sx * .585, 1.6, .8), (sx * .6, 1.7, .74)], .02, BLACK, 6); k.tube('mat', [(sx * .655, .6, .38), (sx * .655, 1.66, .38)], .016, BLACK, 6); k.tube('mat', [(sx * .66, 1.0, -.72), (sx * .66, 1.66, -.72)], .016, BLACK, 6)
        wheel(k, sx * .6, .23, -.88, .23, .13, 'steel', 18); k.box('tl', .12, .09, .02, sx * .5, .82, -1.425, bev=.0); k.box('glow', .07, .06, .03, sx * .36, .84, 1.36, AMBER, bev=.01)
        k.tube('metal', [(sx * .52, 1.12, .92), (sx * .72, 1.24, .92)], .008, STEEL, 5); k.box('mat', .13, .09, .02, sx * .76, 1.26, .92, BLACK, bev=.02)
    k.grid('dglass', [[(x, 1.09, .96 - .1 * abs(x) ** 2) for x in np.linspace(-.5, .5, 7)], [(x * 1.16, 1.68, .82 - .1 * abs(x) ** 2) for x in np.linspace(-.5, .5, 7)]], 0x27343d, flip=False)
    k.box('mat', 1.2, .06, .05, 0, 1.7, .8, BLACK, bev=.02); k.tube('mat', [(.05, 1.1, .98), (.2, 1.4, .92)], .008, BLACK, 4)
    wheel(k, .0601, .22, 1.12, .22, .12, 'steel', 18); wheel(k, -.0601, .22, 1.12, .22, .12, 'steel', 18)
    k.lathe_x('paint', [(-.09, .25), (-.09, .28), (.09, .28), (.09, .25)], (0, .22, 1.12), Y, 14, a0=-1.35, a1=1.15)
    sk = Skin(k, [c, b]); h = sk.hit('front', 0, .9)
    k.ball('metal', (0, .88, 1.4), (.1, .1, .07), CHROME, 14, 7); k.ball('hl', (0, .88, 1.425), (.083, .083, .06), seg=14, rows=7); plate(sk, 'front', .62, YPLATE, .03, .17); plate(sk, 'rear', .58, YPLATE, .02, .17); sk.patch('mat', 'rear', [(-.6, .4), (.6, .4), (.6, .47), (-.6, .47)], TRIM, .03, 6, 1)
    k.box('mat', 1.2, .13, .48, 0, 1.0, -.92, 0x24262b, bev=.04); k.box('mat', 1.2, .5, .1, 0, 1.28, -1.22, 0x24262b, rx=-.12, bev=.04); k.box('mat', .52, .12, .36, 0, .98, .22, 0x24262b, bev=.04); k.box('mat', .5, .5, .06, 0, .74, .2, 0x1b1c20)
    k.tube('metal', [(-.3, 1.2, .72), (0, 1.13, .78), (.3, 1.2, .72)], .014, STEEL, 6)
    person(k, (0, .97, .2), .06, (.27, 1.17, .7), (.17, .93, .62), (.16, .5, .72), False)
    return dict(L=2.9, W=1.4, belt=1.0)

# ------------------------------------------------------------------ two-wheelers
def handlebar(k, y, z, w, back=.06, mirrors=True):
    k.tube('metal', [(-w, y, z - back), (-w * .55, y + .02, z), (w * .55, y + .02, z), (w, y, z - back)], .012, CHROME, 6)
    for sx in (-1, 1):
        k.tube('mat', [(sx * w * .72, y + .01, z - back * .5), (sx * (w + .02), y, z - back)], .02, BLACK, 7)
        if mirrors: k.tube('metal', [(sx * w * .6, y + .02, z), (sx * w * .78, y + .17, z - .02)], .006, STEEL, 4); k.ball('mat', (sx * w * .8, y + .2, z - .02), (.06, .04, .016), BLACK, 10, 6)

def commuter(k):
    moto_wheel(k, .31, .66, .25, .048, 'alloy'); moto_wheel(k, .31, -.64, .25, .055, 'alloy')
    for z0, a0, a1 in ((.66, -.5, 1.25), (-.64, -1.35, .9)): k.lathe_x('paint', [(-.06, .3), (-.055, .335), (0, .348), (.055, .335), (.06, .3)], (0, .31, z0), 0xffffff, 12, a0=a0, a1=a1)
    for sx in (-1, 1):
        k.tube('metal', [(sx * .075, .31, .66), (sx * .075, .66, .55), (sx * .07, .98, .45)], [.028, .024, .02], 0xaab0b6, 8); k.tube('mat', [(sx * .09, .31, -.64), (sx * .09, .42, -.1)], .026, BLACK, 6); k.tube('metal', [(sx * .1, .34, -.6), (sx * .1, .72, -.48)], .03, 0x9a2a22, 8)
        k.ball('paint', (sx * .1, .63, -.2), (.045, .11, .2), seg=12, rows=7); k.ball('glow', (sx * .15, .88, .5), (.026, .026, .04), AMBER, 8, 5); k.ball('glow', (sx * .13, .73, -.7), (.024, .024, .035), AMBER, 8, 5); k.tube('mat', [(sx * .1, .33, 0), (sx * .24, .32, 0)], .015, RUB, 6)
    k.tube('paint', [(0, .8, .42), (0, .87, .34), (0, .9, .18), (0, .86, 0), (0, .8, -.12)], [(.05, .06), (.13, .095), (.15, .115), (.12, .1), (.07, .06)], seg=14)
    k.tube('mat', [(0, .83, -.02), (0, .83, -.16), (0, .82, -.36), (0, .86, -.6), (0, .85, -.68)], [(.06, .03), (.115, .05), (.125, .055), (.1, .045), (.05, .03)], 0x1b1c1f, 12); k.tube('paint', [(0, .74, -.3), (0, .78, -.6), (0, .8, -.76)], [(.1, .06), (.09, .06), (.05, .04)], seg=10)
    k.box('metal', .2, .2, .26, 0, .4, .02, 0x6c7177, bev=.04)
    for i in range(5): k.box('metal', .19, .012, .16, 0, .5 + i * .034, .14, 0x5b6066, rx=-.25)
    k.lathe_x('metal', [(-.15, .09), (.15, .09), (.16, .05), (.16, .004)], (0, .39, -.04), 0x8a8f95, 16); k.tube('metal', [(.08, .5, .2), (.1, .32, .22), (.13, .27, 0), (.15, .32, -.3), (.16, .4, -.72)], [.02, .022, .024, .045, .048], CHROME, 9)
    k.tube('mat', [(0, .92, .44), (0, .4, .24)], .024, BLACK, 6); k.tube('mat', [(0, .82, .38), (0, .74, -.62)], .024, BLACK, 6)
    k.ball('paint', (0, .92, .54), (.1, .11, .09), seg=14, rows=8); k.add('hl', [(math.cos(a) * .08, .905 + math.sin(a) * .08, .628) for a in np.linspace(0, 2 * PI, 17)[:-1]] + [(0, .905, .645)], [(i, (i + 1) % 16, 16) for i in range(16)], uv=[(.5 + .5 * math.cos(a), .5 + .5 * math.sin(a)) for a in np.linspace(0, 2 * PI, 17)[:-1]] + [(.5, .5)]); k.ball('dglass', (0, 1.03, .54), (.09, .1, .04), 0x1a2128, 10, 6); handlebar(k, 1.03, .42, .34)
    k.box('tl', .13, .055, .04, 0, .8, -.79, bev=.012); k.box('mat', .17, .12, .008, 0, .62, -.84, PLATE, rx=.25); k.box('mat', .16, .1, .008, 0, .74, .74, PLATE, rx=-.1)
    person(k, (0, .93, -.2), .16, (.31, 1.05, .38), (.2, .82, .2), (.17, .37, -.02)); return dict(L=2.0, W=.7, belt=.9)

def scooter(k):
    for z in (.6, -.56): moto_wheel(k, .23, z, .175, .055, 'alloy')
    k.lathe_x('paint', [(-.07, .2), (-.065, .25), (0, .268), (.065, .25), (.07, .2)], (0, .23, .6), 0xffffff, 12, a0=-.7, a1=1.3)
    k.tube('paint', [(0, .36, .52), (0, .55, .5), (0, .8, .45), (0, .96, .41)], [(.12, .05), (.2, .075), (.21, .07), (.13, .06)], seg=14); k.tube('mat', [(0, .42, .42), (0, .7, .4), (0, .92, .36)], [(.15, .03), (.18, .03), (.13, .03)], 0x2a2c30, 10)
    k.box('mat', .34, .05, .5, 0, .3, .12, 0x1e2023, bev=.02); k.box('paint', .3, .06, .46, 0, .255, .1, bev=.02)
    k.tube('paint', [(0, .42, -.02), (0, .54, -.12), (0, .58, -.36), (0, .64, -.62), (0, .68, -.78)], [(.1, .1), (.17, .19), (.19, .19), (.14, .12), (.06, .05)], seg=16)
    k.tube('mat', [(0, .77, .0), (0, .8, -.12), (0, .8, -.36), (0, .83, -.58), (0, .81, -.66)], [(.08, .03), (.14, .05), (.15, .055), (.12, .05), (.06, .03)], 0x1b1c1f, 14)
    k.tube('paint', [(0, .98, .36), (0, 1.0, .44), (0, .98, .52)], [(.12, .06), (.15, .075), (.08, .05)], seg=14); k.ball('hl', (0, .985, .52), (.075, .05, .035), seg=12, rows=7); handlebar(k, 1.02, .42, .33)
    for sx in (-1, 1): k.ball('glow', (sx * .15, .8, .49), (.03, .03, .03), AMBER, 8, 5); k.tube('metal', [(sx * .1, .23, -.56), (sx * .12, .5, -.5)], .024, 0x55595e, 7)
    k.box('mat', .16, .2, .4, 0, .27, -.4, 0x33363b, bev=.05); k.tube('metal', [(.13, .24, -.3), (.15, .27, -.72)], [.04, .05], 0x5c6066, 9); k.box('tl', .18, .06, .04, 0, .67, -.8, bev=.015); k.box('mat', .17, .12, .008, 0, .5, -.83, PLATE, rx=.2)
    person(k, (0, .89, -.18), .05, (.31, 1.04, .37), (.15, .8, .27), (.13, .37, .16)); return dict(L=1.85, W=.7, belt=.8)

def sport(k):
    moto_wheel(k, .31, .68, .245, .062, 'alloy'); moto_wheel(k, .31, -.64, .245, .075, 'alloy'); k.lathe_x('paint', [(-.065, .3), (-.06, .335), (0, .35), (.06, .335), (.065, .3)], (0, .31, .68), 0xffffff, 12, a0=-.6, a1=1.1)
    k.tube('paint', [(0, .8, .72), (0, .9, .62), (0, .9, .48)], [(.04, .03), (.13, .1), (.16, .13)], seg=14); k.grid('dglass', [[(x, .97, .62 - x * x * 3) for x in np.linspace(-.12, .12, 5)], [(x * .8, 1.13, .46 - x * x * 3) for x in np.linspace(-.12, .12, 5)]], 0x1a2128)
    for sx in (-1, 1):
        k.tube('metal', [(sx * .085, .31, .68), (sx * .08, .95, .47)], .028, 0xb5914a, 8); k.tube('mat', [(sx * .1, .31, -.64), (sx * .1, .45, -.08)], .034, GUN, 6); k.grid('paint', [[(sx * .16, .92, .56), (sx * .19, .9, .3), (sx * .17, .82, .06)], [(sx * .17, .68, .5), (sx * .2, .6, .28), (sx * .17, .6, .06)], [(sx * .1, .42, .4), (sx * .15, .33, .2), (sx * .13, .36, .02)]], ang=80, flip=sx < 0)
        k.ball('hl', (sx * .065, .86, .7), (.045, .025, .03), seg=10, rows=6); k.ball('glow', (sx * .12, .86, -.7), (.022, .022, .04), AMBER, 8, 5)
    k.tube('paint', [(0, .82, .42), (0, .92, .3), (0, .94, .14), (0, .86, -.06)], [(.08, .06), (.17, .12), (.17, .13), (.1, .07)], seg=14); k.tube('mat', [(0, .85, -.02), (0, .84, -.2), (0, .88, -.34)], [(.08, .03), (.13, .045), (.09, .04)], 0x1b1c1f, 12); k.tube('paint', [(0, .78, -.25), (0, .9, -.5), (0, .97, -.76)], [(.11, .07), (.1, .07), (.03, .03)], seg=12); k.tube('mat', [(0, .92, -.38), (0, .97, -.56)], [(.09, .035), (.07, .03)], 0x1b1c1f, 10)
    k.box('metal', .28, .28, .36, 0, .46, .1, GUN, bev=.05); k.tube('metal', [(.1, .32, .24), (.12, .27, 0), (.15, .38, -.45), (.16, .46, -.62)], [.024, .028, .05, .052], 0x7c8288, 10); handlebar(k, .97, .4, .3, .05); k.box('tl', .12, .04, .03, 0, .95, -.77, bev=.01); k.box('mat', .17, .12, .008, 0, .74, -.8, PLATE, rx=.4)
    person(k, (0, .93, -.12), .52, (.28, .99, .36), (.2, .78, .24), (.17, .42, -.1)); return dict(L=2.0, W=.7, belt=.9)

# ------------------------------------------------------------------ run
argv = sys.argv[sys.argv.index('--') + 1:]; out = argv[0]; prev = argv[1] if len(argv) > 1 else ''; only = argv[2].split(',') if len(argv) > 2 else None
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete()
BUILD = {n: (lambda k, s=s: car(k, s)) for n, s in SPEC.items()}; BUILD.update(commuter=commuter, scooter=scooter, sport=sport, auto=auto, shuttle_bus=bus, ambulance=ambulance)
models = {}; x = 0
for name, fn in BUILD.items():
    if only and name not in only: continue
    k = Kit(); meta = fn(k); slots, objs = finish(k, name, fine=.42 if name in SPEC else 1.0, body_len=meta['L'], body_w=meta['W'], belt=meta['belt']); models[name] = (slots, meta)
    hi = sum(len(r['hi'][1]) // 3 for r in slots.values()); lo = [sum(len(r[q][1]) // 3 for r in slots.values() if q in r) for q in ('lo', 'far')]; print('BUILT', name, 'tris', hi, lo, flush=True)
    em = bpy.data.objects.new(name, None); bpy.context.collection.objects.link(em)
    for o in objs: o.parent = em
    em.rotation_euler = (PI / 2, 0, 0); em.location = (x, 0, 0); x += 2.9
print('BYTES', write_pack(out, models))

COL = {'paint': (.55, .03, .03, 1), 'dglass': (.01, .015, .02, 1), 'hl': (1, 1, .95, 1), 'tl': (.6, .01, .01, 1), 'shirt': (.1, .25, .5, 1), 'helm': (.6, .6, .6, 1), 'livY': (.9, .5, .02, 1), 'led': (.02, .02, .02, 1), 'rearY': (.9, .5, .02, 1), 'beaconA': (.8, .02, .02, 1), 'beaconB': (.8, .02, .02, 1), 'ambS': (.8, .1, .1, 1), 'ambF': (.8, .1, .1, 1), 'tyre': (.012, .012, .013, 1)}
for o in bpy.data.objects:
    if o.type != 'MESH' or not o.data.name.count('.'): continue
    slot = o.data.name.split('.')[1]; mt = bpy.data.materials.get('UF_' + slot)
    if not mt:
        mt = bpy.data.materials.new('UF_' + slot); mt.use_nodes = True; bs = next(n for n in mt.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'); bs.inputs['Roughness'].default_value = {'paint': .25, 'dglass': .06, 'metal': .25, 'tyre': .85}.get(slot, .5); bs.inputs['Metallic'].default_value = {'metal': 1, 'paint': .3}.get(slot, 0)
        if slot in COL: bs.inputs['Base Color'].default_value = COL[slot]
        else: n = mt.node_tree.nodes.new('ShaderNodeVertexColor'); n.layer_name = 'col'; mt.node_tree.links.new(n.outputs[0], bs.inputs['Base Color'])
        if slot == 'paint': bs.inputs['Coat Weight'].default_value = 1
    mt.use_backface_culling = slot not in ('matD', 'dglass')   # the browser hides back faces, so show the same here
    o.data.materials.append(mt)
if not only: bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vehicles.blend'), compress=True)
if prev:
    sc = bpy.context.scene; w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (.55, .68, .85, 1); w.node_tree.nodes['Background'].inputs[1].default_value = .8
    su = bpy.data.lights.new('sun', 'SUN'); su.energy = 4; so = bpy.data.objects.new('sun', su); so.rotation_euler = (.7, .3, .6); bpy.context.collection.objects.link(so); bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, 0))
    cd = bpy.data.cameras.new('c'); co = bpy.data.objects.new('c', cd); bpy.context.collection.objects.link(co); sc.camera = co; cd.lens = 50; sc.render.resolution_x, sc.render.resolution_y = 760, 460
    try: sc.render.engine = 'BLENDER_EEVEE'
    except TypeError: sc.render.engine = 'BLENDER_EEVEE_NEXT'
    for name in models:
        e = bpy.data.objects[name]; s = max(2.6, models[name][1]['L'])
        for tag, d in (('f', (.8, -1.35, .62)), ('r', (-.9, 1.3, .8))):
            t = Vector((e.location.x, 0, .7)); co.location = t + Vector(d) * s * 1.15; co.rotation_euler = (t - co.location).to_track_quat('-Z', 'Y').to_euler(); 
            for o in bpy.data.objects:
                if o.type == 'EMPTY': 
                    for c in o.children: c.hide_render = o.name != name
            sc.render.filepath = os.path.join(prev, f'{name}_{tag}.png'); bpy.ops.render.render(write_still=True)
