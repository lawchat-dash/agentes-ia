// Monitor da IA dentro do Atendimento (dono, 17/12): a aba Atendimento continua a mesma e ganha, na lateral, um trilho
// escuro e fino (no estilo do menu lateral da referência do dono) com os atalhos da IA ao vivo: Atendimento, Ao vivo
// (com o total), Potencial, Análise humana, IA desativada e Tempo real. Todos menos o Tempo real abrem um pop-up
// com os leads (etapa, termômetro e o que falta); "Ver chat" abre a conversa do lead na própria Central (o mesmo
// caminho do "Assumir conversa" do sino: /atendimento?lead=<id>) e fecha o pop-up.
// Do plano Ouro para cima (a rota /api/ao-vivo diz "liberado"); abaixo, o pop-up mostra o aviso do plano.
// 27/12: a versão nova da lateral (Supervisao.tsx) usa os mesmos painéis e buscas daqui; por isso os "export".
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { Bell, BotOff, Check, ChevronDown, Clock3, Headset, History, Lock, MessageCircle, MessagesSquare, Radio, Repeat, Search, TrendingUp, UserCheck, X } from "lucide-react";
import { api } from "../api";
import { useSessao } from "../sessao";
import { pedirConversaNaCentral } from "./camadaLawChat";
import { Folha } from "./celular/Folha";
import { EscolherConversa } from "./celular/RodinhaDaConversa";
import { prepararConversas } from "./conversasProntas";
import {
  ETAPAS, FASES, Numero, haQuanto, useNovidades, useVisivel,
  type Fase, type Lead, type Resposta,
} from "../telas/AoVivo";
import "../telas/aoVivo.css";

const ORDEM: Record<Fase, number> = { sdr: 1, closer: 2, analise: 2, contratos: 3, assinatura: 4 };
// Etiqueta de cada etapa, como as da plataforma (dono, 17/12: "o estilo das tags que criamos").
const ETIQUETA: Record<Fase, string> = {
  sdr: "SDR", closer: "Comercial", contratos: "Contrato", assinatura: "Assinatura", analise: "Análise humana",
};
// Na versão nova da lateral (27/12) as etapas têm o nome do resto do painel: quem abre pela primeira vez não sabe o que é SDR.
export const POR_EXTENSO: Record<Fase, string> = { ...ETIQUETA, sdr: "Qualificação", closer: "Proposta" };
const naVersaoNova = (l: Lead) => ({ etapa: POR_EXTENSO[l.fase], botao: "Abrir conversa" });
const PROXIMA: Record<Fase, string> = { sdr: "a Proposta", closer: "o Contrato", contratos: "a Assinatura", assinatura: "o contrato assinado", analise: "a próxima etapa" };

const ESPERA_DA_IA_MIN = 15;      // com a IA ligada, até aqui é o tempo normal de ela responder
const minutosDesde = (iso: string | null, agora: number) => (iso ? (agora - new Date(iso).getTime()) / 60000 : 0);

/** O lead falou por último e ninguém respondeu (19/12, dono): na hora, se a IA não está com ele; senão depois de 15 min. */
function semResposta(l: Lead, agora: number): boolean {
  return l.ultimo_autor === "lead" && (l.situacao_ia !== "ativa" || minutosDesde(l.ultima_em, agora) >= ESPERA_DA_IA_MIN);
}

/** Recado do lead, só quando há algo a dizer; o que falta já aparece nas etiquetas. */
function recadoDoLead(l: Lead, agora: number): { texto: string; tom: "pronto" | "alerta" | "neutro" } | null {
  if (semResposta(l, agora)) {
    const quem = l.situacao_ia === "desativada" ? "IA desativada: lead" : l.analise_humana ? `${l.motivo_analise ?? "Análise humana"}: lead` : l.situacao_ia === "com_a_equipe" ? "Com a equipe: lead" : "Lead";
    return { texto: `${quem} sem resposta ${haQuanto(l.ultima_em, agora)}`, tom: "alerta" };
  }
  if (l.situacao_ia === "desativada") return { texto: l.ultimo_autor === "humano" ? "IA desativada: a equipe está atendendo" : "IA desativada: a equipe precisa assumir", tom: "neutro" };
  if (l.analise_humana) return { texto: `${l.motivo_analise ?? "A IA pediu análise da equipe"}${l.ultimo_autor === "humano" ? ": a equipe está atendendo" : ""}`, tom: "neutro" };
  if (l.pct !== null && !l.faltam.length) return { texto: `Pronto para ${PROXIMA[l.fase]}`, tom: "pronto" };
  return null;
}

