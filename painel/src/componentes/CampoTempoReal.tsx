// O campo do Tempo real: cada agente no centro, ligado aos leads com quem a IA fala AGORA. Usado pela tela da equipe LawChat
// (telas/AdminTempoReal.tsx, todos os escritórios) e pela do escritório (telas/TempoRealDaConta.tsx, só a conta).
// Espaço + arrastar (ou só arrastar) navega, um toque no espaço vai ao próximo agente, a roda dá zoom. A linha e a bolinha
// mostram a fase (esperando, pensando, enviando, respondeu); 3 minutos parado e a bolinha some.
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from "react";
import { AlertTriangle, Bot, Check, Clock3, Maximize, Minus, Plus, Send, Users } from "lucide-react";
import { api } from "../api";
import { TelaEntrando } from "../telas/Atendimento";
import { Alerta } from "./ui";
import { IconeProduto, type ProdutoVisual } from "./IconeProduto";
import "../telas/tempoReal.css";

type Fase = "esperando" | "pensando" | "enviando" | "respondeu" | "equipe" | "erro";
export type Lead = { id: string; id_agente: string; id_escritorio: string; agente: string; escritorio: string; nome: string; etapa: string | null;
  fase: Fase; segundos: number; partes: number; total_partes: number | null; ultimo_autor: string | null; ultimo_texto: string | null; teste: boolean };
type Agente = { id: string; nome: string; id_escritorio: string; escritorio: string; produto_visual?: ProdutoVisual | null };
export type RespostaTempoReal = { liberado?: boolean; aviso?: string; leads: Lead[]; agentes: Agente[]; fica_s: number };
/** Lead no mapa: guarda o lugar (não pula quando outro sai) e a hora em que o contador foi lido. */
export type Ponto = Lead & { lugar: number; lidoEm: number; maximo: number; saindo?: boolean };

const CADA_MS = 2000;
const SAIDA_MS = 450;
const FASES: { v: Fase; rotulo: string }[] = [{ v: "esperando", rotulo: "Esperando o delay" }, { v: "pensando", rotulo: "Pensando" },
  { v: "enviando", rotulo: "Enviando" }, { v: "respondeu", rotulo: "Respondeu" }, { v: "equipe", rotulo: "Passou para a equipe" }, { v: "erro", rotulo: "Erro" }];
// Os mesmos emojis do Ao vivo e das etiquetas do CRM.
export const ETAPAS: Record<string, { emoji: string; nome: string }> = { sdr: { emoji: "📞", nome: "Qualificação" }, periododegraca: { emoji: "⏳", nome: "Período de Graça" },
  closer: { emoji: "🛒", nome: "Proposta" }, contratos: { emoji: "📄", nome: "Contrato" }, assinatura: { emoji: "✍️", nome: "Assinatura" },
  desqualificado: { emoji: "❌", nome: "Desqualificado" }, contrato_assinado: { emoji: "🎉", nome: "Assinado" } };
const NA_LEGENDA = ["sdr", "periododegraca", "closer", "contratos", "assinatura"];
const CONTA_PARA_TRAS: Fase[] = ["esperando", "respondeu", "equipe", "erro"];

function iniciais(nome: string): string {
  const p = nome.replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean);
  return ((Array.from(p[0] ?? "?")[0] ?? "?") + (Array.from(p[1] ?? "")[0] ?? "")).toUpperCase();
}

/** Segundos do ponto agora: conta para trás (espera e saída) ou para a frente (pensando e enviando). */
export function segundosAgora(p: Ponto, agora: number): number {
  const passou = (agora - p.lidoEm) / 1000;
  return Math.max(0, Math.round(CONTA_PARA_TRAS.includes(p.fase) ? p.segundos - passou : p.segundos + passou));
}

