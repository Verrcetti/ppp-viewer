// PPP Viewer offline cache. Bump VER on every release (matches APP_VER in index.html).
const VER='ppp-viewer-v1.2';
const FILES=["./", "./fonts/ibm-plex-sans-thai-latin-400-normal.woff2", "./fonts/ibm-plex-sans-thai-latin-500-normal.woff2", "./fonts/ibm-plex-sans-thai-latin-600-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-400-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-500-normal.woff2", "./fonts/ibm-plex-sans-thai-thai-600-normal.woff2", "./icons/icon-180.png", "./icons/icon-192.png", "./icons/icon-512.png", "./index.html", "./manifest.webmanifest", "./vendor/OrbitControls.js", "./vendor/clipper.js", "./vendor/occt-import-js.js", "./vendor/occt-import-js.wasm", "./vendor/three.min.js"];
self.addEventListener('install',e=>{e.waitUntil(caches.open(VER).then(c=>c.addAll(FILES)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(n=>n!==VER).map(n=>caches.delete(n)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{const r=e.request;if(r.method!=='GET')return;const u=new URL(r.url);if(u.origin!==location.origin)return;
 if(r.mode==='navigate'){e.respondWith(fetch(r).then(res=>{const c=res.clone();caches.open(VER).then(x=>x.put('./',c));return res}).catch(()=>caches.match('./')));return}
 e.respondWith(caches.match(r,{ignoreSearch:true}).then(m=>m||fetch(r)))});
