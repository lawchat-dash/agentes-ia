// Ao vivo com a IA (dono, 17/12): função da conta do escritório (menu do topo, entre Atendimento e CRM), do plano Ouro
// para cima. Os leads que a IA está atendendo agora, com o progresso da etapa (barra na cor da etapa e o %), o que
// falta e o botão "Abrir atendimento": um pop-up com a Central de Atendimento de verdade (login integrado), só com a
// conversa desse lead (os mesmos cortes do Atendimento, mais a lista de conversas da esquerda), com o progresso ao lado.
// Visual com as peças do painel (Cabecalho, .kpi, .lst, .chip, .panel). Duas formas de ver: Lista e Chat.
// Backend: GET /api/ao-vivo e /api/ao-vivo/{id_lead} (app/gestao/rotas_ao_vivo.py; cálculo em app/gestao/progresso_ia.py).
// A lista busca de novo a cada 15 s e a conversa aberta a cada 8 s, com a aba visível.
// Efeitos (dono, 17/12: "mais visual"): os do próprio painel. Números contando (Numero), o gráfico "Funil agora",
// linhas que entram e trocam de lugar com animação (framer-motion), destaque rápido na linha que recebeu mensagem
// nova, ponto pulsando em quem espera resposta, barras que enchem ao abrir e fundos que deslizam nas opções.
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, animate, motion, useReducedMotion } from "framer-motion";
import { Check, ExternalLink, List, Lock, MessagesSquare, RefreshCw, Search, X } from "lucide-react";
import { api, formatarTelefone } from "../api";
import { Cabecalho } from "../componentes/ui";
import { abrirHelenaEmJanela, CORTE_DIREITA, linkDaHelena, TelaEntrando } from "./Atendimento";
import { TrilhoDaIA } from "../componentes/MonitorDaCentral";
import "./aoVivo.css";

export type Fase = "sdr" | "closer" | "analise" | "contratos" | "assinatura";
export type SituacaoIA = "ativa" | "desativada" | "com_a_equipe";
export interface Lead {
  id: string; nome: string; telefone: string | null; agente: string | null; produto: string | null; etapa: string | null;
  fase: Fase; nome_fase: string; pct: number | null; feitos: number; total: number; faltam: string[];
  situacao_ia: SituacaoIA; motivo_pausa: string | null; pausado_ate: string | null; tem_atendimento: boolean;
  analise_humana?: boolean; motivo_analise?: string | null;
  ultimo_autor: "lead" | "ia" | "humano" | null; ultima_em: string | null; ultimo_texto: string | null;
}
export interface Resposta { liberado: boolean; aviso?: string; leads: Lead[]; horas: number; limite: number }
interface Mensagem { id: string; autor: "lead" | "ia" | "humano"; tipo: string; texto: string | null; midia: boolean; em: string | null }
interface Detalhe extends Omit<Lead, "ultimo_autor" | "ultima_em" | "ultimo_texto"> {
  estado: string; itens: { rotulo: string; feito: boolean }[]; mensagens: Mensagem[];
}

// Cada etapa tem a sua cor (só no ponto e na barra) e o que acontece nela.
// Emoji de cada etapa: os mesmos das etiquetas e colunas do CRM da plataforma (dono, 17/12).
export const ETAPAS: Record<Fase, { nome: string; texto: string; emoji: string }> = {
  sdr: { emoji: "📞", nome: "Qualificação", texto: "A IA faz as perguntas para saber se o lead tem direito." },
  closer: { emoji: "🛒", nome: "Proposta", texto: "A IA apresenta a proposta e os honorários e busca o aceite." },
  contratos: { emoji: "📄", nome: "Dados do contrato", texto: "A IA coleta os dados para montar o contrato." },
  assinatura: { emoji: "✍️", nome: "Assinatura", texto: "Contrato enviado: falta o lead assinar." },
  analise: { emoji: "🙋", nome: "Análise da equipe", texto: "O caso precisa da equipe antes de seguir." },
};
export const FASES: Fase[] = ["sdr", "closer", "contratos", "assinatura", "analise"];
const SITUACOES: { id: SituacaoIA | "todas"; rotulo: string }[] = [
  { id: "todas", rotulo: "Todas" }, { id: "ativa", rotulo: "IA atendendo" },
  { id: "com_a_equipe", rotulo: "Passou para a equipe" }, { id: "desativada", rotulo: "IA desativada" },
];
const ORDEM: Record<Fase, number> = { sdr: 1, closer: 2, analise: 2, contratos: 3, assinatura: 4 };
const JANELAS = [{ h: 1, rotulo: "Última hora" }, { h: 24, rotulo: "Últimas 24 horas" }, { h: 168, rotulo: "Últimos 7 dias" }];
const chaveVisao = "lc-ao-vivo:visao";

