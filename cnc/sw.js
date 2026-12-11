// PPP.CNC moved to https://verrcetti.github.io/ppp-cnc/ — this worker removes the old offline copy and steps aside.
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(n=>/^ppp-cnc-v1\.[0-2]$/.test(n)).map(n=>caches.delete(n))))
 .then(()=>self.registration.unregister()).then(()=>self.clients.matchAll()).then(cs=>cs.forEach(c=>c.navigate(c.url))))});
