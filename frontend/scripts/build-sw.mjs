// Only the public research demo may register this static-shell service worker.
import { readdir, readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
const files = (await readdir('dist/assets')).filter(x=>/\.(js|css|svg|woff2?)$/.test(x)).map(x=>'/assets/'+x);
const shell = ['/index.html', ...files];
const hash = createHash('sha256');
for (const name of shell) hash.update(await readFile('dist'+name));
const cache = 'trinetra-demo-shell-' + hash.digest('hex').slice(0,16);
await writeFile('dist/sw.js', `
const CACHE = ${JSON.stringify(cache)};
const SHELL = ${JSON.stringify(shell)};
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('trinetra-demo-shell-')&&k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== self.location.origin) return;
  if (e.request.mode === 'navigate' && (u.pathname === '/' || u.pathname === '/index.html')) {
    e.respondWith(fetch(e.request).catch(()=>caches.open(CACHE).then(c=>c.match('/index.html')))); return;
  }
  if (SHELL.includes(u.pathname) && u.pathname.startsWith('/assets/')) {
    e.respondWith(caches.open(CACHE).then(async c=>(await c.match(u.pathname))||fetch(e.request)));
  }
});
`);
