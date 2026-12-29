/*
 * Celular, aba Atendimento: a conversa ocupa a tela toda (dono, 29/12), como num aplicativo de mensagens. Some a barra de
 * baixo, as abas da supervisão e o cartão "Você abriu…"; no lugar fica uma linha fina com voltar, quem é e a próxima.
 *  - liga sozinho ao abrir uma conversa pelas listas do painel; tocando direto na lista da plataforma o painel não fica
 *    sabendo (é outro site dentro do quadro), por isso existe também o botão de ampliar;
 *  - a supervisão conta o que fazer e quem é a próxima por `detalharConversa`.
 */
import { useSyncExternalStore } from "react";

export interface Detalhes { fazer?: string; proxima?: { nome: string; abrir: () => void }; lista?: () => void }
interface Cheia { nome: string | null; id: string | null }

let cheia: Cheia | null = null;
let detalhes: Detalhes = {};
const ouvintes = new Set<() => void>();
const avisar = () => ouvintes.forEach((f) => f());
const assinar = (f: () => void) => { ouvintes.add(f); return () => { ouvintes.delete(f); }; };

export function abrirTelaCheia(nome: string | null, id: string | null = null) { cheia = { nome, id }; avisar(); }
export function sairDaTelaCheia() { if (cheia) { cheia = null; avisar(); } }
export function detalharConversa(d: Detalhes) { detalhes = d; avisar(); }
export const useTelaCheia = () => useSyncExternalStore(assinar, () => cheia);
export const useDetalhes = () => useSyncExternalStore(assinar, () => detalhes);
