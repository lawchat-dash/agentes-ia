// Blocos do Placar refeitos em 20/12 (dono: "preciso ter clareza da minha operação"): o funil em que cada lead está em uma
// etapa só (a soma dá o total), o dia a dia medido com a mesma régua e a lista de escritórios que pedem uma conversa.
import { useEffect, useRef, useState } from "react";
import { ChevronRight, PhoneCall } from "lucide-react";

const num = (v: number) => v.toLocaleString("pt-BR");
const pct = (v: number | null | undefined, casas = 0) => (v == null ? "–" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: casas })}%`);

export interface EtapaAgora { fase: string; nome: string; agora: number; pct_total: number | null }
export interface Movimento { closer: number; contratos: number; gerados: number; assinados: number; desqualificados: number }
const LUZ: Record<string, string> = { sdr: "#3b82f6", closer: "#f9761f", analise: "#64748b", contratos: "#f5a70a", assinatura: "#8b5cf6", assinado: "#16a34a", nao_assinou: "#b7791f", desqualificado: "#e5484d" };

/** Número que sobe até o valor (meio segundo). Quem pediu menos movimento no aparelho vê o valor direto. */
function Contando({ valor }: { valor: number }) {
  const [n, setN] = useState(valor);
  const de = useRef(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setN(valor); return; }
    const inicio = performance.now(), partida = de.current;
    let quadro = 0;
    const passo = (agora: number) => {
      const k = Math.min(1, (agora - inicio) / 700), suave = 1 - (1 - k) ** 3;
      setN(Math.round(partida + (valor - partida) * suave));
      if (k < 1) quadro = requestAnimationFrame(passo); else de.current = valor;
    };
    quadro = requestAnimationFrame(passo);
    const fim = window.setTimeout(() => { setN(valor); de.current = valor; }, 900);      // aba escondida não anima: garante o número
    return () => { cancelAnimationFrame(quadro); window.clearTimeout(fim); };
  }, [valor]);
  return <>{num(n)}</>;
}

/** Onde os leads estão agora, em colunas de luz (dono, 20/12). Cada lead aparece uma vez: as etapas somam o total. */
export function FunilDeEtapas({ etapas, total, movimento, frase, quando }: { etapas: EtapaAgora[]; total: number; movimento: Movimento; frase: string; quando: string }) {
  if (!total) return <p className="pl-fn-frase">Nenhum lead nesta visão do período.</p>;
  const max = Math.max(1, ...etapas.map((e) => e.agora));
  const passos: [string, number][] = [["foram ao Closer", movimento.closer], ["foram ao contrato", movimento.contratos], ["receberam o link", movimento.gerados],
    ["assinaram", movimento.assinados], ["saíram do perfil", movimento.desqualificados]];
  return (
    <>
      <p className="pl-fn-frase">{frase}</p>
      <ol className="pl-fn" style={{ gridTemplateColumns: `repeat(${etapas.length}, minmax(0, 1fr))` }}>
        {etapas.map((e, i) => (
          <li key={e.fase} style={{ "--c": LUZ[e.fase], "--i": i } as React.CSSProperties}>
            <b><Contando valor={e.agora} /></b><small>{pct(e.pct_total, (e.pct_total ?? 0) < 10 ? 1 : 0)}</small>
            <span className="pl-fn-trilho"><i style={{ height: `${e.agora ? Math.max(2, (e.agora / max) * 100) : 0}%` }} /></span>
            <span className="pl-fn-nome">{e.nome}</span>
          </li>))}
      </ol>
      <dl className="pl-fn-mov"><dt>{quando}</dt>{passos.map(([r, n]) => <dd key={r}><b>{num(n)}</b> {r}</dd>)}</dl>
    </>
  );
}

export interface DiaDaSerie {
  dia: string; rotulo: string; semana: string; leads: number; assinados: number; gerados: number; avancou_24h_pct: number | null;
  so_primeira_pct: number | null; parcial: boolean; fim_de_semana: boolean;
}

/** Os últimos 14 dias, para ver se está subindo ou caindo: leads em barra e, embaixo, contratos e a % que saiu do SDR nas
 *  primeiras 24 h (a mesma régua para todos os dias). Clique num dia para ver o Placar dele. */
export function DiaADia({ dias, ativo, aoEscolher }: { dias: DiaDaSerie[]; ativo: string; aoEscolher: (dia: string) => void }) {
  const max = Math.max(1, ...dias.map((d) => d.leads));
  return (
    <div className="pl-tabela-wrap">
      <div className="pl-dias" style={{ gridTemplateColumns: `150px repeat(${dias.length}, minmax(52px, 1fr))` }}>
        <span className="pl-dias-rot">Leads novos</span>
        {dias.map((d) => (
          <button key={d.dia} type="button" className={`pl-dias-col${ativo === d.dia ? " on" : ""}${d.fim_de_semana ? " fds" : ""}`} onClick={() => aoEscolher(d.dia)}
            title={`Ver o Placar de ${d.rotulo}`} aria-label={`${d.rotulo}, ${num(d.leads)} leads novos, ${num(d.assinados)} contratos. Ver este dia`}>
            <b>{num(d.leads)}</b><i style={{ height: `${Math.max(2, (d.leads / max) * 72)}px` }} /><span>{d.rotulo}</span><small>{d.semana}</small>
          </button>))}
        <span className="pl-dias-rot">Contratos gerados</span>{dias.map((d) => <span key={d.dia} className="pl-dias-v">{d.gerados || "–"}</span>)}
        <span className="pl-dias-rot">Contratos assinados</span>{dias.map((d) => <span key={d.dia} className={`pl-dias-v${d.assinados ? " verde" : ""}`}>{d.assinados || "–"}</span>)}
        <span className="pl-dias-rot" title="Dos leads que chegaram no dia, quantos passaram do SDR nas primeiras 24 horas deles">Saíram do SDR em 24 h</span>
        {dias.map((d) => <span key={d.dia} className={`pl-dias-v${d.parcial ? " parcial" : ""}`} title={d.parcial ? "Ainda não fechou as 24 h de todos os leads deste dia" : undefined}>{pct(d.avancou_24h_pct)}{d.parcial && d.avancou_24h_pct != null ? "*" : ""}</span>)}
        <span className="pl-dias-rot" title="Dos leads que a IA atendeu, quantos não voltaram a escrever nas primeiras 24 horas">Só a 1ª mensagem em 24 h</span>{dias.map((d) => <span key={d.dia} className={`pl-dias-v${d.parcial ? " parcial" : ""}`}>{pct(d.so_primeira_pct)}{d.parcial && d.so_primeira_pct != null ? "*" : ""}</span>)}
      </div>
      <p className="pl-sub">* O dia ainda não fechou as 24 h de todos os leads: esses números ainda mudam.</p>
    </div>
  );
}

export interface AlertaEscritorio { id: string; nome: string; tipo: string; texto: string; abrir: "assinaturas" | "primeira" | "erros" | "escritorio" }

/** Escritórios que pedem uma conversa hoje, do mais urgente ao menos. O clique abre a janela já naquele escritório. */
export function ComQuemFalar({ alertas, aoAbrir, aoVerTodos, todos }: { alertas: AlertaEscritorio[]; aoAbrir: (a: AlertaEscritorio) => void; aoVerTodos: () => void; todos: boolean }) {
  return (
    <section className="pl-card">
      <h3><PhoneCall size={17} style={{ color: "#e5484d" }} /> Com quem falar</h3>
      {alertas.length ? (
        <ul className="pl-alertas">{(todos ? alertas : alertas.slice(0, 6)).map((a) => (
          <li key={a.id + a.tipo}><button type="button" onClick={() => aoAbrir(a)}><span><b>{a.nome}</b>{a.texto}</span><ChevronRight size={16} /></button></li>))}</ul>
      ) : <p className="pl-vazio">Nenhum escritório pedindo atenção neste período.</p>}
      {alertas.length > 6 && <button type="button" className="pl-ver-todos" onClick={aoVerTodos}>{todos ? "Ver menos" : `Ver todos (${alertas.length})`}</button>}
    </section>
  );
}
