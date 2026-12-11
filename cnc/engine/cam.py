"""CorelDRAW/DXF nest -> G-code (.tap) in the same format as Vectric Cut2D 'G Code (mm) (*.tap)'
for พิพัฒนพงศ์การช่าง.  Rules follow the coreldraw-to-cut2d skill.

Input: a list of drawing items per sheet (sheet coords, frame lower-left = 0,0):
    {'kind': 'BODY'|'LABEL'|'KERF'|'R45'|'PURPLE'|'POCKET', 'pts': Nx2 array, 'closed': bool, 'circle': (cx,cy,r) or None}
Output: .tap text + toolpath metadata for preview/verification.
"""
import math, numpy as np
from shapely.geometry import Polygon, LineString, Point
from shapely.ops import orient
from shapely.strtree import STRtree

SAFE_Z = 6.0
HOME_Z = 20.0
TOOLS = {   # from the user's Cut2D Tool Database (read-only)
    '2.5MM': dict(name='End Mill (2.5 mm)', dia=2.5, pass_depth=4.7, feed=1800.0, plunge=200.0, rpm=18000),
    '3MM':   dict(name='End Mill (3 mm) ลง 2 ครั้ง', dia=3.0, pass_depth=4.7, feed=1800.0, plunge=200.0, rpm=18000),
    'R45':   dict(name='End Mill (3 mm) ลงทีเดียว', dia=3.0, pass_depth=99.0, feed=1800.0, plunge=200.0, rpm=18000),
}

# ---------------------------------------------------------------- geometry helpers
def sample_prim(p, tol=0.002):
    """p = ('L',a,b) | ('A',c,r,a0,sweep) | ('C',c,r)  -> polyline (arc chord error <= tol)"""
    if p[0] == 'L':
        return np.array([p[1], p[2]], float)
    c, r = np.asarray(p[1], float), float(p[2])
    if p[0] == 'A':
        a0, sw = float(p[3]), float(p[4])
    else:
        a0, sw = 0.0, 2 * math.pi
    dth = 2 * math.acos(max(-1.0, 1 - tol / r)) if r > tol else math.pi / 8
    n = max(2, int(math.ceil(abs(sw) / dth)) + 1)
    t = a0 + np.linspace(0, sw, n)
    pts = c + r * np.c_[np.cos(t), np.sin(t)]
    if p[0] == 'C':
        pts[-1] = pts[0]
    return pts

def chain(polys, tol=0.02):
    """join polylines end-to-end. returns list of (pts, closed)  (grid hash, no scipy)"""
    polys = [np.asarray(p, float) for p in polys if len(p) >= 2]
    n = len(polys)
    if n == 0:
        return []
    ends = [p[0] for p in polys] + [p[-1] for p in polys]
    grid = {}
    for k, e in enumerate(ends):
        grid.setdefault((int(math.floor(e[0] / tol)), int(math.floor(e[1] / tol))), []).append(k)
    class _T:
        @staticmethod
        def query_ball_point(pt, r):
            gx, gy = int(math.floor(pt[0] / tol)), int(math.floor(pt[1] / tol)); out = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for k in grid.get((gx + dx, gy + dy), ()):
                        if np.hypot(*(ends[k] - pt)) <= r: out.append(k)
            return sorted(out)
    tree = _T()
    used = [False] * n
    out = []
    def nxt(pt):
        for k in tree.query_ball_point(pt, tol):
            i = k % n
            if not used[i]:
                return i, (k >= n)
        return None
    for i in range(n):
        if used[i]:
            continue
        used[i] = True
        cur = [polys[i]]
        # extend forward
        while True:
            r = nxt(cur[-1][-1])
            if r is None: break
            j, rev = r; used[j] = True
            s = polys[j][::-1] if rev else polys[j]
            cur.append(s[1:])
        # extend backward
        while True:
            r = nxt(cur[0][0])
            if r is None: break
            j, rev = r; used[j] = True
            s = polys[j] if rev else polys[j][::-1]   # we need a piece ending at cur start
            cur.insert(0, s[:-1])
        pts = np.vstack(cur)
        closed = len(pts) > 2 and np.linalg.norm(pts[0] - pts[-1]) < tol
        if closed:
            pts[-1] = pts[0]
        out.append((pts, closed))
    return out

