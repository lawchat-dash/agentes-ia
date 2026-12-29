/*
 * Celular: guarda os arquivos do painel no aparelho (public/sw.js), para o aplicativo abrir na hora também depois de o
 * iPhone fechá-lo por trás. Só arquivos; dado de tela nunca passa por aqui. No computador o navegador já guarda bem.
 */
import { estaNoCelular } from "./celular";

const GUARDADO = "painel-arquivos-1";        // o mesmo nome do public/sw.js

export function guardarArquivosNoAparelho() {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator) || !("caches" in window) || !estaNoCelular()) return;
  const comecar = () => window.setTimeout(async () => {
    try {
      await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
      await navigator.serviceWorker.ready;
      // Na 1ª vez os arquivos desta tela foram baixados antes de ele existir: entram agora (saem do cache do navegador).
      const g = await caches.open(GUARDADO);
      if (!(await g.match("/"))) await g.add("/");
      for (const { name } of performance.getEntriesByType("resource")) {
        const u = new URL(name);
        const serve = (u.origin === window.location.origin && /^\/assets\/.+\.(js|css|woff2?|png|svg|webp|jpg)$/.test(u.pathname)) || u.origin === "https://fonts.gstatic.com";
        if (serve && !(await g.match(name))) await g.add(name).catch(() => undefined);
      }
    } catch { /* navegação privada ou sem espaço: o painel funciona igual, só não guarda */ }
  }, 2500);                                  // depois da primeira tela, para não disputar a internet com ela
  if (document.readyState === "complete") comecar(); else window.addEventListener("load", comecar, { once: true });
}
