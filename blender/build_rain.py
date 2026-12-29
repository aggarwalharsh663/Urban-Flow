# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Models the rain artwork in Blender and renders it to textures for the VIT simulation.
   blender -b --factory-startup -P build_rain.py -- <out_dir> [drops,splash,spray,puddle,dirt]
   lens_drops.png  water drops on the camera glass (R,G slope of the water, B thickness)      lens_ids.png  one grey value per drop
   rain_splash.jpg 8 frames of a drop hitting the road     rain_spray.jpg 4 wheel-spray puffs
   rain_puddle.jpg R where water collects, G damp patches  lens_dirt.jpg  R dried water marks, G wiped smears"""
import bpy, sys, os, math, random
import numpy as np
argv = sys.argv[sys.argv.index('--') + 1:]; OUT = os.path.abspath(argv[0]); KINDS = (argv[1] if len(argv) > 1 else 'drops,splash,spray,puddle,dirt').split(','); os.makedirs(OUT, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__)); TMP = os.path.join(bpy.app.tempdir, 'r.png'); sc = bpy.context.scene

def clear(): bpy.ops.wm.read_factory_settings(use_empty=True); return bpy.context.scene
def gpu():
    sc.render.engine = 'CYCLES'; p = bpy.context.preferences.addons['cycles'].preferences
    for t in ('OPTIX', 'CUDA'):
        try:
            p.compute_device_type = t; p.get_devices(); ok = [d for d in p.devices if d.type == t]
            if ok:
                for d in p.devices: d.use = d.type == t
                sc.cycles.device = 'GPU'; return
        except Exception: pass
def cam(loc, rot, scale, w, h):
    cd = bpy.data.cameras.new('c'); cd.type = 'ORTHO'; cd.ortho_scale = scale; co = bpy.data.objects.new('c', cd); co.location = loc; co.rotation_euler = rot; bpy.context.collection.objects.link(co); sc.camera = co; sc.render.resolution_x, sc.render.resolution_y = w, h
def shot(samples, raw=True, film=False, width=1.5):
    sc.cycles.samples = samples; sc.render.dither_intensity = 0; sc.cycles.use_denoising = False; sc.cycles.filter_width = width; sc.view_settings.view_transform = 'Raw' if raw else 'Standard'; sc.render.film_transparent = film; ims = sc.render.image_settings; ims.file_format = 'PNG'; ims.color_mode = 'RGBA'; ims.color_depth = '8'
    sc.render.filepath = TMP; bpy.ops.render.render(write_still=True); im = bpy.data.images.load(TMP, check_existing=False); im.colorspace_settings.name = 'Non-Color'; w, h = im.size; a = np.empty(w * h * 4, 'f4'); im.pixels.foreach_get(a); bpy.data.images.remove(im); return a.reshape(h, w, 4)[::-1]
def save(name, a, q=90):
    h, w = a.shape[:2]; im = bpy.data.images.new('o', w, h, alpha=False); im.colorspace_settings.name = 'Non-Color'; b = np.ones((h, w, 4), 'f4'); b[..., :3] = np.clip(a, 0, 1)[::-1]; im.pixels.foreach_set(b.ravel())
    im.filepath_raw = os.path.join(OUT, name); im.file_format = 'PNG' if name.endswith('png') else 'JPEG'; im.save(quality=q) if name.endswith('jpg') else im.save(); print('WROTE', name, os.path.getsize(im.filepath_raw) // 1024, 'KB', flush=True)
def emit(name, build):
    m = bpy.data.materials.new(name); m.use_nodes = True; t = m.node_tree; t.nodes.clear(); o = t.nodes.new('ShaderNodeOutputMaterial'); e = t.nodes.new('ShaderNodeEmission'); t.links.new(e.outputs[0], o.inputs[0]); t.links.new(build(t), e.inputs[0]); return m
def fbm(n, base, octs, seed, gain=.55, m=None):
    r = np.random.default_rng(seed); m = m or n; out = np.zeros((n, m)); amp = 1; tot = 0
    for o in range(octs):
        f = base * 2 ** o
        if f > n // 2: break
        g = r.standard_normal((f, f)); y = np.arange(n) * f / n; x = np.arange(m) * f / m; i, k = y.astype(int), x.astype(int); t, u = y - i, x - k; t = t * t * (3 - 2 * t); u = u * u * (3 - 2 * u); j, l = (i + 1) % f, (k + 1) % f
        a = g[i][:, k] * (1 - u)[None] + g[i][:, l] * u[None]; b = g[j][:, k] * (1 - u)[None] + g[j][:, l] * u[None]; out += amp * (a * (1 - t)[:, None] + b * t[:, None]); tot += amp * amp; amp *= gain
    return out / math.sqrt(tot)

def drops():
    """beads of water on glass: metaballs, so drops that touch flow together as real ones do"""
    global sc
    sc = clear(); R = random.Random(11); mb = bpy.data.metaballs.new('Lens drops'); mb.resolution = mb.render_resolution = .035; mb.threshold = .6; ob = bpy.data.objects.new('Lens drops', mb); bpy.context.collection.objects.link(ob); P = []
    def bead(x, y, r, sy=1):
        e = mb.elements.new(type='ELLIPSOID'); e.co = (x, y, 0); e.radius = 1; k = r / .575; e.size_x = k; e.size_y = k * sy; e.size_z = k * .62
    for lo, hi, n in ((.38, .62, 9), (.2, .36, 34), (.1, .19, 110), (.055, .095, 260)):
        for _ in range(n):
            for _try in range(40):
                x, y, r = 0, 0, R.uniform(lo, hi); x, y = R.uniform(r * 1.9, 16 - r * 1.9), R.uniform(r * 2, 9 - r * 2)
                if all(math.hypot(x - a, y - b) > (r + c) * 1.9 + .05 for a, b, c in P): break
            else: continue
            P.append((x, y, r)); bead(x, y, r, R.uniform(1, 1.25))
            if r > .17:
                for _k in range(R.randint(1, 4)): a = R.uniform(0, 6.283); d = r * R.uniform(.35, .85); bead(x + math.cos(a) * d, y + math.sin(a) * d - r * .15, r * R.uniform(.4, .8), R.uniform(.9, 1.3))
    dg = bpy.context.evaluated_depsgraph_get(); me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg)); o2 = bpy.data.objects.new('Lens drops mesh', me); bpy.context.collection.objects.link(o2); ob.hide_render = True
    for p in me.polygons: p.use_smooth = True
    s = o2.modifiers.new('s', 'SMOOTH'); s.iterations = 3; s.factor = .5; gpu(); cam((8, 4.5, 20), (0, 0, 0), 16, 1536, 864)
    def nrm(t): g = t.nodes.new('ShaderNodeNewGeometry'); v = t.nodes.new('ShaderNodeVectorMath'); v.operation = 'MULTIPLY_ADD'; v.inputs[1].default_value = v.inputs[2].default_value = (.5, .5, .5); t.links.new(g.outputs['Normal'], v.inputs[0]); return v.outputs[0]
    def hgt(t): g = t.nodes.new('ShaderNodeNewGeometry'); s = t.nodes.new('ShaderNodeSeparateXYZ'); m = t.nodes.new('ShaderNodeMath'); m.operation = 'MULTIPLY'; m.inputs[1].default_value = 3; t.links.new(g.outputs['Position'], s.inputs[0]); t.links.new(s.outputs[2], m.inputs[0]); return m.outputs[0]
    def idv(t): return t.nodes.new('ShaderNodeNewGeometry').outputs['Random Per Island']
    A = {}
    for k, f in (('n', nrm), ('h', hgt), ('i', idv)): me.materials.clear(); me.materials.append(emit(k, f)); A[k] = shot(1 if k == 'i' else 24, film=True, width=.01 if k == 'i' else 1.5)
    al = A['n'][..., 3:]; n = A['n'][..., :3] * al + .5 * (1 - al); h = np.clip(A['h'][..., :1] * al, 0, 1); save('lens_drops.png', np.concatenate([n[..., :2], h], 2)); i = A['i']; save('lens_ids.png', np.repeat(np.where(i[..., 3:] > .5, .04 + .96 * i[..., :1], 0), 3, 2))
    g = bpy.data.materials.new('Water'); g.use_nodes = True; b = g.node_tree.nodes['Principled BSDF']; b.inputs['Roughness'].default_value = 0; b.inputs['IOR'].default_value = 1.33; b.inputs['Transmission Weight'].default_value = 1; me.materials.clear(); me.materials.append(g); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, 'rain_drops.blend'), compress=True)

def splash():
    """crown splash: thin water sheet with fingers, and the beads thrown off them"""
    global sc
    sc = clear(); R = random.Random(5); gpu(); cam((0, -10, 2.6), (math.radians(78), 0, 0), 2.0, 256, 256); F = []; arms = [(k / 13 * 6.283 + R.uniform(-.12, .12), R.uniform(.6, 1.25)) for k in range(13)]
    def edge(t): w = t.nodes.new('ShaderNodeLayerWeight'); w.inputs[0].default_value = .45; m = t.nodes.new('ShaderNodeMath'); m.operation = 'MULTIPLY_ADD'; m.inputs[1].default_value = .85; m.inputs[2].default_value = .12; t.links.new(w.outputs['Facing'], m.inputs[0]); return m.outputs[0]
    mat = emit('Water sheet', edge); fr = []
    for f in range(8):
        u = (f + .6) / 8; r0 = .1 + .42 * math.sqrt(u); H = .62 * math.sin(math.pi * min(1, u * 1.15)) + .02; V = []; Q = []; N, M = 156, 14
        for i in range(N):
            a = i / N * 6.283; k = max(math.exp(-((a - b + 3.1416) % 6.2832 - 3.1416) ** 2 / .012) * s for b, s in arms)
            for j in range(M): v = j / (M - 1); q = H * (.45 + .75 * k) * v; r = r0 * (1 + .55 * v * v * (.6 + u)); V.append((r * math.cos(a), r * math.sin(a), q))
        for i in range(N):
            for j in range(M - 1): Q.append((i * M + j, ((i + 1) % N) * M + j, ((i + 1) % N) * M + j + 1, i * M + j + 1))
        me = bpy.data.meshes.new('crown'); me.from_pydata(V, [], Q); me.materials.append(mat); ob = bpy.data.objects.new(f'Splash {f}', me); bpy.context.collection.objects.link(ob); obs = [ob]
        for b, s in arms:
            for q in range(3): tt = u * (1 + q * .13); r = r0 * 1.4 + .35 * s * tt; z = (1.75 * s * tt - 1.9 * tt * tt) * (.62 + .12 * q); bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6, radius=.034 * (1.1 - .25 * q) * (1.1 - u * .5), location=(r * math.cos(b), r * math.sin(b), max(z, 0))); o = bpy.context.object; o.data.materials.append(mat); obs.append(o)
        a = shot(24, film=True); g = a[..., 0] * a[..., 3] * (1 - u * .55); fr.append(g)
        for o in obs: o.hide_render = True; o.location.x += f * 2.6
    save('rain_splash.jpg', np.repeat(np.concatenate([np.concatenate(fr[:4], 1), np.concatenate(fr[4:], 1)], 0)[..., None], 3, 2)); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, 'rain_splash.blend'), compress=True)

def spray():
    """wheel spray: real volumes, four different clouds"""
    global sc
    sc = clear(); gpu(); cam((0, -10, 0), (math.radians(90), 0, 0), 2.1, 256, 256); wo = bpy.data.worlds.new('w'); sc.world = wo; wo.use_nodes = True; wo.node_tree.nodes['Background'].inputs[0].default_value = (1, 1, 1, 1); fr = []
    bpy.ops.mesh.primitive_cube_add(size=2); ob = bpy.context.object; ob.name = 'Wheel spray'; m = bpy.data.materials.new('Spray'); m.use_nodes = True; t = m.node_tree; t.nodes.clear(); L = t.links.new; o = t.nodes.new('ShaderNodeOutputMaterial'); v = t.nodes.new('ShaderNodeVolumePrincipled'); L(v.outputs[0], o.inputs['Volume']); v.inputs['Color'].default_value = (1, 1, 1, 1)
    tc = t.nodes.new('ShaderNodeTexCoord'); ln = t.nodes.new('ShaderNodeVectorMath'); ln.operation = 'LENGTH'; L(tc.outputs['Object'], ln.inputs[0]); nz = t.nodes.new('ShaderNodeTexNoise'); nz.noise_dimensions = '4D'; nz.inputs['Scale'].default_value = 2.6; nz.inputs['Detail'].default_value = 7; nz.inputs['Roughness'].default_value = .62; L(tc.outputs['Object'], nz.inputs['Vector'])
    a = t.nodes.new('ShaderNodeMath'); a.operation = 'MULTIPLY_ADD'; a.inputs[1].default_value = 2.1; a.inputs[2].default_value = -.45; L(nz.outputs[0], a.inputs[0]); s = t.nodes.new('ShaderNodeMath'); s.operation = 'SUBTRACT'; L(a.outputs[0], s.inputs[0]); L(ln.outputs['Value'], s.inputs[1]); c = t.nodes.new('ShaderNodeMath'); c.operation = 'MULTIPLY'; c.inputs[1].default_value = 7; c.use_clamp = False; L(s.outputs[0], c.inputs[0]); mx = t.nodes.new('ShaderNodeMath'); mx.operation = 'MAXIMUM'; mx.inputs[1].default_value = 0; L(c.outputs[0], mx.inputs[0]); L(mx.outputs[0], v.inputs['Density']); ob.data.materials.append(m)
    y, x = np.mgrid[-1:1:256j, -1:1:256j]; fade = np.clip((1 - np.hypot(x, y)) / .35, 0, 1)
    for k in range(4): nz.inputs['W'].default_value = k * 3.7; a = shot(48, film=True); fr.append(a[..., 3] * fade)
    save('rain_spray.jpg', np.repeat(np.concatenate([np.concatenate(fr[:2], 1), np.concatenate(fr[2:], 1)], 0)[..., None], 3, 2)); bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, 'rain_spray.blend'), compress=True)

def puddle():
    n = 1024; low = fbm(n, 4, 5, 3) + .35 * fbm(n, 16, 4, 8); r = np.argsort(np.argsort(low.ravel())).reshape(n, n) / n**2; d = fbm(n, 6, 6, 21); d = np.argsort(np.argsort(d.ravel())).reshape(n, n) / n**2; save('rain_puddle.jpg', np.stack([r, d, r], 2))
def dirt():
    h, w = 576, 1024; R = np.random.default_rng(4); y, x = np.mgrid[0:h, 0:w]; a = np.zeros((h, w))
    for _ in range(420):  # dried drops leave a ring
        cx, cy, r = R.random() * w, R.random() * h, 3 + 26 * R.random() ** 3; x0, x1, y0, y1 = max(0, int(cx - r - 8)), min(w, int(cx + r + 8)), max(0, int(cy - r - 8)), min(h, int(cy + r + 8)); d = np.hypot(x[y0:y1, x0:x1] - cx, y[y0:y1, x0:x1] - cy) - r; k = .3 + .7 * R.random(); a[y0:y1, x0:x1] = np.maximum(a[y0:y1, x0:x1], k * (np.exp(-(d / 1.6) ** 2) + .28 * (d < 0)))
    a = np.clip(a * (.75 + .3 * fbm(h, 24, 4, 2, m=w)) + .06 * np.clip(fbm(h, 90, 2, 5, m=w) - 1.1, 0, 3), 0, 1); s = np.clip(.42 + .24 * fbm(h, 3, 5, 6, m=w), 0, 1)
    arc = np.hypot(x - w * .5, (y - h * 1.7)); s = np.clip(s + .1 * np.interp(arc, np.arange(0, 1400, 5), np.random.default_rng(9).standard_normal(280)), 0, 1); save('lens_dirt.jpg', np.stack([a, s, a], 2))
for k in KINDS: {'drops': drops, 'splash': splash, 'spray': spray, 'puddle': puddle, 'dirt': dirt}[k]()
