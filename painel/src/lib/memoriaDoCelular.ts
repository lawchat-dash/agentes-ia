/*
 * Celular: as telas da plataforma que abrem por trás pesam na memória, e um aparelho simples fecha o painel no meio.
 * Quando isso acontece a página recomeça sozinha sem ter avisado que ia sair: aí este aparelho passa 7 dias abrindo cada
 * tela só no toque.
 */
const ABRINDO = "agentesia_preabrindo";          // sessionStorage: fica quando o aparelho fecha a página à força
const SEM = "agentesia_sem_preabrir_ate";
const VIGIAR_MS = 60_000;

let pode: boolean | null = null;

export function podePreabrirNoCelular(): boolean {
  if (pode !== null) return pode;
  pode = true;
  try {
    if (sessionStorage.getItem(ABRINDO)) {
      sessionStorage.removeItem(ABRINDO);
      localStorage.setItem(SEM, String(Date.now() + 7 * 86_400_000));
    }
    if (Number(localStorage.getItem(SEM) || 0) > Date.now()) pode = false;
  } catch { /* sem armazenamento: segue abrindo */ }
  const rede = (navigator as { connection?: { saveData?: boolean; effectiveType?: string } }).connection;
  const memoria = (navigator as { deviceMemory?: number }).deviceMemory;
  if (rede?.saveData || /2g|3g/.test(rede?.effectiveType ?? "") || (memoria && memoria < 4)) pode = false;
  return pode;
}

let vigia = 0;
const limpar = () => { window.clearTimeout(vigia); try { sessionStorage.removeItem(ABRINDO); } catch { /* nada */ } };

/** Uma tela vai abrir por trás agora. Se em um minuto nada aconteceu (ou a pessoa saiu por conta própria), coube. */
export function preabrindoNoCelular() {
  limpar();
  try { sessionStorage.setItem(ABRINDO, "1"); } catch { return; }
  vigia = window.setTimeout(limpar, VIGIAR_MS);
  window.addEventListener("pagehide", limpar, { once: true });
  document.addEventListener("visibilitychange", () => { if (document.hidden) limpar(); }, { once: true });
}
