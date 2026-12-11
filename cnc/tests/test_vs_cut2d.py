"""compare PPP.CNC output with the user's Cut2D .tap files (contour by contour)"""
import sys, numpy as np
sys.path.append('/home/claude/gc')
import app, cmp_cut2d
from shapely.geometry import LineString
def compare(ref, ours, shift=(0, 0), tol=0.06):
    A = cmp_cut2d.cuts(ref); B = [(z, P + shift) for z, P in cmp_cut2d.cuts(ours)]
    used = set(); un = []; worst = 0
    for z, P in A:
        best = None
        for j, (zb, Q) in enumerate(B):
            if zb != z or j in used or np.linalg.norm(P.min(0) - Q.min(0)) > 5: continue
            d = LineString(P).hausdorff_distance(LineString(Q)) if len(P) > 1 and len(Q) > 1 else np.linalg.norm(P.mean(0) - Q.mean(0))
            if best is None or d < best[0]: best = (d, j)
            if d < 1e-3: break
        if best and best[0] < tol: used.add(best[1]); worst = max(worst, best[0])
        else: un.append((z, tuple(np.round(P.mean(0), 1)), len(P), best and round(best[0], 3)))
    extra = [(B[j][0], tuple(np.round(B[j][1].mean(0), 1))) for j in range(len(B)) if j not in used]
    return len(A), len(B), un, extra, worst
if __name__ == '__main__':
    D = '/mnt/user-data/uploads/Desktop/Console F9 ใหม่/'
    R = app.run(open(D + 'CF9N_ALL_SRC.eps', 'rb').read(), 'CF9N_ALL_SRC.eps')
    pairs = {('1', 0): '1. CF9N MDF6 2.5MM', ('2', 0): '2.1 CF9N MDF6 R45', ('2', 1): '2.2 CF9N MDF6 2.5MM',
             ('3', 0): '3.1 CF9N PLY9 R45', ('3', 1): '3.2 CF9N PLY9 3MM'}
    for sh in R['sheets']:
        print('sheet', sh['index'], sh['wood'], sh['thick'], sh['bit'], sh['notes'])
        for k, F in enumerate(sh['files']):
            open('/tmp/' + F['name'], 'w', newline='').write(F['tap'])
            ref = pairs.get((str(sh['index']), k))
            print('  ', F['name'], 'check', 'OK' if F['ok'] else F['errors'][:5], F['kinds'], F['warn'][:3])
            if ref:
                nA, nB, un, extra, worst = compare(D + 'CUT2D_CF9N/' + ref + '.tap', '/tmp/' + F['name'])
                print('      vs Cut2D', ref, ': cut2d', nA, 'ours', nB, 'unmatched', len(un), un[:6], 'extra', extra[:6], 'worst', round(worst, 4))
