// Pi Calendar's service worker: the small background script that lets the
// phone show notifications from the Pi even when the app is closed.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

// A notification arrived from the Pi: show it.
self.addEventListener("push", (event) => {
  const data = event.data ? event.data.json() : {};
  event.waitUntil(self.registration.showNotification(data.title || "Pi Calendar", {
    body: data.message || "",
    icon: "/icon.png",
    badge: "/icon.png",
    tag: data.key,                       // the same alert twice replaces, not stacks
    requireInteraction: !!data.important,
    data: { url: "/#today" },
  }));
});

// Tapping a notification opens the app (or brings it forward) on Today.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const win of windows) {
      if ("focus" in win) {
        await win.focus();
        return win.navigate ? win.navigate(event.notification.data.url) : undefined;
      }
    }
    return self.clients.openWindow(event.notification.data.url);
  })());
});
