// Placar › Casos para estudo (dono, 12/12): leads que a conferência marcou "Não tem direito". A IA levou até o
// contrato um caso que o escritório descartou; aqui eles ficam juntos para estudar depois e melhorar a IA (prompt, base,
// perguntas). Cada caso: conversa inteira, motivo de quem marcou e "Estudado" (sai dos pendentes, dá para reabrir).
// Backend: GET /api/admin/equipe-ia/estudo e POST /api/admin/equipe-ia/estudo/{id_lead} (app/gestao/rotas_equipe_ia.py).
import { useRef, useState } from "react";
import { BookOpenCheck, Check, MessagesSquare, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api, formatarTelefone } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Balao } from "@/components/dashboard/CartaoEquipeIA";
import { useConversaAoVivo, useRolagemDaConversa } from "@/components/dashboard/conversaAoVivo";
import "@/components/dashboard/inicioNovo.css";

interface Caso {
  id: string; nome: string | null; escritorio: string; agente: string | null; telefone: string | null;
  marcado_em: string; motivo: string | null; quem: string | null; estudado: boolean;
}

const quando = (iso: string) => new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

export function CasosEstudo({ escritorio }: { escritorio: string | null }) {
  const { dados, recarregar } = useCarregar<{ casos: Caso[]; a_estudar: number }>(
    `/admin/equipe-ia/estudo${escritorio ? `?escritorio=${escritorio}` : ""}`, [escritorio], { guardar: false });
  const [aba, setAba] = useState<"pendentes" | "estudados">("pendentes");
  const [aberto, setAberto] = useState<Caso | null>(null);
  const [salvando, setSalvando] = useState(false);
  if (!dados) return null;
  const lista = dados.casos.filter((c) => (aba === "pendentes" ? !c.estudado : c.estudado));

  const marcar = async (c: Caso, estudado: boolean) => {
    setSalvando(true);
    try {
      await api(`/admin/equipe-ia/estudo/${c.id}`, { metodo: "POST", corpo: { estudado } });
      toast.success(estudado ? "Caso marcado como estudado." : "Caso reaberto.");
      setAberto(null);
      await recarregar();
    } catch (e) {
      toast.error(`Não deu para salvar: ${(e as Error).message}`);
    } finally { setSalvando(false); }
  };

  return (
    <section className="lc-ini-cartao lc-estudo">
      <div className="lc-estudo__topo">
        <span className="lc-estudo__ic"><BookOpenCheck size={18} /></span>
        <div>
          <h3>Casos para estudo <span className="lc-estudo__n">{dados.a_estudar}</span></h3>
          <p className="lc-ini-cartao__sub">Leads marcados "Não tem direito" na conferência: a IA levou até o contrato um caso que o escritório descartou. Estude cada um para melhorar a IA.</p>
        </div>
      </div>
      <div className="lc-eq-seg" role="tablist">
        <button type="button" role="tab" aria-selected={aba === "pendentes"} className={aba === "pendentes" ? "on" : ""} onClick={() => setAba("pendentes")}>
          A estudar ({dados.a_estudar})</button>
        <button type="button" role="tab" aria-selected={aba === "estudados"} className={aba === "estudados" ? "on" : ""} onClick={() => setAba("estudados")}>
          Estudados ({dados.casos.length - dados.a_estudar})</button>
      </div>
      {lista.length === 0 ? (
        <p className="lc-ini-cartao__sub">{aba === "pendentes" ? "Nenhum caso esperando estudo. Quando alguém marcar \"Não tem direito\", ele aparece aqui." : "Nenhum caso estudado ainda."}</p>
      ) : (
        <ul className="lc-conf-lista">
          {lista.map((c) => (
            <li key={c.id} className="lc-conf-item">
              <span className="lc-conf-av" aria-hidden>{(c.nome || "?").trim().charAt(0).toUpperCase()}</span>
              <div className="lc-conf-meio">
                <div className="lc-conf-linha1">
                  <button type="button" className="lc-conf-nome" onClick={() => setAberto(c)}>{c.nome || "Lead sem nome"}</button>
                  <span className={`lc-conf-st ${c.estudado ? "is-ok" : "is-nao"}`}>{c.estudado ? "Estudado" : "Sem direito"}</span>
                </div>
                <div className="lc-conf-linha2">
                  <span className="lc-conf-onde">{[c.escritorio, c.agente].filter(Boolean).join(" · ")}</span>
                  <span>marcado em <b>{quando(c.marcado_em)}</b>{c.quem ? ` por ${c.quem}` : ""}</span>
                </div>
                <p className="lc-estudo__motivo">{c.motivo ? `“${c.motivo}”` : "Sem motivo escrito."}</p>
              </div>
              <button type="button" className="lc-conf-abrir" onClick={() => setAberto(c)}><MessagesSquare size={14} />Ver conversa</button>
            </li>
          ))}
        </ul>
      )}
      {aberto && <ConversaDoCaso caso={aberto} salvando={salvando} aoFechar={() => setAberto(null)} aoMarcar={(v) => void marcar(aberto, v)} />}
    </section>
  );
}

function ConversaDoCaso({ caso, salvando, aoFechar, aoMarcar }: { caso: Caso; salvando: boolean; aoFechar: () => void; aoMarcar: (estudado: boolean) => void }) {
  const { mensagens, erro } = useConversaAoVivo(caso.id);
  const caixa = useRef<HTMLDivElement>(null);
  const aoRolar = useRolagemDaConversa(caixa, mensagens, () => null);
  return (
    <Dialog open onOpenChange={(a) => { if (!a) aoFechar(); }}>
      <DialogContent className="lc-eq-dialogo max-w-3xl w-[calc(100vw-24px)] p-0 gap-0 overflow-hidden">
        <div className="lc-eq-dialogo__topo">
          <span className="lc-conf-av" aria-hidden>{(caso.nome || "?").trim().charAt(0).toUpperCase()}</span>
          <div style={{ minWidth: 0 }}>
            <DialogTitle className="lc-eq-dialogo__nome">{caso.nome || "Lead sem nome"}</DialogTitle>
            <p className="lc-eq-dialogo__sub">{[caso.escritorio, caso.agente, caso.telefone && formatarTelefone(caso.telefone)].filter(Boolean).join(" · ")}</p>
            <p className="lc-estudo__motivo" style={{ marginTop: 6 }}><b>Motivo:</b> {caso.motivo || "sem motivo escrito"}{caso.quem ? ` (${caso.quem})` : ""}</p>
          </div>
        </div>
        <div className="lc-equipe-chat lc-eq-chat" role="log" aria-label="Conversa do lead" ref={caixa} onScroll={aoRolar}>
          {erro && !mensagens && <p className="lc-eq-chat__vazio">{erro}</p>}
          {!mensagens && !erro && <p className="lc-eq-chat__vazio">Carregando a conversa…</p>}
          {mensagens?.map((m, i) => <div key={i} data-i={i}><Balao m={m} /></div>)}
        </div>
        <div className="lc-eq-dialogo__rodape">
          <span className="lc-eq-dialogo__pergunta">Onde a IA deveria ter percebido que o lead não tinha direito?</span>
          <div className="lc-eq-dialogo__botoes">
            {caso.estudado
              ? <button type="button" className="lc-eq-bt" disabled={salvando} onClick={() => aoMarcar(false)}><RotateCcw size={15} /> Reabrir</button>
              : <button type="button" className="lc-eq-bt is-sim" disabled={salvando} onClick={() => aoMarcar(true)}><Check size={15} /> Marcar como estudado</button>}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