def dedup_prims(P):
    seen = set(); out = []; dup = 0
    for p in P:
        if p[0] == 'L':
            a, b = tuple(np.round(p[1], 4)), tuple(np.round(p[2], 4))
            key = ('L',) + tuple(sorted([a, b]))
        elif p[0] == 'A':
            key = ('A', tuple(np.round(p[1], 4)), round(p[2], 4), round(p[3] % (2 * math.pi), 4), round(p[4], 4))
        else:
            key = ('C', tuple(np.round(p[1], 4)), round(p[2], 4))
        if p[0] == 'L' and np.linalg.norm(np.asarray(p[1]) - np.asarray(p[2])) < 1e-6:
            dup += 1; continue
        if key in seen:
            dup += 1; continue
        seen.add(key); out.append(p)
    return out, dup

def signed_area(pts):
    x, y = pts[:, 0], pts[:, 1]
    return 0.5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))

def ring_pts(geom_ring):
    return np.array(geom_ring.coords)

# ---------------------------------------------------------------- classification
def classify(items):
    """BODY closed loops -> OUTSIDE/INSIDE by nesting parity, guide holes split off.
    returns dict name -> list of features, plus warnings"""
    warn = []
    body = [it for it in items if it['kind'] == 'BODY']
    openb = [it for it in body if not it['closed']]
    if openb:
        warn.append(f'มีเส้นชิ้นงานไม่ปิด {len(openb)} เส้น — ไม่ได้ตัด ตรวจแบบใน CorelDRAW (Join Curves)')
    loops = [it for it in body if it['closed']]
    polys = [Polygon(it['pts']).buffer(0) for it in loops]
    tree = STRtree(polys)
    level = []
    for i, pg in enumerate(polys):
        rp = Point(loops[i]['pts'][0])
        cnt = 0
        for j in tree.query(pg):
            if j == i: continue
            q = polys[j]
            if q.area > pg.area and q.contains(pg.representative_point()) and q.buffer(1e-6).contains(rp):
                cnt += 1
        level.append(cnt)
    feats = {'GUIDE HOLES': [], 'INSIDE': [], 'OUTSIDE': []}
    for it, lv, pg in zip(loops, level, polys):
        c = it.get('circle')
        f = dict(pts=it['pts'], level=lv, poly=pg, circle=c, part=it.get('part'))
        if lv % 2 == 1 and c is not None and 1.4 <= c[2] <= 1.6:
            feats['GUIDE HOLES'].append(f)
        elif lv % 2 == 1:
            feats['INSIDE'].append(f)
        else:
            feats['OUTSIDE'].append(f)
    for k in ('LABEL', 'KERF', 'R45', 'PURPLE', 'POCKET'):
        feats[k] = []
        for it in items:
            if it['kind'] != k: continue
            if np.sum(np.linalg.norm(np.diff(it['pts'], axis=0), axis=1)) < 0.05:
                warn.append(f'micro {k}'); continue
            feats[k].append(dict(pts=it['pts'], closed=it['closed'], part=it.get('part')))
    return feats, warn

# ---------------------------------------------------------------- toolpath building
def depth_levels(depth, pass_depth):
    n = max(1, int(math.ceil(depth / pass_depth - 1e-9)))
    return [round(-depth * (k + 1) / n, 3) for k in range(n)]

def offset_loop(pts, r, side):
    """side 'out' or 'in'. returns list of closed rings (Nx2), outside CW / inside CCW (Cut2D climb)"""
    pg = Polygon(pts).buffer(0)
    g = pg.buffer(r if side == 'out' else -r, quad_segs=64, join_style='round')
    if g.is_empty:
        return []
    geoms = list(g.geoms) if g.geom_type == 'MultiPolygon' else [g]
    out = []
    for q in geoms:
        q = q.simplify(0.001, preserve_topology=True)
        ring = ring_pts(q.exterior)
        a = signed_area(ring)
        if side == 'out' and a > 0: ring = ring[::-1]
        if side == 'in' and a < 0: ring = ring[::-1]
        out.append(ring)
    return out

