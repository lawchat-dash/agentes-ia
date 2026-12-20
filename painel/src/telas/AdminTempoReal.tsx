// Superadmin > Tempo real (dono, 19/12): um campo só com todos os escritórios; cada agente ligado aos leads com quem a
// IA fala AGORA. Espaço + arrastar (ou só arrastar) navega, um toque no espaço vai ao próximo agente, a roda dá zoom. A linha e a
// bolinha mostram a fase (esperando, pensando, enviando, respondeu); 3 minutos parado e a bolinha some. O clique abre a
// conversa ao vivo num pop-up. Dados: GET /api/admin/tempo-real a cada 2 s (app/gestao/rotas_tempo_real.py).
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Bot, Check, Clock3, ExternalLink, FileText, Maximize, Minus, Plus, Send, Users, X } from "lucide-react";
import { api } from "../api";
import { Carregando } from "../componentes/ui";
import { IconeProduto, type ProdutoVisual } from "../componentes/IconeProduto";
import "./tempoReal.css";

type Fase = "esperando" | "pensando" | "enviando" | "respondeu" | "equipe" | "erro";
type Lead = { id: string; id_agente: string; id_escritorio: string; agente: string; escritorio: string; nome: string; etapa: string | null;
  fase: Fase; segundos: number; partes: number; total_partes: number | null; ultimo_autor: string | null; ultimo_texto: string | null; teste: boolean };
type Agente = { id: string; nome: string; id_escritorio: string; escritorio: string; produto_visual?: ProdutoVisual | null };
type Resposta = { leads: Lead[]; agentes: Agente[]; fica_s: number };
type Parte = { tipo: string; texto: string | null; url: string | null };
/** entendido: o que a IA ouviu no áudio ou leu na foto/no documento. */
type Mensagem = Parte & { id: string; autor: "lead" | "ia" | "humano"; entendido: string | null; falhou: boolean; em: string };
type Conversa = { id: string; nome: string; escritorio: string; agente: string | null; vivo: Lead | null; a_enviar: Parte[]; mensagens: Mensagem[] };
/** Lead no mapa: guarda o lugar (não pula quando outro sai) e a hora em que o contador foi lido. */
type Ponto = Lead & { lugar: number; lidoEm: number; maximo: number; saindo?: boolean };

const CADA_MS = 2000;
const SAIDA_MS = 450;
const FASES: { v: Fase; rotulo: string }[] = [{ v: "esperando", rotulo: "Esperando o delay" }, { v: "pensando", rotulo: "Pensando" },
  { v: "enviando", rotulo: "Enviando" }, { v: "respondeu", rotulo: "Respondeu" }, { v: "equipe", rotulo: "Passou para a equipe" }, { v: "erro", rotulo: "Erro" }];
// Os mesmos emojis do Ao vivo e das etiquetas do CRM.
const ETAPAS: Record<string, { emoji: string; nome: string }> = { sdr: { emoji: "📞", nome: "Qualificação" }, periododegraca: { emoji: "⏳", nome: "Período de Graça" },
  closer: { emoji: "🛒", nome: "Proposta" }, contratos: { emoji: "📄", nome: "Contrato" }, assinatura: { emoji: "✍️", nome: "Assinatura" },
  desqualificado: { emoji: "❌", nome: "Desqualificado" }, contrato_assinado: { emoji: "🎉", nome: "Assinado" } };
const NA_LEGENDA = ["sdr", "periododegraca", "closer", "contratos", "assinatura"];
const CONTA_PARA_TRAS: Fase[] = ["esperando", "respondeu", "equipe", "erro"];

function iniciais(nome: string): string {
  const p = nome.replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean);
  return ((Array.from(p[0] ?? "?")[0] ?? "?") + (Array.from(p[1] ?? "")[0] ?? "")).toUpperCase();
}

/** Segundos do ponto agora: conta para trás (espera e saída) ou para a frente (pensando e enviando). */
function segundosAgora(p: Ponto, agora: number): number {
  const passou = (agora - p.lidoEm) / 1000;
  return Math.max(0, Math.round(CONTA_PARA_TRAS.includes(p.fase) ? p.segundos - passou : p.segundos + passou));
}

