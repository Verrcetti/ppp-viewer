"""Independent check of a generated .tap against the drawing read from the EPS.
Does NOT import cam.py: it re-derives loops/levels itself and reads the G-code text back.
Messages are Thai (shown in the PPP.CNC app)."""
import re, math, collections, numpy as np
import shapely
from shapely.geometry import LineString, Polygon, Point, MultiLineString
from shapely.strtree import STRtree

HEAD = ['T1M6', 'G17', 'G0Z20.000', 'G0X0.000Y0.000S18000M3']
FOOT = ['G0Z6.000', 'G0Z20.000', 'G0X0.000Y0.000', 'M30']
TOK = re.compile(r'^(G[01])?(X-?\d+\.\d{3})?(Y-?\d+\.\d{3})?(Z-?\d+\.\d{3})?(F\d+\.\d)?$')
SAFE = 6.0

def read_tap(text_or_bytes):
    raw = text_or_bytes if isinstance(text_or_bytes, bytes) else text_or_bytes.encode('ascii')
    errs = []
    if b'\r\n' not in raw or raw.replace(b'\r\n', b'').count(b'\n'): errs.append('บรรทัดไม่ได้จบด้วย CRLF')
    if not raw.endswith(b'M30\r\n'): errs.append('ไฟล์ไม่ได้จบด้วย M30')
    lines = raw.decode('ascii').split('\r\n')[:-1]
    if lines[:4] != HEAD: errs.append(f'หัวไฟล์ไม่ตรงแบบ Cut2D: {lines[:4]}')
    if lines[-4:] != FOOT: errs.append(f'ท้ายไฟล์ไม่ตรงแบบ Cut2D: {lines[-4:]}')
    x, y, z, f, g = 0.0, 0.0, 20.0, None, 0
    mv = []
    for k, ln in enumerate(lines[4:-1], 5):
        m = TOK.match(ln)
        if not m or ln == '':
            errs.append(f'บรรทัด {k}: รูปแบบผิด "{ln}"'); continue
        if m.group(1): g = int(m.group(1)[1])
        if m.group(5): f = float(m.group(5)[1:])
        nx = float(m.group(2)[1:]) if m.group(2) else x
        ny = float(m.group(3)[1:]) if m.group(3) else y
        nz = float(m.group(4)[1:]) if m.group(4) else z
        if (nx, ny, nz) == (x, y, z): errs.append(f'บรรทัด {k}: คำสั่งไม่ขยับ')
        mv.append((g, x, y, z, nx, ny, nz, f, k)); x, y, z = nx, ny, nz
    return lines, mv, errs

def contours(mv):
    C = []; cur = None
    for m in mv:
        if m[0] == 1:
            if cur is None: cur = []
            cur.append(m)
        elif cur:
            C.append(cur); cur = None
    if cur: C.append(cur)
    return C

def _circle(pts):
    """independent circle test: bbox square, every point within 1 % of the bbox radius"""
    w = np.ptp(pts, axis=0)
    if w.min() <= 0 or w.max() - w.min() > 0.01 * w.max(): return None
    c = pts.min(0) + w / 2; R = w.mean() / 2
    return (c, R) if np.abs(np.hypot(*(pts - c).T) - R).max() < max(0.002, 0.01 * R) else None

