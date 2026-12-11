// Placas de mérito do Painel inicial (pedido do dono, 10/12): uma placa por marca de contratos assinados, no desenho do
// artefato "Placas de mérito por nível" (acrílico na base escura com a marca LawChat). A placa é desenhada num quadro de
// 360 × 360 e escalada para o tamanho pedido; flutua, brilha e solta faíscas (sem animação para quem pede menos movimento).
import { useRef, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import iconeLawChat from "@/assets/lawchat-icone.svg";
import "./placaMerito.css";

export interface NivelPlaca {
  marca: number;
  chave: string;
  nome: string;
  /** Claro, médio e escuro da cor do nível (selo, faixa e brilho). */
  cor: [string, string, string];
  /** Degradê do número (de cima para baixo). */
  numero: [string, string];
  /** Base onde a placa fica (de cima para baixo). */
  base: [string, string];
  /** Fundo do quadro (de cima para baixo). */
  fundo: [string, string];
  icone: "estrela" | "trofeu" | "diamante" | "coroa";
  louros?: boolean;
}

export const NIVEIS_PLACA: NivelPlaca[] = [
  { marca: 1, chave: "cristal", nome: "Cristal", cor: ["#B9F5C9", "#3FD56A", "#0A8A2E"], numero: ["#2BD45A", "#05581F"], base: ["#17402A", "#061A0D"], fundo: ["#F7FCF9", "#E4F2E8"], icone: "estrela" },
  { marca: 10, chave: "turquesa", nome: "Turquesa", cor: ["#A7F3EF", "#14B8A6", "#0F766E"], numero: ["#2DD4BF", "#0F5F59"], base: ["#134E4A", "#042F2C"], fundo: ["#F0FDFB", "#D3F3EE"], icone: "estrela" },
  { marca: 20, chave: "esmeralda", nome: "Esmeralda", cor: ["#6BEA8E", "#00BC33", "#07762A"], numero: ["#2BD45A", "#05581F"], base: ["#17402A", "#061A0D"], fundo: ["#F3FBF5", "#D9EEDF"], icone: "trofeu" },
  { marca: 50, chave: "bronze", nome: "Bronze", cor: ["#F2C29A", "#C9814A", "#7A4420"], numero: ["#D88A4F", "#6E3A14"], base: ["#5A3418", "#2A170A"], fundo: ["#FCF6F1", "#F1E1D3"], icone: "trofeu" },
  { marca: 100, chave: "prata", nome: "Prata", cor: ["#EEF1F5", "#AEB6C2", "#6B7480"], numero: ["#9AA3AF", "#3F4752"], base: ["#374151", "#111827"], fundo: ["#F6F8FA", "#E4E8EE"], icone: "trofeu" },
  { marca: 200, chave: "ouro", nome: "Ouro", cor: ["#FDE68A", "#E2B33C", "#A87A12"], numero: ["#F2C14E", "#8A5A0B"], base: ["#17402A", "#061A0D"], fundo: ["#FFFCF0", "#FAEFC8"], icone: "trofeu" },
  { marca: 500, chave: "ouro-imperial", nome: "Ouro Imperial", cor: ["#FDE68A", "#E2B33C", "#A87A12"], numero: ["#F2C14E", "#8A5A0B"], base: ["#17402A", "#061A0D"], fundo: ["#FFFBEB", "#F7E7B6"], icone: "trofeu", louros: true },
  { marca: 1000, chave: "diamante", nome: "Diamante", cor: ["#E0E7FF", "#93A5D9", "#4C5C9A"], numero: ["#7D8FD6", "#2E3A78"], base: ["#1E2A4A", "#0B1226"], fundo: ["#F5F7FF", "#E2E7FA"], icone: "diamante" },
  { marca: 2000, chave: "lenda", nome: "Lenda", cor: ["#FFF1B8", "#E9B949", "#9A6B10"], numero: ["#F2C14E", "#8A5A0B"], base: ["#1F1A10", "#0A0804"], fundo: ["#FFF8E6", "#EEF6EF"], icone: "coroa" },
];

/** Nível atual (o maior já batido) e o próximo, para o total de contratos assinados. */
export function nivelDaConta(total: number): { atual: NivelPlaca | null; proximo: NivelPlaca | null } {
  let atual: NivelPlaca | null = null;
  for (const n of NIVEIS_PLACA) if (total >= n.marca) atual = n;
  const proximo = NIVEIS_PLACA.find((n) => n.marca > total) ?? null;
  return { atual, proximo };
}

const fmt = (n: number) => n.toLocaleString("pt-BR");

function Icone({ tipo }: { tipo: NivelPlaca["icone"] }) {
  const p = { fill: "none", stroke: "#fff", strokeWidth: 1.9, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (tipo === "estrela") return <svg viewBox="0 0 24 24" {...p}><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" /></svg>;
  if (tipo === "diamante") return <svg viewBox="0 0 24 24" {...p}><path d="M6 4h12l3 5-9 11L3 9z" /><path d="M3 9h18M9 4l3 16 3-16" /></svg>;
  if (tipo === "coroa") return <svg viewBox="0 0 24 24" {...p}><path d="M4 8l4 4 4-7 4 7 4-4-2 10H6z" /><path d="M6 21h12" /></svg>;
  return <svg viewBox="0 0 24 24" {...p}><path d="M8 4h8v5a4 4 0 0 1-8 0V4z" /><path d="M8 6H5a2 2 0 0 0 2 4h1" /><path d="M16 6h3a2 2 0 0 1-2 4h-1" /><path d="M12 13v4" /><path d="M8.5 20h7" /><path d="M9.5 17h5v3h-5z" /></svg>;
}

function Louro({ lado }: { lado: "e" | "d" }) {
  return (
    <svg className={`pm-louro pm-louro-${lado}`} viewBox="0 0 40 90" aria-hidden>
      {[0, 1, 2, 3, 4].map((i) => <ellipse key={i} cx={lado === "e" ? 20 - i * 1.5 : 20 + i * 1.5} cy={78 - i * 16} rx="6" ry="11"
        transform={`rotate(${lado === "e" ? -30 : 30} ${20} ${78 - i * 16})`} />)}
    </svg>
  );
}

/** A placa de um nível. `bloqueada` = ainda não batida (cinza, sem brilho). `tamanho` em px (largura = altura). */
export function PlacaMerito({ nivel, tamanho = 180, bloqueada = false, animada = true, rotulo }: {
  nivel: NivelPlaca; tamanho?: number; bloqueada?: boolean; animada?: boolean; rotulo?: ReactNode;
}) {
  const lenda = nivel.chave === "lenda";
  const numero = lenda ? `+${fmt(nivel.marca)}` : nivel.marca === 1 ? "1º" : fmt(nivel.marca);
  const vars = {
    "--pm-c1": nivel.cor[0], "--pm-c2": nivel.cor[1], "--pm-c3": nivel.cor[2],
    "--pm-n1": nivel.numero[0], "--pm-n2": nivel.numero[1],
    "--pm-b1": nivel.base[0], "--pm-b2": nivel.base[1],
    "--pm-f1": nivel.fundo[0], "--pm-f2": nivel.fundo[1],
    width: tamanho, height: tamanho,
  } as CSSProperties;
  // Inclina em 3D seguindo o mouse (só a placa viva).
  const raiz = useRef<HTMLDivElement>(null);
  const mover = (e: MouseEvent) => {
    const el = raiz.current; if (!el || !animada || bloqueada) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty("--pm-rx", `${(((e.clientY - r.top) / r.height) - 0.5) * -14}deg`);
    el.style.setProperty("--pm-ry", `${(((e.clientX - r.left) / r.width) - 0.5) * 16}deg`);
  };
  const sair = () => { raiz.current?.style.setProperty("--pm-rx", "0deg"); raiz.current?.style.setProperty("--pm-ry", "0deg"); };
  return (
    <div ref={raiz} onMouseMove={mover} onMouseLeave={sair}
      className={`pm ${bloqueada ? "pm-bloq" : ""} ${animada && !bloqueada ? "pm-viva" : ""}`} style={vars}
      role="img" aria-label={`Placa de mérito nível ${nivel.nome}: ${numero} ${nivel.marca === 1 ? "contrato assinado" : "contratos assinados"}${bloqueada ? " (ainda não conquistada)" : ""}`}>
      <div className="pm-quadro" style={{ transform: `scale(${tamanho / 360})` }}>
        <div className="pm-pontos" aria-hidden />
        <div className="pm-halo" aria-hidden />
        {!bloqueada && <div className="pm-faiscas" aria-hidden>{[0, 1, 2, 3, 4, 5].map((i) => <i key={i} />)}</div>}
        <div className="pm-sombra" aria-hidden />
        {!bloqueada && animada && <div className="pm-onda" aria-hidden />}
        <div className="pm-inclina"><div className="pm-flutua">
          <div className="pm-costas" aria-hidden />
          <div className="pm-placa">
            <div className="pm-reflexo" aria-hidden />
            {!bloqueada && <div className="pm-brilho" aria-hidden />}
            {["tl", "tr", "bl", "br"].map((c) => <span key={c} className={`pm-parafuso pm-${c}`} aria-hidden />)}
            <div className="pm-conteudo">
              <div className="pm-topo">
                <span className="pm-medalha"><Icone tipo={nivel.icone} /></span>
                <span className="pm-titulo"><i />PLACA DE MÉRITO<i /></span>
                <span className="pm-selo">NÍVEL {nivel.nome.toUpperCase()}</span>
              </div>
              <div className="pm-meio">
                <span className="pm-frase">{lenda ? "ultrapassou a marca de" : nivel.marca === 1 ? "conquistou seu" : "bateu a marca de"}</span>
                <span className="pm-num-linha">
                  {nivel.louros && <Louro lado="e" />}
                  <b className={`pm-num${numero.length >= 6 ? " pm-num-6" : numero.length >= 5 ? " pm-num-5" : ""}`}>{numero}</b>
                  {nivel.louros && <Louro lado="d" />}
                </span>
                <span className="pm-rodape">{nivel.marca === 1 ? "contrato assinado" : "contratos assinados"}</span>
              </div>
              <span className="pm-espaco">{rotulo}</span>
            </div>
          </div>
          <div className="pm-friso" aria-hidden />
          <div className="pm-base">
            <i aria-hidden />
            <span className="pm-marca"><img src={iconeLawChat} alt="" /><b>law</b>chat</span>
            <i aria-hidden />
          </div>
        </div></div>
      </div>
      {bloqueada && <span className="pm-cadeado" aria-hidden><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg></span>}
    </div>
  );
}

export default PlacaMerito;
