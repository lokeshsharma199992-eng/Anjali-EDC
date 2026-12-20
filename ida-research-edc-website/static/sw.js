const CACHE='ida-edc-shell-v3-participant-management';
const SHELL=['/','/static/index.html','/static/styles.css','/static/app.js','/static/logo.svg','/static/manifest.webmanifest'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL.map(url=>new Request(url,{cache:'reload'})))).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
 const u=new URL(e.request.url);
 if(u.origin===location.origin && SHELL.includes(u.pathname)) e.respondWith(caches.match(e.request).then(hit=>hit||fetch(e.request)));
 // API responses and any patient data are deliberately network-only; they are not cached offline.
});