export function haQuanto(iso: string | null, agora: number): string {
  if (!iso) return "";
  const min = Math.max(0, Math.round((agora - new Date(iso).getTime()) / 60000));
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  return h < 24 ? `há ${h} h` : `há ${Math.round(h / 24)} d`;
}

function diaDe(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const hoje = new Date();
  const ontem = new Date(); ontem.setDate(hoje.getDate() - 1);
  if (d.toDateString() === hoje.toDateString()) return "Hoje";
  if (d.toDateString() === ontem.toDateString()) return "Ontem";
  return d.toLocaleDateString("pt-BR", { day: "2-digit", month: "short" });
}

export const iniciais = (nome: string) => nome.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("") || "?";
export const listaFaltam = (f: string[]) => (f.length <= 2 ? f.join(" e ") : `${f.slice(0, 2).join(", ")} e mais ${f.length - 2}`);
const quemFalou = (a: Lead["ultimo_autor"]) => (a === "ia" ? "IA: " : a === "humano" ? "Equipe: " : "");

export function useVisivel(): boolean {
  const [visivel, setVisivel] = useState(!document.hidden);
  useEffect(() => {
    const f = () => setVisivel(!document.hidden);
    document.addEventListener("visibilitychange", f);
    return () => document.removeEventListener("visibilitychange", f);
  }, []);
  return visivel;
}

/** Ids dos leads cuja última mensagem mudou desde a busca anterior (para o destaque rápido na linha). */
export function useNovidades(leads: Lead[] | undefined): Set<string> {
  const antes = useRef<Map<string, string | null> | null>(null);
  const [novos, setNovos] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!leads) return;
    const agora = new Map(leads.map((l) => [l.id, l.ultima_em]));
    if (antes.current) {
      const mudou = new Set(leads.filter((l) => antes.current!.has(l.id) ? antes.current!.get(l.id) !== l.ultima_em : true).map((l) => l.id));
      if (mudou.size) {
        setNovos(mudou);
        const t = window.setTimeout(() => setNovos(new Set()), 2600);
        antes.current = agora;
        return () => window.clearTimeout(t);
      }
    }
    antes.current = agora;
  }, [leads]);
  return novos;
}

