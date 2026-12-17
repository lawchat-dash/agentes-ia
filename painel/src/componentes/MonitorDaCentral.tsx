// Monitor da IA dentro do Atendimento (dono, 17/12): a aba Atendimento continua a mesma e ganha, na lateral, um trilho
// escuro e fino (no estilo do menu lateral da referência do dono) com os atalhos da IA ao vivo: Atendimento, Ao vivo
// (com o total), Esperando resposta, IA desativada e Visão geral. Ao vivo / Esperando / IA desativada abrem um pop-up
// com os leads (etapa, termômetro e o que falta); "Ver chat" abre a conversa do lead na própria Central (o mesmo
// caminho do "Assumir conversa" do sino: /atendimento?lead=<id>) e fecha o pop-up.
// Do plano Ouro para cima (a rota /api/ao-vivo diz "liberado"); abaixo, o pop-up mostra o aviso do plano.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { Bell, BotOff, ChevronDown, Clock3, Headset, LayoutGrid, Lock, MessageCircle, Radio, Search, X } from "lucide-react";
import { api } from "../api";
import { pedirConversaNaCentral } from "./camadaLawChat";
import {
  Barra, ETAPAS, Etapa, FASES, Numero, haQuanto, listaFaltam, useNovidades, useVisivel,
  type Fase, type Lead, type Resposta,
} from "../telas/AoVivo";
import "../telas/aoVivo.css";

const ORDEM: Record<Fase, number> = { sdr: 1, closer: 2, analise: 2, contratos: 3, assinatura: 4 };
// Etiqueta de cada etapa, como as da plataforma (dono, 17/12: "o estilo das tags que criamos").
const ETIQUETA: Record<Fase, string> = {
  sdr: "📞 SDR", closer: "🛒 COMERCIAL", contratos: "📄 CONTRATO", assinatura: "✍️ ASSINATURA", analise: "🙋 ANÁLISE HUMANA",
};
const PROXIMA: Record<Fase, string> = { sdr: "a Proposta", closer: "o Contrato", contratos: "a Assinatura", assinatura: "o contrato assinado", analise: "a próxima etapa" };

/** Mensagem do momento do lead, embaixo da barra (dono, 17/12: "mensagem interativa ali na porcentagem"). */
function dicaDoLead(l: Lead): { texto: string; tom: string } {
  if (l.situacao_ia === "desativada") return { texto: "🤖 IA desativada: a equipe precisa assumir", tom: "alerta" };
  if (!l.faltam.length) return { texto: `✨ Etapa completa: pronto para ${PROXIMA[l.fase]}`, tom: "pronto" };
  if (l.faltam.length === 1) return { texto: `🎯 Falta só ${l.faltam[0]} para ${PROXIMA[l.fase]}`, tom: "quase" };
  if ((l.pct ?? 0) >= 60) return { texto: `🔥 Quase lá: faltam ${l.faltam.length} itens`, tom: "quase" };
  if (l.ultimo_autor === "lead") return { texto: "💬 O lead respondeu: a IA está na vez", tom: "neutro" };
  return { texto: `🧭 A IA está coletando: ${listaFaltam(l.faltam)}`, tom: "neutro" };
}
type Filtro = "todos" | "esperando" | "desativada";
const TITULO: Record<Filtro, string> = { todos: "Ao vivo com a IA", esperando: "Esperando resposta", desativada: "IA desativada" };