function textoDaFase(l: Lead, s: number): string {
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
type Grupo = { visual?: ProdutoVisual | null; id: string; nome: string; escritorio: string; pontos: Ponto[]; anel: number; x: number; y: number };
const ZOOM_MIN = 0.3, ZOOM_MAX = 2;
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
      <div className={`tr-centro${trabalhando ? " ativo" : ""}`} style={{ top: h / 2 - SOBE }}><div className="tr-logo"><IconeProduto visual={g.visual} tamanho={60} /></div><b>{g.escritorio}</b><small>{g.nome}</small></div>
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
function Campo({ grupos, agora, fica, caiu, pausado, aoAbrir }: { grupos: Grupo[]; agora: number; fica: number; caiu: boolean; pausado: boolean;
  aoAbrir: (id: string) => void }) {
  const caixa = useRef<HTMLDivElement>(null);
  const [tam, setTam] = useState({ w: 1000, h: 560 });
  const [cam, setCam] = useState<Camera>({ x: 0, y: 0, z: 1 });
  const [seguir, setSeguir] = useState(true);
  const [modo, setModo] = useState<"parado" | "espaco" | "arrastando">("parado");
  const espaco = useRef(false);
  const moveu = useRef(false);
  const arrasto = useRef<{ id: number; x: number; y: number } | null>(null);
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
    if (e.button === 2 || alvo.closest(".tr-controles") || (!espaco.current && e.button === 0 && alvo.closest("button"))) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    arrasto.current = { id: e.pointerId, x: e.clientX, y: e.clientY };
    setModo("arrastando");
  };
  const mover = (e: PointerEvent<HTMLDivElement>) => {
    const a = arrasto.current;
    if (!a || a.id !== e.pointerId) return;
    const dx = e.clientX - a.x, dy = e.clientY - a.y;
    if (!dx && !dy) return;
    a.x = e.clientX; a.y = e.clientY; moveu.current = true;
    setSeguir(false);
    setCam((c) => ({ ...c, x: c.x - dx / c.z, y: c.y - dy / c.z }));
  };
  const terminar = (e: PointerEvent<HTMLDivElement>) => {
    if (arrasto.current?.id !== e.pointerId) return;
    arrasto.current = null;
    setModo(espaco.current ? "espaco" : "parado");
  };
  const vivos = grupos.flatMap((g) => g.pontos.filter((p) => !p.saindo));
  const ox = tam.w / 2 - cam.x * cam.z, oy = tam.h / 2 - cam.y * cam.z;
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
          return !n && (f.v === "equipe" || f.v === "erro") ? null : <span key={f.v} className={`f-${f.v}`}><i />{f.rotulo} <b>{n}</b></span>; })}</p>
        <p>{NA_LEGENDA.map((e) => <span key={e}>{ETAPAS[e].emoji} {ETAPAS[e].nome}</span>)}</p>
      </div>
      <div className="tr-controles">
        <button type="button" onClick={() => zoom(1.25)} aria-label="Aproximar" title="Aproximar"><Plus size={20} /></button>
        <span>{Math.round(cam.z * 100)}%</span>
        <button type="button" onClick={() => zoom(1 / 1.25)} aria-label="Afastar" title="Afastar"><Minus size={20} /></button>
        <button type="button" className={seguir ? "on" : ""} onClick={() => { vez.current = -1; setSeguir(true); }} aria-label="Ver todos"
          title="Ver todos. Espaço: próximo escritório. Espaço + arrastar: mover"><Maximize size={18} /></button>
      </div>
    </div>
  );
}

/** Texto como no WhatsApp: *negrito*, _itálico_ e links que abrem. */
function TextoDoChat({ texto }: { texto: string }) {
  return <p>{texto.split(/(https?:\/\/[^\s<>]+|\*[^*\n]+\*|(?<![\p{L}\p{N}])_[^_\n]+_(?![\p{L}\p{N}]))/u).map((t, i) => {
    if (i % 2 === 0) return t;
    if (t.startsWith("http")) return <a key={i} href={t} target="_blank" rel="noopener noreferrer">{t}</a>;
    return t.startsWith("*") ? <strong key={i}>{t.slice(1, -1)}</strong> : <em key={i}>{t.slice(1, -1)}</em>;
  })}</p>;
}

const NOME_DO_TIPO: Record<string, string> = { audio: "Áudio", video: "Vídeo", imagem: "Foto", documento: "Documento", figurinha: "Figurinha" };

