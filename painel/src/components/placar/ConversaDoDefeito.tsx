// Popup do defeito no Placar (dono, 11/12): clicar na mensagem do defeito abre a conversa do lead rolada até ela, com a
// mensagem destacada, para ver o contexto antes de marcar "Resolvido". A conversa se atualiza enquanto o popup está aberto.
import { useMemo, useRef } from "react";
import { Check, ExternalLink } from "lucide-react";
import { Link } from "react-router-dom";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Balao, type Mensagem } from "@/components/dashboard/CartaoEquipeIA";
import { useConversaAoVivo, useRolagemDaConversa } from "@/components/dashboard/conversaAoVivo";
import "@/components/dashboard/inicioNovo.css";

export interface ExemploDefeito { id_lead: string; escritorio: string; trecho: string; enviada_em?: string | null }

const normal = (t: string) => t.toLowerCase().replace(/\s+/g, " ").trim();

/** Índice da mensagem do defeito: a da IA no mesmo horário; senão a última da IA que contém o trecho. */
export function acharMensagem(mensagens: Mensagem[], ex: ExemploDefeito): number {
  if (ex.enviada_em) {
    const alvo = new Date(ex.enviada_em).getTime();
    const i = mensagens.findIndex((m) => m.enviada_em && Math.abs(new Date(m.enviada_em).getTime() - alvo) < 1500);
    if (i >= 0) return i;
  }
  const pedaco = normal(ex.trecho || "").slice(0, 60);
  if (!pedaco || pedaco === "(sem texto)") return -1;
  for (let i = mensagens.length - 1; i >= 0; i--) {
    if (normal(mensagens[i].texto || "").includes(pedaco)) return i;
  }
  return -1;
}

export function ConversaDoDefeito({ exemplo, defeito, aoFechar, aoResolver, ocupado }: {
  exemplo: ExemploDefeito; defeito: string; aoFechar: () => void; aoResolver?: () => Promise<void> | void; ocupado: boolean;
}) {
  const { mensagens, erro } = useConversaAoVivo(exemplo.id_lead);
  const caixa = useRef<HTMLDivElement>(null);
  const alvo = useMemo(() => (mensagens ? acharMensagem(mensagens, exemplo) : -1), [mensagens, exemplo]);
  // Rola até a mensagem do defeito na abertura; depois só acompanha as novas se quem lê estiver no fim.
  const aoRolar = useRolagemDaConversa(caixa, mensagens,
    () => (alvo >= 0 ? caixa.current?.querySelector<HTMLElement>(`[data-i="${alvo}"]`) ?? null : null));

  return (
    <Dialog open onOpenChange={(aberto) => { if (!aberto) aoFechar(); }}>
      <DialogContent className="lc-eq-dialogo max-w-3xl w-[calc(100vw-24px)] p-0 gap-0 overflow-hidden">
        <div className="lc-eq-dialogo__topo">
          <div style={{ minWidth: 0 }}>
            <DialogTitle className="lc-eq-dialogo__nome">{defeito}</DialogTitle>
            <p className="lc-eq-dialogo__sub">{exemplo.escritorio || "Conversa do lead"}{exemplo.trecho ? " · a mensagem está destacada" : ""} · atualiza sozinha</p>
          </div>
        </div>
        <div className="lc-equipe-chat lc-eq-chat" role="log" aria-label="Conversa do lead" ref={caixa} onScroll={aoRolar}>
          {erro && !mensagens && <p className="lc-eq-chat__vazio">{erro}</p>}
          {!mensagens && !erro && <p className="lc-eq-chat__vazio">Carregando a conversa…</p>}
          {mensagens && !mensagens.length && <p className="lc-eq-chat__vazio">Sem mensagens nesta conversa.</p>}
          {mensagens?.map((m, i) => (
            <div key={i} data-i={i} className={i === alvo ? "pl-def-alvo" : undefined}>
              {i === alvo && <div className="lc-equipe-chat__marco">mensagem com o erro</div>}
              <Balao m={m} />
            </div>
          ))}
          {mensagens && alvo < 0 && exemplo.trecho && <p className="lc-eq-chat__vazio">Não achei a mensagem exata nas últimas 150; o trecho foi: “{exemplo.trecho}”</p>}
        </div>
        <div className="lc-eq-dialogo__rodape">
          <Link to={`/admin/execucoes?busca=${exemplo.id_lead}`} className="btn sm ghost"><ExternalLink size={14} /> Execuções</Link>
          {aoResolver && <button className="btn sm" disabled={ocupado} onClick={async () => { await aoResolver(); aoFechar(); }} title="Já conferi e está corrigido">
            <Check size={14} /> Resolvido</button>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
