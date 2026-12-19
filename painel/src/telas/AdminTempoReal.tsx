// Superadmin > Tempo real (dono, 19/12): cada agente no centro, ligado aos leads com quem a IA fala AGORA. A linha e a
// bolinha mostram a fase (esperando, pensando, enviando, respondeu); 1 minuto parado e a bolinha some. O clique abre a
// conversa ao vivo ao lado. Dados: GET /api/admin/tempo-real a cada 2 s (app/gestao/rotas_tempo_real.py).
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { AlertTriangle, Bot, Check, Clock3, Send, Users, X } from "lucide-react";
import { api } from "../api";
import { Cabecalho, Carregando } from "../componentes/ui";
import { FiltroPilula } from "@/components/placar/FiltroPilula";
import "./placar.css";
import "./tempoReal.css";

type Fase = "esperando" | "pensando" | "enviando" | "respondeu" | "equipe" | "erro";
type Lead = { id: string; id_agente: string; id_escritorio: string; agente: string; escritorio: string; nome: string; etapa: string | null;
  fase: Fase; segundos: number; partes: number; total_partes: number | null; ultimo_autor: string | null; ultimo_texto: string | null; teste: boolean };
type Agente = { id: string; nome: string; id_escritorio: string; escritorio: string };
type Resposta = { leads: Lead[]; agentes: Agente[]; fica_s: number };
type Conversa = { id: string; nome: string; escritorio: string; agente: string | null; vivo: Lead | null; a_enviar: string[];
  mensagens: { id: string; autor: "lead" | "ia" | "humano"; tipo: string; texto: string | null; em: string }[] };
/** Lead no mapa: guarda o lugar (não pula quando outro sai) e a hora em que o contador foi lido. */
type Ponto = Lead & { lugar: number; lidoEm: number; maximo: number; saindo?: boolean };

const CADA_MS = 2000;
const SAIDA_MS = 450;
const FASES: { v: Fase; rotulo: string }[] = [{ v: "esperando", rotulo: "Esperando o delay" }, { v: "pensando", rotulo: "Pensando" },
  { v: "enviando", rotulo: "Enviando" }, { v: "respondeu", rotulo: "Respondeu" }, { v: "equipe", rotulo: "Passou para a equipe" }, { v: "erro", rotulo: "Erro" }];
const ETAPAS: Record<string, string> = { sdr: "Qualificação", periododegraca: "Período de Graça", closer: "Proposta", contratos: "Contrato",
  assinatura: "Assinatura", desqualificado: "Desqualificado", contrato_assinado: "Assinado" };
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
  return `respondeu · sai em ${s} s`;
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

function Icone({ fase }: { fase: Fase }) {
  if (fase === "esperando") return <Clock3 />;
  if (fase === "enviando") return <Send />;
  if (fase === "respondeu") return <Check />;
  if (fase === "equipe") return <Users />;
  if (fase === "erro") return <AlertTriangle />;
  return <span className="tr-pontos"><i /><i /><i /></span>;
}