function Arquivo({ tipo, url }: { tipo: string; url: string }) {
  const [falhou, setFalhou] = useState(false);
  const abrir = (texto: string) => <a className="tr-abrir" href={url} target="_blank" rel="noopener noreferrer"><ExternalLink size={13} />{texto}</a>;
  const nome = NOME_DO_TIPO[tipo] ?? "Arquivo";
  if (falhou) return <div className="tr-arquivo"><span className="tr-doc"><FileText size={18} />Não abriu aqui</span>{abrir(`Abrir ${nome.toLowerCase()}`)}</div>;
  if (tipo === "audio") return <div className="tr-arquivo"><audio controls preload="metadata" src={url} onError={() => setFalhou(true)} />{abrir("Abrir áudio")}</div>;
  if (tipo === "video") return <div className="tr-arquivo"><video controls preload="metadata" playsInline src={url} onError={() => setFalhou(true)} />{abrir("Abrir vídeo")}</div>;
  if (tipo === "imagem" || tipo === "figurinha") return (
    <a className={`tr-foto${tipo === "figurinha" ? " figurinha" : ""}`} href={url} target="_blank" rel="noopener noreferrer" title="Abrir em tamanho real">
      <img src={url} alt={`${nome} da conversa`} referrerPolicy="no-referrer" onError={() => setFalhou(true)} /></a>);
  const ext = url.split("?")[0].split(".").pop() ?? "";
  return <div className="tr-arquivo"><span className="tr-doc"><FileText size={18} />Documento{ext.length <= 4 ? ` ${ext.toUpperCase()}` : ""}</span>{abrir("Abrir documento")}</div>;
}

/** O que a IA entendeu do arquivo. Texto longo abre fechado, para não empurrar a conversa. */
function Entendido({ tipo, texto }: { tipo: string; texto: string }) {
  const longo = texto.length > 260;
  const [aberto, setAberto] = useState(false);
  return (
    <div className="tr-entendido">
      <span>{tipo === "audio" || tipo === "video" ? "Transcrição" : "O que a IA leu"}</span>
      <p className={longo && !aberto ? "corta" : ""}>{texto}</p>
      {longo && <button type="button" onClick={() => setAberto(!aberto)}>{aberto ? "Mostrar menos" : "Ver tudo"}</button>}
    </div>
  );
}

const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

function Balao({ m, rodape, classe }: { m: Parte & Partial<Mensagem>; rodape: string; classe: string }) {
  return (
    <div className={`tr-msg ${classe}${m.url ? " com-arquivo" : ""}`}>
      {m.autor === "humano" && <small>Equipe</small>}
      {m.url && <Arquivo tipo={m.tipo} url={m.url} />}
      {m.texto && <TextoDoChat texto={m.texto} />}
      {m.entendido && <Entendido tipo={m.tipo} texto={m.entendido} />}
      <time>{m.falhou && <b>Não entregue · </b>}{rodape}</time>
    </div>
  );
}

