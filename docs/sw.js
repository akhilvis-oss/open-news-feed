// Offline support: app shell cached; news always tried fresh first.
const C='news-v1',SHELL=['./','manifest.json','icon-192.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(C).then(c=>c.addAll(SHELL)));self.skipWaiting()});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==C).map(x=>caches.delete(x)))));self.clients.claim()});
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(u.origin!==location.origin||e.request.method!=='GET'||u.pathname.startsWith('/api/'))return;
  e.respondWith(fetch(e.request).then(r=>{if(r.ok&&r.type==='basic'){const cp=r.clone();caches.open(C).then(c=>c.put(u.pathname.endsWith('feed.json')?'feed.json':e.request,cp))}return r})
    .catch(()=>u.pathname.endsWith('feed.json')
      ? (self.navigator.onLine ? Response.error() : caches.match('feed.json'))  // online failure = sign-in expired, let the page say so
      : caches.match(e.request)));
});