/** "Funil agora": quantos leads em cada etapa, numa barra só; clicar filtra. */
function FunilAgora({ leads, fase, escolher }: { leads: Lead[]; fase: Fase | "todas"; escolher: (f: Fase | "todas") => void }) {
  const total = leads.length || 1;
  const por = FASES.map((f) => ({ f, n: leads.filter((l) => l.fase === f).length })).filter((x) => x.n > 0);
  return (
    <div className="panel aov-funil">
      <div className="aov-funil-cab">
        <h3>Funil agora</h3>
        <span className="muted">{leads.length} {leads.length === 1 ? "lead" : "leads"} em atendimento</span>
        {fase !== "todas" && <button className="btn ghost sm" onClick={() => escolher("todas")}><X size={13} /> Limpar filtro</button>}
      </div>
      <div className="aov-funil-barra">
        {por.map(({ f, n }, i) => (
          <motion.button key={f} className={`e-${f} ${fase === f ? "on" : ""} ${fase !== "todas" && fase !== f ? "apagado" : ""}`}
            title={`${ETAPAS[f].nome}: ${n}`} onClick={() => escolher(fase === f ? "todas" : f)}
            initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: .6, delay: i * .06, ease: [.22, 1, .36, 1] }}
            style={{ flexGrow: n, transformOrigin: "left" }} />
        ))}
      </div>
      <div className="aov-funil-legenda">
        {FASES.map((f) => {
          const n = leads.filter((l) => l.fase === f).length;
          return (
            <button key={f} className={`aov-funil-item ${fase === f ? "on" : ""}`} onClick={() => escolher(fase === f ? "todas" : f)} disabled={!n}>
              <span className="aov-etapa-emoji" aria-hidden>{ETAPAS[f].emoji}</span><span>{ETAPAS[f].nome}</span>
              <b className="num">{n}</b><small>{Math.round((100 * n) / total)}%</small>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** Número que conta do valor anterior até o novo (e sempre termina no valor certo, mesmo se a animação parar). */
export function Numero({ valor }: { valor: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const anterior = useRef(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const de = anterior.current;
    anterior.current = valor;
    if (de === valor || window.matchMedia("(prefers-reduced-motion: reduce)").matches) { el.textContent = String(valor); return; }
    const c = animate(de, valor, { duration: .7, ease: [.22, 1, .36, 1], onUpdate: (v) => { el.textContent = String(Math.round(v)); } });
    return () => { c.stop(); el.textContent = String(valor); };
  }, [valor]);
  return <span ref={ref}>{valor}</span>;
}

export function Barra({ fase, pct }: { fase: Fase; pct: number | null }) {
  return (
    <span className={`aov-barra e-${fase}`} role="progressbar" aria-valuenow={pct ?? 0} aria-valuemin={0} aria-valuemax={100}>
      <i style={{ width: `${pct ?? 0}%` }} />
    </span>
  );
}

export function Etapa({ fase }: { fase: Fase }) {
  return <span className={`aov-etapa e-${fase}`}><span className="aov-etapa-emoji" aria-hidden>{ETAPAS[fase].emoji}</span>{ETAPAS[fase].nome}</span>;
}

function SituacaoChip({ l }: { l: Pick<Lead, "situacao_ia" | "motivo_pausa"> }) {
  if (l.situacao_ia === "desativada") return <span className="chip bad" title={l.motivo_pausa ?? ""}>IA desativada</span>;
  if (l.situacao_ia === "com_a_equipe") return <span className="chip info" title={l.motivo_pausa ?? ""}>Com a equipe</span>;
  return <span className="chip ok"><span className="d" />IA atendendo</span>;
}

export function TelaAoVivo() {
  const visivel = useVisivel();
  const [visao, setVisao] = useState<"lista" | "chat">(() => (localStorage.getItem(chaveVisao) === "chat" ? "chat" : "lista"));
  const [horas, setHoras] = useState(24);
  const [fase, setFase] = useState<Fase | "todas">("todas");
  const [situacao, setSituacao] = useState<SituacaoIA | "todas">("todas");
  const [busca, setBusca] = useState("");
  const [ordem, setOrdem] = useState<"perto" | "recente">("perto");
  const [dados, setDados] = useState<Resposta | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);
  const [aberto, setAberto] = useState<string | null>(null);
  const [atendimento, setAtendimento] = useState<Lead | null>(null);
  const [agora, setAgora] = useState(Date.now());

  const trocarVisao = (v: "lista" | "chat") => { setVisao(v); localStorage.setItem(chaveVisao, v); };

  const buscar = useCallback(async () => {
    setCarregando(true);
    try {
      setDados(await api<Resposta>(`/ao-vivo?horas=${horas}`));
      setErro(null);
      setAgora(Date.now());
    } catch (e) { setErro((e as Error).message); } finally { setCarregando(false); }
  }, [horas]);

  useEffect(() => { buscar(); }, [buscar]);
  useEffect(() => {
    if (!visivel || dados?.liberado === false) return;
    const t = window.setInterval(buscar, 15_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar, dados?.liberado]);

  const todos = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return (dados?.leads ?? []).filter((l) => !termo || `${l.nome} ${l.telefone ?? ""} ${l.produto ?? ""}`.toLowerCase().includes(termo));
  }, [dados, busca]);
  const conta = (f: (l: Lead) => boolean) => todos.filter(f).length;
  const leads = useMemo(() => {
    const lista = todos.filter((l) => (fase === "todas" || l.fase === fase) && (situacao === "todas" || l.situacao_ia === situacao));
    const tempo = (l: Lead) => (l.ultima_em ? new Date(l.ultima_em).getTime() : 0);
    return lista.sort((a, b) => ordem === "recente" ? tempo(b) - tempo(a)
      : (ORDEM[b.fase] - ORDEM[a.fase]) || ((b.pct ?? 0) - (a.pct ?? 0)) || (tempo(b) - tempo(a)));
  }, [todos, fase, situacao, ordem]);
  const novos = useNovidades(dados?.leads);
  const calmo = useReducedMotion();
  const abertoNoChat = visao === "chat" ? (leads.some((l) => l.id === aberto) ? aberto : leads[0]?.id ?? null) : null;

  const acoes = dados?.liberado === false ? undefined : (
    <>
      <span className={`aov-vivo ${visivel ? "" : "parado"}`}><span className="aov-vivo-ponto" />{visivel ? "Ao vivo" : "Pausado"}</span>
      <div className="aov-alternar" role="tablist" aria-label="Forma de ver">
        {(["lista", "chat"] as const).map((v) => (
          <button key={v} role="tab" aria-selected={visao === v} className={visao === v ? "on" : ""} onClick={() => trocarVisao(v)}>
            {visao === v && <motion.span layoutId="aov-alternar-fundo" className="aov-alternar-fundo" transition={{ type: "spring", stiffness: 480, damping: 38 }} />}
            {v === "lista" ? <><List size={15} /> Lista</> : <><MessagesSquare size={15} /> Chat</>}
          </button>
        ))}
      </div>
      <button className="btn" onClick={buscar} disabled={carregando}><RefreshCw size={15} className={carregando ? "aov-girando" : ""} /> Atualizar</button>
    </>
  );
  const cabecalho = (
    <Cabecalho eyebrow="Equipe + IA" titulo="Ao vivo com a IA" acoes={acoes}
      texto="Cada lead que a IA está atendendo, em que etapa está e o que ainda falta. Abra o atendimento na hora certa." />
  );

  // Dentro do Atendimento (dono, 17/12): a barra auxiliar no topo e a tela rolando embaixo, como a Central.
  const casca = (filho: React.ReactNode) => (
    <div className="lc-tela-lawchat-cheia aov-central">
      <TrilhoDaIA atual="tempo" />
      <div className="aov-visao-rolagem">{filho}</div>
    </div>
  );

  if (dados && !dados.liberado) {
    return casca(
      <div className="aov">
        {cabecalho}
        <div className="panel aov-bloqueio"><Lock size={20} /><div><b>Disponível a partir do plano Ouro</b><p className="sec">{dados.aviso}</p></div></div>
      </div>
    );
  }

  return casca(
    <div className="aov">
      {cabecalho}

      <div className="kpis">
        <div className="kpi"><span>Em atendimento</span><b><Numero valor={todos.length} /></b><small>conversas no período</small></div>
        <div className="kpi ok"><span>Perto de fechar</span><b><Numero valor={conta((l) => ORDEM[l.fase] >= 2 || (l.pct ?? 0) >= 60)} /></b><small>da proposta em diante, ou 60%+</small></div>
        <div className="kpi warn"><span>Esperando resposta</span><b><Numero valor={conta((l) => l.ultimo_autor === "lead")} /></b><small>o lead falou por último</small></div>
        <div className="kpi bad"><span>IA desativada</span><b><Numero valor={conta((l) => l.situacao_ia === "desativada")} /></b>
          <small>{conta((l) => l.situacao_ia === "com_a_equipe")} passados para a equipe</small></div>
      </div>

      {todos.length > 0 && <FunilAgora leads={todos} fase={fase} escolher={setFase} />}

      <div className="aov-corpo">
        <aside className="panel aov-lado">
          <label className="aov-busca"><Search size={15} />
            <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar lead" />
            {busca && <button onClick={() => setBusca("")} aria-label="Limpar busca"><X size={13} /></button>}
          </label>
          <p className="aov-lado-t">Etapa</p>
          {(["todas", ...FASES] as (Fase | "todas")[]).map((f) => (
            <button key={f} className={`aov-lado-i ${fase === f ? "on" : ""}`} onClick={() => setFase(f)}>
              {fase === f && <motion.span layoutId="aov-lado-fase" className="aov-lado-fundo" transition={{ type: "spring", stiffness: 480, damping: 40 }} />}
              {f === "todas" ? <span className="aov-ponto todas" /> : <span className="aov-etapa-emoji" aria-hidden>{ETAPAS[f].emoji}</span>}
              <span className="aov-lado-r">{f === "todas" ? "Todas as etapas" : ETAPAS[f].nome}</span>
              <span className="aov-lado-n">{f === "todas" ? todos.length : conta((l) => l.fase === f)}</span>
            </button>
          ))}
          <p className="aov-lado-t">IA</p>
          {SITUACOES.map((s) => {
            const n = s.id === "todas" ? todos.length : conta((l) => l.situacao_ia === s.id);
            return (
              <button key={s.id} className={`aov-lado-i ${situacao === s.id ? "on" : ""}`} onClick={() => setSituacao(s.id)}>
                {situacao === s.id && <motion.span layoutId="aov-lado-ia" className="aov-lado-fundo" transition={{ type: "spring", stiffness: 480, damping: 40 }} />}
                <span className="aov-lado-r">{s.rotulo}</span>
                <span className={`aov-lado-n ${s.id === "desativada" && n ? "alerta" : ""}`}>{n}</span>
              </button>
            );
          })}
          <p className="aov-lado-t">Mostrar</p>
          <select className="inp" value={horas} onChange={(e) => setHoras(Number(e.target.value))} aria-label="Conversa no período">
            {JANELAS.map((j) => <option key={j.h} value={j.h}>{j.rotulo}</option>)}
          </select>
          <select className="inp" value={ordem} onChange={(e) => setOrdem(e.target.value as "perto" | "recente")} aria-label="Ordem">
            <option value="perto">Mais perto de fechar</option>
            <option value="recente">Conversa mais recente</option>
          </select>
        </aside>

        <main className="aov-principal">
          {erro && <div className="aov-erro">{erro}</div>}
          {dados && dados.leads.length >= dados.limite && (
            <div className="aov-aviso">Mostrando os {dados.limite} leads com conversa mais recente. Diminua o período para ver só os de agora.</div>
          )}
          {!dados && !erro && <div className="panel aov-vazio">Carregando os leads…</div>}
          {dados && !leads.length && <div className="panel aov-vazio">Nenhum lead com esses filtros.</div>}

          {visao === "lista" && leads.length > 0 && (
            <div className="lst">
              <table className="aov-tabela">
                <thead><tr><th>Lead</th><th>Etapa</th><th>Progresso</th><th>Falta</th><th>Última mensagem</th><th>IA</th><th /></tr></thead>
                <tbody>
                  <AnimatePresence initial={false}>
                  {leads.map((l, i) => (
                    <motion.tr key={l.id} layout={calmo ? false : "position"} className={`click ${novos.has(l.id) ? "aov-novo" : ""}`}
                      onClick={() => setAtendimento(l)}
                      initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
                      transition={{ duration: .28, delay: Math.min(i, 12) * .025 }}>
                      <td>
                        <div className="aov-quem">
                          <span className={`aov-av aov-av-etapa e-${l.fase}`} title={ETAPAS[l.fase].nome}>{ETAPAS[l.fase].emoji}</span>
                          <div><div className="t">{l.nome}</div><div className="s">{l.produto ?? "Sem produto"}</div></div>
                        </div>
                      </td>
                      <td><Etapa fase={l.fase} /></td>
                      <td><div className="aov-prog-cel"><Barra fase={l.fase} pct={l.pct} /><span className="num">{l.pct ?? 0}%</span></div></td>
                      <td className="aov-falta" title={l.faltam.join(", ")}>{l.faltam.length ? listaFaltam(l.faltam) : <span className="aov-ok"><Check size={13} /> Completa</span>}</td>
                      <td className="aov-ultima">
                        <div className={`aov-ultima-t ${l.ultimo_autor === "lead" ? "lead" : ""}`}>{quemFalou(l.ultimo_autor)}{l.ultimo_texto ?? "—"}</div>
                        <div className="s">{l.ultimo_autor === "lead" && <span className="aov-espera" title="Esperando resposta" />}{haQuanto(l.ultima_em, agora)}</div>
                      </td>
                      <td><SituacaoChip l={l} /></td>
                      <td className="aov-acao">
                        <button className="btn sm" onClick={(e) => { e.stopPropagation(); setAtendimento(l); }}>Abrir atendimento</button>
                      </td>
                    </motion.tr>
                  ))}
                  </AnimatePresence>
                </tbody>
              </table>
            </div>
          )}

          {visao === "chat" && leads.length > 0 && (
            <div className="panel aov-chat">
              <div className="aov-chat-lista">
                {leads.map((l) => (
                  <motion.button key={l.id} layout={calmo ? false : "position"} transition={{ duration: .28 }}
                    className={`aov-linha ${abertoNoChat === l.id ? "on" : ""} ${novos.has(l.id) ? "aov-novo" : ""}`} onClick={() => setAberto(l.id)}>
                    <span className={`aov-av aov-av-etapa e-${l.fase}`} title={ETAPAS[l.fase].nome}>{ETAPAS[l.fase].emoji}</span>
                    <span className="aov-linha-m">
                      <span className="aov-linha-1"><b>{l.nome}</b><small>{l.ultimo_autor === "lead" && <span className="aov-espera" />}{haQuanto(l.ultima_em, agora)}</small></span>
                      <span className={`aov-linha-2 ${l.ultimo_autor === "lead" ? "lead" : ""}`}>{quemFalou(l.ultimo_autor)}{l.ultimo_texto ?? ""}</span>
                      <span className="aov-linha-3"><Etapa fase={l.fase} /><Barra fase={l.fase} pct={l.pct} /><span className="num">{l.pct ?? 0}%</span></span>
                    </span>
                  </motion.button>
                ))}
              </div>
              {abertoNoChat && (
                <Conversa key={abertoNoChat} id={abertoNoChat} visivel={visivel}
                  abrir={() => { const l = leads.find((x) => x.id === abertoNoChat); if (l) setAtendimento(l); }} />
              )}
            </div>
          )}
        </main>
      </div>

      {atendimento && <PopupAtendimento lead={atendimento} visivel={visivel} aoFechar={() => { setAtendimento(null); buscar(); }} />}
    </div>
  );
}

function useDetalhe(id: string, visivel: boolean) {
  const [d, setD] = useState<Detalhe | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const buscar = useCallback(async () => {
    try { setD(await api<Detalhe>(`/ao-vivo/${id}`)); setErro(null); } catch (e) { setErro((e as Error).message); }
  }, [id]);
  useEffect(() => { buscar(); }, [buscar]);
  useEffect(() => {
    if (!visivel) return;
    const t = window.setInterval(buscar, 8_000);
    return () => window.clearInterval(t);
  }, [visivel, buscar]);
  return { d, erro };
}

/** Painel do lead: a etapa e o %, o que falta (primeiro) e o que já foi coletado. */
function Progresso({ d }: { d: Detalhe }) {
  const faltam = d.itens.filter((i) => !i.feito);
  const feitos = d.itens.filter((i) => i.feito);
  return (
    <aside className="aov-p">
      <div className="aov-p-topo">
        <Etapa fase={d.fase} />
        <div className="aov-p-num"><b className="num">{d.pct ?? 0}%</b><span>{d.feitos} de {d.total}</span></div>
        <Barra fase={d.fase} pct={d.pct} />
        <p>{ETAPAS[d.fase].texto}</p>
      </div>
      <div className="aov-p-bloco">
        <h4>Falta</h4>
        {faltam.length ? <ul className="falta">{faltam.map((i) => <li key={i.rotulo}>{i.rotulo}</li>)}</ul>
          : <p className="aov-ok"><Check size={14} /> Nada: etapa completa</p>}
      </div>
      {feitos.length > 0 && (
        <div className="aov-p-bloco">
          <h4>Já tem</h4>
          <ul className="feito">{feitos.map((i) => <li key={i.rotulo}><Check size={13} />{i.rotulo}</li>)}</ul>
        </div>
      )}
      <div className="aov-p-bloco">
        <h4>IA</h4>
        <SituacaoChip l={d} />
        {d.motivo_pausa && <p className="sec aov-p-motivo">{d.motivo_pausa}{d.pausado_ate
          ? `, até ${new Date(d.pausado_ate).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })}` : ""}.</p>}
      </div>
    </aside>
  );
}

function Mensagens({ d }: { d: Detalhe }) {
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => { if (caixa.current) caixa.current.scrollTop = caixa.current.scrollHeight; }, [d.mensagens.length]);
  return (
    <div className="aov-msgs" ref={caixa} aria-live="polite">
      {!d.mensagens.length && <div className="aov-vazio">Sem mensagens ainda.</div>}
      {d.mensagens.map((m, i) => {
        const dia = diaDe(m.em);
        const novoDia = i === 0 || diaDe(d.mensagens[i - 1].em) !== dia;
        const seguida = i > 0 && !novoDia && d.mensagens[i - 1].autor === m.autor;
        return (
          <Fragment key={m.id}>
            {novoDia && dia && <div className="aov-dia">{dia}</div>}
            <motion.div className={`aov-msg ${m.autor} ${seguida ? "seguida" : ""}`}
              initial={{ opacity: 0, y: 6, scale: .98 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: .22 }}>
              {m.autor !== "lead" && !seguida && <div className="aov-msg-q">{m.autor === "ia" ? "IA" : "Equipe"}</div>}
              <span>{m.texto || (m.midia ? `[${m.tipo}]` : "")}</span>
              <time>{m.em ? new Date(m.em).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }) : ""}</time>
            </motion.div>
          </Fragment>
        );
      })}
    </div>
  );
}