def rotate_to(ring, pos):
    """closed ring (first==last) -> start at vertex nearest pos"""
    core = ring[:-1]
    i = int(np.argmin(np.sum((core - pos) ** 2, 1)))
    core = np.vstack([core[i:], core[:i]])
    return np.vstack([core, core[:1]])

def order_greedy(paths, pos):
    """paths: list of dict(pts, closed). nearest-neighbour order; open paths may be reversed"""
    rest = list(paths); out = []
    while rest:
        best = None
        for k, p in enumerate(rest):
            if p.get('keep_start'):
                d = np.sum((p['pts'][0] - pos) ** 2)
            elif p['closed']:
                d = np.min(np.sum((p['pts'] - pos) ** 2, 1))
            else:
                d0 = np.sum((p['pts'][0] - pos) ** 2); d1 = np.sum((p['pts'][-1] - pos) ** 2)
                d = min(d0, d1)
            if best is None or d < best[0]:
                best = (d, k)
        p = rest.pop(best[1])
        if p.get('keep_start'):
            pass
        elif p['closed']:
            p = dict(p, pts=rotate_to(p['pts'], pos))
        elif np.sum((p['pts'][-1] - pos) ** 2) < np.sum((p['pts'][0] - pos) ** 2):
            p = dict(p, pts=p['pts'][::-1])
        out.append(p); pos = p['pts'][-1]
    return out, pos

POCKET_DEPTH = 1.3          # blue lines (user rule CF9N 1/12)
POCKET_STEP = 0.5           # stepover 20 % of 2.5 mm (Cut2D job CF9N: rings every ~0.48 mm)
TAB_THICK = 4.0             # tabs 4 mm thick, ~5 mm long (coreldraw-to-cut2d skill)
TAB_LEN = 5.0

def pocket_paths(feats, r, warn):
    """blue closed loops -> offset rings from the inside out, linked at depth when the link stays inside."""
    from shapely.geometry import Polygon as P_, LineString as L_
    loops = [f for f in feats if f['closed']]
    if len(loops) != len(feats): warn.append('มีเส้นน้ำเงิน (pocket) ที่ไม่ปิด ไม่ได้ทำ pocket')
    polys = [P_(f['pts']).buffer(0) for f in loops]
    # even-odd regions (islands)
    regions = []
    for i, pg in enumerate(polys):
        inside_of = sum(1 for j, q in enumerate(polys) if j != i and q.area > pg.area and q.contains(pg.representative_point()))
        if inside_of % 2 == 0:
            reg = pg
            for j, q in enumerate(polys):
                if j != i and q.area < pg.area and pg.contains(q.representative_point()):
                    reg = reg.difference(q)
            regions.append((reg, loops[i]))
    out = []
    for reg, f in regions:
        safe = reg.buffer(-r + 1e-6, quad_segs=64)
        rings = []          # list of lists of rings (outermost first)
        d = r
        while True:
            g = reg.buffer(-d, quad_segs=64, join_style='round')
            if g.is_empty or g.area < 1e-6: break
            geoms = list(g.geoms) if g.geom_type == 'MultiPolygon' else [g]
            lvl = []
            for q in geoms:
                q = q.simplify(0.001, preserve_topology=True)
                for ring in [q.exterior] + list(q.interiors):
                    pts = np.array(ring.coords)
                    if ring is q.exterior:
                        if signed_area(pts) < 0: pts = pts[::-1]           # wall: CCW (climb inside)
                    else:
                        if signed_area(pts) > 0: pts = pts[::-1]
                    lvl.append(pts)
            rings.append(lvl)
            d += POCKET_STEP
        if not rings:
            warn.append(f'pocket เล็กกว่าดอก ไม่ได้ทำ ใกล้ {np.round(f["pts"][0],1)}'); continue
        seq = [ring for lvl in rings[::-1] for ring in lvl]       # innermost first
        cur = None
        for ring in seq:
            if cur is None:
                cur = dict(pts=ring, closed=True, src=f, pocket=True); continue
            a = cur['pts'][-1]; k = int(np.argmin(np.sum((ring[:-1] - a) ** 2, 1)))
            ring = np.vstack([ring[k:-1], ring[:k], ring[k:k + 1]])
            if L_([a, ring[0]]).within(safe.buffer(1e-4)) and np.hypot(*(ring[0] - a)) <= 2 * POCKET_STEP + 0.01:
                cur['pts'] = np.vstack([cur['pts'], ring]); cur['closed'] = False   # one continuous cut
            else:
                out.append(cur); cur = dict(pts=ring, closed=True, src=f, pocket=True)
        out.append(cur)
    for p in out: p['keep_start'] = True
    return out

