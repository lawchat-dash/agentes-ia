// Lista por trás do cartão "Contratos assinados" do Placar (dono, 11/12): os mesmos filtros do Placar e a mesma regra
// do número (GET /api/admin/placar/contratos). Cada linha: lead, quando assinou, por que conta e, se a equipe entrou,
// em que etapa o humano assumiu; "Ver conversa" abre a mesma janela da Equipe × IA (dá para marcar "Não assinou").
import { useState } from "react";
import { MessagesSquare } from "lucide-react";
import { toast } from "sonner";
import { api } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Conversa, type LeadConferir, type Marca } from "@/components/dashboard/CartaoEquipeIA";
import "@/components/dashboard/inicioNovo.css";

interface Contrato {
  id: string; nome: string | null; escritorio: string | null; produto: string | null; assinado_em: string | null;
  motivo: "contrato_ia" | "conferido" | "card_equipe" | "conversa" | "card"; equipe_em: string | null;
  etapa_na_entrada: string | null;
  /** 18/12: o lead entrou no período (false = lead de antes que assinou agora) */
  novo_no_periodo?: boolean;
}

const MOTIVOS: Record<Contrato["motivo"], [string, LeadConferir["contou_por"]]> = {
  contrato_ia: ["Assinado na ZapSign", "sistema"],
  conferido: ["Conferido: assinou", null],
  card_equipe: ["Card movido pela equipe", "card"],
  conversa: ["\"Já assinei\" com o card em Assinatura", "conversa"],
  card: ["Card em Contrato assinado", "card"],
};
const quando = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");

function paraConversa(c: Contrato): LeadConferir {
  return {
    id: c.id, nome: c.nome, escritorio: c.escritorio, produto: c.produto, equipe_em: c.equipe_em ?? "",
    etapa_na_entrada: c.etapa_na_entrada ?? "", sinais: [MOTIVOS[c.motivo][0]],
    conferido: c.motivo === "conferido" ? true : null, pelo_card: c.motivo !== "conferido", contou_por: MOTIVOS[c.motivo][1],
  };
}

/** `filtros`: a mesma query string do Placar (periodo, escritorio, produto, origem, sistema, atendimento). */
export function ListaContratos({ filtros, total, aoFechar, aoMudar }: {
  filtros: string; total: number; aoFechar: () => void; aoMudar: () => void;
}) {
  const { dados, erro, recarregar } = useCarregar<{ contratos: Contrato[] }>(`/admin/placar/contratos?${filtros}`, [filtros], { guardar: false });
  const [aberto, setAberto] = useState<Contrato | null>(null);
  const lista = dados?.contratos ?? [];
  const marcar = async (v: Marca, motivo?: string) => {
    if (!aberto || v === "pular") { setAberto(null); return; }
    try {
      await api("/equipe-ia/conferir", { metodo: "POST", corpo: v === "sem_direito"
        ? { id_lead: aberto.id, assinou: false, sem_direito: true, motivo } : { id_lead: aberto.id, assinou: v } });
    } catch (e) {
      toast.error(`Não deu para salvar: ${(e as Error).message}`);
      return;
    }
    toast.success(v === "sem_direito" ? "Marcado: não tem direito. Sai da conta e vai para os casos de estudo." : v === false ? "Marcado: não assinou. Sai da conta." : v === true ? "Marcado: assinou." : "Marcação desfeita.");
    setAberto(null);
    await recarregar();
    aoMudar();
  };
  return (
    <>
      <Dialog open={!aberto} onOpenChange={(a) => { if (!a) aoFechar(); }}>
        <DialogContent className="max-w-3xl w-[calc(100vw-24px)] max-h-[85vh] overflow-y-auto">
          <DialogTitle>Contratos assinados ({total.toLocaleString("pt-BR")})</DialogTitle>
          <p className="lc-ini-cartao__sub" style={{ marginTop: -4 }}>Os que entram no número, com os filtros do Placar. Abra a conversa para conferir.</p>
          {erro && <p className="lc-ini-cartao__sub">{erro}</p>}
          {!dados && !erro && <p className="lc-ini-cartao__sub">Carregando…</p>}
          {dados && !lista.length && <p className="lc-ini-cartao__sub">Nenhum contrato com esses filtros.</p>}
          {lista.length > 0 && (
            <ul className="lc-conf-lista">
              {lista.map((c) => (
                <li key={c.id} className="lc-conf-item">
                  <span className="lc-conf-av" aria-hidden>{(c.nome || "?").trim().charAt(0).toUpperCase()}</span>
                  <div className="lc-conf-meio">
                    <div className="lc-conf-linha1">
                      <button type="button" className="lc-conf-nome" onClick={() => setAberto(c)} title="Abrir a conversa">{c.nome || "Lead sem nome"}</button>
                      <span className="lc-conf-st is-ok">{MOTIVOS[c.motivo][0]}</span>
                    </div>
                    <div className="lc-conf-linha2">
                      {(c.escritorio || c.produto) && <span className="lc-conf-onde">{[c.escritorio, c.produto].filter(Boolean).join(" · ")}</span>}
                      <span>Assinou em <b>{quando(c.assinado_em)}</b></span>
                      {c.novo_no_periodo === false && <span title="O lead entrou antes do período e assinou dentro dele">lead de antes</span>}
                    </div>
                    <div className="lc-conf-sinais">
                      <span>{c.etapa_na_entrada ? `Equipe assumiu na etapa ${c.etapa_na_entrada}` : "Só a IA conduziu"}</span>
                    </div>
                  </div>
                  <button type="button" className="lc-conf-abrir" onClick={() => setAberto(c)}><MessagesSquare size={14} />Ver conversa</button>
                </li>
              ))}
            </ul>
          )}
        </DialogContent>
      </Dialog>
      {aberto && <Conversa lead={paraConversa(aberto)} aoFechar={() => setAberto(null)} aoMarcar={marcar} />}
    </>
  );
}
