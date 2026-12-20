// Interação do lead com a IA (pedido do dono, 10/12), com os dados de GET /api/inicio/interacao: de cada 100 leads que a
// IA atendeu, quantos responderam à 1ª, 2ª, 3ª e 4ª mensagem dela, quantos pararam na abertura e quantos voltaram
// depois de um lembrete (follow-up). É a régua das mudanças de roteiro e de follow-up.
import { useState } from "react";
import { MessagesSquare } from "lucide-react";
import { useCarregar } from "../../componentes/ui";
import "./inicioNovo.css";

interface Interacao {
  dias: number;
  leads: number;
  etapas: { mensagem: number; leads: number; pct: number | null; pct_anterior?: number | null }[];
  parou_na_abertura: number;
  parou_na_abertura_pct: number | null;
  followup: { leads: number; voltaram: number; pct: number | null };
}

const fmt = (v: number | null | undefined) => (v == null ? "—" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`);
const ORDINAL = ["", "1ª", "2ª", "3ª", "4ª"];

export function CartaoInteracao({ escritorio }: { escritorio: string | null | undefined }) {
  const [dias, setDias] = useState(7);
  const { dados, erro } = useCarregar<Interacao>(escritorio ? `/inicio/interacao?dias=${dias}` : null, [escritorio, dias]);
  if (!dados && !erro) return null;
  return (
    <section className="lc-ini-cartao lc-interacao" aria-label="Interação dos leads">
      <header className="lc-ini-cartao__cab">
        <h3><MessagesSquare aria-hidden /> Interação dos leads</h3>
        <div className="lc-interacao__dias" role="group" aria-label="Período">
          {[7, 30].map((d) => (
            <button key={d} type="button" className={d === dias ? "is-ativo" : ""} aria-pressed={d === dias} onClick={() => setDias(d)}>
              {d} dias
            </button>
          ))}
        </div>
      </header>
      {!dados ? <p className="lc-ini-cartao__sub">{erro}</p> : <>
      <p className="lc-ini-cartao__sub">
        De <b>{dados.leads.toLocaleString("pt-BR")}</b> leads que a IA atendeu nos últimos {dados.dias} dias, quantos responderam a cada mensagem dela.
      </p>
      {dados.leads === 0 ? <p className="lc-ini-cartao__sub">Ainda não há leads atendidos no período.</p> : (
        <div className="lc-interacao__corpo">
          <ol className="lc-interacao__lista">
            {dados.etapas.map((e) => {
              const dif = e.pct != null && e.pct_anterior != null ? Math.round((e.pct - e.pct_anterior) * 10) / 10 : null;
              return (
                <li key={e.mensagem}>
                  <span className="lc-interacao__rotulo">Responderam à {ORDINAL[e.mensagem]} mensagem</span>
                  <span className="lc-interacao__barra" aria-hidden><i style={{ width: `${Math.max(0, Math.min(100, e.pct ?? 0))}%` }} /></span>
                  <span className="lc-interacao__valor">{fmt(e.pct)}</span>
                  <span className="lc-interacao__qtd">{e.leads.toLocaleString("pt-BR")}</span>
                  {dif != null && dif !== 0 && (
                    <span className={`lc-interacao__dif ${dif > 0 ? "is-sobe" : "is-desce"}`} title="Em relação ao período anterior">
                      {dif > 0 ? "+" : ""}{dif.toLocaleString("pt-BR")} p.p.
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
          <dl className="lc-interacao__rodape">
            <div><dt>Pararam na abertura</dt><dd>{fmt(dados.parou_na_abertura_pct)} <small>({dados.parou_na_abertura.toLocaleString("pt-BR")})</small></dd></div>
            <div><dt>Voltaram depois de um lembrete</dt><dd>{fmt(dados.followup.pct)} <small>({dados.followup.voltaram.toLocaleString("pt-BR")} de {dados.followup.leads.toLocaleString("pt-BR")})</small></dd></div>
          </dl>
        </div>
      )}
      </>}
    </section>
  );
}