/** Modo Chat: conversa (do nosso registro, ao vivo) e progresso do lead escolhido, ao lado da lista. */
function Conversa({ id, visivel, abrir }: { id: string; visivel: boolean; abrir: () => void }) {
  const { d, erro } = useDetalhe(id, visivel);
  return (
    <>
      <div className="aov-conv">
        {erro && <div className="aov-erro">{erro}</div>}
        {d && (
          <>
            <div className="aov-conv-topo">
              <span className="aov-av">{iniciais(d.nome)}</span>
              <div className="aov-conv-q"><b>{d.nome}</b><span>{d.produto ?? "Sem produto"} · {formatarTelefone(d.telefone)}</span></div>
              <button className="btn pri" onClick={abrir}><MessagesSquare size={15} /> Abrir atendimento</button>
            </div>
            <Mensagens d={d} />
          </>
        )}
      </div>
      {d ? <Progresso d={d} /> : <aside className="aov-p" />}
    </>
  );
}

/** Corte da Central dentro do pop-up: o mesmo do Atendimento (topo e chat interno da direita) e mais a lista de
 *  conversas da esquerda (400 px), para ficar só a conversa deste lead. */
const CORTE_LISTA = 400;
const CORTE_TOPO = 58;
const estiloDoPopup = {
  width: `calc(100% + ${CORTE_DIREITA + CORTE_LISTA}px)`, height: `calc(100% + ${CORTE_TOPO}px)`,
  marginTop: -CORTE_TOPO, marginLeft: -CORTE_LISTA,
};

