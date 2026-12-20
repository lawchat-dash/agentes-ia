// Placar › Quem não respondeu (dono, 18/12): a % de leads que deixaram a IA sem resposta por mais de 24 h, separando
// quem nunca respondeu de quem parou no meio, onde pararam, quantos voltaram com o follow-up e por escritório.
// Obedece aos filtros do Placar. Só a equipe LawChat vê, até validar e levar ao cliente.
// Backend: GET /api/admin/sem-resposta (app/gestao/rotas_sem_resposta.py).
import { useState } from "react";
import { MessageCircleOff } from "lucide-react";
import { Alerta, useCarregar } from "../../componentes/ui";
import "@/components/dashboard/inicioNovo.css";

interface Escritorio { id: string; nome: string; leads: number; nunca: number; parou: number; nao_responderam: number; pct: number | null }
interface Ponto { ponto: string; nome: string; n: number; pct: number | null; perguntas: { assunto: string; nome: string; n: number }[] }
interface Dados {
  pontos?: Ponto[];
  leads: number; no_prazo: number; nao_responderam: number; pct: number | null; nunca: number; nunca_pct: number | null;
  parou: number; parou_pct: number | null; concluidos: number; etiquetados: number; com_toque: number; voltaram: number;
  voltaram_pct: number | null; por_fase: { fase: string; nome: string; n: number; pct: number | null }[];
  escritorios: Escritorio[]; nome_periodo: string; horas: number; etiqueta: string;
}

const num = (n: number) => n.toLocaleString("pt-BR");
const pct = (n: number | null) => (n == null ? "—" : `${n.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);

export function NaoResponderam({ filtros, aoEscolher }: { filtros: string; aoEscolher?: (id: string) => void }) {
  const [todos, setTodos] = useState(false);
  const { dados: d, erro } = useCarregar<Dados>(`/admin/sem-resposta?${filtros}`, [filtros]);
  if (erro) return <Alerta tipo="bad">Não deu para carregar quem não respondeu: {erro}</Alerta>;
  if (!d || (d as { preparando?: boolean }).preparando) return null;
  const seguiu = d.leads - d.nao_responderam;
  const pontos = d.pontos ?? [];
  const soma = new Map<string, { nome: string; n: number }>();
  pontos.forEach((p) => p.perguntas.forEach((q) => { const x = soma.get(q.assunto) ?? { nome: q.nome, n: 0 }; x.n += q.n; soma.set(q.assunto, x); }));
  const maior = [...soma].filter(([a]) => a !== "outra" && a !== "sem_pergunta").map(([, x]) => x).sort((a, b) => b.n - a.n)[0];
  const maximo = Math.max(1, ...pontos.flatMap((p) => p.perguntas.map((q) => q.n)));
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
          <div className="pl-nr-barra" role="img" aria-label={`${num(seguiu)} seguiram a conversa, ${num(d.nunca)} nunca responderam e ${num(d.parou)} pararam no meio`}>
            {[["segue", seguiu], ["nunca", d.nunca], ["parou", d.parou]].map(([c, n]) => Number(n) > 0 && <i key={c} className={String(c)} style={{ flex: Number(n) }} />)}
          </div>
          <div className="pl-nr-legenda">
            <div><span><i className="segue" />Seguiram a conversa</span><b>{num(seguiu)}</b><small>{pct(100 - (d.pct ?? 0))}</small></div>
            <div><span><i className="nunca" />Nunca responderam a IA</span><b>{num(d.nunca)}</b><small>{pct(d.nunca_pct)}</small></div>
            <div><span><i className="parou" />Responderam e pararam</span><b>{num(d.parou)}</b><small>{pct(d.parou_pct)}</small></div>
          </div>
          {d.nao_responderam > 0 && (
            <div className="pl-nr-onde">
              <h4>Onde eles param de responder</h4>
              {maior && maior.n >= 5 && <p className="pl-jan-frase">A pergunta que mais perde lead é <b>{maior.nome.toLowerCase()}</b>: <b className="ruim">{num(maior.n)} de {num(d.nao_responderam)}</b> pararam nela.</p>}
              <ol>{pontos.map((p) => (
                <li key={p.ponto}>
                  <div className="pl-nr-etapa"><b>{p.nome}</b><span><strong>{num(p.n)}</strong> {p.n === 1 ? "lead" : "leads"} · {pct(p.pct)}</span></div>
                  <ul>{p.perguntas.slice(0, 5).map((q) => (
                    <li key={q.assunto}><span>{q.nome}</span><span className="pl-nr-trilho"><i style={{ width: `${(q.n / maximo) * 100}%` }} /></span><b>{num(q.n)}</b></li>))}</ul>
                  {p.perguntas.length > 5 && <small className="pl-sub">e mais {num(p.perguntas.slice(5).reduce((s, q) => s + q.n, 0))} em outras perguntas</small>}
                </li>))}</ol>
            </div>
          )}
          {d.com_toque > 0 && <p className="pl-sub pl-nr-fu">Dos {num(d.com_toque)} leads que receberam follow-up, <b>{num(d.voltaram)} ({pct(d.voltaram_pct)})</b> voltaram a falar.</p>}
          {d.escritorios.length > 1 && (
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Escritório</th><th>Leads</th><th>Nunca responderam</th><th>Pararam no meio</th><th>Sem resposta</th></tr></thead>
                <tbody>{(todos ? d.escritorios : d.escritorios.slice(0, 8)).map((e) => (
                  <tr key={e.id}><td>{aoEscolher ? <button type="button" className="pl-link" onClick={() => aoEscolher(e.id)}>{e.nome}</button> : e.nome}</td>
                    <td>{num(e.leads)}</td><td>{num(e.nunca)}</td><td>{num(e.parou)}</td>
                    <td><span className={`pl-nota ${e.leads < 10 ? "" : (e.pct ?? 0) >= 60 ? "ruim" : (e.pct ?? 0) >= 45 ? "medio" : "bom"}`}>{pct(e.pct)}</span></td></tr>))}</tbody>
              </table>
              {d.escritorios.length > 8 && <button type="button" className="pl-ver-todos" onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver todos (${d.escritorios.length})`}</button>}
            </div>
          )}
        </>
      )}
    </section>
  );
}
