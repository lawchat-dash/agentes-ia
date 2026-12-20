// Tempo que a IA poupou da equipe (dono, 19/12): cartão no topo do Painel inicial com o relógio, o total em horas e a
// conta à vista: cada tarefa que a IA fez × os minutos que uma pessoa levaria (app/gestao/metricas.py, TAREFAS_DA_IA).
import { useContagem } from "@/components/graficos/comum";
import "./TempoPoupado.css";

export interface DadosTempoPoupado {
  minutos: number; variacao: number | null; tarefas: number;
  itens: { codigo: string; nome: string; quantidade: number; minutos_cada: number; minutos: number }[];
}

const num = (n: number) => n.toLocaleString("pt-BR");

/** 19065 → "317 h 45 min"; 45 → "45 min"; 120 → "2 h". */
export function horasEMinutos(minutos: number): string {
  const h = Math.floor(minutos / 60), m = Math.round(minutos % 60);
  if (!h) return `${m} min`;
  return m ? `${num(h)} h ${m} min` : `${num(h)} h`;
}

const cada = (m: number) => (m < 1 ? `${Math.round(m * 60)} s` : `${num(m)} min`);

export function TempoPoupado({ d, dias }: { d: DadosTempoPoupado; dias: number }) {
  const minutos = useContagem(d.minutos, 900);
  const jornadas = d.minutos / (8 * 60);
  const itens = d.itens.filter((i) => i.quantidade > 0);
  return (
    <section className="lc-poupado" aria-label="Tempo que a IA poupou da equipe">
      <div className="lc-poupado__total">
        <p className="lc-poupado__rotulo"><span aria-hidden>⏱️</span> Tempo que a IA poupou da sua equipe</p>
        <p className="lc-poupado__valor">{horasEMinutos(Math.round(minutos))}</p>
        <p className="lc-poupado__sub">
          {num(d.tarefas)} {d.tarefas === 1 ? "tarefa concluída" : "tarefas concluídas"} nos últimos {dias} dias
          {d.variacao != null && d.variacao !== 0 && (
            <b className={d.variacao > 0 ? "is-up" : "is-down"} title="Em relação ao período anterior do mesmo tamanho"> {d.variacao > 0 ? "▲" : "▼"} {num(Math.abs(d.variacao))}%</b>
          )}
        </p>
        {jornadas >= 1 && <p className="lc-poupado__sub">≈ {num(Math.round(jornadas))} {Math.round(jornadas) === 1 ? "dia" : "dias"} de trabalho de uma pessoa (8 h por dia)</p>}
      </div>
      <div className="lc-poupado__conta">
        <p className="lc-poupado__explica">Como calculamos: cada tarefa × o tempo que uma pessoa levaria (estimativa)</p>
        <ul>
          {itens.map((i) => (
            <li key={i.codigo}>
              <span className="lc-poupado__nome">{i.nome}</span>
              <b>{horasEMinutos(i.minutos)}</b>
              <small>{num(i.quantidade)} × {cada(i.minutos_cada)}</small>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
