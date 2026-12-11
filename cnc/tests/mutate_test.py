"""mutation tests: break the generated G-code in known ways, the checker must catch every one"""
import re, eps, cam, check, app
D = '/mnt/user-data/uploads/Desktop/Console F9 ใหม่/'
S = eps.sheets(open(D + 'CF9N_ALL_SRC.eps', 'rb').read())
def gen(sh, job, t):
    feats, _ = cam.classify(sh['items']); TP, _, tool = cam.build_job(feats, job, t); return cam.write_tap(TP, tool)[0], tool
def chk(sh, txt, t, job, tool): return check.check(sh['items'], txt, sh['W'], sh['H'], t, job, tool['dia'], tool['pass_depth'])['errors']
cases = []
s1, s2, s3 = S
t1, tool1 = gen(s1, '2.5MM', 6.0)       # has purple+tabs, kerf, labels
t2, tool2 = gen(s2, '2.5MM', 6.0)       # has pocket
t3, tool3 = gen(s3, '3MM', 9.0)         # drills
r2, toolr = gen(s2, 'R45', 6.0)
L1 = t1.split('\r\n')
# 1 remove all tab lifts (Z-2.400 lines + the following plunge)
def no_tabs(txt):
    out = []; L = txt.split('\r\n'); i = 0
    while i < len(L):
        if L[i] == 'Z-2.400':
            i += 2                                   # drop lift + re-plunge; following cut keeps its G1..F1800
            continue
        out.append(L[i]); i += 1
    return '\r\n'.join(out)
cases.append(('tabs removed', s1, no_tabs(t1), 6.0, '2.5MM', tool1))
# 2 tab thicker (lift to -1.400)
cases.append(('tab height wrong', s1, t1.replace('\r\nZ-2.400\r\n', '\r\nZ-1.400\r\n'), 6.0, '2.5MM', tool1))
# 3 pocket deeper
cases.append(('pocket depth 1.8', s2, t2.replace('G1Z-1.300F200.0', 'G1Z-1.800F200.0'), 6.0, '2.5MM', tool2))
# 4 shift one pocket ring point outward
def shift_first_after(txt, key, dx):
    L = txt.split('\r\n'); i = L.index(key) + 1
    while 'X' not in L[i]: i += 1
    L[i] = re.sub(r'X(-?\d+\.\d+)', lambda m: f'X{float(m.group(1)) + dx:.3f}', L[i]); return '\r\n'.join(L)
cases.append(('pocket point pushed 8 mm (past the wall)', s2, shift_first_after(t2, 'G1Z-1.300F200.0', 8.0), 6.0, '2.5MM', tool2))
# 5 drop the pocket toolpath entirely
def drop_block(txt, depth):
    L = txt.split('\r\n'); out = []; skip = False
    for k, l in enumerate(L):
        if l == f'G1Z{depth}F200.0': skip = True; out.pop() if out and out[-1].startswith('G0X') else None; continue
        if skip and l.startswith('G0'): skip = False
        if not skip: out.append(l)
    clean = []
    for l in out:
        if clean and l == clean[-1] == 'G0Z6.000': continue
        clean.append(l)
    return '\r\n'.join(clean)
cases.append(('pocket missing', s2, drop_block(t2, '-1.300'), 6.0, '2.5MM', tool2))
# 6 kerf missing
cases.append(('kerf missing', s1, drop_block(t1, '-4.000'), 6.0, '2.5MM', tool1))
# 7 drill moved 0.5
L = t3.split('\r\n'); i = next(k for k, l in enumerate(L) if l == 'G1Z-9.400F200.0' and L[k + 1] == 'G0Z6.000')
m = re.match(r'G0X(-?\d+\.\d+)Y(-?\d+\.\d+)(.*)', L[i - 1]); L[i - 1] = f'G0X{float(m.group(1)) + 0.5:.3f}Y{m.group(2)}{m.group(3)}'
cases.append(('drill moved 0.5', s3, '\r\n'.join(L), 9.0, '3MM', tool3))
# 8 out of sheet: shift every X by -300
def shift_all(txt, dx):
    return re.sub(r'X(-?\d+\.\d+)', lambda m: f'X{float(m.group(1)) + dx:.3f}' if float(m.group(1)) != 0 else m.group(0), txt)
cases.append(('everything shifted 0.3 mm', s3, shift_all(t3, 0.3), 9.0, '3MM', tool3))
# 9 purple cut as inside of wrong depth
cases.append(('all -6.400 -> -6.000', s1, t1.replace('Z-6.400', 'Z-6.000'), 6.0, '2.5MM', tool1))
# 10 R45 depth
cases.append(('R45 depth 4.0', s2, r2.replace('Z-4.800', 'Z-4.000'), 6.0, 'R45', toolr))
# 11 LF endings
cases.append(('LF line endings', s3, t3.replace('\r\n', '\n'), 9.0, '3MM', tool3))
# 12 feed changed
cases.append(('feed 2400', s3, t3.replace('F1800.0', 'F2400.0'), 9.0, '3MM', tool3))
ok = True
for name, sh, txt, t, job, tool in cases:
    e = chk(sh, txt, t, job, tool)
    print(('CAUGHT ' if e else 'MISSED ') + name, '|', e[:2])
    ok &= bool(e)
base = [chk(s1, t1, 6.0, '2.5MM', tool1), chk(s2, t2, 6.0, '2.5MM', tool2), chk(s3, t3, 9.0, '3MM', tool3)]
print('originals clean:', [len(b) for b in base])
print('ALL MUTATIONS CAUGHT' if ok and not any(base) else 'PROBLEM')