def check(items, tap, W, H, thick, job, tool_dia, pass_depth, tab_thick=4.0, pocket_depth=1.3):
    res = dict(errors=[], notes=[])
    E_ = res['errors'].append; N_ = res['notes'].append
    lines, mv, errs = read_tap(tap)
    for e in errs[:20]: E_(e)
    cut = round(thick + 0.4, 3); r = tool_dia / 2
    tab_z = round(-cut + tab_thick, 3)
    by = collections.defaultdict(list)
    for it in items: by[it['kind']].append(it)
    purple = [LineString(it['pts']) for it in by['PURPLE']]
    purpleM = MultiLineString(purple) if purple else None
    # ---- motion safety
    out_of_sheet = 0
    for (g, x, y, z, nx, ny, nz, f, k) in mv:
        if g == 0 and (nx, ny) != (x, y) and (nz < SAFE - 1e-9 or z < SAFE - 1e-9):
            E_(f'บรรทัด {k}: วิ่งเร็ว (G0) ต่ำกว่าระยะปลอดภัย')
        if g == 0 and nz < SAFE - 1e-9: E_(f'บรรทัด {k}: G0 ลงต่ำกว่า Z{SAFE}')
        if g == 1 and (nx, ny) != (x, y) and nz > 0: E_(f'บรรทัด {k}: เดินตัดเหนือผิวไม้ (Z{nz})')
        if g == 1 and (nx, ny) != (x, y) and f != 1800.0: E_(f'บรรทัด {k}: ความเร็วตัด {f} ไม่ใช่ 1800')
        if g == 1 and (nx, ny) == (x, y) and nz < z and f != 200.0: E_(f'บรรทัด {k}: ความเร็วลงดอก {f} ไม่ใช่ 200')
        if g == 1 and (nx, ny) == (x, y) and nz > z:
            ok = purpleM is not None and abs(nz - tab_z) < 1e-6 and purpleM.distance(Point(nx, ny)) < 0.01
            if not ok: E_(f'บรรทัด {k}: ยกดอกขึ้นด้วย G1 ที่ไม่ใช่ tab')
        if not (-0.001 <= nx <= W + 0.001 and -0.001 <= ny <= H + 0.001): out_of_sheet += 1
        if nz < -cut - 1e-9: E_(f'บรรทัด {k}: ลึกเกิน {cut}: {nz}')
    if out_of_sheet: E_(f'ทางเดินดอก {out_of_sheet} จุดออกนอกแผ่นไม้ (ชิ้นงานชิดหรือเกินขอบกรอบ) — เลื่อนชิ้นงานให้ห่างกรอบก่อน')
    C = contours(mv)
    res['n_contours'] = len(C)
    if job == 'R45':
        ref = [LineString(it['pts']) for it in by['R45']]
        if not ref: E_('ไฟล์ R45 แต่ในแบบไม่มีเส้น R45'); return res
        refL = MultiLineString(ref)
        for c in C:
            P = np.array([[m[4], m[5]] for m in c])
            d = float(np.max(shapely.distance(shapely.points(P), refL)))
            if d > 0.01: E_(f'ทางเดิน R45 ห่างจากเส้น R45 {d:.3f} มม.')
            if abs(min(m[6] for m in c) + (thick - 1.2)) > 1e-6: E_('ความลึก R45 ไม่ใช่ ความหนา − 1.2')
        allseg = MultiLineString([LineString([[m[1], m[2]], [m[4], m[5]]]) for c in C for m in c if (m[1], m[2]) != (m[4], m[5])])
        gap = max(allseg.distance(Point(q)) for s in ref for q in np.array(s.coords)[::max(1, len(s.coords) // 30)])
        if gap > 0.01: E_(f'เส้น R45 ตัดไม่ครบ (ขาด {gap:.3f} มม.)')
        res['kinds'] = {'R45': len(C)}
        return res
    # ---- source loops (independent of the generator)
    body = by['BODY']
    if any(not it['closed'] for it in body): E_(f'มีเส้นชิ้นงานไม่ปิด {sum(1 for it in body if not it["closed"])} เส้น (ไม่ถูกตัด)')
    loops = [it['pts'] for it in body if it['closed']]
    circ = [_circle(p) for p in loops]
    polys = [Polygon(p).buffer(0) for p in loops]
    areas = [pg.area for pg in polys]
    level = []
    for i, p in enumerate(loops):
        q = Point(p[len(p) // 3])
        level.append(sum(1 for j, pg in enumerate(polys) if j != i and areas[j] > areas[i] and pg.contains(q)))
    lstr = [LineString(p) for p in loops]
    tree = STRtree(lstr)
    lab = [LineString(it['pts']) for it in by['LABEL'] if np.sum(np.linalg.norm(np.diff(it['pts'], axis=0), axis=1)) >= 0.05]
    kerf = [LineString(it['pts']) for it in by['KERF']]
    labM = MultiLineString(lab) if lab else None; kerfM = MultiLineString(kerf) if kerf else None
    blue = [Polygon(it['pts']).buffer(0) for it in by['POCKET'] if it['closed']]
    blue_reg = None
    if blue:   # even-odd region
        blue_reg = blue[0]
        for b in blue[1:]: blue_reg = blue_reg.symmetric_difference(b)
    npass = max(1, math.ceil(cut / pass_depth - 1e-9))
    levels_expected = [round(-cut * (k + 1) / npass, 3) for k in range(npass)]
    done = {}; kinds = collections.Counter(); pocket_paths = []; purple_cuts = []; purple_ci = set()
    for ci, c in enumerate(C):
        zmin = min(m[6] for m in c)
        allp = np.array([[c[0][1], c[0][2]]] + [[m[4], m[5]] for m in c])
        if np.allclose(allp, allp[0]):                       # drill
            kinds['drill'] += 1
            hit = [i for i, cc in enumerate(circ) if cc is not None and np.linalg.norm(cc[0] - allp[0]) < 0.01 and abs(cc[1] - 1.5) < 0.1]
            if not hit: E_(f'เจาะที่ {allp[0]} ไม่ตรงศูนย์รูไกด์ Ø3')
            if abs(zmin + cut) > 1e-6: E_(f'ความลึกเจาะ {zmin}')
            for i in hit: done[i] = ci
            continue
        if abs(zmin + 0.3) < 1e-6:
            if labM is None: E_('มีร่อง 0.3 แต่ไม่มีเส้นตัวอักษร'); continue
            d = float(np.max(shapely.distance(shapely.points(allp), labM)))
            if d > 0.01: E_(f'ร่องตัวอักษรเลื่อนจากเส้น {d:.3f} มม.')
            kinds['label'] += 1; continue
        if kerfM is not None and abs(zmin + (thick - 2)) < 1e-6:
            d = float(np.max(shapely.distance(shapely.points(allp), kerfM)))
            if d > 0.01: E_(f'ร่องดัดโค้งเลื่อนจากเส้น {d:.3f} มม.')
            kinds['kerf'] += 1; continue
        if abs(zmin + pocket_depth) < 1e-6 and blue_reg is not None:
            ds = shapely.distance(shapely.points(allp), blue_reg.boundary)
            ins = shapely.contains(blue_reg.buffer(1e-3), shapely.points(allp))
            if not ins.all(): E_('pocket ออกนอกเส้นน้ำเงิน')
            if ds.min() < r - 0.01: E_(f'pocket กินเกินเส้น (ห่าง {ds.min():.3f} < รัศมีดอก {r})')
            pocket_paths.append(allp); kinds['pocket'] += 1; continue
        if purpleM is not None and zmin < -0.3 - 1e-6:
            dpur = shapely.distance(shapely.points(allp), purpleM)
            if float(dpur.max()) < 0.01:
                purple_cuts.append(c); purple_ci.add(ci); kinds['purple'] += 1; continue
        if abs(zmin + cut) > 1e-6:
            E_(f'ทางเดินที่ {ci} ลึก {zmin} ไม่ตรงกับคำสั่งใด'); continue
        zl = sorted({round(m[6], 3) for m in c}, reverse=True)
        if zl != levels_expected: E_(f'ทางเดินที่ {ci}: ความลึกแต่ละรอบ {zl} ≠ {levels_expected}')
        P = np.array([[c[0][1], c[0][2]]] + [[m[4], m[5]] for m in c if m[6] == zmin])
        mid = Point(P[len(P) // 2])
        cand = tree.query(mid.buffer(r + 0.05))
        best = min(cand, key=lambda j: lstr[j].distance(mid)) if len(cand) else None
        if best is None: E_(f'ทางเดินที่ {ci} ไม่ตรงกับเส้นชิ้นงานใด'); continue
        ds = shapely.distance(shapely.points(allp), lstr[best])
        if ds.max() > r + 0.01 or ds.min() < r - 0.01:
            E_(f'ทางเดินที่ {ci}: ห่างเส้น {ds.min():.3f}..{ds.max():.3f} มม. (ควร = {r})')
        cl = LineString(allp)
        for j in tree.query(cl.buffer(r)):
            dj = cl.distance(lstr[j])
            if dj < r - 0.01: E_(f'ทางเดินที่ {ci}: ดอกกินเส้นชิ้นงานอื่น (ห่าง {dj:.3f} มม.)')
        inside = polys[best].contains(Point(P[0]))
        want_inside = level[best] % 2 == 1
        if inside != want_inside: E_(f'ทางเดินที่ {ci}: ตัดผิดฝั่ง (ชั้น {level[best]})')
        a = 0.5 * np.sum(P[:-1, 0] * P[1:, 1] - P[1:, 0] * P[:-1, 1])
        if (want_inside and a < 0) or (not want_inside and a > 0): E_(f'ทางเดินที่ {ci}: ทิศไม่ใช่ climb (นอกตามเข็ม/ในทวนเข็ม)')
        if np.linalg.norm(P[0] - P[-1]) > 0.002: E_(f'ทางเดินที่ {ci} ไม่ปิด')
        kinds['inside' if want_inside else 'outside'] += 1
        done[best] = max(done.get(best, -1), ci)
    # ---- coverage
    for i in range(len(loops)):
        if i in done: continue
        if level[i] % 2 == 1 and polys[i].buffer(-r).is_empty:
            pass   # the generator already reports holes smaller than the tool
        else:
            E_(f'เส้นชิ้นงานไม่ถูกตัด: {np.round(loops[i][0], 1)} (ชั้น {level[i]})')
    for s in purple:
        mid = Point(s.interpolate(0.5, normalized=True))
        hit = [c for c in purple_cuts if MultiLineString([LineString([[m[1], m[2]], [m[4], m[5]]]) for m in c if (m[1], m[2]) != (m[4], m[5])] or [LineString([[0, -1e6], [0, -1e6 + 1]])]).distance(mid) < 0.01]
        if not hit: E_(f'เส้นม่วงไม่ถูกตัด: {np.round(s.coords[0], 1)}'); continue
        zl = sorted({round(m[6], 3) for c in hit for m in c if abs(m[6] - tab_z) > 1e-6}, reverse=True)
        if zl != levels_expected: E_(f'เส้นม่วง: ความลึกแต่ละรอบ {zl} ≠ {levels_expected}')
        for zp in levels_expected:
            if zp >= tab_z - 1e-9: continue
            ntab = 0
            for c in hit:
                zs = [m[6] for m in c]
                if min(zs) != zp and not any(abs(m[6] - zp) < 1e-9 for m in c): continue
                ntab += sum(1 for k, m in enumerate(c) if (m[1], m[2]) == (m[4], m[5]) and m[6] > m[3] and abs(m[6] - tab_z) < 1e-6 and abs(m[3] - zp) < 1e-9)
            if ntab < 2: E_(f'เส้นม่วงที่ {np.round(s.coords[0], 1)} มี tab {ntab} จุดในรอบ Z{zp} (ต้อง ≥ 2)')
    if blue_reg is not None:
        if not pocket_paths: E_('มีเส้นน้ำเงินแต่ไม่มีทางเดิน pocket')
        else:
            cov = shapely.union_all([LineString(p).buffer(r, quad_segs=16) for p in pocket_paths if len(p) > 1])
            left = blue_reg.difference(cov).area
            if left > max(0.5, 0.01 * blue_reg.area): E_(f'pocket ยังเหลือเนื้อไม้ {left:.2f} ตร.มม.')
    allcut = [LineString([[m[1], m[2]], [m[4], m[5]]]) for c in C for m in c if (m[1], m[2]) != (m[4], m[5]) and m[6] >= -(thick - 2) - 1e-6]
    if (lab or kerf) and allcut:
        ct = STRtree(allcut)
        for nm, src in (('ตัวอักษร', lab), ('ร่องดัดโค้ง', kerf)):
            bad = 0
            for s in src:
                for q in np.array(s.coords)[::max(1, len(s.coords) // 10)]:
                    pq = Point(q); j = ct.query(pq.buffer(0.02))
                    if not len(j) or min(allcut[k].distance(pq) for k in j) > 0.01: bad += 1; break
            if bad: E_(f'เส้น{nm} {bad} เส้นไม่ถูกตัด')
    # ---- order: inner before outer, grooves before through cuts
    for i, ci in done.items():
        for j, cj in done.items():
            if i != j and areas[j] > areas[i] and polys[j].contains(Point(loops[i][0])) and ci > cj:
                E_(f'ตัดเส้นนอกก่อนเส้นใน ที่ {np.round(loops[i][0], 1)}')
    gh = {ci for i, ci in done.items() if circ[i] is not None and abs(circ[i][1] - 1.5) < 0.1}
    first_full = min([ci for ci, c in enumerate(C) if abs(min(m[6] for m in c) + cut) < 1e-6 and ci not in gh] or [10 ** 9])
    last_groove = max([ci for ci, c in enumerate(C) if min(m[6] for m in c) > -cut + 1e-6 and ci not in purple_ci] or [-1])
    if last_groove > first_full: E_('มีร่อง/pocket ที่ตัดหลังการตัดทะลุ')
    res['kinds'] = dict(kinds); res['loops'] = len(loops)
    return res
