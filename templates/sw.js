{% load static %}// Only public files are cached. Business pages always need the network.
const NAME = "oms-shell-v2";
const SHELL = ["/offline/", "{% static 'pwa/offline.css' %}", "{% static 'pwa/icon-192.png' %}"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(NAME).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== NAME) await caches.delete(k);
  await self.clients.claim();
})()));
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  if (e.request.mode === "navigate")
    e.respondWith(fetch(e.request).catch(async () => (await caches.open(NAME)).match("/offline/")));
  else if (SHELL.includes(new URL(e.request.url).pathname))
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data.json(); } catch {}
  e.waitUntil(self.registration.showNotification(d.title || "GoGully OMS", { body: d.body || "", icon: "{% static 'pwa/icon-192.png' %}", data: { path: d.path } }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const path = /^\/[a-z]+\/$/.test(e.notification.data?.path || "") ? "/app" + e.notification.data.path : "/app/";
  e.waitUntil(self.clients.matchAll({ type: "window" }).then((w) => w.length ? w[0].focus().then((c) => c.navigate(path)) : self.clients.openWindow(path)));
});