/** Cartão do lead (Ao vivo e Follow-up). O anel em volta do emoji é o % da etapa, na cor da etiqueta dela.
 * 19/12 (dono): cartões arredondados no lugar da lista corrida. 29/12: as animações são de CSS; com uma por cartão no
 * JavaScript a troca de aba travava. */
export function CartaoLead({ l, ordem, botao = "Ver chat", etapa = ETIQUETA[l.fase], aberto = false, novo = false, alerta = false, classe = "", etiquetas, direita, children, acoes, rodape, aoAbrir }: {
  l: Pick<Lead, "nome" | "fase" | "pct" | "faltam">; classe?: string; direita?: ReactNode; acoes?: ReactNode; ordem: number; botao?: string; etapa?: string; aberto?: boolean; novo?: boolean; alerta?: boolean; etiquetas?: ReactNode; children?: ReactNode; rodape: ReactNode; aoAbrir: () => void;
}) {
  const pct = l.pct ?? 0;
  return (
    <article style={{ animationDelay: `${Math.min(ordem, 8) * 20}ms` }}
      className={`aov-cartao e-${l.fase}${aberto ? " on" : ""}${novo ? " novo" : ""}${alerta ? " sem-resposta" : ""}${classe ? ` ${classe}` : ""}`}>
      <div className="aov-cartao-topo">
        <span className="aov-cartao-anel" title={`${ETAPAS[l.fase].nome}: ${pct}% da etapa`}>
          <svg viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="20" />
            <circle cx="22" cy="22" r="20" className="cheio" pathLength={100} strokeDasharray={`${pct} 100`} /></svg>
          <span aria-hidden="true">{ETAPAS[l.fase].emoji}</span>
        </span>
        <div className="aov-cartao-quem">
          <b title={l.nome}>{l.nome}</b>
          <span className="aov-tags"><span className={`aov-tag e-${l.fase}`}>{etapa}</span>{etiquetas}</span>
        </div>
        {direita ?? (l.pct !== null && <strong className={pct >= 100 ? "completo" : ""}>{pct}%</strong>)}
      </div>
      {children}
      {l.faltam.length > 0 && (
        <div className="aov-cartao-falta"><small>Falta</small>
          {l.faltam.slice(0, 3).map((f) => <span key={f}>{f}</span>)}
          {l.faltam.length > 3 && <span title={l.faltam.slice(3).join(", ")}>+{l.faltam.length - 3}</span>}
        </div>
      )}
      <footer><small>{rodape}</small>{acoes}<button type="button" onClick={aoAbrir}><MessageCircle size={14} /> {botao}</button></footer>
    </article>
  );
}

function Recado({ l, agora }: { l: Lead; agora: number }) {
  const r = recadoDoLead(l, agora);
  return r && <p className={`aov-cartao-recado tom-${r.tom}`}>{r.tom === "pronto" ? <Check size={14} /> : r.tom === "alerta" ? <Clock3 size={14} /> : <BotOff size={14} />}{r.texto}</p>;
}

const PRIMEIROS = 6, POR_VEZ = 15;
/** A lista desenha os cartões que cabem na tela, completa 15 logo em seguida e carrega mais ao rolar: a fila pode ter centenas, e
 * desenhar 15 de uma vez segurava a troca de aba (dono, 17/12 e 29/12). */
export function useAosPoucos(chave: string) {
  const [lista, setLista] = useState({ chave, n: PRIMEIROS });
  const mostrar = lista.chave === chave ? lista.n : PRIMEIROS;
  useEffect(() => {
    const t = window.setTimeout(() => setLista((v) => (v.chave === chave && v.n > PRIMEIROS ? v : { chave, n: POR_VEZ })), 60);
    return () => window.clearTimeout(t);
  }, [chave]);
  const aoRolar = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 300) setLista((v) => ({ chave, n: (v.chave === chave ? v.n : PRIMEIROS) + POR_VEZ }));
  };
  return { mostrar, aoRolar };
}

