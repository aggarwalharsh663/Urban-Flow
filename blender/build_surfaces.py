# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Models wall, paving and road surfaces in Blender and renders them to textures for the VIT simulation.
   blender -b --factory-startup -P build_surfaces.py -- <out_dir> <pier|grid|amen|shop|paver|noise>"""
import bpy, sys, os, math, random
import numpy as np
argv = sys.argv[sys.argv.index('--') + 1:]; OUT, KIND = argv[0], argv[1]; os.makedirs(OUT, exist_ok=True)
rng = random.Random(7 + len(KIND)); R = rng.uniform
bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(); sc = bpy.context.scene
lin = lambda h: tuple((((h >> s) & 255) / 255) ** 2.2 for s in (16, 8, 0)) + (1,)

def save(path, a, q=88):
    """a: HxWx3 floats 0..1, row 0 at the top"""
    h, w = a.shape[:2]; im = bpy.data.images.new('o', w, h, alpha=False); im.colorspace_settings.name = 'Non-Color'
    b = np.ones((h, w, 4), 'f4'); b[..., :3] = np.clip(a, 0, 1)[::-1]; im.pixels.foreach_set(b.ravel()); s = sc.render.image_settings; s.file_format = 'JPEG'; s.quality = q
    im.filepath_raw = path; im.file_format = 'JPEG'; im.save(quality=q); print('WROTE', os.path.basename(path), os.path.getsize(path) // 1024, 'KB', flush=True)

# ---------------------------------------------------------------- modelled surfaces
class Wall:
    """x right, y up, z towards the viewer; boxes only, bevelled so that edges catch light"""
    def __init__(s): s.m = {}
    def mat(s, name, col, rough=.85, metal=0, lit=0, var=.0):
        s.m[name] = dict(col=col, rough=rough, metal=metal, lit=lit, V=[], F=[], var=var, C=[])
    def box(s, mat, x0, x1, y0, y1, z0, z1, tilt=0):
        m = s.m[mat]; o = len(m['V']); ax, ay = R(-tilt, tilt), R(-tilt, tilt); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        for x in (x0, x1):
            for y in (y0, y1):
                for z in (z0, z1): m['V'].append((x, y, z + (x - cx) * ax + (y - cy) * ay))
        m['F'] += [tuple(i + o for i in f) for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]; m['C'] += [1 + R(-m['var'], m['var'])] * 6
    def build(s, bevel=.012):
        for n, m in s.m.items():
            if not m['V']: continue
            me = bpy.data.meshes.new(n); me.from_pydata(m['V'], [], m['F']); at = me.color_attributes.new('v', 'FLOAT_COLOR', 'CORNER')
            at.data.foreach_set('color', np.repeat(np.array([(c, c, c, 1) for c in m['C']], 'f4'), 4, 0).ravel()); ob = bpy.data.objects.new(n, me); bpy.context.collection.objects.link(ob)
            if bevel and n not in ('glass', 'dark', 'curtain'): b = ob.modifiers.new('b', 'BEVEL'); b.width = bevel; b.segments = 2; b.limit_method = 'ANGLE'
            m['ob'] = ob; m['mats'] = [s.shade(n, m, k) for k in ('col', 'nrm', 'orm', 'emi')]; me.materials.append(m['mats'][0])
    def shade(s, n, m, kind):
        mt = bpy.data.materials.new(n + kind); mt.use_nodes = True; t = mt.node_tree; t.nodes.clear(); o = t.nodes.new('ShaderNodeOutputMaterial'); L = t.links.new
        if kind == 'col':
            d = t.nodes.new('ShaderNodeBsdfDiffuse'); L(d.outputs[0], o.inputs[0]); vc = t.nodes.new('ShaderNodeVertexColor'); vc.layer_name = 'v'
            g = t.nodes.new('ShaderNodeNewGeometry'); nz = t.nodes.new('ShaderNodeTexNoise'); nz.inputs['Scale'].default_value = 1.1; nz.inputs['Detail'].default_value = 9; mp = t.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (1, .22, 1); L(g.outputs['Position'], mp.inputs[0]); L(mp.outputs[0], nz.inputs[0])
            mr = t.nodes.new('ShaderNodeMapRange'); mr.inputs[1].default_value = .3; mr.inputs[2].default_value = .7; mr.inputs[3].default_value = .84 if m['rough'] > .5 else .97; mr.inputs[4].default_value = 1.04; L(nz.outputs[0], mr.inputs[0])
            a = t.nodes.new('ShaderNodeVectorMath'); a.operation = 'SCALE'; a.inputs[0].default_value = lin(m['col'])[:3]; L(mr.outputs[0], a.inputs['Scale']); b = t.nodes.new('ShaderNodeVectorMath'); b.operation = 'MULTIPLY'; L(a.outputs[0], b.inputs[0]); L(vc.outputs[0], b.inputs[1]); L(b.outputs[0], d.inputs[0]); return mt
        e = t.nodes.new('ShaderNodeEmission'); L(e.outputs[0], o.inputs[0])
        if kind == 'nrm':
            g = t.nodes.new('ShaderNodeNewGeometry'); v = t.nodes.new('ShaderNodeVectorMath'); v.operation = 'MULTIPLY_ADD'; v.inputs[1].default_value = v.inputs[2].default_value = (.5, .5, .5); L(g.outputs['Normal'], v.inputs[0]); L(v.outputs[0], e.inputs[0])
        elif kind == 'orm': e.inputs[0].default_value = (1, m['rough'], m['metal'], 1)
        else: e.inputs[0].default_value = lin(0xffcf8a) if m['lit'] else (0, 0, 0, 1)
        return mt

def render(w, W, H, px, py, name, kinds=('col', 'nrm', 'orm', 'emi')):
    sc.render.engine = 'CYCLES'; p = bpy.context.preferences.addons['cycles'].preferences
    for t in ('OPTIX', 'CUDA'):
        try:
            p.compute_device_type = t; p.get_devices(); ok = [d for d in p.devices if d.type == t]
            if ok:
                for d in p.devices: d.use = d.type == t
                sc.cycles.device = 'GPU'; break
        except Exception: pass
    wo = bpy.data.worlds.new('w'); sc.world = wo; wo.use_nodes = True; t = wo.node_tree; bg = t.nodes['Background']; g = t.nodes.new('ShaderNodeNewGeometry'); s = t.nodes.new('ShaderNodeSeparateXYZ'); mr = t.nodes.new('ShaderNodeMapRange'); t.links.new(g.outputs['Incoming'], s.inputs[0])
    mr.inputs[1].default_value = 1; mr.inputs[2].default_value = -1; mr.inputs[3].default_value = .5; mr.inputs[4].default_value = 1.75; t.links.new(s.outputs[1], mr.inputs[0]); t.links.new(mr.outputs[0], bg.inputs[1]); bg.inputs[0].default_value = (1, 1, 1, 1)
    cd = bpy.data.cameras.new('c'); cd.type = 'ORTHO'; cd.ortho_scale = max(W, H * px / py); co = bpy.data.objects.new('c', cd); co.location = (W / 2, H / 2, 20); bpy.context.collection.objects.link(co); sc.camera = co
    sc.render.resolution_x, sc.render.resolution_y = px, py; sc.view_settings.view_transform = 'Standard'; sc.cycles.use_denoising = True; sc.cycles.filter_width = 1.0
    ims = sc.render.image_settings
    for i, k in enumerate(('col', 'nrm', 'orm', 'emi')):
        if k not in kinds: continue
        for m in w.m.values():
            if 'ob' in m: m['ob'].data.materials[0] = m['mats'][i]
        sc.cycles.samples = 160 if k == 'col' else 12; sc.cycles.use_denoising = k == 'col'; sc.view_settings.view_transform = 'Standard' if k in ('col', 'emi') else 'Raw'
        ims.file_format = 'JPEG'; ims.quality = 90; sc.render.resolution_percentage = 50 if k == 'emi' else 100; sc.render.filepath = os.path.join(OUT, f'{name}_{k}.jpg'); bpy.ops.render.render(write_still=True); print('WROTE', f'{name}_{k}', os.path.getsize(sc.render.filepath) // 1024, 'KB', flush=True)

def facade(kind):
    w = Wall(); crown = dict(pier=0x9a8672, grid=0xd8c9ac, amen=0xb0553b, shop=0xc9bea8)[kind]
    w.mat('wall', 0xf3efe6); w.mat('trim', 0xfaf8f2, .8); w.mat('crown', crown, .8); w.mat('frame', 0xd8d6d0, .4, .3); w.mat('dframe', 0x3a3d42, .4, .4)
    w.mat('glass', 0x33434f, .07, .75, var=.35); w.mat('lit', 0x4a565e, .08, .7, lit=1, var=.2); w.mat('curtain', 0xa89f8f, .35, .15, var=.25); w.mat('rail', 0x6d7277, .45, .6); w.mat('ac', 0xe4e4e0, .55, .1, var=.06); w.mat('dark', 0x2a2b2d, .7); w.mat('pipe', 0xcfcac0, .6); w.mat('door', 0x6b4a34, .6, var=.2); w.mat('cloth', 0xb8604a, .95, var=.5)
    B = w.box; W, H, FL = 16, 14, 3.5
    def wall_with_holes(y0, holes, z=0):
        """one storey of wall around window openings [(x0,x1,y0,y1)]"""
        xs = -.5
        for x0, x1, a, b in sorted(holes): B('wall', xs, x0, y0, y0 + FL, -.6, z); B('wall', x0, x1, y0, a, -.6, z); B('wall', x0, x1, b, y0 + FL, -.6, z); xs = x1
        B('wall', xs, W + .5, y0, y0 + FL, -.6, z)
    def window(x0, x1, y0, y1, n=2, z=-.2, fr='frame', sill=True, transom=True):
        t = .05; pw = (x1 - x0) / n
        for i in range(n):
            a, b = x0 + i * pw, x0 + (i + 1) * pw; g = 'lit' if rng.random() < .4 else 'glass'; B(g, a, b, y0, y1, z - .06, z - .02, .012)
            if rng.random() < .3: B('curtain', a + .04, a + pw * R(.3, .95), y0 + .04, y1 - .04, z - .03, z + .004)
        for i in range(n + 1): x = x0 + i * pw; B(fr, x - t / 2 - (0 if i else -t / 2), x + t / 2 - (t / 2 if i == n else 0), y0, y1, z - .05, z + .035)
        for y in (y0, y1 - t): B(fr, x0, x1, y, y + t, z - .05, z + .035)
        if transom: ym = lerp(y0, y1, .7); B(fr, x0, x1, ym, ym + t * .8, z - .05, z + .03)
        if sill: B('trim', x0 - .1, x1 + .1, y0 - .09, y0, -.2, .09)
    lerp = lambda a, b, t: a + (b - a) * t
    for f in range(-1, 5):
        y = f * FL; holes = []
        if kind == 'pier':
            for b in range(8): holes.append((b * 2 + .42, b * 2 + 1.72, y + .95, y + 2.75))
            wall_with_holes(y, holes)
            for h in holes: window(*h, n=2, z=-.28)
            for b in range(9): B('trim', b * 2 - .14, b * 2 + .18, y, y + FL, -.1, .34)
            B('trim', -.5, W + .5, y - .12, y + .1, -.1, .2)
            for b in range(8): B('crown', b * 2 + .42, b * 2 + 1.72, y + .3, y + .82, -.1, .03)
        elif kind == 'grid':
            for b in range(4): holes.append((b * 4 + .55, b * 4 + 3.45, y + .12, y + 2.85))
            wall_with_holes(y, holes)
            for b, h in enumerate(holes):
                x0, x1, a, c = h; z = -1.0
                B('wall', x0 - .2, x1 + .2, a - .2, c + .2, z - .2, z); B('wall', x0 - .2, x0, a, c, z, -.5); B('wall', x1, x1 + .2, a, c, z, -.5); B('trim', x0, x1, a - .12, a, z, .3); B('trim', x0, x1, c, c + .1, z, .02)
                B('door', x0 + .15, x0 + .98, a, a + 2.1, z - .05, z + .03); B('frame', x0 + .1, x0 + .15, a, a + 2.15, z, z + .06); B('frame', x0 + .98, x0 + 1.03, a, a + 2.15, z, z + .06); window(x0 + 1.25, x1 - .2, a + .9, a + 2.15, 2, z + .1, sill=False)
                for i in range(20): x = lerp(x0 + .04, x1 - .04, i / 19); B('rail', x - .012, x + .012, a, a + .98, .2, .225)
                B('rail', x0, x1, a + .98, a + 1.03, .18, .25); B('rail', x0, x1, a + .08, a + .11, .2, .225)
                if rng.random() < .45:
                    q = x0 + R(.3, 1.4)
                    for i in range(rng.randint(2, 4)): B('cloth', q, q + .34, a + R(.45, .6), a + 1.0, .24, .26); q += .42
                if rng.random() < .5: ax = b * 4 + 3.62; B('ac', ax, ax + .72, y + 1.0, y + 1.52, 0, .3); B('dark', ax + .08, ax + .48, y + 1.05, y + 1.47, .3, .31)
            B('crown', -.5, W + .5, y - .16, y + .06, -.1, .12)
        elif kind == 'amen':
            for b in range(2): holes.append((b * 8 + .6, b * 8 + 7.4, y + 1.0, y + 2.6))
            wall_with_holes(y, holes)
            for h in holes: window(*h, n=6, z=-.25, fr='dframe')
            B('crown', -.5, W + .5, y - .25, y + .3, -.1, .28); B('trim', -.5, W + .5, y + 2.72, y + 2.84, -.1, .5)
        else:
            if f % 4 == 0:
                for b in range(4): holes.append((b * 4 + .25, b * 4 + 3.75, y + .15, y + 2.5))
                wall_with_holes(y, holes)
                for b, h in enumerate(holes): window(*h, n=3, z=-.3, fr='dframe', sill=False); B(('crown', 'cloth', 'rail', 'door')[b], h[0] - .1, h[1] + .1, y + 2.6, y + 3.2, -.1, .12); B('trim', h[0] + .7, h[1] - .7, y + 2.8, y + 3.0, .1, .14)
            else:
                for b in range(4): holes.append((b * 4 + .8, b * 4 + 3.2, y + .95, y + 2.5))
                wall_with_holes(y, holes)
                for b, h in enumerate(holes):
                    window(*h, n=3, z=-.2); B('trim', h[0] - .2, h[1] + .2, y + 2.6, y + 2.7, -.1, .55)
                    if rng.random() < .6: ax = b * 4 + 3.4; B('ac', ax, ax + .8, y + .5, y + 1.05, 0, .32); B('dark', ax + .1, ax + .55, y + .55, y + 1.0, .32, .33)
            B('crown', -.5, W + .5, y - .1, y + .08, -.1, .1)
    if kind != 'pier':
        for x in (3.92, 11.92): B('pipe', x, x + .1, -4, 18, 0, .12)
    w.build(); render(w, W, H, 1024, 896, 'wall_' + kind)

def paver():
    """interlocking concrete blocks, 2.56 m x 2.56 m, tiles seamlessly"""
    w = Wall(); w.mat('sand', 0x6f665a, .95)
    cols = [0xa85c48, 0x9b5442, 0xb2664f, 0x8f4d3d, 0xa06a55, 0xad6048]
    for i, c in enumerate(cols): w.mat(f'b{i}', c, .85, var=.12)
    w.box('sand', -1, 4, -1, 4, -.1, -.012); st = random.Random(3); tab = {}
    for r in range(-2, 34):
        for q in range(-2, 15):
            k = (r % 32, q % 12); bw, bh = 2.56 / 12, .08; x = q * bw + (bw / 2 if r % 2 else 0); y = r * bh
            if k not in tab: tab[k] = (st.randrange(6), st.uniform(-.004, .004))
            c, dz = tab[k]; w.box(f'b{c}', x + .003, x + bw - .003, y + .003, y + bh - .003, -.05, dz, .015)
    w.build(.006); render(w, 2.56, 2.56, 1024, 1024, 'paver', ('col', 'nrm'))

# ---------------------------------------------------------------- tileable procedural surfaces
def fbm(n, base, octs, seed, gain=.55):
    r = np.random.default_rng(seed); out = np.zeros((n, n)); amp = 1; tot = 0
    for o in range(octs):
        f = base * 2 ** o
        if f > n // 2: break
        g = r.standard_normal((f, f)); x = np.arange(n) * f / n; i = x.astype(int); t = x - i; t = t * t * (3 - 2 * t); j = (i + 1) % f
        a = g[i][:, i] * (1 - t)[None] + g[i][:, j] * t[None]; b = g[j][:, i] * (1 - t)[None] + g[j][:, j] * t[None]; out += amp * (a * (1 - t)[:, None] + b * t[:, None]); tot += amp * amp; amp *= gain
    return out / math.sqrt(tot)
def cells(n, k, seed):
    """wrapped Worley noise: nearest and second-nearest feature distance"""
    r = np.random.default_rng(seed); P = r.random((k, k, 2)); y, x = np.mgrid[0:n, 0:n] * k / n; iy, ix = y.astype(int), x.astype(int); d1 = np.full((n, n), 9.); d2 = d1.copy(); idv = np.zeros((n, n))
    rid = r.random((k, k))
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            cy, cx = iy + dy, ix + dx; p = P[cy % k, cx % k]; d = np.hypot(cx + p[..., 0] - x, cy + p[..., 1] - y); near = d < d1; d2 = np.where(near, d1, np.minimum(d2, d)); idv = np.where(near, rid[cy % k, cx % k], idv); d1 = np.where(near, d, d1)
    return d1, d2, idv
def noise():
    n = 1024
    d1, d2, idv = cells(n, 150, 1); stone = np.clip(1 - d1 * 1.5, 0, 1); big = fbm(n, 3, 4, 2); mid = fbm(n, 24, 4, 3); fine = fbm(n, 256, 2, 4)
    c1, c2, _ = cells(n, 5, 9); wob = fbm(n, 16, 4, 10) * .03; crack = np.clip(1 - np.abs(c2 - c1 + wob) / .012, 0, 1) * (fbm(n, 4, 2, 11) > .55)
    lum = .37 + .022 * big + .02 * mid + .035 * (idv - .5) * stone * 2 + .018 * fine - .13 * crack
    save(OUT + '/asphalt_col.jpg', lum[..., None] * np.array([1.0, .99, .965])); h = np.clip(.5 + .3 * (stone - .45) + .04 * fine - .4 * crack, 0, 1); save(OUT + '/asphalt_hgt.jpg', np.repeat(h[..., None], 3, 2), 82)
    # plaster: soft trowel marks and rain streaks (neutral, tinted by the paint colour)
    st = fbm(n, 4, 6, 21); v = .935 + .018 * st + .014 * fbm(n, 64, 4, 22); save(OUT + '/plaster_col.jpg', v[..., None] * np.array([1, .995, .985])); save(OUT + '/plaster_hgt.jpg', np.repeat(np.clip(.5 + .09 * fbm(n, 48, 5, 23), 0, 1)[..., None], 3, 2), 82)
    # roof slab: waterproofing with stains
    s = fbm(n, 5, 6, 31); v = .66 + .05 * s + .02 * fine; j = np.zeros((n, n)); j[::256] = 1; j[:, ::256] = 1; v = v - .1 * np.maximum(j, np.roll(j, 1, 0)) - .07 * np.clip(fbm(n, 6, 5, 33) - .7, 0, 1); save(OUT + '/roof_col.jpg', v[..., None] * np.array([1, .98, .94]))
    # grass seen from above, thousands of blades
    r = np.random.default_rng(5); img = np.zeros((n, n, 3)) + np.array([.2, .2, .1]); N = 150000; X = r.random(N) * n; Y = r.random(N) * n; A = r.random(N) * 6.283; Lb = r.uniform(5, 15, N); tone = r.random(N); pat = fbm(n, 6, 4, 6); dry = np.clip(.35 + .07 * pat, 0, 1)
    for s_ in np.linspace(0, 1, 16):
        x = ((X + np.cos(A) * Lb * s_) % n).astype(int); y = ((Y + np.sin(A) * Lb * s_) % n).astype(int); d = dry[y, x][:, None]; c = (1 - d) * np.array([.33, .43, .17]) + d * np.array([.55, .52, .28]); img[y, x] = c * (.5 + .62 * s_ + .28 * (tone[:, None] - .5))
    save(OUT + '/grass_col.jpg', img, 85)
lerp = lambda a, b, t: a + (b - a) * t
{'paver': paver, 'noise': noise}.get(KIND, lambda: facade(KIND))()
if KIND not in ('noise',): bpy.ops.wm.save_as_mainfile(filepath=os.path.join(os.path.dirname(os.path.abspath(__file__)), f'surface_{KIND}.blend'), compress=True)