export function textoDaFase(l: Lead, s: number): string {
  if (l.fase === "esperando") return s > 0 ? `responde em ${s} s` : "na fila";
  if (l.fase === "pensando") return `pensando · ${s} s`;
  if (l.fase === "enviando") return l.total_partes ? `enviando ${Math.min(l.partes + 1, l.total_partes)} de ${l.total_partes}` : "enviando";
  if (l.fase === "equipe") return "foi para a equipe";
  if (l.fase === "erro") return "erro na resposta";
  return `respondeu · sai em ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

// Lugares em volta do agente: o 1º anel (8) e os de fora, na ordem que espalha melhor.
const ANEIS = [{ n: 8, rx: 148, ry: 128, ordem: [0, 4, 2, 6, 1, 5, 3, 7] }, { n: 14, rx: 292, ry: 226, ordem: [0, 7, 3, 10, 5, 12, 1, 8, 4, 11, 2, 9, 6, 13] },
  { n: 22, rx: 426, ry: 324, ordem: Array.from({ length: 22 }, (_, i) => (i * 9) % 22) }];
const CAIXAS = [{ w: 420, h: 390 }, { w: 708, h: 586 }, { w: 976, h: 782 }];
const SOBE = 16;                 // o centro fica um pouco acima do meio: embaixo de cada bolinha vão o nome e a fase
const LUGARES = ANEIS.flatMap((a, anel) => a.ordem.map((o) => {
  const ang = (o / a.n) * 2 * Math.PI - Math.PI / 2;
  return { x: Math.cos(ang) * a.rx, y: Math.sin(ang) * a.ry, anel };
}));

// Lugares possíveis dos agentes no campo, do centro para fora (o campo é mais largo que alto).
const PASSO = 35;
const VAGAS = Array.from({ length: 121 * 81 }, (_, n) => ({ x: ((n % 121) - 60) * PASSO, y: (Math.floor(n / 121) - 40) * PASSO }))
  .sort((a, b) => Math.hypot(a.x, a.y * 1.9) - Math.hypot(b.x, b.y * 1.9));
type Vaga = { x: number; y: number; anel: number };
const encosta = (a: Vaga, b: Vaga) => Math.abs(a.x - b.x) < (CAIXAS[a.anel].w + CAIXAS[b.anel].w) / 2 && Math.abs(a.y - b.y) < (CAIXAS[a.anel].h + CAIXAS[b.anel].h) / 2;

/** Encaixa os agentes sem encostar. Quem já está no campo fica onde está; só muda quem for empurrado por um que cresceu. */
function encaixar(antes: Map<string, Vaga>, agentes: { id: string; anel: number }[]): Map<string, Vaga> {
  const postos = new Map<string, Vaga>();
  const livre = (v: Vaga) => ![...postos.values()].some((o) => encosta(v, o));
  const ordem = [...agentes].sort((a, b) => Number(antes.has(b.id)) - Number(antes.has(a.id)) || b.anel - a.anel);
  for (const { id, anel } of ordem) {
    const velha = antes.get(id);
    const fica = velha && livre({ ...velha, anel });
    const vaga = fica ? velha : VAGAS.find((v) => livre({ ...v, anel })) ?? { x: 0, y: 0 };
    postos.set(id, { x: vaga.x, y: vaga.y, anel });
  }
  return postos;
}
type Camera = { x: number; y: number; z: number };
export type Grupo = { visual?: ProdutoVisual | null; id: string; nome: string; escritorio: string; pontos: Ponto[]; anel: number; x: number; y: number };
const ZOOM_MIN = 0.3, ZOOM_MAX = 2, CARTAO_W = 312;
const limitar = (n: number, a: number, b: number) => Math.min(b, Math.max(a, n));

function Icone({ fase }: { fase: Fase }) {
  if (fase === "esperando") return <Clock3 />;
  if (fase === "enviando") return <Send />;
  if (fase === "respondeu") return <Check />;
  if (fase === "equipe") return <Users />;
  if (fase === "erro") return <AlertTriangle />;
  return <span className="tr-pontos"><i /><i /><i /></span>;
}

function Constelacao({ g, agora, fica, aoAbrir }: { g: Grupo; agora: number; fica: number; aoAbrir: (id: string) => void }) {
  const { w, h } = CAIXAS[g.anel];
  const trabalhando = g.pontos.some((p) => !p.saindo && (p.fase === "pensando" || p.fase === "enviando"));
  return (
    <section className="tr-agente" aria-label={`${g.nome}, ${g.escritorio}`} style={{ width: w, height: h, transform: `translate(${g.x - w / 2}px, ${g.y - h / 2 + SOBE}px)` }}>
      <svg viewBox={`${-w / 2} ${SOBE - h / 2} ${w} ${h}`} aria-hidden="true">
        {g.pontos.map((p) => {
          const { x, y } = LUGARES[p.lugar];
          return <g key={p.id} className={`tr-linha f-${p.fase}${p.saindo ? " saindo" : ""}`}>
            <line className="tr-fio" x1={0} y1={0} x2={x} y2={y} pathLength={100} />
            <line className="tr-fluxo" x1={0} y1={0} x2={x} y2={y} />
          </g>;
        })}
      </svg>
      <div className={`tr-centro${trabalhando ? " ativo" : ""}`} style={{ top: h / 2 - SOBE }}><div className="tr-logo"><IconeProduto visual={g.visual} tamanho={60} /></div><b>{g.escritorio}</b><small>{g.nome}</small>
        {!g.pontos.length && <small className="tr-livre">Ligado, esperando lead</small>}</div>
      {g.pontos.map((p) => {
        const { x, y } = LUGARES[p.lugar];
        const s = segundosAgora(p, agora);
        const total = p.fase === "esperando" ? p.maximo : fica;
        const fracao = CONTA_PARA_TRAS.includes(p.fase) && total > 0 ? Math.min(1, s / total) : 1;
        return (
          <button key={p.id} type="button" onClick={() => aoAbrir(p.id)} title={p.ultimo_texto ?? undefined}
            className={`tr-lead f-${p.fase}${p.saindo ? " saindo" : ""}`}
            style={{ left: w / 2 + x, top: h / 2 - SOBE + y, "--dx": `${-x}px`, "--dy": `${-y}px` } as CSSProperties}>
            <span className="tr-bola">
              <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="24" className="tr-trilho" />
                <circle cx="26" cy="26" r="24" className="tr-anel" pathLength={100} strokeDasharray={`${fracao * 100} 100`} /></svg>
              <em>{iniciais(p.nome)}</em>
              {p.etapa && ETAPAS[p.etapa] && <span className="tr-etapa" role="img" aria-label={`Etapa: ${ETAPAS[p.etapa].nome}`} title={ETAPAS[p.etapa].nome}>{ETAPAS[p.etapa].emoji}</span>}
              <span className="tr-selo"><Icone fase={p.fase} /></span>
            </span>
            <span className="tr-nome">{p.nome}{p.teste && <i>teste</i>}</span>
            <span className="tr-estado">{textoDaFase(p, s)}</span>
          </button>
        );
      })}
    </section>
  );
}

/** O campo: todos os agentes num espaço só. Enquanto ninguém mexe, a câmera enquadra todos sozinha. */
export function Campo({ grupos, agora, fica, caiu, pausado = false, daConta = false, aoAbrir, cartao, children }: { grupos: Grupo[]; agora: number; fica: number;
  caiu: boolean; pausado?: boolean; daConta?: boolean; aoAbrir: (id: string) => void;
  /** Cartão preso à bolinha de um lead; acompanha o mapa e fecha com um clique no vazio. */
  cartao?: { id: string; conteudo: ReactNode; fechar: () => void } | null; children?: ReactNode }) {
  const caixa = useRef<HTMLDivElement>(null);
  const [tam, setTam] = useState({ w: 1000, h: 560 });
  const [cam, setCam] = useState<Camera>({ x: 0, y: 0, z: 1 });
  const [seguir, setSeguir] = useState(true);
  const [modo, setModo] = useState<"parado" | "espaco" | "arrastando">("parado");
  const espaco = useRef(false);
  const moveu = useRef(false);
  const arrasto = useRef<{ id: number; x: number; y: number; andou: boolean } | null>(null);
  const vez = useRef(-1);
  const atual = useRef({ grupos, tam, cam });
  atual.current = { grupos, tam, cam };

  useEffect(() => {
    const ver = new ResizeObserver(([e]) => setTam({ w: e.contentRect.width, h: e.contentRect.height }));
    if (caixa.current) ver.observe(caixa.current);
    return () => ver.disconnect();
  }, []);

  // Enquadrar todos: refaz quando um agente entra ou sai do campo, ou a janela muda de tamanho.
  const arranjo = grupos.map((g) => `${g.id}:${g.x}:${g.y}:${g.anel}`).join("|");
  useEffect(() => {
    const gs = atual.current.grupos;
    if (!seguir || !gs.length) return;
    const x0 = Math.min(...gs.map((g) => g.x - CAIXAS[g.anel].w / 2)), x1 = Math.max(...gs.map((g) => g.x + CAIXAS[g.anel].w / 2));
    const y0 = Math.min(...gs.map((g) => g.y - CAIXAS[g.anel].h / 2)), y1 = Math.max(...gs.map((g) => g.y + CAIXAS[g.anel].h / 2));
    setCam({ x: (x0 + x1) / 2, y: (y0 + y1) / 2 + SOBE, z: limitar(Math.min(tam.w / (x1 - x0), tam.h / (y1 - y0)), ZOOM_MIN, 1.15) });
  }, [arranjo, seguir, tam]);

  const zoom = useCallback((fator: number, px?: number, py?: number) => {
    setSeguir(false);
    setCam((c) => {
      const { tam: t } = atual.current;
      const z = limitar(c.z * fator, ZOOM_MIN, ZOOM_MAX);
      const dx = (px ?? t.w / 2) - t.w / 2, dy = (py ?? t.h / 2) - t.h / 2;
      return { x: c.x + dx / c.z - dx / z, y: c.y + dy / c.z - dy / z, z };
    });
  }, []);

  // A roda precisa de ouvinte não passivo para não rolar a página junto.
  useEffect(() => {
    const no = caixa.current;
    if (!no) return;
    const rodar = (e: WheelEvent) => {
      e.preventDefault();
      const r = no.getBoundingClientRect();
      zoom(Math.exp(-limitar(e.deltaY, -120, 120) * 0.0016), e.clientX - r.left, e.clientY - r.top);
    };
    no.addEventListener("wheel", rodar, { passive: false });
    return () => no.removeEventListener("wheel", rodar);
  }, [zoom]);

  // Espaço: segurar e arrastar move o campo; um toque vai ao próximo agente com conversa.
  useEffect(() => {
    if (pausado) return;
    const digitando = (e: KeyboardEvent) => e.target instanceof HTMLElement && Boolean(e.target.closest("input, textarea, select, [role=combobox], [role=listbox], [contenteditable=true]"));
    const desce = (e: KeyboardEvent) => {
      if (e.code !== "Space" || digitando(e)) return;
      e.preventDefault();
      if (espaco.current) return;
      espaco.current = true; moveu.current = false;
      setModo((m) => (m === "arrastando" ? m : "espaco"));
    };
    const sobe = (e: KeyboardEvent) => {
      if (e.code !== "Space" || !espaco.current) return;
      e.preventDefault();
      espaco.current = false;
      setModo((m) => (m === "arrastando" ? m : "parado"));
      const { grupos: gs, cam: c } = atual.current;
      if (moveu.current || !gs.length) return;
      vez.current = (vez.current + 1) % gs.length;
      const g = gs[vez.current];
      setSeguir(false);
      setCam({ x: g.x, y: g.y + SOBE, z: Math.max(c.z, 1) });
    };
    const solta = () => { espaco.current = false; arrasto.current = null; setModo("parado"); };
    window.addEventListener("keydown", desce);
    window.addEventListener("keyup", sobe);
    window.addEventListener("blur", solta);
    return () => { solta(); window.removeEventListener("keydown", desce); window.removeEventListener("keyup", sobe); window.removeEventListener("blur", solta); };
  }, [pausado]);

  const comecar = (e: PointerEvent<HTMLDivElement>) => {
    const alvo = e.target as HTMLElement;
    if (e.button === 2 || alvo.closest(".tr-controles, .tr-cartao, .tr-por-cima") || (!espaco.current && e.button === 0 && alvo.closest("button"))) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    arrasto.current = { id: e.pointerId, x: e.clientX, y: e.clientY, andou: false };
    setModo("arrastando");
  };
  const mover = (e: PointerEvent<HTMLDivElement>) => {
    const a = arrasto.current;
    if (!a || a.id !== e.pointerId) return;
    const dx = e.clientX - a.x, dy = e.clientY - a.y;
    if (!dx && !dy) return;
    a.x = e.clientX; a.y = e.clientY; a.andou = true; moveu.current = true;
    setSeguir(false);
    setCam((c) => ({ ...c, x: c.x - dx / c.z, y: c.y - dy / c.z }));
  };
  const terminar = (e: PointerEvent<HTMLDivElement>) => {
    if (arrasto.current?.id !== e.pointerId) return;
    if (!arrasto.current.andou) cartao?.fechar();
    arrasto.current = null;
    setModo(espaco.current ? "espaco" : "parado");
  };
  const vivos = grupos.flatMap((g) => g.pontos.filter((p) => !p.saindo));
  const ox = tam.w / 2 - cam.x * cam.z, oy = tam.h / 2 - cam.y * cam.z;
  // O cartão segue a bolinha; se o lead sair do mapa, fica onde estava até fechar.
  const lugarDoCartao = useRef<{ id: string; x: number; y: number } | null>(null);
  if (cartao) {
    const g = grupos.find((x) => x.pontos.some((p) => p.id === cartao.id));
    const ponto = g?.pontos.find((p) => p.id === cartao.id);
    if (g && ponto) lugarDoCartao.current = { id: cartao.id, x: g.x + LUGARES[ponto.lugar].x, y: g.y + LUGARES[ponto.lugar].y };
  }
  const preso = cartao && lugarDoCartao.current?.id === cartao.id ? lugarDoCartao.current : null;
  const estiloDoCartao = (): CSSProperties => {
    const x = ox + preso!.x * cam.z, y = oy + preso!.y * cam.z, folga = 34 * cam.z + 12;
    const largura = Math.min(CARTAO_W, tam.w - 20);
    const esquerda = x + folga + largura <= tam.w - 10 ? x + folga : x - folga - largura;
    return { width: largura, left: limitar(esquerda, 10, Math.max(10, tam.w - largura - 10)), top: limitar(y - 60, 10, Math.max(10, tam.h - 330)) };
  };
  return (
    <div ref={caixa} className={`panel tr-campo ${modo}`} onPointerDown={comecar} onPointerMove={mover} onPointerUp={terminar} onPointerCancel={terminar}
      style={{ backgroundPosition: `${ox}px ${oy}px`, backgroundSize: `${22 * cam.z}px ${22 * cam.z}px` }}>
      <div className="tr-mundo" style={{ transform: `translate(${ox}px, ${oy}px) scale(${cam.z})` }}>
        {grupos.map((g) => <Constelacao key={g.id} g={g} agora={agora} fica={fica} aoAbrir={aoAbrir} />)}
      </div>
      {!grupos.length && <div className="tr-vazio"><span><Bot /></span><b>Nenhuma conversa neste momento</b>
        <p>Assim que um lead escrever, ele aparece aqui ligado ao agente.</p></div>}
      <div className={`tr-vivo${caiu ? " caiu" : ""}`}><i />{caiu ? "Sem conexão, tentando de novo" : <><b>{vivos.length}</b> {vivos.length === 1 ? "conversa agora" : "conversas agora"}</>}</div>
      <div className="tr-legenda">
        <p>{FASES.map((f) => { const n = vivos.filter((p) => p.fase === f.v).length;
          return !n && (f.v === "equipe" || f.v === "erro") ? null : <span key={f.v} className={`f-${f.v}`}><i />{daConta && f.v === "esperando" ? "Lendo o lead" : f.rotulo} <b>{n}</b></span>; })}</p>
        <p>{NA_LEGENDA.map((e) => <span key={e}>{ETAPAS[e].emoji} {ETAPAS[e].nome}</span>)}</p>
      </div>
      <div className="tr-controles">
        <button type="button" onClick={() => zoom(1.25)} aria-label="Aproximar" title="Aproximar"><Plus size={20} /></button>
        <span>{Math.round(cam.z * 100)}%</span>
        <button type="button" onClick={() => zoom(1 / 1.25)} aria-label="Afastar" title="Afastar"><Minus size={20} /></button>
        <button type="button" className={seguir ? "on" : ""} onClick={() => { vez.current = -1; setSeguir(true); }} aria-label="Ver todos"
          title="Ver todos. Espaço: próximo agente. Espaço + arrastar: mover"><Maximize size={18} /></button>
      </div>
      {children}
      {cartao && preso && <div className="tr-cartao" style={estiloDoCartao()}>{cartao.conteudo}</div>}
    </div>
  );
}

/** Chama `ler` agora e a cada 2 s, uma por vez; com a aba do navegador escondida, para (e volta ao mostrar). */
export function useRepetir(ler: () => Promise<void>, aoErro: (e: string | null) => void) {
  useEffect(() => {
    let vivo = true;
    let relogio = 0;
    const passo = async () => {
      window.clearTimeout(relogio);
      if (!document.hidden) {
        try { await ler(); if (vivo) aoErro(null); } catch (e) { if (vivo) aoErro((e as Error).message); }
      }
      if (vivo) relogio = window.setTimeout(() => void passo(), CADA_MS);
    };
    void passo();
    return () => { vivo = false; window.clearTimeout(relogio); };
  }, [ler, aoErro]);
}

const ARQUIVO_DO_PAINEL = /\/assets\/index-[\w-]+\.js/;

/** Esta tela fica aberta o dia todo: quando sai uma versão nova do painel, recarrega sozinha (nunca com a conversa
 * aberta, para não cortar um áudio). Confere a cada minuto qual é o arquivo principal do index.html. */
export function useVersaoNova(ocupado: boolean) {
  const [nova, setNova] = useState(false);
  useEffect(() => {
    const atual = [...document.scripts].map((x) => x.src.match(ARQUIVO_DO_PAINEL)?.[0]).find(Boolean);
    if (!atual) return;                                      // desenvolvimento: não há arquivo com versão no nome
    const t = window.setInterval(async () => {
      try {
        const publicada = (await (await fetch("/", { cache: "no-store" })).text()).match(ARQUIVO_DO_PAINEL)?.[0];
        if (publicada && publicada !== atual) setNova(true);
      } catch { /* sem conexão ou servidor reiniciando: tenta no próximo minuto */ }
    }, 60_000);
    return () => window.clearInterval(t);
  }, []);
  useEffect(() => { if (nova && !ocupado) window.location.reload(); }, [nova, ocupado]);
}

/** Junta a leitura nova aos pontos da tela: quem continua mantém o lugar, quem chega pega o 1º vago do agente, quem saiu
 * fica mais um instante para a animação de saída. */
function juntar(antes: Ponto[], leads: Lead[], agora: number): Ponto[] {
  const porId = new Map(antes.map((p) => [p.id, p]));
  const ids = new Set(leads.map((l) => l.id));
  const ocupados = new Map<string, Set<number>>();
  const ocupar = (agente: string, lugar: number) => { const o = ocupados.get(agente) ?? new Set<number>(); o.add(lugar); ocupados.set(agente, o); };
  const saindo = antes.filter((p) => !ids.has(p.id) && !p.saindo).map((p) => ({ ...p, saindo: true }));
  for (const p of antes) if (ids.has(p.id)) ocupar(p.id_agente, p.lugar);
  for (const p of saindo) ocupar(p.id_agente, p.lugar);
  const novos: Ponto[] = [];
  for (const l of leads) {
    const p = porId.get(l.id);
    let lugar = p && p.id_agente === l.id_agente ? p.lugar : -1;
    if (lugar < 0) {
      lugar = LUGARES.findIndex((_, i) => !ocupados.get(l.id_agente)?.has(i));
      if (lugar < 0) continue;                              // mais de 44 ao mesmo tempo num agente: conta, mas não desenha
      ocupar(l.id_agente, lugar);
    }
    const maximo = Math.max(l.segundos, p?.fase === "esperando" && l.fase === "esperando" ? p.maximo : 0);
    novos.push({ ...l, lugar, lidoEm: agora, maximo });
  }
  return [...novos, ...saindo];
}

/** Enquanto a primeira leitura não chega: o carregamento da plataforma, no lugar do esqueleto de página. */
export function AbrindoTempoReal({ erro }: { erro?: string | null }) {
  if (erro) return <div className="tr-sem-leitura"><Alerta tipo="bad">{erro}</Alerta></div>;
  return <div role="status"><TelaEntrando titulo="Abrindo o Tempo real" texto="Buscando com quem a IA está falando agora…" /></div>;
}

/** Lê o mapa de `caminho` a cada 2 s e monta os grupos. `comParados`: agente ligado sem conversa também aparece. */
export function useTempoReal(caminho: string, { ocupado = false, comParados = false } = {}) {
  const [dados, setDados] = useState<RespostaTempoReal | null>(null);
  const [pontos, setPontos] = useState<Ponto[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [agora, setAgora] = useState(() => Date.now());
  const ler = useCallback(async () => {
    const r = await api<RespostaTempoReal>(caminho);
    const t = Date.now();
    setDados(r); setAgora(t);
    setPontos((antes) => juntar(antes, r.leads, t));
  }, [caminho]);
  useRepetir(ler, setErro);
  useVersaoNova(ocupado);
  useEffect(() => { const t = window.setInterval(() => setAgora(Date.now()), 1000); return () => window.clearInterval(t); }, []);
  const temSaindo = pontos.some((p) => p.saindo);
  useEffect(() => {
    if (!temSaindo) return;
    const t = window.setTimeout(() => setPontos((a) => a.filter((p) => !p.saindo)), SAIDA_MS);
    return () => window.clearTimeout(t);
  }, [temSaindo]);

  const postos = useRef(new Map<string, Vaga>());
  const agentes = dados?.agentes;
  const grupos = useMemo<Grupo[]>(() => {
    const m = new Map<string, Ponto[]>();
    if (comParados) for (const a of agentes ?? []) m.set(a.id, []);
    for (const p of pontos) m.set(p.id_agente, [...(m.get(p.id_agente) ?? []), p]);
    postos.current = encaixar(postos.current, [...m].map(([id, ps]) => ({ id, anel: Math.max(0, ...ps.map((p) => LUGARES[p.lugar].anel)) })));
    const porId = new Map(agentes?.map((a) => [a.id, a]));
    return [...m].map(([id, ps]) => {
      const a = porId.get(id);
      return { id, pontos: ps, visual: a?.produto_visual, nome: a?.nome ?? ps[0].agente, escritorio: a?.escritorio ?? ps[0].escritorio, ...postos.current.get(id)! };
    }).sort((a, b) => a.y - b.y || a.x - b.x);
  }, [pontos, agentes, comParados]);
  return { dados, erro, agora, grupos, pontos };
}
