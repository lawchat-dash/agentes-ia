// Ferramentas › Central de notificações (dono, 11/12): tudo o que está acontecendo com os leads, ao vivo. Visual do
// "Monitor de Grupos" (pedido do dono): título grande com a palavra em itálico, círculo verde com quem está esperando a
// equipe, métricas do período, abas + busca + filtros por etapa e o gráfico de acontecimentos por hora.
// Backend: GET /api/central-notificacoes/feed (app/gestao/rotas_central_notificacoes.py). Busca de novo a cada 15 s
// com a aba visível; o que chega entra no topo com destaque (e um som curto, se a pessoa ligou em Configurar).
// As escolhas de Configurar ficam neste navegador, por escritório.
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  type LucideIcon, ArrowDownUp, ArrowLeft, BarChart3, Bell, BellRing, CheckCheck, FileCheck2, FilePen, Hand, Inbox, MessageCircle,
  PenLine, RefreshCw, Search, Settings2, Target, TrendingUp, UserCheck, UserPlus, UserX, X,
} from "lucide-react";
import { api, formatarTelefone } from "../api";
import { Interruptor, Modal } from "../componentes/ui";
import { pedirConversaNaCentral } from "../componentes/camadaLawChat";
import { useSessao } from "../sessao";
import "../estilo-central-ao-vivo.css";

type Grupo = "novo" | "qualificado" | "elaboracao" | "assinatura" | "assinado" | "desqualificado" | "intervencao";
type Periodo = "hoje" | "ontem" | "7d" | "30d" | "todos";
type Aba = "tudo" | "esperando" | "funil" | "intervencao";
interface Item {
  id: string; tipo: string; grupo: Grupo; nome: string; acao: string; agente: string | null; telefone: string | null;
  momento: string; id_lead: string; sessao: string | null; precisa: boolean;
}
interface Resposta {
  itens: Item[]; mais: boolean; contagem: Record<Grupo, number>; por_hora: Record<Grupo, number>[];
  esperando: { leads: number; mais_antiga: string | null }; periodo: Periodo; agora: string;
}

const GRUPOS: { id: Grupo; rotulo: string; texto: string; Icone: LucideIcon; cor: string }[] = [
  { id: "intervencao", rotulo: "Intervenção", texto: "IA pausada, lead pediu atendente ou sinalizou algo para a equipe", Icone: Hand, cor: "#DC5A26" },
  { id: "qualificado", rotulo: "Qualificado", texto: "Lead qualificado, pronto para a proposta", Icone: UserCheck, cor: "#00A32C" },
  { id: "elaboracao", rotulo: "Elaboração", texto: "Lead passando os dados do contrato", Icone: FilePen, cor: "#7C3AED" },
  { id: "assinatura", rotulo: "Assinatura", texto: "Contrato enviado, aguardando a assinatura", Icone: PenLine, cor: "#E08A00" },
  { id: "assinado", rotulo: "Assinado", texto: "Contrato assinado", Icone: FileCheck2, cor: "#0F8A5F" },
  { id: "desqualificado", rotulo: "Desqualificado", texto: "Lead que não se encaixa no benefício", Icone: UserX, cor: "#64748B" },
  { id: "novo", rotulo: "Lead novo", texto: "Cada lead que chega (pode ser muita coisa em dia cheio)", Icone: UserPlus, cor: "#2563EB" },
];
const META = Object.fromEntries(GRUPOS.map((g) => [g.id, g])) as Record<Grupo, (typeof GRUPOS)[number]>;
const FUNIL: Grupo[] = ["qualificado", "elaboracao", "assinatura", "assinado", "desqualificado"];
const PERIODOS: { id: Periodo; rotulo: string }[] = [
  { id: "hoje", rotulo: "Hoje" }, { id: "ontem", rotulo: "Ontem" }, { id: "7d", rotulo: "7 dias" }, { id: "30d", rotulo: "30 dias" },
  { id: "todos", rotulo: "Tudo" },
];
const INTERVALO_MS = 15_000;

