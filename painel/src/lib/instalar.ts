/*
 * Colocar o painel na tela inicial do celular (27/12, pedido do dono).
 *  - Android: o Chrome avisa que dá para instalar (beforeinstallprompt); guardamos o convite e o botão abre a janela dele.
 *  - iPhone: não existe convite, só o caminho do menu Compartilhar. O botão mostra os passos.
 * O aviso do Chrome vem logo no começo, antes de a tela existir: por isso entrada.tsx chama prepararInstalacao().
 */
import { useSyncExternalStore } from "react";

interface Convite extends Event { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> }

let convite: Convite | null = null;
let instalado = false;
const ouvintes = new Set<() => void>();
const avisar = () => ouvintes.forEach((f) => f());

export function prepararInstalacao() {
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); convite = e as Convite; avisar(); });
  window.addEventListener("appinstalled", () => { convite = null; instalado = true; avisar(); });
}

const assinar = (f: () => void) => { ouvintes.add(f); return () => { ouvintes.delete(f); }; };
export const useAcabouDeInstalar = () => useSyncExternalStore(assinar, () => instalado);

/** Abre a janela de instalar do Android. false = o navegador não ofereceu: mostre os passos. */
export async function instalarDireto(): Promise<boolean> {
  if (!convite) return false;
  const c = convite;
  convite = null;                       // cada convite só vale uma vez
  await c.prompt();
  await c.userChoice.catch(() => undefined);
  avisar();
  return true;
}