def place_tabs(pts, closed, r):
    """tab windows (s0, s1) along the path length, centred on the longest straight stretches, spread out."""
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1); s = np.r_[0, np.cumsum(seg)]; L = s[-1]
    span = TAB_LEN + 2 * r
    if L < 4 * span: return []
    n = max(2, min(6, int(math.ceil(L / 200.0))))
    # straight stretches: runs of nearly collinear segments
    d = np.diff(pts, axis=0); ang = np.arctan2(d[:, 1], d[:, 0])
    runs = []; i0 = 0
    for i in range(1, len(d) + 1):
        if i == len(d) or abs((ang[i] - ang[i0] + np.pi) % (2 * np.pi) - np.pi) > 0.01:
            if s[i] - s[i0] >= span + 1.0: runs.append((s[i0], s[i]))
            i0 = i
    cands = sorted(runs, key=lambda q: -(q[1] - q[0]))
    chosen = []
    def far(c):
        for q in chosen:
            dd = abs(c - q)
            if closed: dd = min(dd, L - dd)
            if dd < L / (2 * n): return False
        return True
    for a, b in cands:
        c = (a + b) / 2
        if far(c): chosen.append(c)
        if len(chosen) == n: break
    if len(chosen) < 2:                       # fall back: evenly spaced (curved shapes)
        chosen = [L * (k + 0.5) / n for k in range(n)]
    chosen = [c for c in chosen if span < c < L - span]
    return sorted((round(c - span / 2, 4), round(c + span / 2, 4)) for c in chosen)