// ------------------------------------------------------------------ preferências (neste navegador, por escritório)
interface Prefs { grupos: Grupo[]; som: boolean }
const PADRAO: Prefs = { grupos: GRUPOS.filter((g) => g.id !== "novo").map((g) => g.id), som: false };
const chavePrefs = (esc: string) => `lc-central-ao-vivo:${esc}`;
function lerPrefs(esc: string): Prefs {
  try {
    const p = JSON.parse(localStorage.getItem(chavePrefs(esc)) ?? "null");
    if (p && Array.isArray(p.grupos)) return { grupos: p.grupos.filter((g: string) => g in META), som: !!p.som };
  } catch { /* volta ao padrão */ }
  return PADRAO;
}

function tocarSom() {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const tom = (freq: number, ini: number) => {
      const o = ctx.createOscillator(); const g = ctx.createGain();
      o.type = "sine"; o.frequency.value = freq; o.connect(g); g.connect(ctx.destination);
      g.gain.setValueAtTime(0.0001, ctx.currentTime + ini);
      g.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + ini + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + ini + 0.25);
      o.start(ctx.currentTime + ini); o.stop(ctx.currentTime + ini + 0.27);
    };
    tom(880, 0); tom(1320, 0.12);
    window.setTimeout(() => void ctx.close(), 800);
  } catch { /* sem som */ }
}

// ------------------------------------------------------------------ datas
const hora = (iso: string) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
function haQuanto(iso: string, agora: number): string {
  const min = Math.max(0, Math.floor((agora - new Date(iso).getTime()) / 60_000));
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = Math.floor(h / 24);
  return `há ${d} ${d === 1 ? "dia" : "dias"}`;
}
function rotuloDia(iso: string): string {
  const d = new Date(iso); const hoje = new Date();
  const dia = (x: Date) => `${x.getFullYear()}-${x.getMonth()}-${x.getDate()}`;
  const ontem = new Date(hoje); ontem.setDate(hoje.getDate() - 1);
  if (dia(d) === dia(hoje)) return "Hoje";
  if (dia(d) === dia(ontem)) return "Ontem";
  const txt = d.toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "2-digit" });
  return txt.charAt(0).toUpperCase() + txt.slice(1);
}
const iniciais = (nome: string) =>
  nome.replace(/[^\p{L}\s]/gu, "").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("") || "?";

