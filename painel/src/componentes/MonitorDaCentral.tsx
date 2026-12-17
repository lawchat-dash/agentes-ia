// Monitor da IA dentro do Atendimento (dono, 17/12): a aba Atendimento continua a mesma e ganha, na lateral, um trilho
// escuro e fino (no estilo do menu lateral da referência do dono) com os atalhos da IA ao vivo: Atendimento, Ao vivo
// (com o total), Esperando resposta, IA desativada e Visão geral. Ao vivo / Esperando / IA desativada abrem um pop-up
// com os leads (etapa, termômetro e o que falta); "Ver chat" abre a conversa do lead na própria Central (o mesmo
// caminho do "Assumir conversa" do sino: /atendimento?lead=<id>) e fecha o pop-up.
// Do plano Ouro para cima (a rota /api/ao-vivo diz "liberado"); abaixo, o pop-up mostra o aviso do plano.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { Bell, BotOff, Clock3, Headset, LayoutGrid, Lock, MessageCircle, Radio, Search, X } from "lucide-react";
import { api } from "../api";
import { pedirConversaNaCentral } from "./camadaLawChat";
import {
  Barra, ETAPAS, Etapa, FASES, haQuanto, iniciais, listaFaltam, useNovidades, useVisivel,
  type Fase, type Lead, type Resposta,
} from "../telas/AoVivo";
import "../telas/aoVivo.css";

const ORDEM: Record<Fase, number> = { sdr: 1, closer: 2, analise: 2, contratos: 3, assinatura: 4 };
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

  const item = (chave: string, rotulo: string, Icone: typeof Radio, ativo: boolean, clique: () => void, n?: number, tom = "") => (
    <button key={chave} className={`aov-trilho-i ${ativo ? "on" : ""}`} onClick={clique} aria-label={rotulo} data-dica={rotulo}>
      <Icone size={20} />
      {!!n && <b className={tom}>{n > 99 ? "99+" : n}</b>}
    </button>
  );
  const alternar = (f: Filtro) => setAberto(aberto === f ? null : f);

  return (
    <>
      <nav className="aov-trilho" aria-label="IA ao vivo">
        {item("central", "Atendimento", Headset, atual === "central" && !aberto, () => { setAberto(null); navegar("/atendimento"); })}
        <span className="aov-trilho-sep" />
        {item("vivo", "Ao vivo com a IA", Radio, aberto === "todos", () => alternar("todos"), leads.length, "verde")}
        {item("espera", "Esperando resposta", Clock3, aberto === "esperando", () => alternar("esperando"), esperando, "ambar")}
        {item("off", "IA desativada", BotOff, aberto === "desativada", () => alternar("desativada"), desativada, "vermelho")}
        <span className="aov-trilho-sep" />
        {item("visao", "Visão geral", LayoutGrid, atual === "visao" && !aberto, () => { setAberto(null); navegar("/atendimento/visao-geral"); })}
        {bloqueado && <span className="aov-trilho-cadeado" title={dados?.aviso}><Lock size={13} /></span>}
      </nav>
      <AnimatePresence>
        {aberto && <PopupAoVivo key="pop" filtroInicial={aberto} dados={dados} erro={erro} fechar={fechar} />}
      </AnimatePresence>
    </>
  );
}

