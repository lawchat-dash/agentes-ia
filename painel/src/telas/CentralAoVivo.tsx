// Ferramentas › Central de notificações (dono, 11/12): tudo o que está acontecendo com os leads, ao vivo, com filtro de
// período e de etapa e um botão para abrir a conversa do lead na Central de Atendimento. A pessoa escolhe o que quer
// ver (Configurar), e a escolha fica guardada neste navegador, por escritório.
// Backend: GET /api/central-notificacoes/feed (app/gestao/rotas_central_notificacoes.py). Busca de novo a cada 15 s
// com a aba visível; o que chega entra no topo com destaque (e um som curto, se a pessoa ligou).
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  type LucideIcon, ArrowLeft, Bell, FileCheck2, FilePen, Hand, MessageCircle, PenLine, RefreshCw, Settings2, UserCheck, UserPlus, UserX, X,
} from "lucide-react";
import { api, formatarTelefone } from "../api";
import { Carregando, Interruptor, Modal } from "../componentes/ui";
import { pedirConversaNaCentral } from "../componentes/camadaLawChat";
import { useSessao } from "../sessao";
import "../estilo-central-ao-vivo.css";

type Grupo = "novo" | "qualificado" | "elaboracao" | "assinatura" | "assinado" | "desqualificado" | "intervencao";
type Periodo = "hoje" | "ontem" | "7d" | "30d" | "todos";
interface Item {
  id: string; tipo: string; grupo: Grupo; nome: string; acao: string; agente: string | null; telefone: string | null;
  momento: string; id_lead: string; sessao: string | null; precisa: boolean;
}
interface Resposta { itens: Item[]; mais: boolean; contagem: Record<Grupo, number>; periodo: Periodo; agora: string }

