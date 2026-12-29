# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""Small modelling kit used by build_vehicles.py (runs inside Blender).
Everything is modelled in simulation space: +x right, +y up, +z forward, metres, ground at y=0."""
import bpy, bmesh, math, json, struct, random
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

PI = math.pi
to_bl = lambda v: (v[0], -v[2], v[1])
to_sim = lambda v: (v[0], v[2], -v[1])

class Kit:
    """A vehicle under construction: parts filed by material slot."""
    def __init__(s): s.parts = []
    def add(s, slot, verts, faces, col=0xffffff, uv=None, ang=40):
        s.parts.append(dict(slot=slot, v=np.asarray(verts, float).reshape(-1, 3), f=[tuple(f) for f in faces], col=col, uv=uv, ang=ang))
        return s.parts[-1]
    # -- primitives ---------------------------------------------------------
    def grid(s, slot, P, col=0xffffff, closed=False, uv=None, ang=40, flip=False):
        """P[i][j] points -> quads; closed joins the last j to the first"""
        P = np.asarray(P, float); n, m = P.shape[:2]; F = []; w = m if closed else m - 1
        for i in range(n - 1):
            for j in range(w):
                a, b = i * m + j, i * m + (j + 1) % m
                q = (a, b, b + m, a + m); F.append(q[::-1] if flip else q)
        return s.add(slot, P.reshape(-1, 3), F, col, uv, ang)
    def box(s, slot, w, h, d, x, y, z, col=0xffffff, rx=0, ry=0, rz=0, bev=0.0):
        """box with chamfered edges"""
        b = min(bev, w * .45, h * .45, d * .45); X, Y, Z = w / 2, h / 2, d / 2; V = []; idx = {}
        if b <= 0:
            for a in (-1, 1):
                for c in (-1, 1):
                    for e in (-1, 1): V.append((a * X, c * Y, e * Z))
            F = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        else:
            bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1)
            for v in bm.verts: v.co = (v.co.x * w, v.co.y * h, v.co.z * d)
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=b, segments=2, profile=.5, affect='EDGES')
            bm.verts.index_update(); V = [tuple(v.co) for v in bm.verts]; F = [tuple(v.index for v in f.verts) for f in bm.faces]; bm.free()
        return s.add(slot, xf(V, x, y, z, rx, ry, rz), F, col, ang=50 if b > 0 else 20)
    def tube(s, slot, path, rad, col=0xffffff, seg=10, cap=True, flat=None):
        """sweep an ellipse along a path; rad = number, or list of r / (rx, ry). flat = preferred side axis"""
        P = [np.array(p, float) for p in path]; n = len(P)
        R = rad if isinstance(rad, (list, tuple)) and len(rad) == n else [rad] * n
        side = np.array(flat if flat is not None else (1, 0, 0), float); rings = []
        for i in range(n):
            t = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]; t /= np.linalg.norm(t) + 1e-9
            u = side - t * side.dot(t)
            if np.linalg.norm(u) < .05: u = np.array((0, 0, 1.)) - t * t[2]
            u /= np.linalg.norm(u); w = np.cross(t, u); a, b = R[i] if isinstance(R[i], (list, tuple)) else (R[i], R[i])
            rings.append([P[i] + u * a * math.cos(k * 2 * PI / seg) + w * b * math.sin(k * 2 * PI / seg) for k in range(seg)])
        p = s.grid(slot, rings, col, closed=True, ang=60)
        if cap:
            m = seg; p['f'].append(tuple(reversed(range(m)))); p['f'].append(tuple(range((n - 1) * m, n * m)))
        return p
    def ball(s, slot, c, r, col=0xffffff, seg=14, rows=9, rx=0, y0=0, y1=PI):
        r = r if isinstance(r, (list, tuple)) else (r, r, r); P = []
        for i in range(rows + 1):
            a = y0 + (y1 - y0) * i / rows
            P.append([(r[0] * math.sin(a) * math.cos(k * 2 * PI / seg), r[1] * math.cos(a), -r[2] * math.sin(a) * math.sin(k * 2 * PI / seg)) for k in range(seg)])
        P = np.array(P); return s.grid(slot, xf(P.reshape(-1, 3), *c, rx, 0, 0).reshape(P.shape), col, closed=True, ang=180, flip=True)
    def lathe_x(s, slot, prof, c, col=0xffffff, seg=24, sx=1, uvt=False, a0=0, a1=2 * PI):
        """revolve (x offset, radius) profile around the axle through c"""
        P = []; UV = []; full = abs(a1 - a0 - 2 * PI) < 1e-6; n = seg + 1
        for i, (px, pr) in enumerate(prof):
            P.append([(c[0] + sx * px, c[1] + pr * math.cos(a0 + (a1 - a0) * k / seg), c[2] + pr * math.sin(a0 + (a1 - a0) * k / seg)) for k in range(n)])
            UV += [(k / seg, i / (len(prof) - 1)) for k in range(n)]
        return s.grid(slot, P, col, uv=UV if uvt else None, ang=40, flip=sx < 0)

def rot(rx, ry, rz):
    c, s_ = math.cos, math.sin
    X = np.array([[1, 0, 0], [0, c(rx), -s_(rx)], [0, s_(rx), c(rx)]]); Y = np.array([[c(ry), 0, s_(ry)], [0, 1, 0], [-s_(ry), 0, c(ry)]]); Z = np.array([[c(rz), -s_(rz), 0], [s_(rz), c(rz), 0], [0, 0, 1]])
    return X @ Y @ Z
def xf(V, x, y, z, rx=0, ry=0, rz=0): return np.asarray(V, float) @ rot(rx, ry, rz).T + np.array((x, y, z))

def bvh_of(parts):
    V = []; F = []
    for p in parts:
        o = len(V); V += [Vector(v) for v in p['v']]; F += [tuple(i + o for i in f) for f in p['f']]
    return BVHTree.FromPolygons(V, F)

class Skin:
    """projects flat patches onto an already modelled body, so lamps, seams and trim follow its curves"""
    def __init__(s, kit, parts): s.k = kit; s.b = bvh_of(parts)
    def hit(s, face, a, y):
        if face == 'front': o, d = (a, y, 9), (0, 0, -1)
        elif face == 'rear': o, d = (a, y, -9), (0, 0, 1)
        elif face == 'right': o, d = (9, y, a), (-1, 0, 0)
        elif face == 'left': o, d = (-9, y, a), (1, 0, 0)
        else: o, d = (a, 9, y), (0, -1, 0)
        p, n, i, _ = s.b.ray_cast(Vector(o), Vector(d))
        if p is None: return None
        if n.dot(Vector(d)) > 0: n = -n
        return p, n
    def patch(s, slot, face, corners, col=0xffffff, off=.006, nu=6, nv=3, rnd=0.0, depth=0):
        """corners: 4 (a, y) points in order bl, br, tr, tl as seen in the (a, y) plane"""
        c = np.array(corners, float); P = []; ok = []; UV = []
        for j in range(nv + 1):
            for i in range(nu + 1):
                u, v = i / nu, j / nv
                if rnd:  # pull the corners in for a rounded outline
                    q, w = 2 * u - 1, 2 * v - 1; q2, w2 = q * math.sqrt(1 - rnd * w * w / 2), w * math.sqrt(1 - rnd * q * q / 2); uu, vv = (q2 + 1) / 2, (w2 + 1) / 2
                else: uu, vv = u, v
                a, y = (c[0] * (1 - uu) + c[1] * uu) * (1 - vv) + (c[3] * (1 - uu) + c[2] * uu) * vv
                h = s.hit(face, a, y); ok.append(h is not None)
                P.append(tuple(h[0] + h[1] * off) if h else (0, 0, 0)); UV.append((u, v))
        F = []; m = nu + 1
        ref = {'front': (0, 0, 1), 'rear': (0, 0, -1), 'right': (1, 0, 0), 'left': (-1, 0, 0), 'top': (0, 1, 0)}[face]
        for j in range(nv):
            for i in range(nu):
                q = (j * m + i, j * m + i + 1, (j + 1) * m + i + 1, (j + 1) * m + i)
                if all(ok[k] for k in q):
                    A, B, C = (np.array(P[k]) for k in q[:3])
                    if np.dot(np.cross(B - A, C - A), ref) < 0: q = q[::-1]
                    F.append(q)
        if F: s.k.add(slot, P, F, col, UV, 60)
    def line(s, face, pts, w=.009, col=0x08090a, slot='mat', off=.006):
        """thin strip along a polyline: panel gaps, trim"""
        for (a0, y0), (a1, y1) in zip(pts, pts[1:]):
            d = np.array((a1 - a0, y1 - y0)); l = np.linalg.norm(d); t = np.array((-d[1], d[0])) / l * w / 2; n = max(1, int(l / .07))
            s.patch(slot, face, [(a0 - t[0], y0 - t[1]), (a1 - t[0], y1 - t[1]), (a1 + t[0], y1 + t[1]), (a0 + t[0], y0 + t[1])], col, off, n, 1)
    def mirror(s, fn):
        for f, sx in (('right', 1), ('left', -1)): fn(f, sx)

def solidify_mesh(V, F, sub=0, cuts=(), name='tmp'):
    """subdivision surface + wheel-arch cuts through Blender modifiers -> new verts/faces"""
    me = bpy.data.meshes.new(name); me.from_pydata([tuple(v) for v in V], [], F); bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4); bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); bpy.context.collection.objects.link(ob)
    if sub: m = ob.modifiers.new('s', 'SUBSURF'); m.levels = m.render_levels = sub
    tmp = []
    for (x0, x1, y, z, r) in cuts:
        cm = bpy.data.meshes.new('cut'); b2 = bmesh.new(); n = 40
        A = [b2.verts.new((x0, y + r * math.cos(k * 2 * PI / n), z + r * math.sin(k * 2 * PI / n))) for k in range(n)]
        B = [b2.verts.new((x1, y + r * math.cos(k * 2 * PI / n), z + r * math.sin(k * 2 * PI / n))) for k in range(n)]
        b2.faces.new(A); b2.faces.new(B[::-1])
        for k in range(n): b2.faces.new((A[k], B[k], B[(k + 1) % n], A[(k + 1) % n]))
        bmesh.ops.recalc_face_normals(b2, faces=b2.faces); b2.to_mesh(cm); b2.free()
        co = bpy.data.objects.new('cut', cm); bpy.context.collection.objects.link(co); tmp.append(co)
        m = ob.modifiers.new('b', 'BOOLEAN'); m.operation = 'DIFFERENCE'; m.object = co; m.solver = 'EXACT'
    dg = bpy.context.evaluated_depsgraph_get(); ev = ob.evaluated_get(dg).to_mesh()
    V2 = np.array([v.co[:] for v in ev.vertices]); F2 = [tuple(p.vertices) for p in ev.polygons]
    for o in tmp + [ob]: bpy.data.objects.remove(o)
    return V2, F2

# ---------------------------------------------------------------- finishing
def srgb(h): return ((h >> 16) & 255, (h >> 8) & 255, h & 255)

def finish(kit, name, lo_ratio=.28, body_len=4.4, body_w=1.8, belt=1.0, keep=(), fine=1.0):
    """merge parts per slot, compute normals + ambient occlusion, make the far-distance version"""
    bv = bvh_of(kit.parts); rng = random.Random(4)
    dirs = []
    while len(dirs) < 22:
        d = Vector((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)))
        if d.length > .01: dirs.append(d.normalized())
    cache = {}
    def ao(p, n):
        k = (round(p.x, 2), round(p.y, 2), round(p.z, 2), round(n.x, 1), round(n.y, 1), round(n.z, 1))
        if n.length < .5: return 1.0
        if k in cache: return cache[k]
        o = p + n * .012; occ = tot = 0.
        for d in dirs:
            c = d.dot(n)
            if c < 0: d = -d; c = -c
            tot += c; h = bv.ray_cast(o, d, 1.1)
            if h[0] is not None: occ += c * (1 - .55 * h[3] / 1.1)
            elif d.y < -.05 and o.y / -d.y < 1.4: occ += c * .55
        cache[k] = 1 - .88 * occ / tot; return cache[k]
    out = {}; objs = []
    slots = {}
    for p in kit.parts: slots.setdefault(p['slot'], []).append(p)
    for slot, ps in slots.items():
        bm = bmesh.new(); uvl = bm.loops.layers.uv.new('uv'); cl = bm.loops.layers.color.new('col')
        for p in ps:
            vs = [bm.verts.new(v) for v in p['v']]; loc = []
            for f in p['f']:
                ff = []
                for i in f:
                    if vs[i] not in ff: ff.append(vs[i])
                if len(ff) < 3: continue
                try: fc = bm.faces.new(ff)
                except ValueError: continue
                fc.smooth = True; loc.append(fc); ix = {vs[i]: i for i in f}
                for l in fc.loops:
                    i = ix[l.vert]
                    if p['uv'] is not None: l[uvl].uv = p['uv'][i]
                    l[cl] = [c / 255 for c in srgb(p['col'])] + [1]
            es = {e for f in loc for e in f.edges}
            bmesh.ops.remove_doubles(bm, verts=vs, dist=2e-4)
            for e in es:
                if e.is_valid and len(e.link_faces) == 2 and e.calc_face_angle(0) > math.radians(p['ang']): e.smooth = False
        bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
        if slot == 'paint':  # same unwrap as the original cars, so the colour packs keep working
            for f in bm.faces:
                n = f.normal; side = abs(n.x) > abs(n.y) * 1.15 and abs(n.x) > abs(n.z) * 1.15
                for l in f.loops:
                    c = l.vert.co; u = min(.99, max(.01, .5 - c.z / body_len))
                    l[uvl].uv = (u, .02 + .24 * min(1, max(0, (c.y - .2) / max(.3, belt - .2)))) if side else (u, .32 + .66 * min(1, max(0, c.x / body_w + .5)))
        me = bpy.data.meshes.new(f'{name}.{slot}'); bm.to_mesh(me); bm.free()
        ob = bpy.data.objects.new(f'{name}.{slot}', me); bpy.context.collection.objects.link(ob); objs.append(ob)
        rec = {}
        for lod in ('hi', 'lo', 'far'):
            if lod != 'hi':
                if lod == 'far' and slot in ('metal', 'live', 'glow', 'livY', 'livG', 'led', 'rearY', 'ambF'): continue
                if len(me.polygons) < 40 or slot in keep: rec[lod] = rec['hi']; continue
                m = ob.modifiers.new('d', 'DECIMATE'); m.ratio = (lo_ratio * fine if slot == 'paint' else lo_ratio) if lod == 'lo' else .13 * (fine if slot == 'paint' else 1) if slot in ('paint', 'shirt', 'matD') else .05
                M = ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
            else: M = me
            nl = len(M.loops); vi = np.empty(nl, int); M.loops.foreach_get('vertex_index', vi)
            co = np.array([v.co[:] for v in M.vertices]); nr = np.array([c.vector[:] for c in M.corner_normals]); uv = np.empty(nl * 2); M.uv_layers[0].data.foreach_get('uv', uv)
            if slot in ('ambS', 'livY'): uv[::2] = 1 - uv[::2]  # side lettering reads left to right from outside
            ca = M.color_attributes[0].data; cc = np.array([ca[i].color_srgb[:3] for i in range(nl)])
            A = np.array([ao(Vector(co[vi[i]]), Vector(nr[i])) for i in range(nl)])
            rec[lod] = pack(co[vi], nr, uv.reshape(-1, 2), cc, A)
            if lod != 'hi': ob.modifiers.clear()
        out[slot] = rec
    return out, objs

def pack(P, N, U, C, A):
    """unique vertices + index; quantised"""
    q = np.concatenate([np.round(P * 4000).astype(int), np.round(np.clip(N, -1, 1) * 32000).astype(int), np.round(np.clip(U, 0, 1) * 65535).astype(int), np.round(np.clip(C, 0, 1) * 255).astype(int), np.round(np.clip(A, 0, 1) * 255).astype(int)[:, None]], 1)
    u, inv = np.unique(q, axis=0, return_inverse=True); return u, inv.reshape(-1)

def write_pack(path, models):
    """header JSON + blobs. per mesh: pos i16*3, normal i16*3+pad, uv u16*2, colour u8*3 + ao u8, index u16/u32"""
    head = {}; blob = bytearray(); seen = {}
    for name, (slots, meta) in models.items():
        head[name] = dict(meta=meta, slots={})
        for slot, rec in slots.items():
            e = {}
            for lod, (u, ix) in rec.items():
                if id(u) not in seen:
                    n = len(u); o = len(blob)
                    blob += np.clip(u[:, :3], -32767, 32767).astype('<i2').tobytes(); blob += b'\0' * (-len(blob) % 4)
                    blob += np.concatenate([u[:, 3:6], np.zeros((n, 1), int)], 1).astype('<i2').tobytes() + u[:, 6:8].astype('<u2').tobytes() + u[:, 8:12].astype('u1').tobytes()
                    blob += ix.astype('<u4' if n > 65535 else '<u2').tobytes(); blob += b'\0' * (-len(blob) % 4); seen[id(u)] = [o, n, len(ix)]
                e[lod] = seen[id(u)]
            head[name]['slots'][slot] = e
    h = json.dumps(head, separators=(',', ':')).encode(); h += b' ' * (-len(h) % 4)
    open(path, 'wb').write(b'UFM2' + struct.pack('<I', len(h)) + h + blob); return len(blob)
