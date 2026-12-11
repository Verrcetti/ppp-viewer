"""PPP.CNC entry point: one CorelDRAW EPS (one sheet) -> .tap file(s) + check report + preview data."""
import re, math, json, numpy as np
import eps, cam, check

WOODS = {'MDF6': 6.0, 'MDF4': 4.0, 'MDF9': 9.0, 'PLY9': 9.0, 'PLY5': 5.0, 'กระดาษอัด2.5': 2.5}

def bit_for(thick):
    return '3MM' if thick >= 8.5 else '2.5MM'

def parse_name(fname):
    """'1.2 CF9N MDF6 2.5MM.eps' -> dict(no='1.2', job='CF9N', wood='MDF6', bit='2.5MM')"""
    base = re.sub(r'\.eps$', '', fname, flags=re.I).strip()
    s = base.replace('กระดาษอัด 2.5', 'กระดาษอัด2.5')
    out = dict(base=base, no=None, wood=None, bit=None, r45=False, name=None)
    m = re.match(r'^(\d+)(?:\.(\d+))?\.?\s+', s)
    if m:
        out['no'] = m.group(1); s = s[m.end():]
    toks = s.split()
    rest = []
    for t in toks:
        u = t.upper()
        if u in WOODS or t in WOODS: out['wood'] = u if u in WOODS else t
        elif u == 'R45': out['r45'] = True
        elif re.fullmatch(r'\d+(\.\d+)?MM', u): out['bit'] = u
        else: rest.append(t)
    out['name'] = ' '.join(rest) or None
    return out

def out_name(info, wood, job, n_files, idx):
    wood_txt = 'กระดาษอัด 2.5' if wood == 'กระดาษอัด2.5' else wood
    if not info['no']:
        stem = ' '.join(x for x in [info['name'], wood_txt] if x) or 'sheet'
        return f'{stem} {job}'
    pre = f"{info['no']}.{idx + 1}" if n_files > 1 else f"{info['no']}."
    return ' '.join(x for x in [pre, info['name'], wood_txt, job] if x)

def preview_data(items, TP, meta, moves, tool, W, H, thick, frames=None):
    draw = []
    for it in items:
        p = it['pts']
        if len(p) > 600: p = p[::int(math.ceil(len(p) / 600))]
        draw.append(dict(k=it['kind'], c=1 if it['closed'] else 0, p=np.round(p, 2).ravel().tolist()))
    tps = []
    for m in meta:
        seg = moves[m['m0']:m['m1']]
        cuts = []; plunges = []; rapids = []; cur = None; length = 0.0; prev = None
        for (g, x, y, z) in seg:
            if prev is None: prev = (x, y, z)
            px, py, pz = prev
            if g == 1 and (x, y) == (px, py):
                if z < pz: plunges.append([round(x, 2), round(y, 2), z])
                cur = [round(x, 2), round(y, 2)]; cuts.append(cur)
            elif g == 1:
                length += math.hypot(x - px, y - py)
                if cur is None: cur = [round(px, 2), round(py, 2)]; cuts.append(cur)
                cur += [round(x, 2), round(y, 2)]
            else:
                if (x, y) != (px, py): rapids += [round(px, 2), round(py, 2), round(x, 2), round(y, 2)]
                cur = None
            prev = (x, y, z)
        tps.append(dict(name=m['name'], kind=m['kind'], depth=m['depth'], levels=m['levels'], n=m['n'],
                        cuts=cuts, plunges=plunges, rapids=rapids, length=round(length / 1000, 2),
                        minutes=round(length / tool['feed'] + sum(SAFE_Z - p[2] for p in plunges) / tool['plunge'], 1)))
    return dict(W=W, H=H, thick=thick, frames=frames or [[0, 0, W, H]], tool=dict(name=tool['name'], dia=tool['dia'], feed=tool['feed'], plunge=tool['plunge'],
                rpm=tool['rpm'], pass_depth=tool['pass_depth']), draw=draw, tps=tps,
                minutes=round(sum(t['minutes'] for t in tps), 1))

SAFE_Z = 6.0

