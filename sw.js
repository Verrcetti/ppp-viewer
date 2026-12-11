// PPP Viewer offline cache. Bump VER on every release (matches APP_VER in index.html).
const VER='ppp-viewer-v1.5';
const FILES=["./", "./fonts/ibm-plex-sans-thai-latin-400-normal.woff2", "./fonts/ibm-plex-sans-thai-latin-500-normal.woff2", "./fonts/ibm-plex-sans-thai-latin-600-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-400-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-500-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-600-normal.woff2", "./icons/icon-180.png", "./icons/icon-192.png", "./icons/icon-512.png", "./index.html", "./manifest.webmanifest", "./vendor/OrbitControls.js", "./vendor/clipper.js", "./vendor/occt-import-js.js", "./vendor/occt-import-js.wasm", "./vendor/three.min.js"];
// New versions wait until the user taps "อัปเดตเลย" (message 'skip').
// Pages from V 1.3 or older have no update button, and V 1.4 answered PPP.CNC (/cnc/) pages with the viewer: upgrade those automatically.
self.addEventListener('install',e=>{e.waitUntil(caches.open(VER).then(c=>c.addAll(FILES.map(u=>new Request(u,{cache:'reload'})))).then(()=>caches.keys()).then(k=>{if(k.some(n=>/^ppp-viewer-v1\.[0-4]$/.test(n)))return self.skipWaiting()}))});
self.addEventListener('message',e=>{if(e.data==='skip')self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(n=>n.startsWith('ppp-viewer-')&&n!==VER).map(n=>caches.delete(n)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{const r=e.request;if(r.method!=='GET')return;const u=new URL(r.url);if(u.origin!==location.origin)return;if(u.pathname.endsWith('/version.json'))return;if(u.pathname.includes('/cnc/'))return; // PPP.CNC has its own worker
 if(r.mode==='navigate'){e.respondWith(caches.open(VER).then(c=>c.match('./')).then(m=>m||fetch(r)));return}
 e.respondWith(caches.match(r,{ignoreSearch:true}).then(m=>m||fetch(r)))});