function Constelacao({ agente, pontos, agora, fica, filtro, aberto, aoAbrir }: { agente: { nome: string; escritorio: string }; pontos: Ponto[];
  agora: number; fica: number; filtro: Fase | null; aberto: string | null; aoAbrir: (id: string) => void }) {
  const anel = Math.max(0, ...pontos.map((p) => LUGARES[p.lugar].anel));
  const { w, h } = CAIXAS[anel];
  const vivos = pontos.filter((p) => !p.saindo);
  const trabalhando = vivos.some((p) => p.fase === "pensando" || p.fase === "enviando");
  return (
    <section className={`panel tr-agente anel-${anel}`} aria-label={`${agente.nome}, ${agente.escritorio}`}>
      <header><b>{agente.escritorio}</b><span>{vivos.length} {vivos.length === 1 ? "conversa" : "conversas"}</span></header>
      <div className="tr-palco"><div className="tr-mapa" style={{ width: w, height: h }}>
        <svg viewBox={`${-w / 2} ${SOBE - h / 2} ${w} ${h}`} aria-hidden="true">
          {pontos.map((p) => {
            const { x, y } = LUGARES[p.lugar];
            return <g key={p.id} className={`tr-linha f-${p.fase}${p.saindo ? " saindo" : ""}${filtro && filtro !== p.fase ? " apagado" : ""}`}>
              <line className="tr-fio" x1={0} y1={0} x2={x} y2={y} pathLength={100} />
              <line className="tr-fluxo" x1={0} y1={0} x2={x} y2={y} />
            </g>;
          })}
        </svg>
        <div className={`tr-centro${trabalhando ? " ativo" : ""}`} style={{ top: h / 2 - SOBE }}><span><Bot /></span><b>{agente.nome}</b></div>
        {pontos.map((p) => {
          const { x, y } = LUGARES[p.lugar];
          const s = segundosAgora(p, agora);
          const total = p.fase === "esperando" ? p.maximo : fica;
          const fracao = CONTA_PARA_TRAS.includes(p.fase) && total > 0 ? Math.min(1, s / total) : 1;
          return (
            <button key={p.id} type="button" onClick={() => aoAbrir(p.id)} title={p.ultimo_texto ?? undefined}
              className={`tr-lead f-${p.fase}${p.saindo ? " saindo" : ""}${aberto === p.id ? " on" : ""}${filtro && filtro !== p.fase ? " apagado" : ""}`}
              style={{ left: w / 2 + x, top: h / 2 - SOBE + y, "--dx": `${-x}px`, "--dy": `${-y}px` } as CSSProperties}>
              <span className="tr-bola">
                <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="24" className="tr-trilho" />
                  <circle cx="26" cy="26" r="24" className="tr-anel" pathLength={100} strokeDasharray={`${fracao * 100} 100`} /></svg>
                <em>{iniciais(p.nome)}</em>
                <span className="tr-selo"><Icone fase={p.fase} /></span>
              </span>
              <span className="tr-nome">{p.nome}{p.teste && <i>teste</i>}</span>
              <span className="tr-estado">{textoDaFase(p, s)}</span>
            </button>
          );
        })}
      </div></div>
    </section>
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
  useEffect(() => { if (noFim.current && caixa.current) caixa.current.scrollTop = caixa.current.scrollHeight; }, [c]);
  const v = c?.vivo;
  return (
    <aside className="panel tr-conversa" aria-label="Conversa ao vivo">
      <header>
        <div><b>{c?.nome ?? "Abrindo…"}</b><span>{c ? [c.agente, c.escritorio].filter(Boolean).join(" · ") : ""}</span></div>
        <button type="button" className="tr-fechar" onClick={aoFechar} aria-label="Fechar conversa"><X size={17} /></button>
      </header>
      {c && <div className={`tr-faixa ${v ? `f-${v.fase}` : "fora"}`}>
        <i />{v ? textoDaFase(v, v.segundos) : "Parado há mais de 1 minuto"}{v?.etapa && <span>{ETAPAS[v.etapa] ?? v.etapa}</span>}</div>}
      <div className="tr-msgs" ref={caixa} onScroll={(e) => { const d = e.currentTarget; noFim.current = d.scrollHeight - d.scrollTop - d.clientHeight < 60; }}>
        {erro && !c && <p className="tr-vazio-msg">{erro}</p>}
        {c?.mensagens.map((m) => (
          <div key={m.id} className={`tr-msg ${m.autor}`}>
            {m.autor === "humano" && <small>Equipe</small>}
            <p>{m.texto || `[${m.tipo}]`}</p><time>{new Date(m.em).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}</time>
          </div>))}
        {c?.a_enviar.map((t, i) => <div key={`f${i}`} className="tr-msg ia fila"><p>{t}</p><time>{i === 0 ? "enviando agora" : "na sequência"}</time></div>)}
        {v?.fase === "pensando" && <div className="tr-msg ia pensando"><span className="tr-pontos"><i /><i /><i /></span></div>}
      </div>
    </aside>
  );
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
  const [escritorio, setEscritorio] = useState("");
  const [filtro, setFiltro] = useState<Fase | null>(null);
  const [aberto, setAberto] = useState<string | null>(null);
  const fechar = useCallback(() => setAberto(null), []);

  const ler = useCallback(async () => {
    const r = await api<Resposta>("/admin/tempo-real");
    const t = Date.now();
    setDados(r); setAgora(t);
    setPontos((antes) => juntar(antes, r.leads, t));
  }, []);
  useRepetir(ler, setErro);
  useEffect(() => { const t = window.setInterval(() => setAgora(Date.now()), 1000); return () => window.clearInterval(t); }, []);
  const temSaindo = pontos.some((p) => p.saindo);
  useEffect(() => {
    if (!temSaindo) return;
    const t = window.setTimeout(() => setPontos((a) => a.filter((p) => !p.saindo)), SAIDA_MS);
    return () => window.clearTimeout(t);
  }, [temSaindo]);

  const visiveis = useMemo(() => pontos.filter((p) => !escritorio || p.id_escritorio === escritorio), [pontos, escritorio]);
  const leads = (dados?.leads ?? []).filter((l) => !escritorio || l.id_escritorio === escritorio);
  const grupos = useMemo(() => {
    const m = new Map<string, Ponto[]>();
    for (const p of visiveis) m.set(p.id_agente, [...(m.get(p.id_agente) ?? []), p]);
    return [...m.values()].sort((a, b) => a[0].escritorio.localeCompare(b[0].escritorio, "pt-BR") || a[0].agente.localeCompare(b[0].agente, "pt-BR"));
  }, [visiveis]);
  const agentes = (dados?.agentes ?? []).filter((a) => !escritorio || a.id_escritorio === escritorio);
  const parados = agentes.filter((a) => !visiveis.some((p) => p.id_agente === a.id));
  const escritorios = [...new Map((dados?.agentes ?? []).map((a) => [a.id_escritorio, a.escritorio])).entries()];

  return (
    <div className="page tr">
      <Cabecalho eyebrow="Superadmin · Tempo real" titulo="Tempo real." texto="Com quem a IA está falando agora e o que ela está fazendo."
        acoes={<div className="tr-acoes">
          <span className={`tr-vivo${erro ? " caiu" : ""}`}><i />{erro ? "Sem conexão, tentando de novo" : "Ao vivo"}</span>
          <FiltroPilula rotulo="Escritório" valor={escritorio} aoMudar={setEscritorio}
            todos="Todos os escritórios" opcoes={escritorios} />
        </div>} />
      {!dados ? <Carregando erro={erro} /> : <>
        <div className="tr-fases" role="group" aria-label="Destacar fase">
          <span className="tr-total"><b>{leads.length}</b> {leads.length === 1 ? "conversa agora" : "conversas agora"}</span>
          {FASES.map((f) => {
            const n = leads.filter((l) => l.fase === f.v).length;
            if (!n && (f.v === "equipe" || f.v === "erro") && filtro !== f.v) return null;
            return <button key={f.v} type="button" className={`f-${f.v}${filtro === f.v ? " on" : ""}`} aria-pressed={filtro === f.v}
              onClick={() => setFiltro(filtro === f.v ? null : f.v)}><i />{f.rotulo}<b>{n}</b></button>;
          })}
        </div>
        <div className={`tr-corpo${aberto ? " com-conversa" : ""}`}>
          <div className="tr-agentes">
            {grupos.map((g) => <Constelacao key={g[0].id_agente} agente={{ nome: g[0].agente, escritorio: g[0].escritorio }} pontos={g} agora={agora}
              fica={dados.fica_s} filtro={filtro} aberto={aberto} aoAbrir={setAberto} />)}
            {!grupos.length && <div className="panel tr-vazio"><span><Bot /></span><b>Nenhuma conversa neste momento</b>
              <p>Assim que um lead escrever, ele aparece aqui ligado ao agente.</p></div>}
          </div>
          {aberto && <PainelConversa id={aberto} aoFechar={fechar} />}
        </div>
        {parados.length > 0 && <div className="tr-parados"><span>Ligados, sem conversa agora</span>
          {parados.map((a) => <em key={a.id}><i />{a.escritorio}<small>{a.nome}</small></em>)}</div>}
      </>}
    </div>
  );
}
