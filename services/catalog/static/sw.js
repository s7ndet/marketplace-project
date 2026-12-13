const V='om-v7',SHELL=['/products/ui'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(V).then(c=>c.add('/products/ui')).catch(()=>{}));self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(x=>caches.delete(x)))));self.clients.claim()});
self.addEventListener('fetch',e=>{const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname!=='/products/ui')return;
  e.respondWith(fetch(e.request).then(r=>{const c=r.clone();caches.open(V).then(x=>x.put('/products/ui',c));return r}).catch(()=>caches.match('/products/ui')))});