/** Os leads ao vivo (o trilho e o pop-up usam a mesma busca): de novo a cada 20 s com a aba visível. */
function useLeadsAoVivo() {
  const visivel = useVisivel();
  const [dados, setDados] = useState<Resposta | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const buscar = useCallback(async () => {
    try { setDados(await api<Resposta>("/ao-vivo?horas=24")); setErro(null); } catch (e) { setErro((e as Error).message); }
  }, []);
  useEffect(() => { buscar(); }, [buscar]);
  useEffect(() => {
    if (!visivel || dados?.liberado === false) return;
    const t = window.setInterval(buscar, 20_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar, dados?.liberado]);
  return { dados, erro };
}

/** Trilho escuro na lateral do Atendimento. `atual`: em que tela está (Central ou Visão geral). */
export function TrilhoDaIA({ atual }: { atual: "central" | "visao" }) {
  const navegar = useNavigate();
  const { dados, erro } = useLeadsAoVivo();
  const [aberto, setAberto] = useState<Filtro | null>(null);
  const leads = dados?.liberado ? dados.leads : [];
  const esperando = leads.filter((l) => l.ultimo_autor === "lead").length;
  const desativada = leads.filter((l) => l.situacao_ia === "desativada").length;
  const bloqueado = dados?.liberado === false;
  const fechar = useCallback(() => setAberto(null), []);
  // 17/12 (dono): o pop-up flutua por cima (portal no body, position fixed ao lado do trilho). Dentro da tela ele
  // empurrava e espremia a Central. A posição segue o trilho quando a janela muda de tamanho.
  const trilho = useRef<HTMLElement>(null);
  const [lugar, setLugar] = useState<CSSProperties | null>(null);
  useLayoutEffect(() => {
    if (!aberto) return;
    const medir = () => {
      const r = trilho.current?.getBoundingClientRect();
      if (r) setLugar({ left: r.right + 10, top: r.top, height: r.height });
    };
    medir();
    window.addEventListener("resize", medir);
    window.addEventListener("scroll", medir, true);
    return () => { window.removeEventListener("resize", medir); window.removeEventListener("scroll", medir, true); };
  }, [aberto]);

  const item = (chave: string, rotulo: string, Icone: typeof Radio, ativo: boolean, clique: () => void, n?: number, tom = "") => (
    <button key={chave} className={`aov-trilho-i ${ativo ? "on" : ""}`} onClick={clique} aria-label={rotulo} data-dica={rotulo}>
      <Icone size={20} />
      {!!n && <b className={tom}>{n > 99 ? "99+" : n}</b>}
    </button>
  );
  const alternar = (f: Filtro) => setAberto(aberto === f ? null : f);

  return (
    <>
      <nav ref={trilho} className="aov-trilho" aria-label="IA ao vivo">
        {item("central", "Atendimento", Headset, atual === "central" && !aberto, () => { setAberto(null); navegar("/atendimento"); })}
        <span className="aov-trilho-sep" />
        {item("vivo", "Ao vivo com a IA", Radio, aberto === "todos", () => alternar("todos"), leads.length, "verde")}
        {item("espera", "Esperando resposta", Clock3, aberto === "esperando", () => alternar("esperando"), esperando, "ambar")}
        {item("off", "IA desativada", BotOff, aberto === "desativada", () => alternar("desativada"), desativada, "vermelho")}
        <span className="aov-trilho-sep" />
        {item("visao", "Visão geral", LayoutGrid, atual === "visao" && !aberto, () => { setAberto(null); navegar("/atendimento/visao-geral"); })}
        {bloqueado && <span className="aov-trilho-cadeado" title={dados?.aviso}><Lock size={13} /></span>}
      </nav>
      {createPortal(
        <AnimatePresence>
          {aberto && lugar && <PopupAoVivo key="pop" filtroInicial={aberto} dados={dados} erro={erro} fechar={fechar} lugar={lugar} />}
        </AnimatePresence>,
        document.body,
      )}
    </>
  );
}

// Notificações que a IA está gerando (dono, 17/12: "embaixo as notificações que a IA tá passando"): o mesmo feed da
// Central de notificações (GET /api/central-notificacoes/feed), as mais novas primeiro.
type Grupo = "novo" | "qualificado" | "elaboracao" | "assinatura" | "assinado" | "desqualificado" | "intervencao";
interface Aviso { id: string; grupo: Grupo; nome: string; acao: string; momento: string; id_lead: string; precisa: boolean }
const EMOJI_GRUPO: Record<Grupo, string> = {
  intervencao: "🙋", qualificado: "✅", elaboracao: "📄", assinatura: "✍️", assinado: "🎉", desqualificado: "❌", novo: "👋",
};
const CHAVE_AVISOS = "lc-ao-vivo:avisos-abertos";

function useAvisos() {
  const visivel = useVisivel();
  const [avisos, setAvisos] = useState<Aviso[] | null>(null);
  const buscar = useCallback(async () => {
    try { setAvisos((await api<{ itens: Aviso[] }>("/central-notificacoes/feed?periodo=hoje&limite=30")).itens); } catch { /* sem avisos */ }
  }, []);
  useEffect(() => { buscar(); }, [buscar]);
  useEffect(() => {
    if (!visivel) return;
    const t = window.setInterval(buscar, 20_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar]);
  return avisos;
}

/** Pop-up dos leads ao vivo, ao lado do trilho. "Ver chat" abre a conversa na Central e fecha o pop-up. */
function PopupAoVivo({ filtroInicial, dados, erro, fechar, lugar }: {
  filtroInicial: Filtro; dados: Resposta | null; erro: string | null; fechar: () => void; lugar: CSSProperties;
}) {
  const navegar = useNavigate();
  const local = useLocation();
  const leadAberto = new URLSearchParams(local.search).get("lead");
  const [filtro, setFiltro] = useState<Filtro>(filtroInicial);
  const [fase, setFase] = useState<Fase | "todas">("todas");
  const [busca, setBusca] = useState("");
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => setFiltro(filtroInicial), [filtroInicial]);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") fechar(); };
    const fora = (e: MouseEvent) => {
      const alvo = e.target as HTMLElement;
      if (caixa.current && !caixa.current.contains(alvo) && !alvo.closest(".aov-trilho")) fechar();
    };
    document.addEventListener("keydown", tecla);
    document.addEventListener("mousedown", fora);
    return () => { document.removeEventListener("keydown", tecla); document.removeEventListener("mousedown", fora); };
  }, [fechar]);

  const todos = dados?.leads ?? [];
  const novos = useNovidades(dados?.leads);
  const agora = Date.now();
  const leads = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return todos
      .filter((l) => (filtro === "todos" || (filtro === "esperando" ? l.ultimo_autor === "lead" : l.situacao_ia === "desativada"))
        && (fase === "todas" || l.fase === fase) && (!termo || `${l.nome} ${l.telefone ?? ""}`.toLowerCase().includes(termo)))
      .sort((a, b) => (ORDEM[b.fase] - ORDEM[a.fase]) || ((b.pct ?? 0) - (a.pct ?? 0)));
  }, [todos, filtro, fase, busca]);
  const conta = (f: (l: Lead) => boolean) => todos.filter(f).length;
  // Score ao vivo (dono, 17/12): a média do % da etapa dos leads da aba; atualiza sozinho a cada busca.
  const score = leads.length ? Math.round(leads.reduce((t, l) => t + (l.pct ?? 0), 0) / leads.length) : 0;
  const perto = leads.filter((l) => !l.faltam.length || l.faltam.length === 1).length;
  // Troca de aba ou de etapa: um carregamento curto (esqueleto) antes da lista entrar em cascata.
  const [trocando, setTrocando] = useState(false);
  const primeira = useRef(true);
  useEffect(() => {
    if (primeira.current) { primeira.current = false; return; }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    setTrocando(true);
    const t = window.setTimeout(() => setTrocando(false), 320);
    return () => window.clearTimeout(t);
  }, [filtro, fase]);
  const avisos = useAvisos();
  // Notificações recolhidas por padrão (dono, 17/12): só a faixa com o total e a última; o clique abre a lista.
  const [avisosAbertos, setAvisosAbertos] = useState(() => localStorage.getItem(CHAVE_AVISOS) === "1");
  const alternarAvisos = () => setAvisosAbertos((v) => { localStorage.setItem(CHAVE_AVISOS, v ? "0" : "1"); return !v; });

  const abrirChat = (id: string, nome: string) => {
    pedirConversaNaCentral(id, nome);
    navegar(`/atendimento?lead=${encodeURIComponent(id)}`);
    fechar();
  };
  const verChat = (l: Lead) => abrirChat(l.id, l.nome);

  return (
    <motion.div ref={caixa} className="aov-pop-lado" role="dialog" aria-label={TITULO[filtro]} style={lugar}
      initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -10 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
      <header className="aov-pop-lado-topo">
        <span className="aov-vivo-forte" aria-hidden><i /><i /><i /></span>
        <AnimatePresence mode="wait" initial={false}>
          <motion.b key={filtro} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: .18 }}>
            {TITULO[filtro]}
          </motion.b>
        </AnimatePresence>
        <button className="btn ghost sm" onClick={fechar} aria-label="Fechar"><X size={15} /></button>
      </header>

      {dados && !dados.liberado ? (
        <div className="aov-mon-bloqueio"><Lock size={18} /><b>Disponível a partir do plano Ouro</b><p className="sec">{dados.aviso}</p></div>
      ) : (
        <>
          {/* abas com fundo que desliza e números que contam (dono, 17/12: "mais animado") */}
          <div className="aov-pop-lado-abas">
            {(["todos", "esperando", "desativada"] as Filtro[]).map((f) => {
              const n = f === "todos" ? todos.length : f === "esperando" ? conta((l) => l.ultimo_autor === "lead") : conta((l) => l.situacao_ia === "desativada");
              return (
                <button key={f} className={`${filtro === f ? "on" : ""} t-${f}`} onClick={() => setFiltro(f)}>
                  {filtro === f && <motion.span layoutId="aov-pop-aba" className="aov-pop-aba-fundo" transition={{ type: "spring", stiffness: 520, damping: 38 }} />}
                  <span className="aov-pop-aba-txt">{f === "todos" ? "Todos" : f === "esperando" ? "Esperando" : "IA desativada"}</span>
                  <motion.small key={n} initial={{ scale: 1.35 }} animate={{ scale: 1 }} transition={{ type: "spring", stiffness: 500, damping: 14 }}>
                    <Numero valor={n} />
                  </motion.small>
                </button>
              );
            })}
          </div>
          <div className="aov-score" title="Média do % da etapa dos leads desta aba. Atualiza sozinho.">
            <span className="aov-score-anel" style={{ ["--p" as string]: `${score}%` } as CSSProperties}><b className="num"><Numero valor={score} /></b></span>
            <span className="aov-score-txt">
              <b>Score ao vivo</b>
              <small>média da etapa · {perto} {perto === 1 ? "lead perto" : "leads perto"} de avançar</small>
            </span>
            <span className="aov-score-barra"><motion.i animate={{ width: `${score}%` }} transition={{ duration: .8, ease: [.22, 1, .36, 1] }} /></span>
          </div>
          <div className="aov-mon-funil">
            {FASES.map((f) => {
              const n = conta((l) => l.fase === f);
              return (
                <motion.button key={f} layout transition={{ type: "spring", stiffness: 300, damping: 32 }}
                  className={`e-${f} ${fase === f ? "on" : ""} ${fase !== "todas" && fase !== f ? "apagado" : ""} ${n ? "" : "zero"}`}
                  style={{ flexGrow: Math.max(n, 0.35) }} onClick={() => setFase(fase === f ? "todas" : f)} title={`${ETAPAS[f].nome}: ${n}`}>
                  <i><motion.em initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: .7, ease: [.22, 1, .36, 1] }} /></i>
                  <b><Numero valor={n} />{n > 0 && <span className="aov-funil-pct"><Numero valor={todos.length ? Math.round((100 * n) / todos.length) : 0} />%</span>}</b>
                </motion.button>
              );
            })}
          </div>
          {fase !== "todas" && (
            <div className="aov-mon-filtro"><span>{ETAPAS[fase].nome}</span><button onClick={() => setFase("todas")}>Limpar</button></div>
          )}
          <label className="aov-busca aov-mon-busca"><Search size={14} />
            <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead" />
            {busca && <button onClick={() => setBusca("")} aria-label="Limpar busca"><X size={13} /></button>}
          </label>

          <div className="aov-mon-lista">
            {erro && <div className="aov-erro">{erro}</div>}
            {((!dados && !erro) || trocando) && [0, 1, 2, 3].map((i) => <div key={i} className="aov-mon-esqueleto" style={{ animationDelay: `${i * .12}s` }}><i /><i /><i /></div>)}
            {dados && !trocando && !leads.length && <div className="aov-vazio">Nenhum lead aqui agora.</div>}
            {!trocando && leads.map((l, i) => (
              <motion.div key={`${filtro}-${fase}-${l.id}`} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}
                transition={{ duration: .28, delay: Math.min(i, 10) * .04, ease: [.22, 1, .36, 1] }}
                className={`aov-mon-lead e-${l.fase} ${leadAberto === l.id ? "on" : ""} ${novos.has(l.id) ? "aov-novo" : ""}`}>
                <span className="aov-mon-l1">
                  <span className={`aov-av aov-av-etapa e-${l.fase}`} title={ETAPAS[l.fase].nome}>{ETAPAS[l.fase].emoji}{l.situacao_ia === "desativada" && <i className="aov-av-off" title="IA desativada" />}</span>
                  <span className="aov-mon-nome">
                    <b>{l.nome}</b>
                    {/* etiquetas no estilo das da plataforma (as do CRM): a etapa e, se for o caso, a IA */}
                    <span className="aov-tags">
                      <span className={`aov-tag e-${l.fase}`}>{ETIQUETA[l.fase]}</span>
                      {l.situacao_ia === "desativada" && <span className="aov-tag t-off">🤖 IA DESATIVADA</span>}
                      {l.situacao_ia === "com_a_equipe" && <span className="aov-tag t-equipe">🙋 COM A EQUIPE</span>}
                    </span>
                  </span>
                  <span className="aov-mon-pct"><b className="num"><Numero valor={l.pct ?? 0} />%</b><small>da etapa</small></span>
                </span>
                <span className="aov-barra-viva"><Barra fase={l.fase} pct={l.pct} /></span>
                {l.faltam.length > 0 && (
                  <span className="aov-faltam">
                    <small>Falta</small>
                    {l.faltam.slice(0, 3).map((f) => <span key={f} className="aov-falta-tag">{f}</span>)}
                    {l.faltam.length > 3 && <span className="aov-falta-tag mais">+{l.faltam.length - 3}</span>}
                  </span>
                )}
                {(() => { const d = dicaDoLead(l); return (
                  <motion.button className={`aov-dica ${d.tom}`} onClick={() => verChat(l)} title="Ver o chat deste lead"
                    initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: .25 + Math.min(i, 10) * .04 }}>
                    {d.texto}
                  </motion.button>
                ); })()}
                <span className="aov-mon-l4">
                  <small>{l.ultimo_autor === "lead" && <span className="aov-espera" />}{l.ultimo_autor === "lead" ? "Lead respondeu " : "Última mensagem "}{haQuanto(l.ultima_em, agora)}</small>
                  <button className="btn sm" onClick={() => verChat(l)}><MessageCircle size={14} /> Ver chat</button>
                </span>
              </motion.div>
            ))}
          </div>

          <div className={`aov-avisos ${avisosAbertos ? "aberto" : ""}`}>
            <button className="aov-avisos-topo" onClick={alternarAvisos} aria-expanded={avisosAbertos}>
              <Bell size={14} />
              <b>O que a IA está fazendo</b>
              {!!avisos?.length && <span className="aov-avisos-n">{avisos.length} hoje</span>}
              <ChevronDown size={15} className="aov-avisos-seta" />
            </button>
            {!avisosAbertos && avisos?.[0] && (
              <button className="aov-avisos-ultima" onClick={alternarAvisos}>
                <span aria-hidden>{EMOJI_GRUPO[avisos[0].grupo]}</span>
                <span className="aov-avisos-ultima-t"><b>{avisos[0].nome}</b> {avisos[0].acao}</span>
                <small>{haQuanto(avisos[0].momento, agora)}</small>
              </button>
            )}
            <AnimatePresence initial={false}>
              {avisosAbertos && (
                <motion.div className="aov-avisos-lista" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }} transition={{ duration: .25, ease: [.22, 1, .36, 1] }}>
                  {avisos === null && <div className="aov-vazio">Carregando…</div>}
                  {avisos?.length === 0 && <div className="aov-vazio">Nenhuma notificação hoje.</div>}
                  {avisos?.map((a) => (
                    <button key={a.id} className={`aov-aviso-i ${a.precisa ? "pede" : ""}`} onClick={() => abrirChat(a.id_lead, a.nome)}
                      title={`${a.nome} ${a.acao}`}>
                      <span className="aov-aviso-emoji" aria-hidden>{EMOJI_GRUPO[a.grupo]}</span>
                      <span className="aov-aviso-t"><b>{a.nome}</b> <em>{a.acao}</em></span>
                      <small>{haQuanto(a.momento, agora)}</small>
                    </button>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </>
      )}
    </motion.div>
  );
}