// ------------------------------------------------------------------ tela
export function TelaCentralAoVivo() {
  const { escritorio } = useSessao();
  const esc = escritorio ?? "";
  const navegar = useNavigate();
  const [prefs, setPrefs] = useState<Prefs>(() => lerPrefs(esc));
  const [periodo, setPeriodo] = useState<Periodo>("hoje");
  const [aba, setAba] = useState<Aba>("tudo");
  const [filtro, setFiltro] = useState<Grupo | null>(null);
  const [busca, setBusca] = useState("");
  const [ordem, setOrdem] = useState<"recentes" | "antigas">("recentes");
  const [dados, setDados] = useState<Resposta | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const [maisCarregando, setMaisCarregando] = useState(false);
  const [configurar, setConfigurar] = useState(false);
  const [novas, setNovas] = useState<Set<string>>(new Set());
  const [agora, setAgora] = useState(() => Date.now());
  const versao = useRef(0);
  const caminhoDosDados = useRef<string | null>(null);      // de que filtro é a lista na tela
  const caminhoAgora = useRef("");
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  const listaRef = useRef<HTMLDivElement>(null);

  useEffect(() => { setPrefs(lerPrefs(esc)); }, [esc]);
  const salvarPrefs = (p: Prefs) => { setPrefs(p); try { localStorage.setItem(chavePrefs(esc), JSON.stringify(p)); } catch { /* ok */ } };

  // Grupos pedidos ao servidor: o chip escolhido, senão os da aba que a pessoa quer ver.
  const daAba: Grupo[] = aba === "funil" ? FUNIL : aba === "intervencao" || aba === "esperando" ? ["intervencao"] : GRUPOS.map((g) => g.id);
  const gruposPedidos = filtro ? [filtro] : daAba.filter((g) => prefs.grupos.includes(g) || aba === "esperando");
  const vazioDePrefs = gruposPedidos.length === 0;
  const caminho = `/central-notificacoes/feed?periodo=${periodo}&grupos=${gruposPedidos.join(",") || "intervencao"}&limite=60`
    + (aba === "esperando" ? "&esperando=true" : "");
  caminhoAgora.current = caminho;

  const buscar = useCallback(async (silencioso: boolean) => {
    const minha = ++versao.current;
    if (!silencioso) { setErro(null); setNovas(new Set()); setCarregando(true); }
    try {
      const r = await api<Resposta>(caminho);
      if (minha !== versao.current) return;
      setAgora(Date.now());
      setErro(null);                                        // a tela estava em "Não deu para carregar" e o servidor voltou
      const mesmaLista = caminhoDosDados.current === caminho;
      caminhoDosDados.current = caminho;
      setDados((antes) => {
        if (!silencioso || !antes || !mesmaLista) return r;  // outro filtro: troca a lista, não junta
        // Ao vivo: o que não estava na lista entra no topo com destaque; o que já foi carregado fica.
        const vistos = new Set(antes.itens.map((i) => i.id));
        const chegaram = r.itens.filter((i) => !vistos.has(i.id));
        if (chegaram.length) {
          setNovas(new Set(chegaram.map((i) => i.id)));
          if (prefsRef.current.som) tocarSom();
        }
        const atualizados = new Map(r.itens.map((i) => [i.id, i]));
        // Em "Esperando", quem foi respondido sai. A busca traz só os 60 primeiros: os mais antigos, abertos no "Carregar
        // mais", ficam (antes sumiam na atualização seguinte e o botão não voltava).
        const ate = r.mais ? new Date(r.itens[r.itens.length - 1].momento).getTime() : -Infinity;
        const fica = aba === "esperando" ? antes.itens.filter((i) => atualizados.has(i.id) || new Date(i.momento).getTime() < ate) : antes.itens;
        return { ...r, itens: [...chegaram, ...fica.map((i) => atualizados.get(i.id) ?? i)], mais: antes.mais };
      });
    } catch (e) {
      // Sem lista deste filtro na tela (a busca do "ao vivo" passou na frente da primeira): o erro aparece, senão ficava no
      // carregamento para sempre.
      if ((!silencioso || caminhoDosDados.current !== caminho) && minha === versao.current) setErro(e instanceof Error ? e.message : "Não deu para carregar.");
    } finally {
      if (minha === versao.current) setCarregando(false);
    }
  }, [caminho, aba]);

  useEffect(() => { void buscar(false); }, [buscar, esc]);

  // Ao vivo: só quando o período inclui agora e a aba do navegador está visível.
  const aoVivo = periodo !== "ontem";
  useEffect(() => {
    if (!aoVivo) return;
    const t = window.setInterval(() => { if (document.visibilityState === "visible") void buscar(true); }, INTERVALO_MS);
    const voltou = () => { if (document.visibilityState === "visible") void buscar(true); };
    document.addEventListener("visibilitychange", voltou);
    return () => { window.clearInterval(t); document.removeEventListener("visibilitychange", voltou); };
  }, [aoVivo, buscar]);

  useEffect(() => {
    if (!novas.size) return;
    const t = window.setTimeout(() => setNovas(new Set()), 6000);
    return () => window.clearTimeout(t);
  }, [novas]);

  const carregarMais = async () => {
    if (!dados?.itens.length) return;
    setMaisCarregando(true);
    try {
      const ultimo = dados.itens[dados.itens.length - 1];
      const r = await api<Resposta>(`${caminho}&antes=${encodeURIComponent(ultimo.momento)}`);
      if (caminho !== caminhoAgora.current) return;         // trocou o filtro enquanto buscava: não mistura as listas
      setDados((d) => {
        if (!d) return r;
        const vistos = new Set(d.itens.map((i) => i.id));
        return { ...d, itens: [...d.itens, ...r.itens.filter((i) => !vistos.has(i.id))], mais: r.mais };
      });
    } catch { /* tenta de novo no próximo clique */ } finally { setMaisCarregando(false); }
  };

  const abrirConversa = (i: Item) => {
    pedirConversaNaCentral(i.id_lead, i.nome);
    navegar(`/atendimento?lead=${encodeURIComponent(i.id_lead)}`);
  };
  const escolher = (nova: Aba, grupo: Grupo | null = null, rolar = true) => {
    setAba(nova); setFiltro(grupo);
    if (rolar) listaRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // Busca e ordem (na lista já carregada) e separação por dia.
  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const digitos = termo.replace(/\D/g, "");
    let lista = dados?.itens ?? [];
    if (termo) {
      lista = lista.filter((i) => i.nome.toLowerCase().includes(termo) || (i.agente ?? "").toLowerCase().includes(termo)
        || (digitos.length >= 3 && (i.telefone ?? "").includes(digitos)));
    }
    return ordem === "antigas" ? [...lista].reverse() : lista;
  }, [dados, busca, ordem]);
  const porDia = useMemo(() => {
    const saida: { dia: string; itens: Item[] }[] = [];
    for (const i of visiveis) {
      const dia = rotuloDia(i.momento);
      if (saida.length && saida[saida.length - 1].dia === dia) saida[saida.length - 1].itens.push(i);
      else saida.push({ dia, itens: [i] });
    }
    return saida;
  }, [visiveis]);

  const c = dados?.contagem;
  const nomePeriodo = PERIODOS.find((p) => p.id === periodo)?.rotulo.toLowerCase() ?? "";
  const esperando = dados ? dados.esperando.leads : null;
  const conversao = c && c.qualificado ? Math.round((c.assinado / c.qualificado) * 100) : null;
  const chipsDaAba = (aba === "funil" ? FUNIL : aba === "tudo" ? GRUPOS.map((g) => g.id) : []).filter((g) => prefs.grupos.includes(g));
  const totalDaAba = chipsDaAba.reduce((s, g) => s + (c?.[g] ?? 0), 0);

  return (
    <div className="cv">
      {/* ---------- topo ---------- */}
      <header className="cv-cab">
        <div className="cv-cab-txt">
          <div className="cv-eyebrow">
            <Link to="/ferramentas" className="cv-eyebrow-link"><ArrowLeft size={14} /> Ferramentas</Link>
            <span aria-hidden>·</span> Central de notificações
            <span className={`cv-vivo${aoVivo ? "" : " parado"}`} title={aoVivo ? "Atualiza sozinho a cada 15 segundos" : "Período fechado: não atualiza sozinho"}>
              <span className="cv-vivo-ponto" aria-hidden />{aoVivo ? "AO VIVO" : "PAUSADO"}
            </span>
          </div>
          <h1>O que está <em>acontecendo.</em></h1>
          <p>Cada passo dos leads com a sua equipe e a IA, quem está esperando por vocês — e o que fazer com isso.</p>
        </div>
        <div className="cv-cab-acoes">
          <Link to="/avisos" className="cv-btn escuro"><BellRing size={17} /> Avisos no WhatsApp</Link>
          <button type="button" className="cv-btn" onClick={() => setConfigurar(true)}><Settings2 size={17} /> Configurar</button>
        </div>
      </header>

      {/* ---------- círculo: quem está esperando a equipe ---------- */}
      <section className={`cv-orbe-bloco${esperando ? " alerta" : ""}`} aria-live="polite">
        <button type="button" className="cv-orbe" onClick={() => escolher("esperando")} disabled={!esperando}
          aria-label={esperando ? `${esperando} leads esperando a equipe: ver quem` : "Ninguém esperando"}>
          <span className="cv-orbe-anel" aria-hidden /><span className="cv-orbe-anel dois" aria-hidden />
          <span className="cv-orbe-bola">{esperando === null ? <span className="cv-orbe-traco" /> : esperando}</span>
        </button>
        <b className="cv-orbe-titulo">
          {esperando === null ? "Lendo a central…" : esperando === 0 ? "Ninguém esperando"
            : `${esperando} ${esperando === 1 ? "lead esperando" : "leads esperando"} a equipe`}
        </b>
        <span className="cv-orbe-sub">
          {esperando && dados?.esperando.mais_antiga
            ? <>o mais antigo espera {haQuanto(dados.esperando.mais_antiga, agora).replace("há ", "")} ·{" "}
                <button type="button" onClick={() => escolher("esperando")}>ver quem é</button></>
            : "toda conversa que pediu a equipe já foi respondida"}
        </span>
      </section>

      {/* ---------- métricas do período ---------- */}
      <div className="cv-periodo">
        <span className="cv-rotulo">Métricas de</span>
        {PERIODOS.map((p) => (
          <button key={p.id} type="button" aria-pressed={periodo === p.id} className={`cv-pilula${periodo === p.id ? " on" : ""}`}
            onClick={() => setPeriodo(p.id)}>{p.rotulo}</button>
        ))}
      </div>

      <div className="cv-metricas">
        <div className="cv-card duplo">
          <button type="button" className="cv-metrica" onClick={() => escolher("funil", "qualificado")}>
            <span className="cv-rotulo"><UserCheck size={14} /> Qualificados</span>
            <strong>{c?.qualificado ?? "–"}</strong>
            <small>prontos para a proposta · {nomePeriodo}</small>
          </button>
          <button type="button" className="cv-metrica" onClick={() => escolher("funil", "assinado")}>
            <span className="cv-rotulo"><Target size={14} /> Contratos assinados</span>
            <strong>{c?.assinado ?? "–"}{conversao !== null && <em>{Math.min(conversao, 999)}%</em>}</strong>
            <span className="cv-barra"><span style={{ width: `${Math.min(100, conversao ?? 0)}%` }} /></span>
            <small>{conversao !== null ? `${c?.assinado} assinados para ${c?.qualificado} qualificados` : "sem qualificados no período"}</small>
          </button>
        </div>
        {([
          ["elaboracao", "Em elaboração", "passando os dados do contrato"],
          ["assinatura", "Em assinatura", "contrato enviado, falta assinar"],
          ["intervencao", "Pedem atenção", "IA pausada ou lead sinalizou algo"],
        ] as [Grupo, string, string][]).map(([g, rotulo, texto]) => {
          const m = META[g];
          return (
            <button key={g} type="button" className="cv-card cv-metrica-p" style={{ "--cv-cor": m.cor } as CSSProperties}
              onClick={() => (g === "intervencao" ? escolher("intervencao") : escolher("funil", g))}>
              <span className="cv-ic"><m.Icone size={18} /></span>
              <span className="cv-metrica-txt">
                <span className="cv-rotulo">{rotulo}</span>
                <strong>{c?.[g] ?? "–"}</strong>
                <small>{texto}</small>
              </span>
            </button>
          );
        })}
      </div>

      {/* ---------- lista + gráfico ---------- */}
      <div className="cv-grade" ref={listaRef}>
        <div className="cv-coluna">
          {/* Abas (dono, 11/12: "melhore aqui tudo"): cada uma com a sua contagem no período, a cor do que ela mostra e
              o fundo branco que desliza até a ativa. "Esperando" fica laranja forte quando tem alguém. */}
          <div className="cv-abas" role="tablist" aria-label="O que mostrar">
            {([
              ["tudo", "Tudo", Inbox, prefs.grupos.reduce((s, g) => s + (c?.[g] ?? 0), 0), "#0B5E27"],
              ["esperando", "Esperando", Bell, esperando, "#C2410C"],
              ["funil", "Funil", TrendingUp, FUNIL.filter((g) => prefs.grupos.includes(g)).reduce((s, g) => s + (c?.[g] ?? 0), 0), "#00852A"],
              ["intervencao", "Intervenção", Hand, c?.intervencao ?? null, "#DC5A26"],
            ] as [Aba, string, LucideIcon, number | null, string][]).map(([id, rotulo, Icone, n, cor]) => (
              <button key={id} type="button" role="tab" aria-selected={aba === id}
                className={`cv-aba${aba === id ? " on" : ""}${id === "esperando" && n ? " alerta" : ""}`}
                style={{ "--cv-cor": cor } as CSSProperties} onClick={() => escolher(id, null, false)}>
                {aba === id && <motion.span layoutId="cv-aba-fundo" className="cv-aba-fundo" transition={{ type: "spring", stiffness: 480, damping: 38 }} />}
                <span className="cv-aba-ic"><Icone size={16} /></span>
                <span className="cv-aba-txt">{rotulo}</span>
                {n !== null && dados && <span className="cv-aba-n">{n}</span>}
              </button>
            ))}
          </div>

          <div className="cv-busca-linha">
            <label className="cv-busca">
              <Search size={17} />
              <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead, telefone ou agente…" />
              {busca && <button type="button" onClick={() => setBusca("")} aria-label="Limpar busca"><X size={15} /></button>}
            </label>
            <label className="cv-ordem">
              <ArrowDownUp size={16} />
              <select value={ordem} onChange={(e) => setOrdem(e.target.value as "recentes" | "antigas")} aria-label="Ordem">
                <option value="recentes">Mais recentes</option>
                <option value="antigas">Mais antigas</option>
              </select>
            </label>
            <button type="button" className="cv-atualizar" onClick={() => void buscar(false)} aria-label="Atualizar agora" title="Atualizar agora">
              <RefreshCw size={16} />
            </button>
          </div>

          {chipsDaAba.length > 0 && (
            <div className="cv-chips">
              <button type="button" className={`cv-chip${!filtro ? " on" : ""}`} onClick={() => setFiltro(null)}>
                Tudo ({totalDaAba})
              </button>
              {chipsDaAba.map((g) => {
                const m = META[g];
                return (
                  <button key={g} type="button" className={`cv-chip cor${filtro === g ? " on" : ""}`} style={{ "--cv-cor": m.cor } as CSSProperties}
                    aria-pressed={filtro === g} onClick={() => setFiltro((f) => (f === g ? null : g))}>
                    {m.rotulo} ({c?.[g] ?? 0})
                  </button>
                );
              })}
            </div>
          )}

          {vazioDePrefs ? (
            <Vazio icone={<Settings2 size={24} />} titulo="Nada ligado para esta aba"
              texto="Escolha em Configurar o que você quer acompanhar aqui."
              acao={<button type="button" className="cv-btn" onClick={() => setConfigurar(true)}><Settings2 size={16} /> Configurar</button>} />
          ) : erro ? (
            <Vazio icone={<X size={24} />} titulo="Não deu para carregar" texto={erro}
              acao={<button type="button" className="cv-btn" onClick={() => void buscar(false)}><RefreshCw size={16} /> Tentar de novo</button>} />
          ) : carregando || !dados ? (
            <div className="cv-lista">{[0, 1, 2, 3].map((i) => <div key={i} className="cv-esqueleto carregando-brilho" />)}</div>
          ) : visiveis.length === 0 ? (
            busca ? <Vazio icone={<Search size={24} />} titulo="Nada com essa busca" texto="Confira o nome ou o telefone, ou troque o período." />
              : aba === "esperando" ? <Vazio icone={<CheckCheck size={24} />} titulo="Ninguém esperando a equipe"
                  texto="Quando a IA pausar uma conversa ou um lead pedir atendimento, ele aparece aqui até alguém responder." />
              : <Vazio icone={<Inbox size={24} />} titulo={`Nada por aqui ${periodo === "hoje" ? "ainda hoje" : `em ${nomePeriodo}`}`}
                  texto="Quando um lead for qualificado, um contrato for enviado ou assinado, ou a IA precisar da equipe, aparece aqui na hora." />
          ) : (
            <>
              {porDia.map((bloco) => (
                <section key={bloco.dia} className="cv-dia">
                  <h2>{bloco.dia}<span>{bloco.itens.length}</span></h2>
                  <ul className="cv-lista">
                    <AnimatePresence initial={false}>
                      {bloco.itens.map((i) => {
                        const m = META[i.grupo];
                        return (
                          <motion.li key={i.id} layout="position" initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }}
                            transition={{ duration: 0.28, ease: [0.23, 1, 0.32, 1] }}
                            className={`cv-item${novas.has(i.id) ? " chegou" : ""}${i.precisa ? " precisa" : ""}`}
                            style={{ "--cv-cor": m.cor } as CSSProperties}>
                            <span className="cv-avatar" aria-hidden>
                              {iniciais(i.nome)}
                              <span className="cv-avatar-ic"><m.Icone size={11} /></span>
                            </span>
                            <div className="cv-item-txt">
                              <p><b>{i.nome}</b> {i.acao}</p>
                              <small>
                                <span className="cv-etapa">{m.rotulo}</span>
                                {i.agente && <span>{i.agente}</span>}
                                {i.telefone && <span>{formatarTelefone(i.telefone)}</span>}
                              </small>
                            </div>
                            <div className="cv-item-lado">
                              <span className="cv-hora" title={new Date(i.momento).toLocaleString("pt-BR")}>
                                {hora(i.momento)}<em>{haQuanto(i.momento, agora)}</em>
                              </span>
                              {i.precisa && <span className="cv-precisa">Esperando</span>}
                              <button type="button" className="cv-abrir" onClick={() => abrirConversa(i)}>
                                <MessageCircle size={14} /> {i.precisa ? "Assumir" : "Abrir conversa"}
                              </button>
                            </div>
                          </motion.li>
                        );
                      })}
                    </AnimatePresence>
                  </ul>
                </section>
              ))}
              {dados.mais && !busca && (
                <div className="cv-mais">
                  <button type="button" className="cv-btn" disabled={maisCarregando} onClick={() => void carregarMais()}>
                    {maisCarregando ? "Carregando…" : "Carregar mais"}
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        <aside className="cv-lado">
          <GraficoPorHora porHora={dados?.por_hora ?? null} periodo={periodo} />
          <PorEtapa contagem={c ?? null} grupos={prefs.grupos}
            aoEscolher={(g) => (g === "intervencao" ? escolher("intervencao") : escolher(FUNIL.includes(g) ? "funil" : "tudo", g))} />
        </aside>
      </div>

      {configurar && (
        <ConfigurarCentral prefs={prefs} aoFechar={() => setConfigurar(false)}
          aoSalvar={(p) => { salvarPrefs(p); if (filtro && !p.grupos.includes(filtro)) setFiltro(null); setConfigurar(false); }} />
      )}
    </div>
  );
}

function Vazio({ icone, titulo, texto, acao }: { icone: ReactNode; titulo: string; texto: string; acao?: ReactNode }) {
  return (
    <div className="cv-vazio">
      <span className="cv-vazio-ic">{icone}</span>
      <b>{titulo}</b>
      <p>{texto}</p>
      {acao}
    </div>
  );
}

/** Acontecimentos por hora do dia (horário de Brasília). Cor da barra: laranja se a hora teve mais intervenção do que
 *  avanço no funil, verde se o funil andou, azul se só chegaram leads novos ou desqualificados. */
function GraficoPorHora({ porHora, periodo }: { porHora: Record<Grupo, number>[] | null; periodo: Periodo }) {
  const totais = Array.from({ length: 24 }, (_, h) => (porHora?.[h] ? Object.values(porHora[h]).reduce((s, n) => s + n, 0) : 0));
  const max = Math.max(1, ...totais);
  const comDado = totais.map((t, i) => (t ? i : -1)).filter((i) => i >= 0);
  const de = Math.min(8, ...comDado);
  const ate = Math.max(18, ...comDado);
  const pico = totais.indexOf(Math.max(...totais));
  const agoraH = new Date().getHours();
  return (
    <div className="cv-card cv-grafico">
      <div className="cv-grafico-cab">
        <b><BarChart3 size={17} /> Acontecimentos por hora</b>
        {totais[pico] > 0 && <span className="cv-pico">pico {pico}h</span>}
      </div>
      <small>{periodo === "hoje" ? "hoje" : periodo === "ontem" ? "ontem" : "no período"} · cor = o que mais aconteceu na hora</small>
      <div className="cv-barras" role="img" aria-label="Acontecimentos por hora">
        {Array.from({ length: ate - de + 1 }, (_, k) => de + k).map((h) => {
          const t = totais[h];
          const linha = porHora?.[h];
          const interv = linha?.intervencao ?? 0;
          const funil = linha ? linha.qualificado + linha.elaboracao + linha.assinatura + linha.assinado : 0;
          const cor = !t ? "vazia" : interv > funil ? "laranja" : funil > 0 ? "verde" : "azul";
          return (
            <div key={h} className="cv-barra-col" title={`${h}h: ${t} ${t === 1 ? "acontecimento" : "acontecimentos"}`}>
              <span className="cv-barra-trilho">
                <span className={`cv-barra-v ${cor}`} style={{ height: t ? `${Math.max(6, (t / max) * 100)}%` : 4 }} />
              </span>
              <span className={`cv-barra-h${periodo === "hoje" && h === agoraH ? " agora" : ""}`}>{h}</span>
            </div>
          );
        })}
      </div>
      <div className="cv-legenda">
        <span><i className="verde" /> funil andou</span>
        <span><i className="laranja" /> mais intervenção</span>
        <span><i className="azul" /> leads novos e outros</span>
      </div>
    </div>
  );
}

function PorEtapa({ contagem, grupos, aoEscolher }: { contagem: Record<Grupo, number> | null; grupos: Grupo[]; aoEscolher: (g: Grupo) => void }) {
  const lista = GRUPOS.filter((g) => grupos.includes(g.id));
  const max = Math.max(1, ...lista.map((g) => contagem?.[g.id] ?? 0));
  return (
    <div className="cv-card cv-etapas">
      <b className="cv-etapas-tit">Por etapa</b>
      <ul>
        {lista.map((g) => {
          const n = contagem?.[g.id] ?? 0;
          return (
            <li key={g.id} style={{ "--cv-cor": g.cor } as CSSProperties}>
              <button type="button" onClick={() => aoEscolher(g.id)}>
                <span className="cv-etapas-nome"><g.Icone size={14} /> {g.rotulo}</span>
                <span className="cv-etapas-barra"><span style={{ width: `${(n / max) * 100}%` }} /></span>
                <span className="cv-etapas-n">{contagem ? n : "–"}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ConfigurarCentral({ prefs, aoSalvar, aoFechar }: { prefs: Prefs; aoSalvar: (p: Prefs) => void; aoFechar: () => void }) {
  const [rascunho, setRascunho] = useState<Prefs>(prefs);
  const alternar = (g: Grupo, v: boolean) =>
    setRascunho((r) => ({ ...r, grupos: v ? GRUPOS.map((x) => x.id).filter((x) => x === g || r.grupos.includes(x)) : r.grupos.filter((x) => x !== g) }));
  return (
    <Modal titulo="O que aparece na central" largura={520} aoFechar={aoFechar}
      texto="Escolha o que você quer acompanhar. Vale para você, neste navegador."
      rodape={<>
        <button type="button" className="btn" onClick={aoFechar}>Cancelar</button>
        <button type="button" className="btn pri" onClick={() => aoSalvar(rascunho)}>Salvar</button>
      </>}>
      <ul className="cv-config">
        {GRUPOS.map((g) => (
          <li key={g.id} style={{ "--cv-cor": g.cor } as CSSProperties}>
            <span className="cv-ic" aria-hidden><g.Icone size={16} /></span>
            <div><b>{g.rotulo}</b><small>{g.texto}</small></div>
            <Interruptor rotulo={g.rotulo} ligado={rascunho.grupos.includes(g.id)} aoMudar={(v) => alternar(g.id, v)} />
          </li>
        ))}
        <li className="cv-config-som">
          <span className="cv-ic" aria-hidden><Bell size={16} /></span>
          <div><b>Som quando chegar algo novo</b><small>Um toque curto enquanto esta tela estiver aberta</small></div>
          <Interruptor rotulo="Som" ligado={rascunho.som} aoMudar={(v) => { setRascunho((r) => ({ ...r, som: v })); if (v) tocarSom(); }} />
        </li>
      </ul>
      <p className="cv-config-nota">
        Para receber no WhatsApp, use os <Link to="/avisos">Avisos no WhatsApp</Link>. Quem está esperando a equipe aparece sempre.
      </p>
    </Modal>
  );
}
