// Placar › Quem não respondeu (dono, 18/12): a % de leads que deixaram a IA sem resposta por mais de 24 h, separando
// quem nunca respondeu de quem parou no meio, onde pararam, quantos voltaram com o follow-up e por escritório.
// Obedece aos filtros do Placar. Só a equipe LawChat vê, até validar e levar ao cliente.
// Backend: GET /api/admin/sem-resposta (app/gestao/rotas_sem_resposta.py).
import { MessageCircleOff } from "lucide-react";
import { Alerta, useCarregar } from "../../componentes/ui";
import "@/components/dashboard/inicioNovo.css";

interface Escritorio { id: string; nome: string; leads: number; nunca: number; parou: number; nao_responderam: number; pct: number | null }
interface Dados {
  leads: number; no_prazo: number; nao_responderam: number; pct: number | null; nunca: number; nunca_pct: number | null;
  parou: number; parou_pct: number | null; concluidos: number; etiquetados: number; com_toque: number; voltaram: number;
  voltaram_pct: number | null; por_fase: { fase: string; nome: string; n: number; pct: number | null }[];
  escritorios: Escritorio[]; nome_periodo: string; horas: number; etiqueta: string;
}

const num = (n: number) => n.toLocaleString("pt-BR");
const pct = (n: number | null) => (n == null ? "—" : `${n.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);

export function NaoResponderam({ filtros, aoEscolher }: { filtros: string; aoEscolher?: (id: string) => void }) {
  const { dados: d, erro } = useCarregar<Dados>(`/admin/sem-resposta?${filtros}`, [filtros]);
  if (erro) return <Alerta tipo="bad">Não deu para carregar quem não respondeu: {erro}</Alerta>;
  if (!d || (d as { preparando?: boolean }).preparando) return null;
  return (
    <section className="lc-ini-cartao" style={{ gap: 14 }}>
      <div className="lc-eq-cab">
        <div>
          <h3><MessageCircleOff /> Quem não respondeu</h3>
          <p>De <b>{num(d.leads)}</b> leads que chegaram ({d.nome_periodo.toLowerCase()}) e a IA atendeu há mais de {d.horas} h.
            {d.no_prazo > 0 && ` Outros ${num(d.no_prazo)} chegaram há menos tempo e ainda não entram na conta.`}</p>
        </div>
      </div>
      {d.leads === 0 ? <p className="lc-ini-cartao__sub">Nenhum lead com mais de {d.horas} h neste período.</p> : (
        <>
          <div className="lc-eq-kpis">
            <div className="lc-eq-kpi"><span>Não responderam</span><b>{pct(d.pct)}</b><small>{num(d.nao_responderam)} leads</small></div>
            <div className="lc-eq-kpi"><span>Nunca responderam</span><b>{pct(d.nunca_pct)}</b><small>{num(d.nunca)} leads: nada depois da primeira fala da IA</small></div>
            <div className="lc-eq-kpi"><span>Pararam no meio</span><b>{pct(d.parou_pct)}</b><small>{num(d.parou)} leads: conversaram e sumiram</small></div>
          </div>
          <div className="lc-eq-sinais">
            <div><span>Voltaram depois do follow-up</span><b>{pct(d.voltaram_pct)}</b><small>{num(d.voltaram)} de {num(d.com_toque)} que receberam toque</small></div>
            <div><span>Concluídos por falta de interação</span><b>{num(d.concluidos)}</b><small>dos que não responderam</small></div>
            <div><span>Etiqueta {d.etiqueta}</span><b>{num(d.etiquetados)}</b><small>dos que não responderam</small></div>
          </div>
          <div className="lc-eq-duas">
            <div className="lc-eq-painel">
              <h4>Em que etapa ficaram</h4>
              <p className="lc-eq-painel__sub">Dos {num(d.nao_responderam)} que não responderam</p>
              <ul className="lc-eq-barras">
                {d.por_fase.map((f) => (
                  <li key={f.fase}><span className="lc-eq-barras__rot">{f.nome}</span>
                    <span className="lc-eq-barras__barra"><i style={{ width: `${f.pct ?? 0}%` }} /></span>
                    <span className="lc-eq-barras__rot">{num(f.n)} ({pct(f.pct)})</span></li>
                ))}
              </ul>
            </div>
            {d.escritorios.length > 1 && (
              <div className="lc-eq-painel">
                <h4>Por escritório</h4>
                <p className="lc-eq-painel__sub">Da maior para a menor % sem resposta; com menos de 10 leads, no fim{aoEscolher ? ". Clique para filtrar o Placar." : ""}</p>
                <ul className="lc-eq-barras" style={{ maxHeight: 340, overflowY: "auto" }}>
                  {d.escritorios.map((e) => (
                    <li key={e.id}>
                      <span className="lc-eq-barras__rot">
                        {aoEscolher ? <button type="button" onClick={() => aoEscolher(e.id)} style={{ all: "unset", cursor: "pointer" }}>{e.nome}</button> : e.nome}
                        <small>{num(e.nunca)} nunca, {num(e.parou)} pararam, de {num(e.leads)}</small></span>
                      <span className="lc-eq-barras__barra"><i style={{ width: `${e.pct ?? 0}%` }} /></span>
                      <span className="lc-eq-barras__rot">{pct(e.pct)}</span></li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
