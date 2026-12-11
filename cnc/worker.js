/* PPP.CNC engine worker: Pyodide (Python in the browser) + numpy + shapely + our engine (engine/*.py).
   Everything is loaded from this site and cached offline by sw.js. */
importScripts('pyodide/pyodide.js');
let py = null, ready = null;
const ENGINE = ['eps.py', 'cam.py', 'check.py', 'app.py'];
function boot(v) {
  if (!ready) ready = (async () => {
    postMessage({ t: 'status', msg: 'กำลังโหลดเครื่องคำนวณ (Python)…' });
    py = await loadPyodide({ indexURL: new URL('pyodide/', location.href).href });
    postMessage({ t: 'status', msg: 'กำลังโหลด numpy + shapely…' });
    await py.loadPackage(['numpy', 'shapely']);
    py.FS.mkdirTree('/eng');
    for (const f of ENGINE) {
      const r = await fetch('engine/' + f + '?v=' + v);
      if (!r.ok) throw new Error('โหลด engine/' + f + ' ไม่ได้');
      py.FS.writeFile('/eng/' + f, await r.text());
    }
    py.runPython('import sys; sys.path.insert(0, "/eng"); import app');
    postMessage({ t: 'ready' });
  })();
  return ready;
}
onmessage = async (e) => {
  const m = e.data;
  try {
    await boot(m.v || '');
    if (m.t === 'open') {
      py.FS.writeFile('/in.eps', new Uint8Array(m.buf));
      py.globals.set('NAME', m.name);
      postMessage({ t: 'opened', id: m.id, res: JSON.parse(py.runPython('app.open_eps(open("/in.eps","rb").read(), NAME)')) });
    } else if (m.t === 'make') {
      py.globals.set('OPTS', JSON.stringify(m.opts || {}));
      const s = py.runPython(`app.make(${m.index | 0}, OPTS)`);
      postMessage({ t: 'made', id: m.id, index: m.index, res: JSON.parse(s) });
    }
  } catch (err) {
    postMessage({ t: 'error', id: m.id, msg: String(err && err.message || err) });
  }
};