const GRUPOS: { id: Grupo; rotulo: string; texto: string; Icone: LucideIcon; cor: string }[] = [
  { id: "intervencao", rotulo: "Intervenção", texto: "IA pausada, lead pediu atendente ou sinalizou algo para a equipe", Icone: Hand, cor: "#DC2626" },
  { id: "qualificado", rotulo: "Qualificado", texto: "Lead qualificado, pronto para a proposta", Icone: UserCheck, cor: "#00A32C" },
  { id: "elaboracao", rotulo: "Elaboração", texto: "Lead passando os dados do contrato", Icone: FilePen, cor: "#7C3AED" },
  { id: "assinatura", rotulo: "Assinatura", texto: "Contrato enviado, aguardando a assinatura", Icone: PenLine, cor: "#D97706" },
  { id: "assinado", rotulo: "Assinado", texto: "Contrato assinado", Icone: FileCheck2, cor: "#059669" },
  { id: "desqualificado", rotulo: "Desqualificado", texto: "Lead que não se encaixa no benefício", Icone: UserX, cor: "#64748B" },
  { id: "novo", rotulo: "Lead novo", texto: "Cada lead que chega (pode ser muita coisa em dia cheio)", Icone: UserPlus, cor: "#2563EB" },
];
const META = Object.fromEntries(GRUPOS.map((g) => [g.id, g])) as Record<Grupo, (typeof GRUPOS)[number]>;
const PERIODOS: { id: Periodo; rotulo: string }[] = [
  { id: "hoje", rotulo: "Hoje" }, { id: "ontem", rotulo: "Ontem" }, { id: "7d", rotulo: "7 dias" }, { id: "30d", rotulo: "30 dias" },
  { id: "todos", rotulo: "Todos" },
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
  const min = Math.floor((agora - new Date(iso).getTime()) / 60_000);
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.floor(min / 60);
  return h < 24 ? `há ${h} h` : "";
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

// ------------------------------------------------------------------ tela
export function TelaCentralAoVivo() {
  const { escritorio } = useSessao();
  const esc = escritorio ?? "";
  const navegar = useNavigate();
  const [prefs, setPrefs] = useState<Prefs>(() => lerPrefs(esc));
  const [periodo, setPeriodo] = useState<Periodo>("hoje");
  const [filtro, setFiltro] = useState<Grupo | null>(null);
  const [dados, setDados] = useState<Resposta | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [maisCarregando, setMaisCarregando] = useState(false);
  const [configurar, setConfigurar] = useState(false);
  const [novas, setNovas] = useState<Set<string>>(new Set());
  const [agora, setAgora] = useState(() => Date.now());
  const versao = useRef(0);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;

  useEffect(() => { setPrefs(lerPrefs(esc)); }, [esc]);
  const salvarPrefs = (p: Prefs) => { setPrefs(p); try { localStorage.setItem(chavePrefs(esc), JSON.stringify(p)); } catch { /* ok */ } };

  // Grupos pedidos ao servidor: o chip escolhido ou tudo o que a pessoa quer ver.
  const gruposPedidos = filtro ? [filtro] : prefs.grupos;
  const caminho = `/central-notificacoes/feed?periodo=${periodo}&grupos=${gruposPedidos.join(",")}&limite=60`;
  const vazioDePrefs = prefs.grupos.length === 0;

  const buscar = useCallback(async (silencioso: boolean) => {
    const minha = ++versao.current;
    if (!silencioso) { setDados(null); setErro(null); setNovas(new Set()); }
    try {
      const r = await api<Resposta>(caminho);
      if (minha !== versao.current) return;
      setAgora(Date.now());
      setDados((antes) => {
        if (!silencioso || !antes) return r;
        // Atualização ao vivo: o que não estava na lista entra no topo com destaque; o que já foi carregado fica.
        const vistos = new Set(antes.itens.map((i) => i.id));
        const chegaram = r.itens.filter((i) => !vistos.has(i.id));
        if (chegaram.length) {
          setNovas(new Set(chegaram.map((i) => i.id)));
          if (prefsRef.current.som) tocarSom();
        }
        const atualizados = new Map(r.itens.map((i) => [i.id, i]));
        return { ...r, itens: [...chegaram, ...antes.itens.map((i) => atualizados.get(i.id) ?? i)], mais: antes.mais };
      });
    } catch (e) {
      if (!silencioso && minha === versao.current) setErro(e instanceof Error ? e.message : "Não deu para carregar.");
    }
  }, [caminho]);

  useEffect(() => { if (!vazioDePrefs) void buscar(false); }, [buscar, vazioDePrefs, esc]);

  // Ao vivo: só quando o período inclui agora e a aba está visível.
  const aoVivo = periodo !== "ontem" && !vazioDePrefs;
  useEffect(() => {
    if (!aoVivo) return;
    const t = window.setInterval(() => { if (document.visibilityState === "visible") void buscar(true); }, INTERVALO_MS);
    const voltou = () => { if (document.visibilityState === "visible") void buscar(true); };
    document.addEventListener("visibilitychange", voltou);
    return () => { window.clearInterval(t); document.removeEventListener("visibilitychange", voltou); };
  }, [aoVivo, buscar]);

  // O destaque de "acabou de chegar" some depois de alguns segundos.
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

  // Itens separados por dia.
  const porDia = useMemo(() => {
    const saida: { dia: string; itens: Item[] }[] = [];
    for (const i of dados?.itens ?? []) {
      const dia = rotuloDia(i.momento);
      if (saida.length && saida[saida.length - 1].dia === dia) saida[saida.length - 1].itens.push(i);
      else saida.push({ dia, itens: [i] });
    }
    return saida;
  }, [dados]);

  const contagem = dados?.contagem;
  const gruposVisiveis = GRUPOS.filter((g) => prefs.grupos.includes(g.id));
  const total = gruposVisiveis.reduce((s, g) => s + (contagem?.[g.id] ?? 0), 0);
  const nomePeriodo = PERIODOS.find((p) => p.id === periodo)?.rotulo.toLowerCase() ?? "";
  const resumo: { id: Grupo; rotulo: string }[] = [
    { id: "qualificado", rotulo: "Qualificados" }, { id: "assinatura", rotulo: "Em assinatura" },
    { id: "assinado", rotulo: "Contratos assinados" }, { id: "intervencao", rotulo: "Pedem atenção" },
  ];

  return (
    <div className="cv">
      <div className="cv-topo">
        <Link to="/ferramentas" className="cv-voltar" aria-label="Voltar para Ferramentas"><ArrowLeft size={18} /></Link>
        <span className="cv-topo-ic" aria-hidden><Bell size={18} /></span>
        <div className="cv-topo-txt">
          <h1>Central de notificações</h1>
          <p>Tudo o que sua equipe com a IA está fazendo com os leads, na hora em que acontece.</p>
        </div>
        <div className="cv-topo-acoes">
          <span className={`cv-vivo${aoVivo ? "" : " parado"}`} title={aoVivo ? "Atualiza sozinho a cada 15 segundos" : "Período fechado: não atualiza sozinho"}>
            <span className="cv-vivo-ponto" aria-hidden />{aoVivo ? "Ao vivo" : "Pausado"}
          </span>
          <button type="button" className="btn" onClick={() => void buscar(false)} aria-label="Atualizar agora"><RefreshCw size={15} /></button>
          <button type="button" className="btn" onClick={() => setConfigurar(true)}><Settings2 size={15} /> Configurar</button>
        </div>
      </div>

      {/* Resumo do período: clicar filtra. */}
      <div className="cv-resumo">
        {resumo.map((r) => {
          const g = META[r.id];
          const ligado = prefs.grupos.includes(r.id);
          return (
            <button key={r.id} type="button" disabled={!ligado}
              className={`cv-num${filtro === r.id ? " on" : ""}`} style={{ "--cv-cor": g.cor } as CSSProperties}
              onClick={() => setFiltro((f) => (f === r.id ? null : r.id))}>
              <span className="cv-num-ic"><g.Icone size={16} /></span>
              <b>{ligado ? contagem?.[r.id] ?? "–" : "–"}</b>
              <small>{r.rotulo}{ligado ? ` · ${nomePeriodo}` : " · desligado"}</small>
            </button>
          );
        })}
      </div>

      {/* Filtros: período e etapa. */}
      <div className="cv-filtros">
        <div className="cv-periodos" role="tablist" aria-label="Período">
          {PERIODOS.map((p) => (
            <button key={p.id} type="button" role="tab" aria-selected={periodo === p.id} className={periodo === p.id ? "on" : ""}
              onClick={() => setPeriodo(p.id)}>{p.rotulo}</button>
          ))}
        </div>
        <span className="cv-sep" aria-hidden />
        <div className="cv-chips">
          {gruposVisiveis.map((g) => (
            <button key={g.id} type="button" className={`cv-chip${filtro === g.id ? " on" : ""}`} style={{ "--cv-cor": g.cor } as CSSProperties}
              aria-pressed={filtro === g.id} onClick={() => setFiltro((f) => (f === g.id ? null : g.id))}>
              <g.Icone size={13} />{g.rotulo}<span className="cv-chip-n">{contagem?.[g.id] ?? 0}</span>
            </button>
          ))}
        </div>
        {filtro && <button type="button" className="cv-limpar" onClick={() => setFiltro(null)}><X size={13} /> Limpar</button>}
      </div>

      <div className="cv-cab-lista">
        <b>{filtro ? META[filtro].rotulo : "Tudo"}</b>
        <span>{filtro ? contagem?.[filtro] ?? 0 : total} no período</span>
      </div>

      {vazioDePrefs ? (
        <div className="cv-vazio">
          <Settings2 size={26} />
          <b>Nenhum tipo de notificação ligado</b>
          <p>Escolha em Configurar o que você quer acompanhar aqui.</p>
          <button type="button" className="btn pri" onClick={() => setConfigurar(true)}>Configurar</button>
        </div>
      ) : erro ? (
        <Carregando erro={erro} />
      ) : !dados ? (
        <div className="cv-lista">{[0, 1, 2, 3, 4].map((i) => <div key={i} className="cv-esqueleto carregando-brilho" />)}</div>
      ) : dados.itens.length === 0 ? (
        <div className="cv-vazio">
          <span className="cv-vazio-ic"><Bell size={24} /></span>
          <b>Nada por aqui {periodo === "hoje" ? "ainda hoje" : `em ${nomePeriodo}`}</b>
          <p>Quando um lead for qualificado, um contrato for enviado ou assinado, ou a IA precisar da equipe, aparece aqui na hora.</p>
        </div>
      ) : (
        <>
          {porDia.map((bloco) => (
            <section key={bloco.dia} className="cv-dia">
              <h2>{bloco.dia}</h2>
              <ul className="cv-lista">
                <AnimatePresence initial={false}>
                  {bloco.itens.map((i) => {
                    const g = META[i.grupo];
                    return (
                      <motion.li key={i.id} layout="position" initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.28, ease: [0.23, 1, 0.32, 1] }}
                        className={`cv-item${novas.has(i.id) ? " chegou" : ""}${i.precisa ? " precisa" : ""}`}
                        style={{ "--cv-cor": g.cor } as CSSProperties}>
                        <span className="cv-item-ic" aria-hidden><g.Icone size={17} /></span>
                        <div className="cv-item-txt">
                          <p><b>{i.nome}</b> {i.acao}</p>
                          <small>
                            <span className="cv-etapa">{g.rotulo}</span>
                            {i.agente && <span>{i.agente}</span>}
                            {i.telefone && <span>{formatarTelefone(i.telefone)}</span>}
                          </small>
                        </div>
                        <div className="cv-item-lado">
                          {i.precisa && <span className="cv-precisa">Precisa de você</span>}
                          <span className="cv-hora" title={new Date(i.momento).toLocaleString("pt-BR")}>
                            {hora(i.momento)}{haQuanto(i.momento, agora) && <em> · {haQuanto(i.momento, agora)}</em>}
                          </span>
                          <button type="button" className="cv-abrir" onClick={() => abrirConversa(i)}>
                            <MessageCircle size={14} /> {i.precisa ? "Assumir conversa" : "Abrir conversa"}
                          </button>
                        </div>
                      </motion.li>
                    );
                  })}
                </AnimatePresence>
              </ul>
            </section>
          ))}
          {dados.mais && (
            <div className="cv-mais">
              <button type="button" className="btn" disabled={maisCarregando} onClick={() => void carregarMais()}>
                {maisCarregando ? "Carregando…" : "Carregar mais"}
              </button>
            </div>
          )}
        </>
      )}

      {configurar && (
        <ConfigurarCentral prefs={prefs} aoFechar={() => setConfigurar(false)}
          aoSalvar={(p) => { salvarPrefs(p); if (filtro && !p.grupos.includes(filtro)) setFiltro(null); setConfigurar(false); }} />
      )}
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
            <span className="cv-item-ic" aria-hidden><g.Icone size={16} /></span>
            <div><b>{g.rotulo}</b><small>{g.texto}</small></div>
            <Interruptor rotulo={g.rotulo} ligado={rascunho.grupos.includes(g.id)} aoMudar={(v) => alternar(g.id, v)} />
          </li>
        ))}
        <li className="cv-config-som">
          <span className="cv-item-ic" aria-hidden><Bell size={16} /></span>
          <div><b>Som quando chegar algo novo</b><small>Um toque curto enquanto esta tela estiver aberta</small></div>
          <Interruptor rotulo="Som" ligado={rascunho.som} aoMudar={(v) => { setRascunho((r) => ({ ...r, som: v })); if (v) tocarSom(); }} />
        </li>
      </ul>
      <p className="cv-config-nota">
        Para receber no WhatsApp, use os <Link to="/avisos">Avisos no WhatsApp</Link>.
      </p>
    </Modal>
  );
}
