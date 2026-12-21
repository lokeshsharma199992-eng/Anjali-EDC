// Keep the installable PWA, but never serve outdated application code or clinical
// responses from a service-worker cache. The app requires a live connection.
self.addEventListener('install', e => e.waitUntil(self.skipWaiting()));
self.addEventListener('activate', e => e.waitUntil(
    caches.keys().then(keys => Promise.all(
        keys.filter(key => key.startsWith('ida-edc-shell-')).map(key => caches.delete(key))
    )).then(() => self.clients.claim())
));
// No fetch handler: all requests use the network and normal HTTP cache policy.
