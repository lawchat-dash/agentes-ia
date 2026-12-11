// Cartão-herói do Painel Inicial: data, "IA atendendo · N agentes no ar", a frase do dia e 4 números em mono.
// Só CSS (entrada uma vez) e contagem que para sozinha (useContagem). Sem efeitos de cursor.
import type { ReactNode } from "react";
import { useContagem } from "@/components/graficos/comum";
import "./inicioNovo.css";

export interface DadosHero {
  nome: string;
  agentesNoAr: number;
  /** Conversas de hoje (pessoas que a IA atendeu). */
  pessoasHoje: number;
  /** Contratos assinados hoje; null quando a pessoa não vê esse número. */
  contratosHoje: number | null;
  qualificadosHoje: number | null;
  respostaMediaS: number | null;
  acao?: ReactNode;
}

export function saudacaoDaHora(hora = new Date().getHours()): string {
  return hora < 12 ? "Bom dia" : hora < 18 ? "Boa tarde" : "Boa noite";
}

/** "quinta, 26 de novembro" (sem o "-feira"). */
export function dataDeHoje(d = new Date()): string {
  return d.toLocaleDateString("pt-BR", { weekday: "long", day: "numeric", month: "long" }).replace("-feira", "");
}

export function tempoCurto(s: number | null): string {
  if (s == null || !Number.isFinite(s)) return "—";
  const t = Math.round(s);
  if (t < 60) return `${t}s`;
  if (t < 3600) return `${Math.floor(t / 60)}m ${String(t % 60).padStart(2, "0")}s`;
  return `${Math.floor(t / 3600)}h ${String(Math.floor((t % 3600) / 60)).padStart(2, "0")}m`;
}

const fmt = (n: number) => Math.round(n).toLocaleString("pt-BR");

function Conta({ v }: { v: number | null }) {
  const n = useContagem(v ?? 0, 900);
  return <>{v == null ? "—" : fmt(n)}</>;
}

/** 11/12 (dono): a frase do topo comemora o dia da EQUIPE, com a IA como apoio (braço direito do comercial), nunca
 *  "a IA fez tudo sozinha". Varia por dia (a mesma frase no dia todo) e mostra a melhor conquista primeiro
 *  (contrato > lead qualificado > pessoas atendidas); sem conversa ainda, fala que a IA está pronta para apoiar. */
type Hl = (n: number, um: string, varios: string) => ReactNode;
const FRASES_CONTRATO: ((c: Hl, n: number) => ReactNode)[] = [
  (h, n) => <>Hoje a sua equipe, com o apoio da IA, já fechou {h(n, "contrato", "contratos")}. Que dia! 🎉</>,
  (h, n) => <>Equipe afiada: {h(n, "contrato fechado", "contratos fechados")} hoje, com a IA preparando o caminho. 🏆</>,
  (h, n) => <>Trabalho de time! A IA qualificou e a sua equipe fechou {h(n, "contrato", "contratos")} hoje. 🤝</>,
  (h, n) => <>Mais {h(n, "contrato", "contratos")} para a conta hoje: a sua equipe no comando e a IA de braço direito. 🚀</>,
];
const FRASES_QUALIFICADO: ((c: Hl, n: number) => ReactNode)[] = [
  (h, n) => <>A IA já deixou {h(n, "lead qualificado", "leads qualificados")} prontos para a sua equipe hoje. Contrato a caminho! 🚀</>,
  (h, n) => <>{h(n, "lead qualificado", "leads qualificados")} hoje esperando o toque da sua equipe para virar contrato. 💪</>,
  (h, n) => <>A IA fez a triagem e separou {h(n, "lead qualificado", "leads qualificados")} hoje. Agora é com a sua equipe! 🎯</>,
];
const FRASES_ATENDIDO: ((c: Hl, n: number) => ReactNode)[] = [
  (h, n) => <>A IA já atendeu {h(n, "pessoa", "pessoas")} hoje, ganhando tempo para a sua equipe focar em fechar. 👏</>,
  (h, n) => <>{h(n, "conversa", "conversas")} hoje com a IA dando apoio à sua equipe desde a primeira mensagem. ⚡</>,
  (h, n) => <>Seu escritório não parou: {h(n, "pessoa atendida", "pessoas atendidas")} hoje, com a IA de apoio ao time. 🙌</>,
];

function Frase({ pessoas, contratos, qualificados, noAr }: { pessoas: number; contratos: number | null; qualificados: number | null; noAr: boolean }) {
  const hl: Hl = (n, um, varios) => <span className="lc-hero__hl">{fmt(n)} {n === 1 ? um : varios}</span>;
  const dia = Math.floor(Date.now() / 86_400_000);
  const uma = <T,>(lista: T[]) => lista[dia % lista.length];
  const c = contratos ?? 0;
  const q = qualificados ?? 0;
  if (c > 0) return <>{uma(FRASES_CONTRATO)(hl, c)}</>;
  if (q > 0) return <>{uma(FRASES_QUALIFICADO)(hl, q)}</>;
  if (pessoas > 0) return <>{uma(FRASES_ATENDIDO)(hl, pessoas)}</>;
  return noAr
    ? <>A IA está no ar e pronta para apoiar a sua equipe em cada lead que chegar hoje. ✨</>
    : <>Sua IA está pronta para entrar no ar e apoiar a sua equipe. ✨</>;
}

export function SaudacaoHero({ d }: { d: DadosHero }) {
  const noAr = d.agentesNoAr > 0;
  const stats: { rotulo: string; valor: ReactNode }[] = [
    { rotulo: "conversas hoje", valor: <Conta v={d.pessoasHoje} /> },
    { rotulo: "leads qualificados", valor: <Conta v={d.qualificadosHoje} /> },
    { rotulo: "contratos assinados", valor: <Conta v={d.contratosHoje} /> },
  ];
  return (
    <section className="lc-hero" aria-label="Resumo de hoje">
      <div className="lc-hero__brilho" aria-hidden />
      <div className="lc-hero__linha">
        <span className="lc-hero__data">{dataDeHoje()}</span>
        <span className={`lc-hero__pilula${noAr ? "" : " is-off"}`}>
          <i aria-hidden />
          {noAr ? `IA atendendo · ${d.agentesNoAr} ${d.agentesNoAr === 1 ? "agente" : "agentes"} no ar` : "IA parada · nenhum agente no ar"}
        </span>
        {d.acao && <span className="lc-hero__acao">{d.acao}</span>}
      </div>
      <h1 className="lc-hero__titulo">{saudacaoDaHora()}, {d.nome}. <Frase pessoas={d.pessoasHoje} contratos={d.contratosHoje} qualificados={d.qualificadosHoje} noAr={noAr} /></h1>
      <dl className="lc-hero__stats">
        {stats.map((s) => (
          <div key={s.rotulo}><dt>{s.rotulo}</dt><dd>{s.valor}</dd></div>
        ))}
      </dl>
    </section>
  );
}
