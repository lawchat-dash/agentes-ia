/*
 * O aplicativo da tela inicial fica dias aberto por trás: sem isto, a pessoa seguia na versão velha do painel depois de um
 * deploy. Ao voltar para ele depois de um tempo fora, confere a página do servidor; se mudou, recarrega na hora (é o
 * momento em que ninguém está no meio de nada). Só no celular: no computador fica como sempre foi.
 */
import { estaNoCelular } from "./celular";

const FORA_MINIMO = 5 * 60_000;
const arquivoDeEntrada = (html: string) => /src="(\/assets\/[^"]+\.js)"/.exec(html)?.[1];

/** Tem algo escrito ou uma janela aberta: recarregar perderia o que a pessoa estava fazendo. */
function noMeioDeAlgo() {
  if (document.querySelector('[role="dialog"], [role="alertdialog"], .ov')) return true;
  return [...document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input:not([type=checkbox]):not([type=radio]):not([type=search]), textarea")]
    .some((c) => c.value !== c.defaultValue && c.offsetParent !== null);
}

export function acompanharVersaoNova() {
  const atual = document.querySelector<HTMLScriptElement>('script[type="module"][src^="/assets/"]')?.getAttribute("src");
  if (!atual) return;                   // painel em desenvolvimento
  let saiu = 0;
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState === "hidden") { saiu = Date.now(); return; }
    if (!saiu || Date.now() - saiu < FORA_MINIMO || !estaNoCelular()) return;
    saiu = 0;
    try {
      const r = await fetch("/", { cache: "no-store" });
      const novo = r.ok ? arquivoDeEntrada(await r.text()) : undefined;
      if (novo && novo !== atual && !noMeioDeAlgo()) window.location.reload();
    } catch { /* sem internet agora: confere na próxima volta */ }
  });
}