function PainelConversa({ id, aoFechar }: { id: string; aoFechar: () => void }) {
  const [c, setC] = useState<Conversa | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const caixa = useRef<HTMLDivElement>(null);
  const noFim = useRef(true);
  const ler = useCallback(async () => { setC(await api<Conversa>(`/admin/tempo-real/${id}`)); }, [id]);
  useEffect(() => { setC(null); noFim.current = true; }, [id]);
  useRepetir(ler, setErro);
  useEffect(() => {
    const fechar = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); };
    window.addEventListener("keydown", fechar);
    return () => window.removeEventListener("keydown", fechar);
  }, [aoFechar]);
  // Foto e vídeo só ganham altura depois de carregar: desce de novo se a pessoa estava no fim da conversa.
  const descer = useCallback(() => { if (noFim.current && caixa.current) caixa.current.scrollTop = caixa.current.scrollHeight; }, []);
  useEffect(descer, [c, descer]);
  const janela = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const antes = document.activeElement as HTMLElement | null;
    janela.current?.focus();
    return () => antes?.focus?.({ preventScroll: true });
  }, []);
  const v = c?.vivo;
  // Fora da página (portal): o mapa atrás não muda de tamanho. A classe "tr" leva as cores das fases.
  return createPortal(
    <div className="tr tr-fundo" onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar(); }}>
    <div className="tr-conversa" role="dialog" aria-modal="true" aria-label="Conversa ao vivo" tabIndex={-1} ref={janela}>
      <header>
        <div><b>{c?.nome ?? "Abrindo…"}</b><span>{c ? [c.agente, c.escritorio].filter(Boolean).join(" · ") : ""}</span></div>
        <button type="button" className="tr-fechar" onClick={aoFechar} aria-label="Fechar conversa"><X size={17} /></button>
      </header>
      {c && <div className={`tr-faixa ${v ? `f-${v.fase}` : "fora"}`}>
        <i />{v ? textoDaFase(v, v.segundos) : "Fora do mapa: parado há alguns minutos"}{v?.etapa && <span>{ETAPAS[v.etapa] ? `${ETAPAS[v.etapa].emoji} ${ETAPAS[v.etapa].nome}` : v.etapa}</span>}</div>}
      <div className="tr-msgs" ref={caixa} onLoadCapture={descer} onLoadedMetadataCapture={descer} onScroll={(e) => { const d = e.currentTarget; noFim.current = d.scrollHeight - d.scrollTop - d.clientHeight < 60; }}>
        {erro && !c && <p className="tr-vazio-msg">{erro}</p>}
        {c?.mensagens.map((m) => <Balao key={m.id} m={m} rodape={hora(m.em)} classe={m.autor} />)}
        {c?.a_enviar.map((p, i) => <Balao key={`f${i}`} m={p} rodape={i === 0 ? "enviando agora" : "na sequência"} classe="ia fila" />)}
        {v?.fase === "pensando" && <div className="tr-msg ia pensando"><span className="tr-pontos"><i /><i /><i /></span></div>}
      </div>
    </div>
    </div>, document.body);
}

/** Chama `ler` agora e a cada 2 s, uma por vez; com a aba do navegador escondida, para (e volta ao mostrar). */
function useRepetir(ler: () => Promise<void>, aoErro: (e: string | null) => void) {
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
function useVersaoNova(ocupado: boolean) {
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

export function TelaAdminTempoReal() {
  const [dados, setDados] = useState<Resposta | null>(null);
  const [pontos, setPontos] = useState<Ponto[]>([]);
  const [erro, setErro] = useState<string | null>(null);
  const [agora, setAgora] = useState(() => Date.now());
  const [aberto, setAberto] = useState<string | null>(null);
  const fechar = useCallback(() => setAberto(null), []);

  const ler = useCallback(async () => {
    const r = await api<Resposta>("/admin/tempo-real");
    const t = Date.now();
    setDados(r); setAgora(t);
    setPontos((antes) => juntar(antes, r.leads, t));
  }, []);
  useRepetir(ler, setErro);
  useVersaoNova(Boolean(aberto));
  useEffect(() => { const t = window.setInterval(() => setAgora(Date.now()), 1000); return () => window.clearInterval(t); }, []);
  const temSaindo = pontos.some((p) => p.saindo);
  useEffect(() => {
    if (!temSaindo) return;
    const t = window.setTimeout(() => setPontos((a) => a.filter((p) => !p.saindo)), SAIDA_MS);
    return () => window.clearTimeout(t);
  }, [temSaindo]);

  const postos = useRef(new Map<string, Vaga>());
  const grupos = useMemo<Grupo[]>(() => {
    const m = new Map<string, Ponto[]>();
    for (const p of pontos) m.set(p.id_agente, [...(m.get(p.id_agente) ?? []), p]);
    postos.current = encaixar(postos.current, [...m].map(([id, ps]) => ({ id, anel: Math.max(0, ...ps.map((p) => LUGARES[p.lugar].anel)) })));
    const visual = new Map(dados?.agentes.map((a) => [a.id, a.produto_visual]));
    return [...m].map(([id, ps]) => ({ id, pontos: ps, visual: visual.get(id), nome: ps[0].agente, escritorio: ps[0].escritorio, ...postos.current.get(id)! }))
      .sort((a, b) => a.y - b.y || a.x - b.x);
  }, [pontos, dados?.agentes]);

  return (
    <div className="tr tr-tela">
      <h1 className="tr-so-leitor">Tempo real</h1>
      {!dados ? <Carregando erro={erro} />
        : <Campo grupos={grupos} agora={agora} fica={dados.fica_s} caiu={Boolean(erro)} pausado={Boolean(aberto)} aoAbrir={setAberto} />}
      {aberto && <PainelConversa id={aberto} aoFechar={fechar} />}
    </div>
  );
}