def run_sheet(sh, info, multi, wood=None, bit=None, thick=None):
    w = wood or (None if multi else info['wood']) or sh['wood']
    if w is None: raise ValueError(f'แผ่น {sh["index"]}: ไม่รู้ชนิดไม้ (สีชิ้นงาน {sh["body_rgb"]}) — เลือกชนิดไม้เอง')
    t = float(thick) if thick else WOODS.get(w, sh['thick'])
    nb = None if multi else (info['bit'] if info['bit'] in ('2.5MM', '3MM') else None)
    b = bit or nb or bit_for(t)
    notes = list(sh['notes'])
    if not multi and info['wood'] and sh['wood'] and info['wood'] != sh['wood']:
        notes.append(f'ชื่อไฟล์บอก {info["wood"]} แต่สีชิ้นงานเป็นของ {sh["wood"]} — ใช้ {w}')
    if not multi and info['bit'] and info['bit'] not in (b,):
        notes.append(f'ชื่อไฟล์บอกดอก {info["bit"]} แต่ใช้ {b}')
    if sh['nframes'] > 1:
        notes.append(f'แผ่นนี้คือแผ่นเศษ {sh["nframes"]} แผ่นต่อกัน ทำเป็นงานเดียว ขนาด {sh["W"]:g}×{sh["H"]:g} (มุมซ้ายล่างของแผ่นล่างสุด = 0,0)')
    feats, warn = cam.classify(sh['items'])
    jobs = (['R45'] if feats['R45'] else []) + [b]
    if not multi and info['r45'] and not feats['R45']:
        notes.append('ชื่อไฟล์มี R45 แต่ในแบบไม่มีเส้น R45 (สีแดง) — ทำแค่ไฟล์ดอกตัด')
    no = info['no'] if not multi else str(sh['index'])
    inf = dict(info, no=no)
    files = []
    for idx, job in enumerate(jobs):
        TP, w2, tool = cam.build_job(feats, job, t)
        txt, meta, moves = cam.write_tap(TP, tool)
        res = check.check(sh['items'], txt, sh['W'], sh['H'], t, job, tool['dia'], tool['pass_depth'],
                          tab_thick=cam.TAB_THICK, pocket_depth=cam.POCKET_DEPTH)
        name = out_name(inf, w, job, len(jobs), idx)
        files.append(dict(name=name + '.tap', job=job, tap=txt, ok=not res['errors'], errors=res['errors'],
                          notes=res['notes'], warn=[x for x in warn + w2 if not x.startswith('micro')],
                          dropped=sum(1 for x in warn if x.startswith('micro')),
                          toolpaths=[dict(name=m['name'], kind=m['kind'], n=m['n'], levels=m['levels']) for m in meta],
                          kinds=res.get('kinds', {}), lines=txt.count('\n'),
                          preview=preview_data(sh['items'], TP, meta, moves, tool, sh['W'], sh['H'], t, sh['frames'])))
    return dict(index=sh['index'], W=sh['W'], H=sh['H'], wood=w, thick=t, bit=b, body=sh['body_rgb'], kinds=sh['kinds'],
                notes=notes, files=files)

def run(data, fname, opts=None):
    """opts: {sheet_index: dict(wood, bit, thick)} -> dict(info, sheets=[...])"""
    opts = opts or {}
    info = parse_name(fname)
    S = [s for s in eps.sheets(bytes(data))]
    multi = len(S) > 1
    out = []
    for sh in S:
        if sh.get('empty'):
            out.append(dict(index=sh['index'], W=sh['W'], H=sh['H'], empty=True, notes=sh['notes'], files=[])); continue
        o = opts.get(str(sh['index'])) or opts.get(sh['index']) or {}
        out.append(run_sheet(sh, info, multi, o.get('wood'), o.get('bit'), o.get('thick')))
    return dict(info=info, multi=multi, sheets=out)

_STATE = {}

def open_eps(data, fname):
    """step 1 (fast): parse the EPS and list the sheets. JSON for the app."""
    try:
        info = parse_name(fname)
        S = eps.sheets(bytes(data))
        _STATE.clear(); _STATE.update(info=info, sheets=S, multi=len(S) > 1)
        out = []
        for sh in S:
            w = (None if len(S) > 1 else info['wood']) or sh['wood']
            t = WOODS.get(w, sh['thick']) if w else None
            out.append(dict(index=sh['index'], W=sh['W'], H=sh['H'], nframes=sh['nframes'], empty=sh.get('empty', False),
                            wood=w, thick=t, bit=bit_for(t) if t else None, body=sh['body_rgb'], kinds=sh['kinds'],
                            notes=sh['notes']))
        return json.dumps(dict(ok=True, info=info, multi=len(S) > 1, sheets=out), ensure_ascii=False)
    except ValueError as e:
        return json.dumps(dict(ok=False, error=str(e)), ensure_ascii=False)

def make(index, opts_json='{}'):
    """step 2 (slow): toolpaths + check for one sheet of the opened EPS"""
    try:
        o = json.loads(opts_json or '{}')
        sh = _STATE['sheets'][int(index) - 1]
        r = run_sheet(sh, _STATE['info'], _STATE['multi'], o.get('wood'), o.get('bit'), o.get('thick'))
        return json.dumps(dict(ok=True, **r), ensure_ascii=False, separators=(',', ':'))
    except ValueError as e:
        return json.dumps(dict(ok=False, error=str(e)), ensure_ascii=False)

def run_json(data, fname, opts_json='{}'):
    try:
        return json.dumps(dict(ok=True, **run(data, fname, json.loads(opts_json or '{}'))), ensure_ascii=False, separators=(',', ':'))
    except ValueError as e:
        return json.dumps(dict(ok=False, error=str(e)), ensure_ascii=False)
