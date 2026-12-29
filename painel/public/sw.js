/*
 * O aplicativo do celular por trás da tela:
 *  - guarda no aparelho os ARQUIVOS do painel (telas, letras e ícones), para abrir na hora. Nunca guarda dado: nada de /api,
 *    conversa, áudio ou documento (o que a tela mostra ao reabrir é de cachePersistente.ts, que apaga tudo ao sair);
 *  - mostra as notificações no Android. No iPhone quem mostra é o próprio sistema, pelo mesmo texto.
 */
const GUARDADO = "painel-arquivos-1";
const ESPERA_DA_PAGINA_MS = 1500;      // a página é sempre conferida no servidor; internet ruim: abre a última guardada
const MAXIMO = 450;                    // cada versão tem uns 150 arquivos; passou disso, saem os mais antigos

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const nome of await caches.keys()) if (nome.startsWith("painel-") && nome !== GUARDADO) await caches.delete(nome);
  await self.clients.claim();
})()));

const eHtml = (r) => (r.headers.get("content-type") || "").includes("text/html");

/** O nome do arquivo muda quando o conteúdo muda: o guardado vale para sempre. */
async function doAparelho(pedido) {
  const g = await caches.open(GUARDADO);
  const tem = await g.match(pedido);
  if (tem) return tem;
  const r = await fetch(pedido);
  if (r.status === 200 && !eHtml(r)) await g.put(pedido, r.clone()).then(() => podar(g)).catch(() => undefined);
  return r;
}

async function podar(g) {
  const todos = await g.keys();
  for (const velho of todos.slice(0, Math.max(0, todos.length - MAXIMO))) await g.delete(velho);
}

/** Mostra o guardado e confere por trás (só a lista de letras do Google). */
async function guardadoEConfere(e) {
  const g = await caches.open(GUARDADO);
  const novo = fetch(e.request).then(async (r) => { if (r.ok || r.type === "opaque") await g.put(e.request, r.clone()); return r; });
  const tem = await g.match(e.request);
  if (!tem) return novo;
  e.waitUntil(novo.catch(() => undefined));
  return tem;
}

/** A página: a do servidor. Demorou ou o servidor está reiniciando: a última que abriu. */
async function pagina(e) {
  const g = await caches.open(GUARDADO);
  const servidor = fetch(e.request).then(async (r) => { if (r.status === 200 && eHtml(r)) await g.put("/", r.clone()); return r; });
  e.waitUntil(servidor.catch(() => undefined));
  const tem = await g.match("/");
  if (!tem) return servidor;
  const guardada = new Promise((ok) => setTimeout(() => ok(tem.clone()), ESPERA_DA_PAGINA_MS));
  return Promise.race([servidor.then((r) => (r.status >= 500 ? tem.clone() : r), () => tem.clone()), guardada]);
}

self.addEventListener("fetch", (e) => {
  const { request } = e;
  if (request.method !== "GET" || request.headers.has("range")) return;
  const url = new URL(request.url);
  if (url.origin === "https://fonts.gstatic.com") { e.respondWith(doAparelho(request)); return; }
  if (url.origin === "https://fonts.googleapis.com") { e.respondWith(guardadoEConfere(e)); return; }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/assets/") && !/\.(mp4|webm|mp3|ogg)$/.test(url.pathname)) { e.respondWith(doAparelho(request)); return; }
  // telas do painel (caminho sem extensão); arquivo, mídia e /api vão direto ao servidor
  if (request.mode === "navigate" && !/^\/(api|midia|webhooks?|saude)(\/|$)/.test(url.pathname) && !/\.[a-z0-9]+$/i.test(url.pathname)) e.respondWith(pagina(e));
});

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