// Notificações que a IA está gerando (dono, 17/12: "embaixo as notificações que a IA tá passando"): o mesmo feed da
// Central de notificações (GET /api/central-notificacoes/feed), as mais novas primeiro.
type Grupo = "novo" | "qualificado" | "elaboracao" | "assinatura" | "assinado" | "desqualificado" | "intervencao";
interface Aviso { id: string; grupo: Grupo; nome: string; acao: string; momento: string; id_lead: string; precisa: boolean }
const COR_GRUPO: Record<Grupo, string> = {
  intervencao: "var(--bad)", qualificado: "#00852A", elaboracao: "#6D4FC2", assinatura: "#A85B06", assinado: "#0F8A5F",
  desqualificado: "#69786F", novo: "#3E63B8",
};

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
function PopupAoVivo({ filtroInicial, dados, erro, fechar }: {
  filtroInicial: Filtro; dados: Resposta | null; erro: string | null; fechar: () => void;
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
  const avisos = useAvisos();

  const abrirChat = (id: string, nome: string) => {
    pedirConversaNaCentral(id, nome);
    navegar(`/atendimento?lead=${encodeURIComponent(id)}`);
    fechar();
  };
  const verChat = (l: Lead) => abrirChat(l.id, l.nome);

  return (
    <motion.div ref={caixa} className="aov-pop-lado" role="dialog" aria-label={TITULO[filtro]}
      initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -10 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
      <header className="aov-pop-lado-topo">
        <span className="aov-vivo"><span className="aov-vivo-ponto" /></span>
        <b>{TITULO[filtro]}</b>
        <button className="btn ghost sm" onClick={fechar} aria-label="Fechar"><X size={15} /></button>
      </header>

      {dados && !dados.liberado ? (
        <div className="aov-mon-bloqueio"><Lock size={18} /><b>Disponível a partir do plano Ouro</b><p className="sec">{dados.aviso}</p></div>
      ) : (
        <>
          <div className="aov-pop-lado-abas">
            {(["todos", "esperando", "desativada"] as Filtro[]).map((f) => (
              <button key={f} className={filtro === f ? "on" : ""} onClick={() => setFiltro(f)}>
                {f === "todos" ? "Todos" : f === "esperando" ? "Esperando" : "IA desativada"}
                <small>{f === "todos" ? todos.length : f === "esperando" ? conta((l) => l.ultimo_autor === "lead") : conta((l) => l.situacao_ia === "desativada")}</small>
              </button>
            ))}
          </div>
          <div className="aov-mon-funil">
            {FASES.map((f) => {
              const n = conta((l) => l.fase === f);
              return (
                <button key={f} className={`e-${f} ${fase === f ? "on" : ""} ${fase !== "todas" && fase !== f ? "apagado" : ""}`}
                  style={{ flexGrow: Math.max(n, 0.35) }} onClick={() => setFase(fase === f ? "todas" : f)} title={`${ETAPAS[f].nome}: ${n}`}>
                  <i /><b>{n}</b>
                </button>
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
            {!dados && !erro && <div className="aov-vazio">Carregando…</div>}
            {dados && !leads.length && <div className="aov-vazio">Nenhum lead aqui agora.</div>}
            {leads.map((l) => (
              <div key={l.id} className={`aov-mon-lead e-${l.fase} ${leadAberto === l.id ? "on" : ""} ${novos.has(l.id) ? "aov-novo" : ""}`}>
                <span className="aov-mon-l1">
                  <span className="aov-av">{iniciais(l.nome)}{l.situacao_ia === "desativada" && <i className="aov-av-off" title="IA desativada" />}</span>
                  <span className="aov-mon-nome"><b>{l.nome}</b><Etapa fase={l.fase} /></span>
                  <span className="aov-mon-pct num">{l.pct ?? 0}%</span>
                </span>
                <Barra fase={l.fase} pct={l.pct} />
                <span className="aov-mon-l3">
                  {l.faltam.length ? <span className="aov-mon-falta">Falta {listaFaltam(l.faltam)}</span> : <span className="aov-ok">Etapa completa</span>}
                  <small>{l.ultimo_autor === "lead" && <span className="aov-espera" />}{haQuanto(l.ultima_em, agora)}</small>
                </span>
                <span className="aov-mon-l4">
                  {l.situacao_ia === "com_a_equipe" && <span className="aov-mon-equipe">Com a equipe</span>}
                  {l.situacao_ia === "desativada" && <span className="aov-mon-off-selo">IA desativada</span>}
                  <button className="btn sm" onClick={() => verChat(l)}><MessageCircle size={14} /> Ver chat</button>
                </span>
              </div>
            ))}
          </div>

          <div className="aov-avisos">
            <div className="aov-avisos-topo"><Bell size={14} /><b>O que a IA está fazendo</b><small>hoje</small></div>
            <div className="aov-avisos-lista">
              {avisos === null && <div className="aov-vazio">Carregando…</div>}
              {avisos?.length === 0 && <div className="aov-vazio">Nenhuma notificação hoje.</div>}
              <AnimatePresence initial={false}>
                {avisos?.map((a) => (
                  <motion.button key={a.id} className={`aov-aviso-i ${a.precisa ? "pede" : ""}`} onClick={() => abrirChat(a.id_lead, a.nome)}
                    initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .2 }}
                    title="Ver o chat deste lead">
                    <i style={{ background: COR_GRUPO[a.grupo] }} />
                    <span><b>{a.nome}</b> {a.acao}</span>
                    <small>{haQuanto(a.momento, agora)}</small>
                  </motion.button>
                ))}
              </AnimatePresence>
            </div>
          </div>
        </>
      )}
    </motion.div>
  );
}