def build_job(feats, job, thick, tabs=None):
    """job: '2.5MM' | '3MM' | 'R45'. returns list of toolpaths (name, tool, kind, depth, levels, paths)"""
    tool = TOOLS[job]; r = tool['dia'] / 2
    cut = round(thick + 0.4, 3)
    TP = []; warn = []
    pos = np.array([0.0, 0.0])
    if job == 'R45':
        d = round(thick - 1.2, 3)
        paths = [dict(pts=f['pts'], closed=f['closed'], src=f) for f in feats['R45']]
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='R45', kind='on', depth=d, levels=depth_levels(d, tool['pass_depth']), paths=paths))
        return TP, warn, tool
    # 1 guide holes
    gh = feats['GUIDE HOLES']
    if gh:
        if abs(tool['dia'] - 3.0) < 1e-6:
            paths = [dict(pts=np.array([[f['circle'][0], f['circle'][1]]]), closed=False, src=f) for f in gh]
            paths, pos = order_greedy(paths, pos)
            TP.append(dict(name='GUIDE HOLES', kind='drill', depth=cut, levels=[-cut], paths=paths))
        else:
            paths = []
            for f in gh:
                rings = offset_loop(f['pts'], r, 'in')
                if not rings: warn.append(f'รูไกด์เล็กกว่าดอก ไม่ได้ตัด ที่ {np.round(f["circle"][:2], 1)}')
                paths += [dict(pts=q, closed=True, src=f) for q in rings]
            paths, pos = order_greedy(paths, pos)
            TP.append(dict(name='GUIDE HOLES', kind='inside', depth=cut, levels=depth_levels(cut, tool['pass_depth']), paths=paths))
    # 2 pocket (not implemented – stop if present)
    if feats['POCKET']:
        paths = pocket_paths(feats['POCKET'], r, warn)
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='POCKET', kind='pocket', depth=POCKET_DEPTH, levels=depth_levels(POCKET_DEPTH, tool['pass_depth']), paths=paths))
    # 3 label groove 0.3
    if feats['LABEL']:
        paths = [dict(pts=f['pts'], closed=f['closed'], src=f) for f in feats['LABEL']]
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='GROOVE', kind='on', depth=0.3, levels=[-0.3], paths=paths))
    # 4 kerf groove: thickness - 2
    if feats['KERF']:
        d = round(thick - 2.0, 3)
        paths = [dict(pts=f['pts'], closed=f['closed'], src=f) for f in feats['KERF']]
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='KERF', kind='on', depth=d, levels=depth_levels(d, tool['pass_depth']), paths=paths))
    # 5 inside, deepest nesting level first
    ins = feats['INSIDE']
    for lv in sorted({f['level'] for f in ins}, reverse=True):
        paths = []
        for f in [f for f in ins if f['level'] == lv]:
            rings = offset_loop(f['pts'], r, 'in')
            if not rings: warn.append(f'รูเล็กกว่าดอก ไม่ได้ตัด ที่ X{f["pts"][:,0].mean():.1f} Y{f["pts"][:,1].mean():.1f}')
            paths += [dict(pts=q, closed=True, src=f) for q in rings]
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='INSIDE' if lv == 1 else f'INSIDE L{lv}', kind='inside', depth=cut,
                       levels=depth_levels(cut, tool['pass_depth']), paths=paths))
    # 6 purple On + tabs (not implemented – stop if present)
    if feats['PURPLE']:
        paths = []
        for f in feats['PURPLE']:
            pts = f['pts']
            if f['closed'] and signed_area(pts) > 0: pts = pts[::-1]          # Cut2D: closed On = CW
            p = dict(pts=pts, closed=f['closed'], src=f)
            p['tabs'] = place_tabs(pts, f['closed'], r)
            if len(p['tabs']) < 2: warn.append(f'เส้นม่วงวาง tab ได้ {len(p["tabs"])} จุด ใกล้ {np.round(pts[0],1).tolist()}')
            paths.append(p)
        paths, pos = order_greedy(paths, pos)
        for p in paths: p['tabs'] = place_tabs(p['pts'], p['closed'], r)   # re-place after start rotation
        TP.append(dict(name='PURPLE', kind='on', depth=cut, levels=depth_levels(cut, tool['pass_depth']), paths=paths,
                       tab_z=round(-cut + TAB_THICK, 3)))
    # 7 outside, deepest first
    outs = feats['OUTSIDE']
    for lv in sorted({f['level'] for f in outs}, reverse=True):
        paths = []
        for f in [f for f in outs if f['level'] == lv]:
            rings = offset_loop(f['pts'], r, 'out')
            paths += [dict(pts=q, closed=True, src=f) for q in rings]
        paths, pos = order_greedy(paths, pos)
        TP.append(dict(name='OUTSIDE' if lv == 0 else f'OUTSIDE L{lv}', kind='outside', depth=cut,
                       levels=depth_levels(cut, tool['pass_depth']), paths=paths))
    return TP, warn, tool

# ---------------------------------------------------------------- writer (Cut2D 'G Code (mm)' format)
def f3(v):
    s = f'{v:.3f}'
    return '0.000' if s == '-0.000' else s

