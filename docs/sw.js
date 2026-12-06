const CACHE = 'racefinder-v6';
const ASSETS = [
  './',
  'index.html',
  'races.json',
  'styles.css?v=distances-1',
  'app.js?v=distances-1',
  'hero.png',
  'manifest.webmanifest',
  'icon-192.png',
  'icon-512.png',
  'favicon-32.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(ASSETS)));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith('racefinder-') && key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin
      || !url.href.startsWith(self.registration.scope)) return;

  // Pagine e catalogo: prima la rete (contenuti freschi), poi la copia in cache.
  if (request.mode === 'navigate' || url.pathname.endsWith('/races.json')) {
    event.respondWith(
      fetch(request)
        .then(async (response) => {
          if (!response.ok) return (await caches.match(request)) ?? response;
          const copy = response.clone();
          try {
            const cache = await caches.open(CACHE);
            await cache.put(request, copy);
          } catch { /* The network response is still usable. */ }
          return response;
        })
        .catch(async () => (await caches.match(request)) ?? Response.error())
    );
    return;
  }

  // Il resto: prima la cache (veloce e offline), poi la rete.
  event.respondWith(
    caches.match(request).then((cached) => cached || fetch(request).then((response) => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    }))
  );
});
