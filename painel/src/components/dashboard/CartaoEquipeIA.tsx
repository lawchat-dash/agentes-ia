// Equipe × IA (pedido do dono, 10/12): o que a equipe faz com os leads que a IA começou a atender. Só métrica (não
// muda a IA). Dados de GET /api/relatorios/equipe-ia (cliente) ou /api/admin/equipe-ia (Placar da IA).
// Os leads com sinal de contrato pela equipe (link da ZapSign, pedido de documentos, card em contrato) ficam "a
// conferir": abre a conversa numa janela, como no chat, e marca "Assinou" ou "Não assinou" (POST /api/equipe-ia/conferir).
// Marcado "Assinou", conta como contrato IA + equipe.
import { useState } from "react";
import { Check, MessagesSquare, Users, X } from "lucide-react";
import { api } from "../../api";
import { useCarregar } from "../../componentes/ui";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import "./inicioNovo.css";

interface LeadConferir { id: string; nome: string | null; equipe_em: string; etapa_na_entrada: string; sinais: string[]; conferido: boolean | null; pelo_card?: boolean }
interface EquipeIA {
  dias: number;
  leads_ia: number;
  equipe_entrou: number;
  equipe_entrou_pct: number | null;
  equipe_por_etapa: { etapa: string; leads: number }[];
  conversao_por_etapa: { etapa: string; leads: number; contratos: number; pct: number | null }[];
  card_movido_pela_equipe: number;
  link_contrato_equipe: number;
  pediu_documentos: number;
  contratos_com_ajuda_da_ia: number;
  contratos_ia_mais_equipe: number;
  a_conferir: number;
  contratos_so_ia: number;
  contratos_assinados?: number;
  contratos_fora_do_horario?: number;
  contratos_fora_do_horario_pct?: number | null;
  leads_para_conferir: LeadConferir[];
}
interface Mensagem { autor: string; tipo: string; texto: string | null; url_midia: string | null; enviada_em: string | null }

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);
const n = (v: number) => v.toLocaleString("pt-BR");
const data = (iso: string) => new Date(iso).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
const hora = (iso: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
const QUEM: Record<string, string> = { lead: "Lead", ia: "IA", humano: "Equipe", automacao: "Automação" };

function Conversa({ lead, aoFechar, aoMarcar }: { lead: LeadConferir; aoFechar: () => void; aoMarcar: (assinou: boolean | null) => Promise<void> }) {
  const { dados, erro } = useCarregar<{ mensagens: Mensagem[] }>(`/equipe-ia/conversa/${lead.id}`, [lead.id], { guardar: false });
  const [salvando, setSalvando] = useState(false);
  const marcar = async (v: boolean | null) => { setSalvando(true); try { await aoMarcar(v); } finally { setSalvando(false); } };
  return (
    <Dialog open onOpenChange={(aberto) => { if (!aberto) aoFechar(); }}>
      <DialogContent className="max-w-2xl">
        <DialogTitle>{lead.nome || "Lead sem nome"} · equipe entrou na etapa {lead.etapa_na_entrada}</DialogTitle>
        <p className="lc-ini-cartao__sub" style={{ margin: 0 }}>{lead.sinais.join(" · ")}</p>
        <div className="lc-equipe-chat" role="log" aria-label="Conversa do lead">
          {erro && <p>{erro}</p>}
          {!dados && !erro && <p>Carregando a conversa…</p>}
          {dados?.mensagens.map((m, i) => (
            <div key={i} className={`lc-equipe-chat__msg is-${m.autor}`}>
              <small>{QUEM[m.autor] ?? m.autor} · {hora(m.enviada_em)}</small>
              <div>{m.texto || (m.url_midia ? `[${m.tipo}]` : "")}{/zapsign/i.test(m.texto || "") ? " 🔗" : ""}</div>
            </div>
          ))}
        </div>
        <div className="lc-equipe-chat__acoes">
          <span>Pelo que aconteceu depois do link do contrato, o lead assinou?</span>
          <button type="button" className="btn" disabled={salvando} onClick={() => marcar(true)}><Check size={15} /> Assinou</button>
          <button type="button" className="btn" disabled={salvando} onClick={() => marcar(false)}><X size={15} /> Não assinou</button>
          {lead.conferido != null && <button type="button" className="lc-ini-link" disabled={salvando} onClick={() => marcar(null)}>Desfazer</button>}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** `admin`: usa a rota do Placar (todos os escritórios ou o escolhido). */
export function CartaoEquipeIA({ admin = false, escritorio }: { admin?: boolean; escritorio?: string | null }) {
  const [dias, setDias] = useState(30);
  const [verLista, setVerLista] = useState(false);
  const [aberto, setAberto] = useState<LeadConferir | null>(null);
  const caminho = admin ? `/admin/equipe-ia?dias=${dias}${escritorio ? `&escritorio=${escritorio}` : ""}`
                        : (escritorio ? `/relatorios/equipe-ia?dias=${dias}` : null);
  const { dados, recarregar } = useCarregar<EquipeIA>(caminho, [escritorio, dias, admin]);
  if (!dados) return null;
  const marcar = async (assinou: boolean | null) => {
    if (!aberto) return;
    await api("/equipe-ia/conferir", { metodo: "POST", corpo: { id_lead: aberto.id, assinou } });
    setAberto(null);
    await recarregar();
  };
  return (
    <section className="lc-ini-cartao lc-interacao" aria-label="Equipe e IA">
      <header className="lc-ini-cartao__cab">
        <h3><Users aria-hidden /> Equipe × IA</h3>
        <div className="lc-interacao__dias" role="group" aria-label="Período">
          {[7, 30, 90].map((d) => (
            <button key={d} type="button" className={d === dias ? "is-ativo" : ""} aria-pressed={d === dias} onClick={() => setDias(d)}>{d} dias</button>
          ))}
        </div>
      </header>
      <p className="lc-ini-cartao__sub">
        O que a equipe faz com os <b>{n(dados.leads_ia)}</b> leads que a IA atendeu: onde entra na conversa, em que etapa converte mais e os contratos fechados juntos.
      </p>
      <dl className="lc-interacao__rodape" style={{ borderTop: 0, paddingTop: 0, marginTop: 8 }}>
        <div><dt>A equipe entrou na conversa</dt><dd>{pct(dados.equipe_entrou_pct)} <small>({n(dados.equipe_entrou)})</small></dd></div>
        <div><dt>Contratos IA + equipe</dt><dd>{n(dados.contratos_ia_mais_equipe)} <small>({n(dados.a_conferir)} a conferir)</small></dd></div>
        <div><dt>Contratos só da IA</dt><dd>{n(dados.contratos_so_ia)}</dd></div>
        {dados.contratos_assinados != null && (
          <div><dt>Contratos fora do horário comercial</dt><dd>{n(dados.contratos_fora_do_horario ?? 0)} <small>({pct(dados.contratos_fora_do_horario_pct)} de {n(dados.contratos_assinados)} · fora de seg a sex, 8h às 18h)</small></dd></div>
        )}
        <div><dt>Link de contrato pela equipe</dt><dd>{n(dados.link_contrato_equipe)}</dd></div>
        <div><dt>Equipe pediu documentos</dt><dd>{n(dados.pediu_documentos)}</dd></div>
        <div><dt>Cards movidos pela equipe</dt><dd>{n(dados.card_movido_pela_equipe)}</dd></div>
      </dl>
      {dados.conversao_por_etapa.length > 0 && (
        <>
          <p className="lc-ini-cartao__sub" style={{ marginTop: 14 }}>Onde a equipe entrou e quanto virou contrato:</p>
          <ol className="lc-interacao__lista">
            {dados.conversao_por_etapa.map((e) => (
              <li key={e.etapa}>
                <span className="lc-interacao__rotulo">{e.etapa} · {n(e.leads)} {e.leads === 1 ? "lead" : "leads"}</span>
                <span className="lc-interacao__barra" aria-hidden><i style={{ width: `${Math.min(100, e.pct ?? 0)}%` }} /></span>
                <span className="lc-interacao__valor">{pct(e.pct)}</span>
                <span className="lc-interacao__qtd">{n(e.contratos)}</span>
                <span />
              </li>
            ))}
          </ol>
        </>
      )}
      {dados.leads_para_conferir.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <button type="button" className="lc-ini-link" onClick={() => setVerLista((v) => !v)} aria-expanded={verLista}>
            {verLista ? "Esconder" : "Ver"} os contratos da equipe para conferir ({n(dados.a_conferir)} em aberto de {n(dados.leads_para_conferir.length)})
          </button>
          {verLista && (
            <ul className="lc-interacao__conferir">
              {dados.leads_para_conferir.map((l) => (
                <li key={l.id}>
                  <button type="button" className="lc-ini-link" onClick={() => setAberto(l)}><MessagesSquare size={13} /> {l.nome || "Lead sem nome"}</button>
                  <span> · {l.pelo_card ? "✅ contrato (pelo card)" : l.conferido === true ? "✅ assinou" : l.conferido === false ? "❌ não assinou" : "⏳ a conferir"}</span>
                  <span> · equipe entrou em {data(l.equipe_em)}, na etapa {l.etapa_na_entrada}</span>
                  <small> · {l.sinais.join(" · ")}</small>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {aberto && <Conversa lead={aberto} aoFechar={() => setAberto(null)} aoMarcar={marcar} />}
    </section>
  );
}