class Writer:
    def __init__(self, tool):
        self.L = []; self.x = None; self.y = None; self.z = None; self.mode = None; self.tool = tool
        self.moves = []   # (G, x, y, z) for metadata
    def line(self, s): self.L.append(s)
    def header(self):
        self.line('T1M6'); self.line('G17'); self.line(f'G0Z{f3(HOME_Z)}')
        self.line(f'G0X{f3(0)}Y{f3(0)}S{self.tool["rpm"]}M3')
        self.x, self.y, self.z = 0.0, 0.0, HOME_Z; self.mode = 0
    def rapid_xy(self, x, y, with_z=False):
        x, y = round(x, 3), round(y, 3)
        if not with_z and (x, y) == (self.x, self.y): return      # already there (path starts where the last ended)
        s = f'G0X{f3(x)}Y{f3(y)}' + (f'Z{f3(SAFE_Z)}' if with_z else '')
        self.line(s); self.x, self.y = x, y
        if with_z: self.z = SAFE_Z
        self.mode = 0; self.moves.append((0, x, y, self.z))
    def retract(self):
        if self.z is not None and abs(self.z - SAFE_Z) < 1e-9: return
        self.line(f'G0Z{f3(SAFE_Z)}'); self.z = SAFE_Z; self.mode = 0; self.moves.append((0, self.x, self.y, self.z))
    def plunge(self, z):
        z = round(z, 3)
        self.line(f'G1Z{f3(z)}F{self.tool["plunge"]:.1f}'); self.z = z; self.mode = 'plunge'
        self.moves.append((1, self.x, self.y, z))
    def cut(self, x, y):
        x, y = round(x, 3), round(y, 3)
        dx, dy = (x != self.x), (y != self.y)
        if not dx and not dy: return
        s = (f'X{f3(x)}' if dx else '') + (f'Y{f3(y)}' if dy else '')
        if self.mode != 'cut':
            s = 'G1' + s + f'F{self.tool["feed"]:.1f}'
        self.line(s); self.x, self.y = x, y; self.mode = 'cut'
        self.moves.append((1, x, y, self.z))
    def tab_up(self, z):
        z = round(z, 3)
        self.line(f'Z{f3(z)}'); self.z = z; self.mode = 'cut'    # Cut2D: bare Z line, stays in G1 feed
        self.moves.append((1, self.x, self.y, z))
    def footer(self):
        self.retract(); self.line(f'G0Z{f3(HOME_Z)}'); self.line(f'G0X{f3(0)}Y{f3(0)}'); self.line('M30')
    def text(self): return '\r\n'.join(self.L) + '\r\n'

def with_tabs(pts, tabs):
    """yield ('cut',x,y) / ('up',) / ('down',) along pts (from pts[1]) with tab windows (s0,s1) on path length"""
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1); s = np.r_[0, np.cumsum(seg)]
    ev = []   # (arc length, type)
    for a, b in tabs: ev += [(a, 'up'), (b, 'down')]
    ev.sort()
    k = 0
    def at(t):
        i = min(max(int(np.searchsorted(s, t) - 1), 0), len(seg) - 1)
        u = (t - s[i]) / seg[i] if seg[i] > 0 else 0.0
        return pts[i] + u * (pts[i + 1] - pts[i])
    for i in range(1, len(pts)):
        while k < len(ev) and ev[k][0] <= s[i] + 1e-9:
            q = at(ev[k][0]); yield ('cut', q[0], q[1]); yield (ev[k][1],); k += 1
        yield ('cut', pts[i][0], pts[i][1])

def write_tap(TP, tool):
    W = Writer(tool); W.header(); meta = []
    first = True
    for tp in TP:
        m0 = len(W.moves)
        for k, p in enumerate(tp['paths']):
            pts = p['pts']
            if k == 0:
                if not first: W.retract()
                W.rapid_xy(*pts[0], with_z=True)
            else:
                W.retract(); W.rapid_xy(*pts[0])
            first = False
            if tp['kind'] == 'drill':
                W.plunge(tp['levels'][-1]); W.retract(); continue
            for z in tp['levels']:
                if not p['closed'] and z != tp['levels'][0]:
                    W.retract(); W.rapid_xy(*pts[0])
                W.plunge(z)
                tabs = p.get('tabs') or []
                if tabs and z < tp['tab_z'] - 1e-9:
                    for q in with_tabs(pts, tabs):
                        if q[0] == 'up': W.tab_up(tp['tab_z'])
                        elif q[0] == 'down': W.plunge(z)
                        else: W.cut(q[1], q[2])
                else:
                    for q in pts[1:]:
                        W.cut(*q)
        W.retract()
        meta.append(dict(name=tp['name'], kind=tp['kind'], depth=tp['depth'], levels=tp['levels'],
                         n=len(tp['paths']), m0=m0, m1=len(W.moves)))
    W.footer()
    return W.text(), meta, W.moves
