// Placar › Tempo de resposta da equipe (dono, 28/12): quando a IA para e chama a equipe, em quanto tempo alguém responde e
// quantos assinam. Só a equipe LawChat vê, até validar. Backend: app/gestao/rotas_resposta_equipe.py.
import { useState } from "react";
import { Timer } from "lucide-react";
import { Alerta, useCarregar } from "../../componentes/ui";
import "@/components/dashboard/inicioNovo.css";

interface Dados {
  preparando?: boolean; leads: number; no_prazo: number; respondidos: number; respondidos_pct: number | null; nunca: number; nunca_pct: number | null;
  minutos: number | null; assinou_respondido_pct: number | null; assinou_nunca_pct: number | null; nome_periodo: string; prazo_h: number;
  faixas: { faixa: string; nome: string; n: number; pct: number | null; assinaram: number; assinou_pct: number | null }[];
  escritorios: { id: string; nome: string; leads: number; nunca: number; nunca_pct: number | null; minutos: number | null }[];
}
const num = (n: number) => n.toLocaleString("pt-BR");
const pct = (n: number | null) => (n == null ? "—" : `${n.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);
const tempo = (m: number | null) => (m == null ? "—" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`);

export function RespostaDaEquipe({ filtros, aoEscolher }: { filtros: string; aoEscolher?: (id: string) => void }) {
  const [todos, setTodos] = useState(false);
  const { dados: d, erro } = useCarregar<Dados>(`/admin/resposta-equipe?${filtros}`, [filtros]);
  if (erro) return <Alerta tipo="bad">Não deu para carregar o tempo de resposta da equipe: {erro}</Alerta>;
  if (!d || d.preparando) return null;
  return (
    <section className="lc-ini-cartao" style={{ gap: 14 }}>
      <div className="lc-eq-cab">
        <div>
          <h3><Timer /> Tempo de resposta da equipe</h3>
          <p>A IA chamou a equipe para <b>{num(d.leads)}</b> {d.leads === 1 ? "lead" : "leads"} ({d.nome_periodo.toLowerCase()}).
            {d.no_prazo > 0 && ` Outros ${num(d.no_prazo)} foram chamados há menos de ${d.prazo_h} h e ainda não entram na conta.`}</p>
        </div>
      </div>
      {d.leads === 0 ? <p className="lc-ini-cartao__sub">Nenhum lead para contar neste período.</p> : (
        <>
          <div className="pl-nr-legenda" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }}>
            <div><span>Tempo do meio, no horário comercial</span><b>{tempo(d.minutos)}</b><small>metade respondeu antes disso</small></div>
            <div><span>A equipe respondeu</span><b>{num(d.respondidos)}</b><small>{pct(d.respondidos_pct)}, e {pct(d.assinou_respondido_pct)} deles assinaram</small></div>
            <div><span>Ninguém respondeu</span><b>{num(d.nunca)}</b><small>{pct(d.nunca_pct)}, e {pct(d.assinou_nunca_pct)} deles assinaram</small></div>
          </div>
          <div className="pl-tabela-wrap">
            <table className="pl-tabela">
              <thead><tr><th>Quando a equipe respondeu</th><th>Leads</th><th>Parte</th><th>Assinaram</th></tr></thead>
              <tbody>{d.faixas.map((f) => <tr key={f.faixa}><td>{f.nome}</td><td>{num(f.n)}</td><td>{pct(f.pct)}</td><td>{f.n ? `${num(f.assinaram)} (${pct(f.assinou_pct)})` : "—"}</td></tr>)}</tbody>
            </table>
          </div>
          {d.escritorios.length > 1 && (
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Escritório</th><th>Leads</th><th>Tempo do meio</th><th>Ninguém respondeu</th></tr></thead>
                <tbody>{(todos ? d.escritorios : d.escritorios.slice(0, 8)).map((e) => (
                  <tr key={e.id}><td>{aoEscolher ? <button type="button" className="pl-link" onClick={() => aoEscolher(e.id)}>{e.nome}</button> : e.nome}</td>
                    <td>{num(e.leads)}</td><td>{tempo(e.minutos)}</td><td>{num(e.nunca)} ({pct(e.nunca_pct)})</td></tr>))}</tbody>
              </table>
              {d.escritorios.length > 8 && <button type="button" className="pl-ver-todos" onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver todos (${d.escritorios.length})`}</button>}
            </div>
          )}
          <p className="pl-sub">Conta só mensagem na conversa: ligação e outro número não aparecem. A equipe pode ter escolhido antes os melhores casos.</p>
        </>
      )}
    </section>
  );
}