export type Filtro = "todos" | "potencial" | "analise" | "desativada";
const TITULO: Record<Filtro, string> = { todos: "Ao vivo com a IA", potencial: "Leads com potencial", analise: "Análise humana", desativada: "IA desativada" };
const ROTULO: Record<Filtro, string> = { todos: "Todos", potencial: "🔥 Potencial", analise: "🙋 Análise humana", desativada: "IA desativada" };
// Potencial (dono, 17/12): quem está do Closer para frente (Proposta, Dados do contrato e Assinatura), para a equipe
// ir acompanhando os leads mais perto de fechar.
const POTENCIAL: Fase[] = ["closer", "contratos", "assinatura"];
export const ePotencial = (l: Lead) => POTENCIAL.includes(l.fase);
/** O lead entra na aba? Análise humana (dono, 21/12): a IA saiu e pediu a equipe, como a etiqueta "🙋 Análise Humana". */
export const naAba = (l: Lead, f: Filtro) => f === "todos" || (f === "potencial" ? ePotencial(l) : f === "analise" ? !!l.analise_humana : l.situacao_ia === "desativada");

/** Os leads ao vivo (o trilho e o pop-up usam a mesma busca): de novo a cada 20 s com a aba visível. */
export function useLeadsAoVivo() {
  const visivel = useVisivel();
  const [dados, setDados] = useState<Resposta | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const buscar = useCallback(async () => {
    try { setDados(await api<Resposta>("/ao-vivo?horas=24")); setErro(null); } catch (e) { setErro((e as Error).message); }
  }, []);
  // Ao abrir, a cada 20 s e na hora em que a pessoa volta para a aba do navegador.
  useEffect(() => {
    if (!visivel || dados?.liberado === false) return;
    void buscar();
    const t = window.setInterval(buscar, 20_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar, dados?.liberado]);
  return { dados, erro };
}

// Aba Follow-up (dono, 17/12): o lead que ficou 24 h sem responder é concluído na plataforma (sai da fila da equipe e
// do Ao vivo) e o follow-up segue com ele concluído. Aqui aparece cada um com a etapa, o toque da cadência e o que falta.
interface LeadFollowup extends Lead {
  concluido: boolean; concluido_em: string | null; motivo_conclusao: string | null;
  toque: number | null; toques: number; enviados: number; proximo_em: string | null; ultimo_toque_em: string | null;
}
interface RespostaFollowup { liberado: boolean; aviso?: string; leads: LeadFollowup[] }

export function useLeadsFollowup() {
  const visivel = useVisivel();
  const [dados, setDados] = useState<RespostaFollowup | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const buscar = useCallback(async () => {
    try { setDados(await api<RespostaFollowup>("/ao-vivo/followup")); setErro(null); } catch (e) { setErro((e as Error).message); }
  }, []);
  useEffect(() => { buscar(); }, [buscar]);
  useEffect(() => {
    if (!visivel || dados?.liberado === false) return;
    const t = window.setInterval(buscar, 60_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar, dados?.liberado]);
  return { dados, erro };
}

/** "em 2 h", "amanhã às 09:00", "em 3 dias" (o próximo toque). */
function quandoVem(iso: string | null, agora: number): string {
  if (!iso) return "";
  const alvo = new Date(iso);
  const min = Math.round((alvo.getTime() - agora) / 60000);
  if (min <= 1) return "agora";
  if (min < 60) return `em ${min} min`;
  const hora = alvo.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const hoje = new Date(agora);
  const dias = Math.round((new Date(alvo.toDateString()).getTime() - new Date(hoje.toDateString()).getTime()) / 86_400_000);
  if (dias === 0) return `hoje às ${hora}`;
  if (dias === 1) return `amanhã às ${hora}`;
  return `em ${dias} dias`;
}

/** Com espaço na tela, o painel ENCAIXA: a Central (ou o Tempo real) encolhe para o lado e volta ao fechar (dono, 19/12).
 * Em tela estreita ele continua flutuando por cima, senão a conversa ficaria espremida. */
const CABE_ENCAIXADO = "(min-width: 1100px)";
export function useEncaixado(medida = CABE_ENCAIXADO): boolean {
  const [cabe, setCabe] = useState(() => window.matchMedia(medida).matches);
  useEffect(() => {
    const m = window.matchMedia(medida);
    const mudou = () => setCabe(m.matches);
    m.addEventListener("change", mudou);
    return () => m.removeEventListener("change", mudou);
  }, [medida]);
  return cabe;
}

/** Trilho escuro na lateral do Atendimento. `atual`: em que tela está (Central ou Tempo real). */
export function TrilhoDaIA({ atual }: { atual: "central" | "tempo" }) {
  const navegar = useNavigate();
  const { dados, erro } = useLeadsAoVivo();
  const followup = useLeadsFollowup();
  const [aberto, setAberto] = useState<Filtro | "followup" | null>(null);
  const leads = dados?.liberado ? dados.leads : [];
  const potencial = leads.filter(ePotencial).length;
  const desativada = leads.filter((l) => l.situacao_ia === "desativada").length;
  const analise = leads.filter((l) => naAba(l, "analise")).length;
  const bloqueado = dados?.liberado === false;
  const fechar = useCallback(() => setAberto(null), []);
  // 17/12 (dono): o pop-up flutua por cima (portal no body, position fixed ao lado do trilho). Dentro da tela ele
  // empurrava e espremia a Central. A posição segue o trilho quando a janela muda de tamanho.
  const encaixado = useEncaixado();
  // Celular: a conversa aberta por esta lista já chega na rodinha, sem escolher a pessoa (dono, 29/12).
  const celular = useEncaixado("(max-width: 700px)");
  const [recentes, setRecentes] = useState(false);
  const abrirRecente = (id: string, nome: string) => { setRecentes(false); pedirConversaNaCentral(id, nome); navegar(`/atendimento?lead=${encodeURIComponent(id)}`); };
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
    <button key={chave} data-i={chave} className={`aov-trilho-i ${ativo ? "on" : ""}`} onClick={clique} aria-label={rotulo}
      // Com o painel aberto a etiqueta preta saía por trás dele (sobrava um pedaço): fica só a dica do navegador.
      data-dica={aberto ? undefined : rotulo} title={aberto ? rotulo : undefined}>
      <Icone size={20} />
      {!!n && <b className={tom}>{n > 99 ? "99+" : n}</b>}
    </button>
  );
  const alternar = (f: Filtro | "followup") => setAberto(aberto === f ? null : f);
  const emFollowup = followup.dados?.liberado ? followup.dados.leads.length : 0;

  return (
    <>
      <nav ref={trilho} className="aov-trilho" aria-label="IA ao vivo">
        {item("central", "Atendimento", Headset, atual === "central" && !aberto && !recentes, () => { setAberto(null); navegar("/atendimento"); })}
        {celular && item("recentes", "Recentes", History, recentes, () => { setAberto(null); setRecentes(true); })}
        <span className="aov-trilho-sep" />
        {item("vivo", "Ao vivo com a IA", MessagesSquare, aberto === "todos", () => alternar("todos"), leads.length, "verde")}
        {item("potencial", "Leads com potencial (Proposta em diante)", TrendingUp, aberto === "potencial", () => alternar("potencial"), potencial, "verde")}
        {item("analise", "Análise humana", UserCheck, aberto === "analise", () => alternar("analise"), analise, "ambar")}
        {item("off", "IA desativada", BotOff, aberto === "desativada", () => alternar("desativada"), desativada, "vermelho")}
        {item("followup", "Follow-up", Repeat, aberto === "followup", () => alternar("followup"), emFollowup, "azul")}
        <span className="aov-trilho-sep" />
        {item("tempo", "Tempo real", Radio, atual === "tempo" && !aberto, () => { setAberto(null); navegar("/atendimento/tempo-real"); })}
        {bloqueado && <span className="aov-trilho-cadeado" title={dados?.aviso}><Lock size={13} /></span>}
      </nav>
      <Folha aberta={recentes} aoFechar={() => setRecentes(false)} titulo="Conversas recentes" cheia classe="rod-folha">
        <EscolherConversa aoEscolher={(l) => abrirRecente(l.id_lead, l.nome)} />
      </Folha>
      {/* O lugar do painel dentro da tela: abre e fecha junto com ele, e quem está ao lado encolhe e volta. */}
      <span className={`aov-encaixe${aberto && encaixado ? " aberto" : ""}`} aria-hidden />
      {createPortal(
        <AnimatePresence>
          {aberto && aberto !== "followup" && lugar && <PopupAoVivo key="pop" filtroInicial={aberto} dados={dados} erro={erro} fechar={fechar} lugar={lugar} encaixado={encaixado} />}
          {aberto === "followup" && lugar && <PopupFollowup key="fu" dados={followup.dados} erro={followup.erro} fechar={fechar} lugar={lugar} encaixado={encaixado} />}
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
export const EMOJI_GRUPO: Record<Grupo, string> = {
  intervencao: "🙋", qualificado: "✅", elaboracao: "📄", assinatura: "✍️", assinado: "🎉", desqualificado: "❌", novo: "👋",
};
const CHAVE_AVISOS = "lc-ao-vivo:avisos-abertos";

export function useAvisos() {
  const visivel = useVisivel();
  const [avisos, setAvisos] = useState<Aviso[] | null>(null);
  const [mais, setMais] = useState(false);
  const [erro, setErro] = useState(false);
  const buscar = useCallback(async () => {
    try {
      // contar=false: só a lista (as contagens da Central não aparecem aqui).
      const r = await api<{ itens: Aviso[]; mais: boolean }>("/central-notificacoes/feed?periodo=hoje&limite=30&contar=false");
      setAvisos(r.itens); setMais(r.mais); setErro(false);
    } catch { setErro(true); }
  }, []);
  // Ao abrir, a cada 20 s e na hora em que a pessoa volta para a aba do navegador.
  useEffect(() => {
    if (!visivel) return;
    void buscar();
    const t = window.setInterval(buscar, 20_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar]);
  return { avisos, mais, erro };
}

/** Pop-up dos leads ao vivo, ao lado do trilho. "Ver chat" abre a conversa na Central e fecha o pop-up.
 * `nova`: na versão nova o trilho já tem as quatro abas com nome; repetir em cima da lista só empurrava os leads.
 * `marcado`: o lead que está aberto, quando quem chama sabe (o endereço só mostra ?lead= por um instante). */
export function PopupAoVivo({ filtroInicial, dados, erro, fechar, lugar, encaixado, nova = false, marcado }: {
  filtroInicial: Filtro; dados: Resposta | null; erro: string | null; fechar: () => void; lugar: CSSProperties; encaixado: boolean;
  nova?: boolean; marcado?: string | null;
}) {
  const navegar = useNavigate();
  const local = useLocation();
  const leadAberto = marcado ?? new URLSearchParams(local.search).get("lead");
  const [filtro, setFiltro] = useState<Filtro>(filtroInicial);
  const [fase, setFase] = useState<Fase | "todas">("todas");
  const [busca, setBusca] = useState("");
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => setFiltro(filtroInicial), [filtroInicial]);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") fechar(); };
    const fora = (e: MouseEvent) => {
      if (encaixado) return;                  // encaixado não cobre nada: só fecha no X, no Esc ou no próprio ícone
      const alvo = e.target as HTMLElement;
      if (caixa.current && !caixa.current.contains(alvo) && !alvo.closest(".aov-trilho, .sup-trilho")) fechar();
    };
    document.addEventListener("keydown", tecla);
    document.addEventListener("mousedown", fora);
    return () => { document.removeEventListener("keydown", tecla); document.removeEventListener("mousedown", fora); };
  }, [fechar, encaixado]);

  const todos = dados?.leads ?? [];
  const novos = useNovidades(dados?.leads);
  const agora = Date.now();
  const leads = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return todos
      .filter((l) => naAba(l, filtro)
        && (fase === "todas" || l.fase === fase) && (!termo || `${l.nome} ${l.telefone ?? ""}`.toLowerCase().includes(termo)))
      .sort((a, b) => {
        // Nas abas IA desativada e Análise humana, quem está sem resposta vem primeiro, do que espera há mais tempo para o mais novo.
        if (filtro === "desativada" || filtro === "analise") {
          const ea = a.ultimo_autor === "lead", eb = b.ultimo_autor === "lead";
          if (ea !== eb) return ea ? -1 : 1;
          if (ea) return (a.ultima_em ?? "").localeCompare(b.ultima_em ?? "");
        }
        return (ORDEM[b.fase] - ORDEM[a.fase]) || ((b.pct ?? 0) - (a.pct ?? 0));
      });
  }, [todos, filtro, fase, busca]);
  const conta = (f: (l: Lead) => boolean) => todos.filter(f).length;
  const { mostrar, aoRolar } = useAosPoucos(`${filtro}|${fase}|${busca}`);
  // Score ao vivo (dono, 17/12): a média do % da etapa dos leads da aba; atualiza sozinho a cada busca.
  const score = leads.length ? Math.round(leads.reduce((t, l) => t + (l.pct ?? 0), 0) / leads.length) : 0;
  const perto = leads.filter((l) => !l.faltam.length || l.faltam.length === 1).length;
  // Troca de aba ou de etapa: um carregamento curto (esqueleto) antes da lista entrar em cascata.
  const [trocando, setTrocando] = useState(false);
  const primeira = useRef(true);
  useEffect(() => {
    if (primeira.current) { primeira.current = false; return; }
    if (nova || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;      // na lateral nova a troca é na hora
    setTrocando(true);
    const t = window.setTimeout(() => setTrocando(false), 320);
    return () => window.clearTimeout(t);
  }, [filtro, fase, nova]);
  const { avisos, mais: maisAvisos, erro: erroAvisos } = useAvisos();
  // Notificações recolhidas por padrão (dono, 17/12): só a faixa com o total e a última; o clique abre a lista.
  const [avisosAbertos, setAvisosAbertos] = useState(() => localStorage.getItem(CHAVE_AVISOS) === "1");
  const alternarAvisos = () => setAvisosAbertos((v) => { localStorage.setItem(CHAVE_AVISOS, v ? "0" : "1"); return !v; });

  const { escritorio } = useSessao();
  useEffect(() => { if (nova) prepararConversas(escritorio, leads.slice(0, mostrar)); }, [nova, escritorio, leads, mostrar]);
  const abrirChat = (id: string, nome: string) => {
    pedirConversaNaCentral(id, nome);
    navegar(`/atendimento?lead=${encodeURIComponent(id)}`);
    if (!encaixado) fechar();
  };
  const verChat = (l: Lead) => abrirChat(l.id, l.nome);

  return (
    <motion.div ref={caixa} className={`aov-pop-lado${nova ? " compacto" : ""}${encaixado ? " encaixado" : ""}`} role="dialog" aria-label={TITULO[filtro]} style={lugar}
      initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} exit={encaixado ? { opacity: 0, transition: { duration: 0 } } : { opacity: 0, x: -10 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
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
          {!nova && <div className="aov-pop-lado-abas quatro">
            {(["todos", "potencial", "analise", "desativada"] as Filtro[]).map((f) => {
              const n = conta((l) => naAba(l, f));
              return (
                <button key={f} className={`${filtro === f ? "on" : ""} t-${f}`} onClick={() => setFiltro(f)}>
                  {filtro === f && <motion.span layoutId="aov-pop-aba" className="aov-pop-aba-fundo" transition={{ type: "spring", stiffness: 520, damping: 38 }} />}
                  <span className="aov-pop-aba-txt">{ROTULO[f]}</span>
                  <motion.small key={n} initial={{ scale: 1.35 }} animate={{ scale: 1 }} transition={{ type: "spring", stiffness: 500, damping: 14 }}>
                    <Numero valor={n} />
                  </motion.small>
                </button>
              );
            })}
          </div>}
          <div className="aov-score" title="Média do % da etapa dos leads desta aba. Atualiza sozinho.">
            <span className="aov-score-anel" style={{ ["--p" as string]: `${score}%` } as CSSProperties}><b className="num"><Numero valor={score} /></b></span>
            <span className="aov-score-txt">
              <b>Score ao vivo</b>
              <small>média da etapa · {perto} {perto === 1 ? "lead perto" : "leads perto"} de avançar</small>
            </span>
            <span className="aov-score-barra"><motion.i animate={{ width: `${score}%` }} transition={{ duration: .8, ease: [.22, 1, .36, 1] }} /></span>
          </div>
          {/* funil: a barra é o resumo; as pílulas embaixo são os filtros (dono, 17/12: "não dá para entender que é clicável") */}
          <div className="aov-funil2">
            <div className="aov-funil2-barra" aria-hidden>
              {FASES.map((f) => {
                const n = conta((l) => l.fase === f);
                return n ? (
                  <motion.span key={f} layout className={`e-${f} ${fase !== "todas" && fase !== f ? "apagado" : ""}`} style={{ flexGrow: n }}
                    initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: .6, ease: [.22, 1, .36, 1] }} />
                ) : null;
              })}
            </div>
            <div className="aov-funil2-pilulas" role="group" aria-label="Filtrar por etapa">
              {FASES.map((f) => {
                const n = conta((l) => l.fase === f);
                if (!n) return null;
                return (
                  <button key={f} className={`aov-pilula-etapa e-${f} ${fase === f ? "on" : ""}`} onClick={() => setFase(fase === f ? "todas" : f)}
                    aria-pressed={fase === f} title={`Mostrar só ${ETAPAS[f].nome}`}>
                    <span aria-hidden>{ETAPAS[f].emoji}</span>
                    <b><Numero valor={n} /></b>
                    <small><Numero valor={todos.length ? Math.round((100 * n) / todos.length) : 0} />%</small>
                    {fase === f && <X size={11} className="aov-pilula-x" />}
                  </button>
                );
              })}
            </div>
          </div>
          <label className="aov-busca aov-mon-busca"><Search size={14} />
            <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead" />
            {busca && <button onClick={() => setBusca("")} aria-label="Limpar busca"><X size={13} /></button>}
          </label>

          <div className="aov-mon-lista" onScroll={aoRolar}>
            {erro && <div className="aov-erro">{erro}</div>}
            {((!dados && !erro) || trocando) && [0, 1, 2, 3].map((i) => <div key={i} className="aov-mon-esqueleto" style={{ animationDelay: `${i * .12}s` }}><i /><i /><i /></div>)}
            {dados && !trocando && !leads.length && <div className="aov-vazio">Nenhum lead aqui agora.</div>}
            {!trocando && leads.slice(0, mostrar).map((l, i) => (
              <CartaoLead key={`${filtro}-${fase}-${l.id}`} l={l} ordem={i} {...(nova ? naVersaoNova(l) : {})} aberto={leadAberto === l.id} novo={novos.has(l.id)} alerta={semResposta(l, agora)} aoAbrir={() => verChat(l)}
                etiquetas={<>
                  {l.situacao_ia === "desativada" && <span className="aov-tag t-off">IA desativada</span>}
                  {l.analise_humana ? <span className="aov-tag t-analise">Análise humana</span>
                    : l.situacao_ia === "com_a_equipe" && <span className="aov-tag t-equipe">Com a equipe</span>}
                </>}
                rodape={semResposta(l, agora) ? "Último a falar: o lead" : `${l.ultimo_autor === "lead" ? "Lead respondeu" : l.ultimo_autor === "humano" ? "Equipe respondeu" : "IA respondeu"} ${haQuanto(l.ultima_em, agora)}`}>
                <Recado l={l} agora={agora} />
              </CartaoLead>
            ))}
          </div>

          <div className={`aov-avisos ${avisosAbertos ? "aberto" : ""}`}>
            <button className="aov-avisos-topo" onClick={alternarAvisos} aria-expanded={avisosAbertos}>
              <Bell size={14} />
              <b>O que a IA está fazendo</b>
              {!!avisos?.length && <span className="aov-avisos-n">{avisos.length}{maisAvisos ? "+" : ""} hoje</span>}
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
                  {avisos === null && <div className="aov-vazio">{erroAvisos ? "Não deu para carregar agora. Tentando de novo…" : "Carregando…"}</div>}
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

type FiltroFu = "todos" | "concluidos" | "na_fila";

/** Pop-up da aba Follow-up: os leads concluídos e os que têm toque na fila, com a etapa, o toque e o que falta. */
export function PopupFollowup({ dados, erro, fechar, lugar, encaixado, nova = false }: {
  dados: RespostaFollowup | null; erro: string | null; fechar: () => void; lugar: CSSProperties; encaixado: boolean; nova?: boolean;
}) {
  const navegar = useNavigate();
  const [filtro, setFiltro] = useState<FiltroFu>("todos");
  const [busca, setBusca] = useState("");
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") fechar(); };
    const fora = (e: MouseEvent) => {
      if (encaixado) return;                  // encaixado não cobre nada: só fecha no X, no Esc ou no próprio ícone
      const alvo = e.target as HTMLElement;
      if (caixa.current && !caixa.current.contains(alvo) && !alvo.closest(".aov-trilho, .sup-trilho")) fechar();
    };
    document.addEventListener("keydown", tecla);
    document.addEventListener("mousedown", fora);
    return () => { document.removeEventListener("keydown", tecla); document.removeEventListener("mousedown", fora); };
  }, [fechar, encaixado]);
  const todos = dados?.leads ?? [];
  const agora = Date.now();
  const leads = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return todos.filter((l) => (filtro === "todos" || (filtro === "concluidos" ? l.concluido : !l.concluido))
      && (!termo || `${l.nome} ${l.telefone ?? ""}`.toLowerCase().includes(termo)));
  }, [todos, filtro, busca]);
  // 15 cartões por vez, como no Ao vivo: a fila pode ter 400 leads e redesenhava todos a cada busca e troca de aba.
  const POR_VEZ = 15;
  const [mostrar, setMostrar] = useState(POR_VEZ);
  useEffect(() => setMostrar(POR_VEZ), [filtro, busca]);
  const aoRolar = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 240 && mostrar < leads.length) setMostrar((m) => m + POR_VEZ);
  };
  const verChat = (l: LeadFollowup) => {
    pedirConversaNaCentral(l.id, l.nome);
    navegar(`/atendimento?lead=${encodeURIComponent(l.id)}`);
    if (!encaixado) fechar();
  };
  const ABAS: { id: FiltroFu; rotulo: string; n: number }[] = [
    { id: "todos", rotulo: "Todos", n: todos.length },
    { id: "concluidos", rotulo: "Concluídos", n: todos.filter((l) => l.concluido).length },
    { id: "na_fila", rotulo: "Abertos", n: todos.filter((l) => !l.concluido).length },
  ];
  return (
    <motion.div ref={caixa} className={`aov-pop-lado${encaixado ? " encaixado" : ""}`} role="dialog" aria-label="Follow-up" style={lugar}
      initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -10 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
      <header className="aov-pop-lado-topo">
        <Repeat size={16} className="aov-fu-ic" />
        <b>Follow-up</b>
        <button className="btn ghost sm" onClick={fechar} aria-label="Fechar"><X size={15} /></button>
      </header>
      {dados && !dados.liberado ? (
        <div className="aov-mon-bloqueio"><Lock size={18} /><b>Disponível a partir do plano Ouro</b><p className="sec">{dados.aviso}</p></div>
      ) : (
        <>
          <p className="aov-fu-ajuda">Lead 24 h sem responder é concluído e sai da fila; o follow-up continua. Quando ele responde, o atendimento reabre e volta para o Ao vivo.</p>
          <div className="aov-pop-lado-abas">
            {ABAS.map((a) => (
              <button key={a.id} className={filtro === a.id ? "on" : ""} onClick={() => setFiltro(a.id)}>
                {filtro === a.id && <motion.span layoutId="aov-fu-aba" className="aov-pop-aba-fundo" transition={{ type: "spring", stiffness: 520, damping: 38 }} />}
                <span className="aov-pop-aba-txt">{a.rotulo}</span>
                <small><Numero valor={a.n} /></small>
              </button>
            ))}
          </div>
          <label className="aov-busca aov-mon-busca"><Search size={14} />
            <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead" />
            {busca && <button onClick={() => setBusca("")} aria-label="Limpar busca"><X size={13} /></button>}
          </label>
          <div className="aov-mon-lista" onScroll={aoRolar}>
            {erro && <div className="aov-erro">{erro}</div>}
            {!dados && !erro && [0, 1, 2].map((i) => <div key={i} className="aov-mon-esqueleto" style={{ animationDelay: `${i * .12}s` }}><i /><i /><i /></div>)}
            {dados && !leads.length && <div className="aov-vazio">Nenhum lead em follow-up agora.</div>}
            {leads.slice(0, mostrar).map((l, i) => (
              <CartaoLead key={`${filtro}-${l.id}`} l={l} ordem={i} {...(nova ? naVersaoNova(l) : {})} aoAbrir={() => verChat(l)}
                etiquetas={l.concluido ? <span className="aov-tag t-concluido">Concluído</span> : <span className="aov-tag t-aberto">Aberto</span>}
                rodape={l.concluido ? `Concluído ${haQuanto(l.concluido_em, agora)}` : `Última mensagem ${haQuanto(l.ultima_em, agora)}`}>
                <span className="aov-fu-ciclo">
                  <span className="aov-fu-pontos" aria-hidden>
                    {Array.from({ length: Math.max(l.toques, 1) }, (_, k) => (
                      <i key={k} className={k < l.enviados ? "feito" : l.toque === k + 1 ? "proximo" : ""} />
                    ))}
                  </span>
                  <small>
                    {l.toque ? <>Follow-up <b>{l.toque} de {l.toques}</b> · {quandoVem(l.proximo_em, agora)}</>
                      : l.enviados ? <>Cadência encerrada · {l.enviados} {l.enviados === 1 ? "toque" : "toques"} enviados</> : <>Sem toque na fila</>}
                  </small>
                </span>
              </CartaoLead>
            ))}
          </div>
        </>
      )}
    </motion.div>
  );
}
