// As conversas aparecem na hora do clique (dono, 28/12). A tela da plataforma leva alguns segundos para abrir; o navegador
// guarda as últimas mensagens dos primeiros leads de cada aba e mostra na hora (ConversaAbrindo.tsx), enquanto a conversa abre
// por trás. Só em memória: some ao fechar a aba ou trocar de conta. Abrir as telas de verdade por antecipação não serve: a
// plataforma marcaria as mensagens como lidas sem ninguém ter lido.
import { enviar } from "../api";

export interface MensagemPronta { autor: "lead" | "ia" | "humano"; texto: string; em: string | null }
export interface ConversaPronta { sessao: string | null; mensagens: MensagemPronta[]; ate: string }
interface Pedida { id: string; ultima_em?: string | null }

const POR_VEZ = 15;          // o servidor aceita até 15 por pedido
const MAXIMO = 250;
const FOLGA_MS = 400;        // entre um pedido e outro, para não disputar com o que está na tela

const guardadas = new Map<string, ConversaPronta>();
let conta: string | null = null;
let espera: Pedida[] = [];
let andando = false;
const ouvintes = new Set<() => void>();
export const assinarProntas = (f: () => void) => { ouvintes.add(f); return () => { ouvintes.delete(f); }; };

export const conversaPronta = (escritorio: string | null, id: string): ConversaPronta | null =>
  (escritorio === conta ? guardadas.get(id) ?? null : null);

async function buscar(lote: Pedida[]) {
  const daConta = conta;
  const r = await enviar<{ conversas: Record<string, Omit<ConversaPronta, "ate">> }>("/supervisao/conversas", { ids: lote.map((l) => l.id) });
  if (daConta !== conta) return;                               // trocou de conta no meio: não é desta
  for (const l of lote) {
    const c = r.conversas[l.id];
    if (!c) continue;
    const ultima = c.mensagens[c.mensagens.length - 1]?.em ?? "";
    guardadas.delete(l.id);                                    // volta para o fim: sai primeiro quem foi lido há mais tempo
    guardadas.set(l.id, { ...c, ate: ultima > (l.ultima_em ?? "") ? ultima : l.ultima_em ?? "" });
  }
  for (const velha of guardadas.keys()) { if (guardadas.size <= MAXIMO) break; guardadas.delete(velha); }
  ouvintes.forEach((f) => f());
}

function daConta(escritorio: string | null) {
  if (conta === escritorio) return;
  conta = escritorio;
  espera = [];
  guardadas.clear();
}

/** Guarda as conversas destes leads, 15 por vez. Quem já está guardado e não teve mensagem nova não é lido de novo. */
export function prepararConversas(escritorio: string | null, leads: Pedida[]) {
  daConta(escritorio);
  for (const l of leads) {
    const g = guardadas.get(l.id);
    if (g && (l.ultima_em ?? "") <= g.ate) continue;
    if (!espera.some((e) => e.id === l.id)) espera.push(l);
  }
  if (andando || !espera.length) return;
  andando = true;
  void (async () => {
    while (espera.length) {
      try { await buscar(espera.splice(0, POR_VEZ)); } catch { espera = []; }      // sem conexão: a próxima atualização da lista pede de novo
      await new Promise((r) => window.setTimeout(r, FOLGA_MS));
    }
    andando = false;
  })();
}

/** Esta, agora (a pessoa clicou em quem ainda não estava guardado). */
export async function buscarConversa(escritorio: string | null, id: string): Promise<ConversaPronta | null> {
  daConta(escritorio);
  if (!guardadas.has(id)) { try { await buscar([{ id }]); } catch { /* abre do mesmo jeito, sem as mensagens */ } }
  return conversaPronta(escritorio, id);
}
