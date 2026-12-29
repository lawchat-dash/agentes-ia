import { useEffect } from "react";
import { ChevronLeft, ChevronRight, Maximize2 } from "lucide-react";
import { abrirTelaCheia, sairDaTelaCheia, useDetalhes } from "@/lib/telaCheia";

/** A linha fina em cima da conversa em tela cheia (lib/telaCheia.ts). Amarela quando a equipe LawChat está na conta de um cliente. */
export function TopoDaConversa({ nome, conta }: { nome: string | null; conta: string | null }) {
  const { fazer, proxima, lista } = useDetalhes();
  const voltar = () => { sairDaTelaCheia(); if (nome) lista?.(); };
  useEffect(() => {                         // o voltar do Android sai da tela cheia, e não da aba
    const Vigia = (window as { CloseWatcher?: new () => { onclose: (() => void) | null; destroy: () => void } }).CloseWatcher;
    let vigia: { onclose: (() => void) | null; destroy: () => void } | null = null;
    try { if (Vigia) { vigia = new Vigia(); vigia.onclose = () => sairDaTelaCheia(); } } catch { /* navegador sem isso */ }
    return () => vigia?.destroy();
  }, []);
  const detalhe = [conta && `Conta de ${conta}`, nome && fazer].filter(Boolean).join(" · ");
  return (
    <div className={`cel-conversa${conta ? " na-conta" : ""}`}>
      <button type="button" className="cel-conversa-volta" onClick={voltar} aria-label={nome && lista ? "Voltar para a lista" : "Mostrar o menu"}><ChevronLeft aria-hidden /></button>
      <span className="cel-conversa-quem"><b>{nome ?? "Atendimento"}</b>{detalhe && <small>{detalhe}</small>}</span>
      {nome && proxima && <button type="button" className="cel-conversa-prox" onClick={proxima.abrir} aria-label={`Próxima: ${proxima.nome}`}>Próxima <ChevronRight size={16} aria-hidden /></button>}
    </div>
  );
}

export const BotaoAmpliar = () => (
  <button type="button" className="cel-topo-bt" onClick={() => abrirTelaCheia(null)} aria-label="Conversa em tela cheia"><Maximize2 aria-hidden /></button>
);
