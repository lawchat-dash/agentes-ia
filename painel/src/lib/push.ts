/*
 * Notificações no celular (27/12, pedido do dono). O servidor é app/push_celular.py e quem mostra é o sistema (iPhone) ou
 * o public/sw.js (Android). Regras:
 *  - a permissão só é pedida a partir de um toque (a Apple exige), em Mais > Notificações;
 *  - o aparelho é de quem está logado: ao sair ele é apagado, e ao entrar outra pessoa o antigo deixa de receber.
 */
import { api, enviar } from "../api";
import { eIPhone } from "./celular";

export interface OpcoesDeAviso {
  disponivel: boolean; chave?: string; grupos?: { codigo: string; nome: string; descricao: string }[]; escolhidos?: string[];
  contas?: string[] | null; opcoes_contas?: { id: string; nome: string }[] | null;
}
const CAMINHO = "/notificacoes-celular";
const LIGADO_POR = "agentesia_push_de";                        // id de quem ligou neste aparelho

export const daParaNotificar = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

const bytes = (b64: string) => {
  const cru = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(cru, (c) => c.charCodeAt(0));
};
const texto = (dados: ArrayBuffer | null) => (dados ? btoa(String.fromCharCode(...new Uint8Array(dados))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "") : "");
const guardar = (id: string | null) => { try { if (id) localStorage.setItem(LIGADO_POR, id); else localStorage.removeItem(LIGADO_POR); } catch { /* sem armazenamento */ } };
const ligadoPor = () => { try { return localStorage.getItem(LIGADO_POR); } catch { return null; } };

const registro = async () => {
  await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
  return navigator.serviceWorker.ready;
};
const inscricaoAtual = async () => (await (await navigator.serviceWorker.getRegistration("/"))?.pushManager.getSubscription()) ?? null;

async function inscrever(chave: string, idUsuario: string) {
  const r = await registro();
  let inscricao = await r.pushManager.getSubscription();
  // inscrição feita com outra chave do servidor não serve mais
  if (inscricao && texto(inscricao.options.applicationServerKey) !== chave) { await inscricao.unsubscribe(); inscricao = null; }
  inscricao ??= await r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(chave) });
  await enviar(`${CAMINHO}/ligar`, { endereco: inscricao.endpoint, chave: texto(inscricao.getKey("p256dh")), segredo: texto(inscricao.getKey("auth")),
    aparelho: eIPhone() ? "iPhone" : /Android/.test(navigator.userAgent) ? "Android" : "Computador" });
  guardar(idUsuario);
}

export const notificacoesLigadas = async (): Promise<boolean> =>
  daParaNotificar() && Notification.permission === "granted" && Boolean(await inscricaoAtual());

/** Chamar direto do toque. "negado" = a pessoa (ou o celular) bloqueou. */
export async function ligarNotificacoes(chave: string, idUsuario: string): Promise<"ligado" | "negado"> {
  if ((await Notification.requestPermission()) !== "granted") return "negado";
  await inscrever(chave, idUsuario);
  return "ligado";
}

export async function desligarNotificacoes() {
  if (!daParaNotificar()) return;
  guardar(null);
  const inscricao = await inscricaoAtual();
  if (!inscricao) return;
  await enviar(`${CAMINHO}/desligar`, { endereco: inscricao.endpoint }).catch(() => undefined);
  await inscricao.unsubscribe().catch(() => undefined);
}

/** Ao sair do painel: não deixa a pessoa esperando se a internet estiver ruim. */
export const desligarAoSair = () => Promise.race([desligarNotificacoes().catch(() => undefined), new Promise((r) => window.setTimeout(r, 2500))]);

export async function testarNotificacao() {
  const inscricao = await inscricaoAtual();
  if (!inscricao) throw new Error("Este celular não está mais ligado. Ligue de novo.");
  await enviar(`${CAMINHO}/testar`, { endereco: inscricao.endpoint });
}

/** A cada entrada no painel: o celular ainda é desta pessoa? E se o iPhone derrubou a inscrição sozinho, refaz. */
export async function conferirNotificacoes(idUsuario: string) {
  if (!daParaNotificar() || Notification.permission !== "granted") return;
  const inscricao = await inscricaoAtual();
  if (inscricao) {
    const { ligado } = await enviar<{ ligado: boolean }>(`${CAMINHO}/conferir`, { endereco: inscricao.endpoint });
    if (ligado) return;
    if (ligadoPor() !== idUsuario) { guardar(null); await inscricao.unsubscribe(); return; }
  }
  if (ligadoPor() !== idUsuario) return;
  const o = await api<OpcoesDeAviso>(CAMINHO);
  if (o.disponivel && o.chave) await inscrever(o.chave, idUsuario);
}
