/*
 * Notificações do painel no celular. Só isso: não guarda página nem dado (por isso o aplicativo nunca fica em versão velha).
 * No iPhone quem mostra a notificação é o próprio sistema, pelo mesmo texto; este arquivo atende o Android.
 */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let n = {};
  try { n = e.data.json().notification || {}; } catch { /* sem texto: mostra o aviso genérico */ }
  e.waitUntil(self.registration.showNotification(n.title || "LawChat", {
    body: n.body || "Toque para abrir o painel", tag: n.tag, lang: "pt-BR", icon: "/icone-192.png", badge: "/icone-aviso.png",
    data: { abrir: n.navigate || "/atendimento" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const alvo = new URL(e.notification.data?.abrir || "/atendimento", self.location.origin);
  if (alvo.origin !== self.location.origin) return;
  e.waitUntil((async () => {
    const abertas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const aba of abertas) {
      try { const nova = await aba.navigate(alvo.href); return await (nova || aba).focus(); } catch { /* aba de fora do alcance: tenta a próxima */ }
    }
    return self.clients.openWindow(alvo.href);
  })());
});