/** "Abrir atendimento": a conversa do lead na Central de verdade (login integrado), com o progresso ao lado. Sem
 *  atendimento aberto (ou sem login integrado), mostra a conversa do nosso registro e o botão de janela separada. */
function PopupAtendimento({ lead, visivel, aoFechar }: { lead: Lead; visivel: boolean; aoFechar: () => void }) {
  const { d } = useDetalhe(lead.id, visivel);
  const [url, setUrl] = useState<string | null>(null);
  const [falhou, setFalhou] = useState<string | null>(null);
  const [entrando, setEntrando] = useState(true);
  const [vez, setVez] = useState(0);

  useEffect(() => {
    let vivo = true;
    setUrl(null); setFalhou(null); setEntrando(true);
    if (!lead.tem_atendimento) { setFalhou("Este lead ainda não tem atendimento aberto na Central."); return; }
    linkDaHelena(lead.id).then((u) => vivo && setUrl(u)).catch((e) => vivo && setFalhou((e as Error).message));
    return () => { vivo = false; };
  }, [lead.id, lead.tem_atendimento, vez]);
  const janela = () => abrirHelenaEmJanela(lead.id).catch((e) => setFalhou((e as Error).message));

  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") aoFechar(); };
    document.addEventListener("keydown", tecla);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", tecla); document.body.style.overflow = ""; };
  }, [aoFechar]);

  const fase = d?.fase ?? lead.fase;
  const pct = d?.pct ?? lead.pct;
  const primeiroNome = lead.nome.split(" ")[0];
  return createPortal(
    <motion.div className="aov-pop-fundo" onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar(); }}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: .18 }}>
      <motion.div className="aov-pop" role="dialog" aria-modal="true" aria-label={`Atendimento de ${lead.nome}`}
        initial={{ opacity: 0, y: 18, scale: .97 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: .28, ease: [.22, 1, .36, 1] }}>
        <div className="aov-pop-topo">
          <span className="aov-av">{iniciais(lead.nome)}</span>
          <div className="aov-conv-q"><b>{lead.nome}</b><span>{lead.produto ?? "Sem produto"} · {formatarTelefone(lead.telefone)}</span></div>
          <div className="aov-pop-etapa"><Etapa fase={fase} /><Barra fase={fase} pct={pct} /><span className="num">{pct ?? 0}%</span></div>
          <button className="btn ghost sm" title="Recarregar" onClick={() => setVez((v) => v + 1)}><RefreshCw size={14} /></button>
          <button className="btn ghost sm" onClick={janela}><ExternalLink size={14} /> Janela separada</button>
          <button className="btn ghost sm" title="Fechar (Esc)" onClick={aoFechar}><X size={15} /></button>
        </div>
        <div className="aov-pop-corpo">
          <div className="aov-pop-central">
            {url && (
              <div className="aov-pop-quadro">
                {entrando && <TelaEntrando titulo={`Abrindo o atendimento de ${primeiroNome}`} />}
                <iframe key={url} title={`Atendimento de ${lead.nome}`} src={url} className="border-0" style={estiloDoPopup}
                  onLoad={() => window.setTimeout(() => setEntrando(false), 1500)}
                  allow="clipboard-read; clipboard-write; microphone; camera" referrerPolicy="no-referrer" />
              </div>
            )}
            {!url && !falhou && <div className="aov-pop-quadro"><TelaEntrando titulo={`Abrindo o atendimento de ${primeiroNome}`} /></div>}
            {falhou && (
              <>
                <div className="aov-pop-aviso">{falhou} Abaixo, a conversa como está agora.</div>
                {d && <Mensagens d={d} />}
              </>
            )}
          </div>
          {d ? <Progresso d={d} /> : <aside className="aov-p" />}
        </div>
      </motion.div>
    </motion.div>,
    document.body,
  );
}
