// Superadmin > Placar da IA: como a IA está indo, semana a semana, para acompanhar cada pequena vitória.
// 20/12 (dono): os números dizem o que aconteceu no período, o funil soma o total de leads, os cartões abrem janelas com o
// escritório e os leads, os erros vêm da auditoria das conversas e a tela avisa quando está buscando.
// Backend: app/gestao/rotas_placar.py e placar_calculo.py (só a equipe LawChat).
import { FiltroPilula } from "@/components/placar/FiltroPilula";
import { CartaoEquipeIA } from "@/components/dashboard/CartaoEquipeIA";
import { CasosEstudo } from "@/components/placar/CasosEstudo";
import { NaoResponderam } from "@/components/placar/NaoResponderam";
import { RespostaDaEquipe } from "@/components/placar/RespostaDaEquipe";
import { PlacarSupervisor } from "@/components/placar/PlacarSupervisor";
import { ListaContratos } from "@/components/placar/ListaContratos";
import { ConversaDoDefeito, type ExemploDefeito } from "@/components/placar/ConversaDoDefeito";
import { JanelaDoPlacar, type QualJanela, type ResumoErros } from "@/components/placar/JanelasDoPlacar";
import { Buscando, FiltroPeriodo, nomeDoPeriodo, PERIODOS } from "@/components/placar/FiltroPeriodo";
import { ComQuemFalar, DiaADia, FunilDeEtapas, type AlertaEscritorio, type DiaDaSerie, type EtapaAgora, type Movimento } from "@/components/placar/BlocosDoPlacar";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Package, AlertTriangle, ArrowDownRight, ArrowUpRight, BarChart3, Building2, CalendarDays, Check, CheckCheck, ChevronDown, ChevronRight, Info, MessageCircleOff, Search, X,
  ClipboardList, FileCheck2, FileText, Gauge, RefreshCw, ShieldAlert, ShieldCheck, Sparkles, Target, Trophy, TrendingUp, Zap,
} from "lucide-react";
import { api, geracaoAtual, guardarResposta, temResposta, ultimaResposta } from "../api";
import { Cabecalho, useAcao, useCarregar } from "../componentes/ui";
import { Filtros } from "../componentes/celular/Filtros";
import { estaNoCelular, useCelular } from "@/lib/celular";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { IconeProduto, type ProdutoVisual } from "../componentes/IconeProduto";
import "./placar.css";

interface Kpis {
  /** leads da visão escolhida; `novos` = os que entraram no período */
  leads: number; novos: number; assinados: number; assinados_antes: number; gerados: number; gerados_assinados: number; taxa_assinatura: number | null;
  desqualificados: number; conversao: number | null; avancaram: number; eficiencia: number | null; parados_sdr: number; movimentaram: number;
  atendidos: number; so_primeira: number; so_primeira_pct: number | null; ate_tres: number; conversas: number;
  /** da auditoria: conversas lidas e quantas sem erro confirmado */
  sem_erro_pct: number | null; lidas: number; com_erro: number; com_defeito: number;
  custo_brl: number; custo_por_lead_brl: number | null;
}
interface Defeito { codigo: string; nome: string; explicacao: string; conversas: number; resolvidos: number; exemplos: ExemploDefeito[] }
interface Semana {
  semana: string; rotulo: string; atual: boolean; leads: number; assinados: number; gerados: number; conversas: number; conversao: number | null;
  lidas: number; sem_erro_pct: number | null; custo_brl: number; custo_por_lead_brl: number | null;
}
interface Escritorio {
  id: string; nome: string; leads: number; novos: number; assinados: number; gerados: number; taxa_assinatura: number | null; desqualificados: number;
  conversao: number | null; eficiencia: number | null; so_primeira_pct: number | null; conversas: number; sem_erro_pct: number | null; lidas: number;
  custo_brl: number; custo_por_lead_brl: number | null; nota?: number;
}

/** Nota geral 0-100 de cada escritório: contratos (40), conversão (30) e leads que saíram do SDR (30), contra o melhor do
 *  período. 20/12: o terceiro item era o detector automático de erros, que dava quase a mesma nota para todos. */
function comNota(escritorios: Escritorio[]): Escritorio[] {
  const ativos = escritorios.filter((e) => e.leads > 0);
  const max = (f: (e: Escritorio) => number) => Math.max(1, ...ativos.map(f));
  const [assin, conv, sdr] = [max((e) => e.assinados), max((e) => e.conversao ?? 0), max((e) => e.eficiencia ?? 0)];
  return escritorios.map((e) => ({ ...e, nota: e.leads > 0
    ? Math.round(40 * (e.assinados / assin) + 30 * ((e.conversao ?? 0) / conv) + 30 * ((e.eficiencia ?? 0) / sdr)) : 0 }));
}
interface AntesDepois {
  id: string; nome: string; virada: string; dias_com_ia: number; antes_leads: number; antes_assinados: number;
  antes_conversao: number | null; depois_leads: number; depois_assinados: number; depois_conversao: number | null;
  diferenca: number | null;
}
interface Placar {
  periodo: { codigo: string; rotulo: string }; kpis: Kpis; anterior: Kpis | null; variacoes: Record<string, number | null>;
  calculado_em?: string;
  /** 18/12: a base do Placar ainda está na 1ª leitura (logo depois de subir uma versão) */
  preparando?: boolean; progresso?: string;
  visao: string; comparado_com: string | null; funil: EtapaAgora[]; movimento: Movimento; erros: ResumoErros; alertas: AlertaEscritorio[]; dias: DiaDaSerie[];
  defeitos: Defeito[]; travas: { tipo: string; nome: string; vezes: number }[];
  semanas: Semana[]; escritorios: Escritorio[]; antes_depois: AntesDepois[]; vitorias: { tipo: string; texto: string }[];
  aviso_defeitos: string | null; opcoes_escritorios?: OpcaoEscritorio[];
  produtos?: ProdutoLinha[]; opcoes_produtos?: string[]; produto?: string | null;
  sistema?: string; opcoes_sistema?: string[];
}
interface OpcaoEscritorio { id: string; nome: string; tem_agente: boolean }
interface ProdutoLinha {
  nome: string; agentes_no_ar: number; agentes_em_teste: number; escritorios: number; leads: number; assinados: number;
  desqualificados: number; conversao: number | null; conversas: number; so_primeira_pct: number | null;
  visual?: ProdutoVisual | null; lista_escritorios?: EscritorioDoProduto[];
}
interface EscritorioDoProduto { id: string; nome: string; agentes: { nome: string; no_ar: boolean }[]; leads: number; assinados: number; assinados_antes?: number }

/** Lista que abre dentro do cartão: cada escritório com o produto, os agentes ligados (no ar ou em teste), leads e contratos. */
function EscritoriosDoProduto({ lista }: { lista: EscritorioDoProduto[] }) {
  if (!lista.length) return <div className="pl-prod-vazio">Nenhum escritório com este produto ligado.</div>;
  return (
    <ul className="pl-prod-lista">
      {lista.map((e) => (
        <li key={e.id}>
          <div className="pl-prod-esc">
            <b title={e.nome}>{e.nome}</b>
            <span>{num(e.leads)} {e.leads === 1 ? "lead novo" : "leads novos"} · <em className={e.assinados ? "verde" : ""}>{num(e.assinados)} {e.assinados === 1 ? "contrato" : "contratos"}</em>
              {e.assinados_antes ? <small className="pl-prod-antes" title="Contrato assinado no período por lead que entrou antes dele"> ({e.assinados_antes === e.assinados ? "lead de antes" : `${e.assinados_antes} de leads de antes`})</small> : null}</span>
          </div>
          {e.agentes.length ? (
            <div className="pl-prod-ags">
              {e.agentes.map((a, i) => (
                <span key={i} className={`pl-prod-ag${a.no_ar ? "" : " teste"}`}><i />{a.nome}<small>{a.no_ar ? "no ar" : "em teste"}</small></span>
              ))}
            </div>
          ) : <div className="pl-prod-ags"><span className="pl-prod-ag off"><i />Agente desligado (leads de antes)</span></div>}
        </li>
      ))}
    </ul>
  );
}

/** Por produto: o que cada produto está fechando. Clique num cartão para ver a tela toda só daquele produto. */
function Produtos({ produtos, ativo, aoEscolher }: { produtos: ProdutoLinha[]; ativo: string; aoEscolher: (nome: string) => void }) {
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});
  if (!produtos.length) return null;
  const max = Math.max(1, ...produtos.map((p) => p.leads));
  return (
    <section className="pl-card">
      <div className="pl-card-topo">
        <h3><Package size={17} style={{ color: "#0f766e" }} /> Produtos</h3>
        <span className="pl-sub" style={{ margin: 0 }}>{ativo ? "Clique de novo para ver todos os produtos." : "Clique num produto para ver o placar só dele."}</span>
      </div>
      <div className="pl-prods">
        {produtos.map((p) => {
          const aberto = !!abertos[p.nome];
          const lista = p.lista_escritorios ?? [];
          return (
            <div key={p.nome} className={`pl-prod${ativo === p.nome ? " on" : ""}`}>
              <button type="button" className="pl-prod-corpo" onClick={() => aoEscolher(ativo === p.nome ? "" : p.nome)}
                title={ativo === p.nome ? "Ver todos os produtos" : "Ver o placar só deste produto"}>
                <div className="pl-prod-topo">
                  <IconeProduto visual={p.visual ? { ...p.visual, nome: p.nome } : null} tamanho={38} apagado={!p.agentes_no_ar} />
                  <div className="pl-prod-tit">
                    <b>{p.nome}</b>
                    <div className="pl-prod-sub">{p.escritorios} {p.escritorios === 1 ? "escritório" : "escritórios"}{p.agentes_em_teste && p.agentes_no_ar ? ` · ${p.agentes_em_teste} em teste` : ""}</div>
                  </div>
                  <span className={`pl-prod-ar${p.agentes_no_ar ? "" : " off"}`}>{p.agentes_no_ar ? `${p.agentes_no_ar} no ar` : p.agentes_em_teste ? `${p.agentes_em_teste} em teste` : "nenhum no ar"}</span>
                </div>
                <div className="pl-prod-nums">
                  <span><small>Leads</small><b>{num(p.leads)}</b></span>
                  <span><small>Contratos</small><b className="verde">{num(p.assinados)}</b></span>
                  <span><small>Conversão</small><b>{pct(p.conversao)}</b></span>
                  <span title="Dos leads novos, quantos mandaram só a primeira mensagem"><small>Só a 1ª msg</small><b>{pct(p.so_primeira_pct, 0)}</b></span>
                </div>
                <div className="pl-top-barra"><i style={{ width: `${(p.leads / max) * 100}%`, background: "#0f766e" }} /></div>
              </button>
              <button type="button" className={`pl-prod-abrir${aberto ? " on" : ""}`} aria-expanded={aberto}
                onClick={() => setAbertos((a) => ({ ...a, [p.nome]: !aberto }))}>
                <Building2 size={14} /> {aberto ? "Fechar" : "Ver escritórios e agentes"}
                <span className="pl-prod-cont">{lista.length}</span>
                <ChevronDown size={14} className="pl-prod-seta" />
              </button>
              {aberto && <EscritoriosDoProduto lista={lista} />}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/** Filtro de escritório: botão com o nome; abre uma lista com busca (primeiro os que têm agente). */
function SeletorEscritorio({ opcoes, valor, aoMudar, numeros }: {
  opcoes: OpcaoEscritorio[]; valor: string; aoMudar: (id: string) => void; numeros: Escritorio[];
}) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const atual = opcoes.find((o) => o.id === valor);
  const leads = new Map(numeros.map((e) => [e.id, e.leads]));
  const termo = busca.trim().toLowerCase();
  const lista = opcoes.filter((o) => !termo || o.nome.toLowerCase().includes(termo))
    .sort((a, b) => Number(b.tem_agente) - Number(a.tem_agente) || (leads.get(b.id) ?? 0) - (leads.get(a.id) ?? 0) || a.nome.localeCompare(b.nome));
  const escolher = (id: string) => { aoMudar(id); setAberto(false); setBusca(""); };
  return (
    <Popover open={aberto} onOpenChange={setAberto} modal={estaNoCelular()}>
      <PopoverTrigger asChild>
        <button type="button" className={`pl-esc${valor ? " on" : ""}`} aria-label="Filtrar por escritório">
          <Building2 size={16} /><span>{atual ? atual.nome : "Todos os escritórios"}</span>
          {valor ? <X size={15} className="pl-esc-limpar" onClick={(e) => { e.stopPropagation(); escolher(""); }} /> : <ChevronDown size={15} />}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="pl-esc-menu">
        <div className="pl-esc-busca"><Search size={15} />
          <input autoFocus placeholder="Buscar escritório…" value={busca} onChange={(e) => setBusca(e.target.value)} /></div>
        <ul>
          {!termo && <li><button className={!valor ? "on" : ""} onClick={() => escolher("")}><span>Todos os escritórios</span>{!valor && <Check size={15} />}</button></li>}
          {lista.map((o) => (
            <li key={o.id}><button className={o.id === valor ? "on" : ""} onClick={() => escolher(o.id)}>
              <span>{o.nome}{!o.tem_agente && <small> · sem agente</small>}</span>
              {leads.get(o.id) ? <em>{leads.get(o.id)} leads</em> : null}{o.id === valor && <Check size={15} />}
            </button></li>
          ))}
          {!lista.length && <li className="pl-esc-nada">Nenhum escritório com esse nome.</li>}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

const num = (v: number | null | undefined) => v == null ? "—" : v.toLocaleString("pt-BR");
const pct = (v: number | null | undefined, casas = 1) => v == null ? "—" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: casas })}%`;
const reais = (v: number | null | undefined) => v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

/** Variação contra o período anterior. `menorMelhor`: custo e defeitos (cair é bom). */
function Variacao({ valor, menorMelhor = false, contra }: { valor: number | null | undefined; menorMelhor?: boolean; contra?: string | null }) {
  if (valor == null || valor === 0) return null;
  const bom = menorMelhor ? valor < 0 : valor > 0;
  const Icone = valor > 0 ? ArrowUpRight : ArrowDownRight;
  return <span className={`pl-var ${bom ? "bom" : "ruim"}`} title={contra ? `Contra ${contra}` : undefined}><Icone size={12} />{Math.abs(valor)}%</span>;
}

/** "mesmos dias da semana passada" -> "os mesmos dias da semana passada" */
const artigo = (t: string) => (t.startsWith("mesmo dia") ? `o ${t}` : `os ${t}`);

/** 20/12 (dono: "melhore o front aqui"): todos os cartões com o mesmo esqueleto (nome, número com a variação ao lado, uma
 *  linha que explica) e a mesma altura. `forte` = os quatro passos do lead até o contrato; `destaque` = o contrato. */
function Kpi({ rotulo, valor, sub, icone: Icone, cor, variacao, menorMelhor, aoClicar, dica, contra, abrir = "Ver quem são", forte, destaque }: {
  rotulo: string; valor: string; sub?: string; icone: typeof Trophy; cor: string; variacao?: number | null; menorMelhor?: boolean;
  aoClicar?: () => void; dica?: string; contra?: string | null; abrir?: string; forte?: boolean; destaque?: boolean;
}) {
  const miolo = (
    <>
      <span className="pl-c-nome"><i><Icone size={forte ? 18 : 16} /></i>{rotulo}{dica ? <Info size={13} className="pl-kpi-dica" aria-hidden /> : null}</span>
      <span className="pl-c-num"><b>{valor}</b><Variacao valor={variacao} menorMelhor={menorMelhor} contra={contra} /></span>
      {sub && <span className="pl-c-sub">{sub}</span>}
      {aoClicar && <span className="pl-c-abrir">{abrir} <ChevronRight size={14} /></span>}
    </>
  );
  const classe = `pl-c${forte ? " forte" : ""}${destaque ? " destaque" : ""}`;
  const tom = { "--t": cor } as React.CSSProperties;
  return aoClicar ? <button type="button" className={classe} style={tom} onClick={aoClicar} title={dica}>{miolo}</button> : <div className={classe} style={tom} title={dica}>{miolo}</div>;
}

const ABAS_TOP = [
  { id: "geral", rotulo: "Geral", icone: "🏅", cor: "#0f766e", valor: (e: Escritorio) => e.nota ?? 0, txt: (e: Escritorio) => `${e.nota ?? 0} pts` },
  { id: "contratos", rotulo: "Top Contratos", icone: "🏆", cor: "#f59e0b", valor: (e: Escritorio) => e.assinados, txt: (e: Escritorio) => num(e.assinados) },
  { id: "avanco", rotulo: "Saíram do SDR", icone: "🚀", cor: "#8b5cf6", valor: (e: Escritorio) => e.leads >= 10 ? e.eficiencia ?? 0 : 0, txt: (e: Escritorio) => pct(e.eficiencia, 0) },
  { id: "leads", rotulo: "Top Leads", icone: "📥", cor: "#3b82f6", valor: (e: Escritorio) => e.leads, txt: (e: Escritorio) => num(e.leads) },
] as const;

/** Ranking dos escritórios (pedido do dono, 09/12: "estilo de ranking, com ênfase no Top Contratos"): pódio com os 3
 *  primeiros e a lista dos demais, em abas Top Contratos / Top Qualidade / Top Leads. */
function TopEscritorios({ escritorios, periodo }: { escritorios: Escritorio[]; periodo: string }) {
  const [aba, setAba] = useState<(typeof ABAS_TOP)[number]["id"]>("geral");
  const [todos, setTodos] = useState(false);
  const def = ABAS_TOP.find((a) => a.id === aba)!;
  const lista = escritorios.filter((e) => def.valor(e) > 0).sort((a, b) => def.valor(b) - def.valor(a));
  const max = Math.max(1, ...lista.map(def.valor));
  const podio = [lista[1], lista[0], lista[2]].map((e, i) => ({ e, pos: [2, 1, 3][i] }));
  const resto = lista.slice(3);
  const detalhe = (e: Escritorio) => aba === "geral" ? `${num(e.assinados)} contratos · ${pct(e.conversao)} conversão · ${pct(e.eficiencia, 0)} saíram do SDR`
    : aba === "contratos" ? `${num(e.leads)} leads · ${pct(e.conversao)} conversão`
    : aba === "avanco" ? `${num(e.leads)} leads` : `${num(e.assinados)} contratos`;
  return (
    <section className="pl-card pl-ranking">
      <div className="pl-card-topo">
        <h3><Trophy size={17} style={{ color: "#d97706" }} /> Ranking dos escritórios — {periodo}</h3>
        <div className="pl-abas-top" role="tablist">
          {ABAS_TOP.map((a) => (
            <button key={a.id} role="tab" aria-selected={aba === a.id} className={aba === a.id ? "on" : ""} onClick={() => { setAba(a.id); setTodos(false); }}>
              <span>{a.icone}</span>{a.rotulo}</button>
          ))}
        </div>
      </div>
      {lista.length ? (
        <>
          <div className="pl-podio">
            {podio.map(({ e, pos }) => !e ? (
              <div key={`vazio${pos}`} className={`pl-degrau p${pos} vazio`}><span className="pl-podio-nome">—</span><div className="pl-base">{pos}º</div></div>
            ) : (
              <div key={e.id} className={`pl-degrau p${pos}`}>
                <span className="pl-medalha">{["🥇", "🥈", "🥉"][pos - 1]}</span>
                <span className="pl-podio-nome" title={e.nome}>{e.nome}</span>
                <b className="pl-podio-valor" style={{ color: pos === 1 ? def.cor : undefined }}>{def.txt(e)}</b>
                <small>{detalhe(e)}</small>
                <div className="pl-base" style={pos === 1 ? { background: `linear-gradient(180deg, ${def.cor}33, ${def.cor}14)` } : undefined}>{pos}º</div>
              </div>
            ))}
          </div>
          {resto.length > 0 && (
            <ol className="pl-rank-resto" start={4}>
              {(todos ? resto : resto.slice(0, 7)).map((e, i) => (
                <li key={e.id}>
                  <span className="pl-rank-pos">{i + 4}º</span>
                  <span className="pl-rank-nome" title={e.nome}>{e.nome}</span>
                  <span className="pl-top-barra"><i style={{ width: `${(def.valor(e) / max) * 100}%`, background: def.cor }} /></span>
                  <b>{def.txt(e)}</b>
                </li>
              ))}
            </ol>
          )}
        </>
      ) : <p className="pl-vazio">Nenhum escritório com números neste período ainda.</p>}
      {resto.length > 7 && <button className="pl-ver-todos" onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver todos (${lista.length}) →`}</button>}
    </section>
  );
}


const SISTEMAS: [string, string][] = [["todos", "Todos os sistemas"], ["nativo", "IA nova"], ["n8n", "IA N8N"], ["weaver", "IA Weaver"]];

const ICONE_VITORIA: Record<string, string> = { contrato: "🏆", qualidade: "✨", conversao: "📈", custo: "💰", defeito: "🧹", recorde: "🥇" };

/** Com base em quê os números são contados (dono, 20/12). */
const VISOES: [string, string, string][] = [
  ["tudo", "Tudo do período", "Quem chegou no período, e todo contrato e toda saída que aconteceu nele, de lead novo ou antigo."],
  ["criados", "Criados", "Só os leads que chegaram no período, e o que aconteceu com eles até agora."],
  ["atualizados", "Atualizados", "Só os leads que mudaram de etapa, assinaram ou saíram no período, tenham chegado quando for."],
  ["conversou", "IA conversou", "Só os leads com quem a IA conversou no período, tenham chegado quando for."],
];
const ROTULO_LEADS: Record<string, string> = { tudo: "Leads novos", criados: "Leads criados", atualizados: "Leads que andaram", conversou: "Leads em conversa" };
const FRASE_FUNIL: Record<string, (n: string) => string> = {
  tudo: (n) => `Os ${n} leads que chegaram no período, cada um na etapa em que está agora.`,
  criados: (n) => `Os ${n} leads que chegaram no período, cada um na etapa em que está agora.`,
  atualizados: (n) => `Os ${n} leads que mudaram de etapa no período, cada um na etapa em que está agora.`,
  conversou: (n) => `Os ${n} leads com quem a IA conversou no período, cada um na etapa em que está agora.`,
};

export function TelaAdminPlacar() {
  const [periodo, setPeriodo] = useState("7d");
  const [escritorio, setEscritorio] = useState("");
  const [produto, setProduto] = useState("");
  const [origem, setOrigem] = useState("");
  // sistema de onde o lead veio (10/12): direto na IA nova ou trazido dos fluxos antigos (n8n por escritório, Weaver)
  const [sistema, setSistema] = useState("todos");
  const [atendimento, setAtendimento] = useState("");
  const [aberto, setAberto] = useState<string | null>(null);
  const [verTodos, setVerTodos] = useState(false);
  const [abaDir, setAbaDir] = useState<"defeitos" | "travas" | "antes">("defeitos");
  // 20/12: com base em quê (tudo do período, criados, atualizados ou com quem a IA conversou) e a janela aberta
  const [visao, setVisao] = useState("tudo");
  const [janela, setJanela] = useState<{ qual: QualJanela; escritorio?: string; causa?: string } | null>(null);
  const [todosAlertas, setTodosAlertas] = useState(false);
  const topo = useRef<HTMLDivElement>(null);
  const montar = (p: string, v: string) => `/admin/placar?periodo=${p}${v !== "tudo" ? `&visao=${v}` : ""}${escritorio ? `&escritorio=${escritorio}` : ""}${produto ? `&produto=${encodeURIComponent(produto)}` : ""}${origem ? `&origem=${origem}` : ""}${sistema !== "todos" ? `&sistema=${sistema}` : ""}${atendimento ? `&atendimento=${atendimento}` : ""}`;
  const caminho = montar(periodo, visao);
  const { dados: resposta, erro, carregando, recarregar, setDados } = useCarregar<Placar>(caminho, [], { guardar: true });
  // 18/12: logo depois de subir uma versão o servidor ainda lê a base (1 a 2 min): mostra o andamento e pergunta de novo.
  const dados = resposta && !resposta.preparando ? resposta : null;
  useEffect(() => {
    if (!resposta?.preparando) return;
    const t = window.setTimeout(() => void recarregar(), 4000);
    return () => window.clearTimeout(t);
  }, [resposta, recarregar]);
  // 20/12 (dono: "os filtros não funcionam"): ao trocar o filtro, a tela mostrava os números do filtro ANTERIOR até a resposta
  // chegar, sem avisar. Agora os números velhos ficam apagados e um aviso diz que está buscando.
  // A cópia guardada no navegador só vale como "na hora" se tiver menos de 15 min (a de ontem não é o "Hoje" de hoje).
  const caminhoAgora = useRef(caminho);
  caminhoAgora.current = caminho;
  const velha = !!dados?.calculado_em && Date.now() - new Date(dados.calculado_em).getTime() > 15 * 60_000;
  const buscando = carregando && (!temResposta(caminho) || velha);
  // Deixa os outros períodos deste filtro prontos no navegador: trocar de "3 dias" para "7 dias" fica instantâneo.
  const prontos = useRef("");
  useEffect(() => {
    if (!dados || buscando) return;
    const chave = montar("", visao);
    if (prontos.current === chave) return;
    prontos.current = chave;
    void (async () => {
      for (const [p] of PERIODOS) {
        const c = montar(p, visao);
        if (prontos.current !== chave) return;
        if (temResposta(c)) continue;
        const g = geracaoAtual();
        try { const r = await api<Placar>(c); if (!r.preparando) guardarResposta(c, r, g); } catch { return; }
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dados, buscando, caminho]);
  // Atualizar (11/12): o servidor guarda o Placar e renova a cada 10 min; o botão pede o cálculo na hora.
  const [atualizando, setAtualizando] = useState(false);
  const [verContratos, setVerContratos] = useState(false);
  // defeito aberto no popup da conversa (11/12): a mensagem com o contexto antes de marcar "Resolvido"
  const [defeitoAberto, setDefeitoAberto] = useState<{ codigo: string; nome: string; exemplo: ExemploDefeito } | null>(null);
  // 12/12 (dono: Placar lento): o Equipe × IA só montava depois do Placar chegar (mais 2-3 s em fila). Pede os dois
  // juntos; o cartão acha a resposta guardada ao montar.
  useEffect(() => {
    const equipe = "/admin/equipe-ia?dias=30";
    if (ultimaResposta(equipe) !== undefined) return;
    const g = geracaoAtual();
    api(equipe).then((r) => guardarResposta(equipe, r, g)).catch(() => undefined);
  }, []);
  const atualizarAgora = async () => {
    const pedido = caminho;
    const g = geracaoAtual();
    setAtualizando(true);
    try {
      const r = await api<Placar>(`${pedido}&fresco=1`);
      // trocou o filtro enquanto esperava: guarda para quando voltar, sem cobrir o que está na tela
      if (caminhoAgora.current === pedido) setDados(r); else if (!r.preparando) guardarResposta(pedido, r, g);
    } catch { await recarregar(); } finally { setAtualizando(false); }
  };
  // a lista de escritórios do filtro: todos (o servidor manda), guardada para não sumir ao filtrar
  const [opcoes, setOpcoes] = useState<OpcaoEscritorio[]>([]);
  useEffect(() => { if (dados?.opcoes_escritorios?.length) setOpcoes(dados.opcoes_escritorios); }, [dados]);
  // produtos: a lista (cartões e opções) vem da visão sem filtro de produto, para não sumir ao escolher um
  const [produtosTodos, setProdutosTodos] = useState<ProdutoLinha[]>([]);
  useEffect(() => { if (dados && !dados.produto && dados.produtos) setProdutosTodos(dados.produtos); }, [dados]);
  const [atualizado, setAtualizado] = useState("");
  // a hora em que o servidor calculou (o Placar fica guardado e se renova sozinho a cada 10 min)
  useEffect(() => { if (!dados) return;
    const em = new Date(dados.calculado_em ?? Date.now());
    const dia = em.toDateString() === new Date().toDateString() ? "" : `${em.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })} `;
    setAtualizado(dia + em.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })); }, [dados]);
  const { ocupado, executar } = useAcao();
  const resolver = (codigo: string, leads: string[]) => executar(async () => {
    await api("/admin/placar/defeitos/resolver", { metodo: "POST", corpo: { codigo, leads } });
    await recarregar();
  }, leads.length > 1 ? "Defeitos marcados como resolvidos." : "Defeito marcado como resolvido.");

  const celular = useCelular();
  const k = dados?.kpis as Kpis;                       // só usado com `dados` na tela
  const contra = dados?.comparado_com;
  const acoes = (
    <div className="pl-acoes">
      {atualizado && <span className="pl-pill"><i style={{ background: "#16a34a" }} />Atualizado {atualizado}</span>}
      <Link className="btn" to="/admin/placar/escritorios"><Building2 size={15} /> Escritórios</Link>
      <button className="btn" onClick={() => void atualizarAgora()} disabled={atualizando || (carregando && !dados)}><RefreshCw size={15} className={atualizando || (carregando && !dados) ? "gira" : ""} /> Atualizar</button>
    </div>
  );

  const comBase = (
    <div className="pl-visao">
      <span id="pl-visao-rot">Com base em</span>
      <div className="pl-seg" role="group" aria-labelledby="pl-visao-rot">
        {VISOES.map(([v, r]) => <button key={v} type="button" aria-pressed={visao === v} className={visao === v ? "on" : ""} onClick={() => setVisao(v)}>{r}</button>)}
      </div>
      <p>{VISOES.find(([v]) => v === visao)?.[2]}</p>
    </div>
  );
  const filtrosLigados = [escritorio, produto, origem, sistema !== "todos", atendimento, visao !== VISOES[0][0]].filter(Boolean).length;
  const limparFiltros = () => { setEscritorio(""); setProduto(""); setOrigem(""); setSistema("todos"); setAtendimento(""); setVisao(VISOES[0][0]); };

  return (
    <div className="page pl" ref={topo}>
      <Cabecalho eyebrow="Resultados · Placar da IA" titulo="Placar da IA."
        acoes={acoes} />

      <div className="pl-filtros">
        <Filtros ativos={filtrosLigados} aoLimpar={limparFiltros} resumo={opcoes.find((o) => o.id === escritorio)?.nome ?? "Todos os escritórios"}>
        <SeletorEscritorio opcoes={opcoes} valor={escritorio} aoMudar={setEscritorio} numeros={dados?.escritorios ?? []} />
        <FiltroPilula rotulo="Filtrar por produto" valor={produto} aoMudar={setProduto} todos="Todos os produtos"
          opcoes={[...new Set([...produtosTodos.map((p) => p.nome), ...(produto ? [produto] : [])])].map((n) => [n, n] as [string, string])} />
        {/* 10/12: só os leads que vieram de anúncio (campanha/UTM gravada) ou só os sem anúncio */}
        <FiltroPilula rotulo="Filtrar pela origem do lead" valor={origem} aoMudar={setOrigem} todos="Todas as origens"
          opcoes={[["anuncio", "Leads de anúncio (UTM)"], ["sem_anuncio", "Leads sem anúncio"]]} />
        <FiltroPilula rotulo="Filtrar pelo sistema de onde o lead veio" valor={sistema === "todos" ? "" : sistema}
          aoMudar={(v) => setSistema(v || "todos")} todos="Todos os sistemas" opcoes={SISTEMAS.filter(([v]) => v !== "todos")} />
        {/* 11/12: quem atendeu — só a IA ou a IA com a equipe entrando na conversa */}
        <FiltroPilula rotulo="Filtrar por quem atendeu" valor={atendimento} aoMudar={setAtendimento} todos="Todos"
          opcoes={[["ia_equipe", "IA + equipe"], ["so_ia", "Só IA"]]} />
        {celular && comBase}
        </Filtros>
        <FiltroPeriodo valor={periodo} aoMudar={setPeriodo} />
      </div>
      {!celular && comBase}

      {erro && !buscando ? <div className="pl-card pl-jan-erro">Não deu para buscar os dados: {erro} <button type="button" className="btn sm" onClick={() => void recarregar()}>Tentar de novo</button></div> : null}
      {!dados ? (!erro && <Buscando texto={resposta?.preparando ? `O servidor acabou de subir e está lendo a base (${resposta.progresso}). Abre sozinho em instantes…` : "Buscando os dados…"} />) : (
        <div className={`pl-corpo${buscando || erro ? " pl-velho" : ""}`} aria-busy={buscando}>
          {buscando && <Buscando texto={`Buscando os dados: ${[nomeDoPeriodo(periodo), opcoes.find((o) => o.id === escritorio)?.nome, produto].filter(Boolean).join(" · ")}…`} />}
          <div className="pl-c-linha forte">
            <Kpi forte rotulo={ROTULO_LEADS[dados.visao] ?? "Leads novos"} valor={num(k.leads)} icone={BarChart3} cor="#3b82f6" variacao={dados.variacoes.leads} contra={contra}
              sub={dados.visao === "tudo" || dados.visao === "criados" ? "chegaram no período" : `${num(k.novos)} chegaram no período`}
              dica="Não conta teste, número da LawChat nem lead de número sem IA." />
            <Kpi forte rotulo="Saíram do SDR" valor={num(k.avancaram)} sub={`${pct(k.eficiencia, 0)} dos leads`} icone={Gauge} cor="#0f766e" variacao={dados.variacoes.eficiencia} contra={contra}
              dica="Taxa de eficiência: leads que passaram da qualificação e não foram desqualificados. A seta compara a porcentagem." />
            <Kpi forte rotulo="Contratos gerados" valor={num(k.gerados)} sub={k.gerados ? `${pct(k.taxa_assinatura, 0)} já assinaram` : "nenhum no período"} icone={FileText} cor="#8b5cf6" variacao={dados.variacoes.gerados} contra={contra}
              aoClicar={() => setJanela({ qual: "assinaturas" })} abrir="Ver quem falta assinar" dica="Leads que receberam o link de assinatura no período, e quantos deles já assinaram." />
            <Kpi forte destaque rotulo="Contratos assinados" valor={num(k.assinados)} icone={FileCheck2} cor="#12803f" variacao={dados.variacoes.assinados} contra={contra}
              sub={k.assinados ? `${num(k.assinados - k.assinados_antes)} de leads novos, ${num(k.assinados_antes)} de antigos` : "nenhum no período"}
              dica="Conta no dia da assinatura. Lead novo entrou no período; antigo entrou antes e assinou agora. Vale contrato assinado na ZapSign, card em contrato assinado ou conferido na conversa."
              aoClicar={() => setVerContratos(true)} />
          </div>
          <div className="pl-c-linha">
            <Kpi rotulo="Taxa de conversão" valor={pct(k.conversao)} sub={`${num(k.assinados)} contratos em ${num(k.leads)} leads`} icone={TrendingUp} cor="#8b5cf6" variacao={dados.variacoes.conversao} contra={contra}
              dica="Contratos assinados divididos pelos leads desta visão." />
            <Kpi rotulo="Mandaram só a 1ª mensagem" valor={pct(k.so_primeira_pct, 0)} sub={`${num(k.so_primeira)} de ${num(k.atendidos)} que a IA atendeu`} icone={MessageCircleOff} cor="#d97706"
              variacao={dados.variacoes.so_primeira_pct} menorMelhor contra={contra} aoClicar={() => setJanela({ qual: "primeira-mensagem" })}
              dica="Leads novos que a IA respondeu e que não escreveram mais nada depois disso." />
            <Kpi destaque rotulo="Desqualificados" valor={num(k.desqualificados)} sub="saíram do perfil no período" icone={AlertTriangle} cor="#d92d20" variacao={dados.variacoes.desqualificados} menorMelhor contra={contra}
              dica="Leads tirados do perfil no período, pela IA ou pela equipe." />
            <Kpi rotulo="Conversas sem erro da IA" valor={k.lidas ? pct(k.sem_erro_pct, 0) : "–"} sub={k.lidas ? `${num(k.lidas)} conversas lidas` : "sem auditoria neste período"} icone={ShieldCheck} cor="#12803f"
              variacao={dados.variacoes.sem_erro_pct} contra={contra} aoClicar={k.lidas ? () => setJanela({ qual: "erros" }) : undefined} abrir="Ver os erros"
              dica="Conversas lidas uma a uma na auditoria, sem nenhum erro grave ou médio da IA. Não é detector automático." />
          </div>
          {contra && <p className="pl-c-nota">As setas comparam com {artigo(contra)}.</p>}

          <div className={`pl-linha2${escritorio ? " pl-linha-uma" : ""}`}>
            <div className="pl-coluna">
              <section className="pl-card">
              <h3><Zap size={17} style={{ color: "#f26b1d" }} /> Funil: onde os leads estão agora</h3>
              <FunilDeEtapas etapas={dados.funil} total={k.leads} movimento={dados.movimento} quando={dados.visao === "criados" ? "Até agora" : "No período"} frase={FRASE_FUNIL[dados.visao]?.(num(k.leads)) ?? ""} />
            </section>
              <section className="pl-card">
                <h3><Sparkles size={17} style={{ color: "#d97706" }} /> Pequenas vitórias</h3>
                {dados.vitorias.length ? (
                  <ul className="pl-vitorias">{dados.vitorias.map((v) => <li key={v.texto}><span>{ICONE_VITORIA[v.tipo] ?? "⭐"}</span>{v.texto}</li>)}</ul>
                ) : <p className="pl-vazio">Nenhuma vitória nova neste período. Elas aparecem quando um número melhora.</p>}
              </section>
            </div>
            {!escritorio && <div className="pl-coluna">
              <ComQuemFalar alertas={dados.alertas} todos={todosAlertas} aoVerTodos={() => setTodosAlertas(!todosAlertas)} aoAbrir={(a) => {
                if (a.abrir === "escritorio") setEscritorio(a.id);
                else setJanela({ qual: a.abrir === "primeira" ? "primeira-mensagem" : a.abrir, escritorio: a.id });
              }} />
            </div>}
          </div>

          <section className="pl-card">
            <h3><CalendarDays size={17} style={{ color: "#3b82f6" }} /> Dia a dia</h3>
            <p className="pl-sub">Os últimos 14 dias com os filtros de cima. Clique num dia para ver o Placar dele.</p>
            <DiaADia dias={dados.dias} ativo={periodo} aoEscolher={(d) => { setPeriodo(d); topo.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
          </section>

          <Produtos produtos={produto ? (dados.produtos ?? []) : produtosTodos} ativo={produto} aoEscolher={setProduto} />
          {/* 18/12: % de leads que não responderam (nunca responderam ou pararam), onde pararam e por escritório */}
          <NaoResponderam filtros={caminho.split("?")[1] ?? ""} aoEscolher={escritorio ? undefined : setEscritorio} />
          {/* 28/12: a IA chamou a equipe: em quanto tempo alguém respondeu e quantos assinaram */}
          <RespostaDaEquipe filtros={caminho.split("?")[1] ?? ""} aoEscolher={escritorio ? undefined : setEscritorio} />
          {/* 10/12: equipe × IA (onde a equipe entra, contratos da equipe com ajuda da IA, cards movidos) */}
          <CartaoEquipeIA admin escritorio={escritorio || null} produtos={produtosTodos} />
          {janela && <JanelaDoPlacar qual={janela.qual} causa={janela.causa} aoFechar={() => setJanela(null)} nomeEscritorio={(id) => opcoes.find((o) => o.id === id)?.nome ?? "Escritório"}
            filtros={{ periodo, escritorio: janela.escritorio ?? escritorio, produto, origem, sistema, atendimento, visao }} />}
          {/* 12/12: leads "Não tem direito" da conferência, para estudar e melhorar a IA */}
          <CasosEstudo escritorio={escritorio || null} />
          {verContratos && dados && (
            <ListaContratos filtros={caminho.split("?")[1] ?? ""} total={dados.kpis.assinados}
              aoFechar={() => setVerContratos(false)} aoMudar={() => void atualizarAgora()} />
          )}
          {defeitoAberto && (
            <ConversaDoDefeito exemplo={defeitoAberto.exemplo} defeito={defeitoAberto.nome} ocupado={ocupado}
              aoFechar={() => setDefeitoAberto(null)}
              aoResolver={() => resolver(defeitoAberto.codigo, [defeitoAberto.exemplo.id_lead])} />
          )}

          <TopEscritorios escritorios={comNota(dados.escritorios)} periodo={dados.periodo.rotulo} />

          <section className="pl-card">
            <div className="pl-card-topo">
              <h3><TrendingUp size={17} style={{ color: "#16a34a" }} /> Semana a semana</h3>
            </div>
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Semana</th><th>Leads novos</th><th>Contratos gerados</th><th>Assinados</th><th>Conversão</th><th>Conversas</th><th title="Das conversas lidas na auditoria (30 ou mais na semana)">Sem erro da IA</th><th>Gasto da IA</th></tr></thead>
                <tbody>{[...dados.semanas].reverse().map((s) => (
                  <tr key={s.semana} className={s.atual ? "atual" : ""}>
                    <td>{s.atual ? "Esta semana" : `Semana de ${s.rotulo}`}</td><td>{num(s.leads)}</td><td>{num(s.gerados)}</td><td className="verde">{num(s.assinados)}</td><td>{pct(s.conversao)}</td>
                    <td>{num(s.conversas)}</td><td>{pct(s.sem_erro_pct, 0)}</td><td>{reais(s.custo_brl)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </section>

          <section className="pl-card">
            <h3><Trophy size={17} style={{ color: "#d97706" }} /> Escritórios — {dados.periodo.rotulo}</h3>
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Escritório</th><th>Leads</th><th title="Dos leads novos, quantos mandaram só a primeira mensagem">Só a 1ª msg</th><th>Saíram do SDR</th><th>Gerados</th><th>Assinados</th><th title="Dos contratos gerados no período, quantos já assinaram">Assinatura</th><th>Conversão</th><th>Desqual.</th><th>Sem erro da IA</th><th>Gasto da IA</th></tr></thead>
                <tbody>{(verTodos ? dados.escritorios : dados.escritorios.slice(0, 10)).map((e, i) => (
                  <tr key={e.id}>
                    <td>{i < 3 && e.assinados ? ["🥇", "🥈", "🥉"][i] + " " : ""}<button type="button" className="pl-link" onClick={() => setEscritorio(e.id)}>{e.nome}</button></td><td>{num(e.leads)}</td><td>{pct(e.so_primeira_pct, 0)}</td><td>{pct(e.eficiencia, 0)}</td>
                    <td>{num(e.gerados)}</td><td className="verde">{num(e.assinados)}</td><td>{pct(e.taxa_assinatura, 0)}</td><td>{pct(e.conversao)}</td><td>{num(e.desqualificados)}</td>
                    <td>{e.lidas >= 10 ? <span className={`pl-nota ${(e.sem_erro_pct ?? 0) >= 80 ? "bom" : (e.sem_erro_pct ?? 0) >= 60 ? "medio" : "ruim"}`}>{pct(e.sem_erro_pct, 0)}</span> : "–"}</td>
                    <td title={e.custo_por_lead_brl != null ? `${reais(e.custo_por_lead_brl)} por lead novo` : undefined}>{reais(e.custo_brl)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            <p className="pl-sub" style={{ marginTop: 10 }}>Gasto da IA: o que a LawChat pagou de inteligência artificial nas conversas do período. No total, {reais(k.custo_brl)}{k.custo_por_lead_brl != null ? ` (${reais(k.custo_por_lead_brl)} por lead novo)` : ""}.</p>
            {dados.escritorios.length > 10 && <button className="pl-ver-todos" onClick={() => setVerTodos(!verTodos)}>{verTodos ? "Ver menos" : `Ver todos (${dados.escritorios.length})`}</button>}
          </section>

          <div className="pl-linha-def">
            <section className="pl-card">
              <div className="pl-abas2" role="tablist">
                <button role="tab" aria-selected={abaDir === "defeitos"} className={abaDir === "defeitos" ? "on" : ""} onClick={() => setAbaDir("defeitos")}>
                  <ClipboardList size={15} /> Suspeitas automáticas <span className="pl-badge">{num(k.com_defeito)}</span></button>
                <button role="tab" aria-selected={abaDir === "travas"} className={abaDir === "travas" ? "on" : ""} onClick={() => setAbaDir("travas")}>
                  <ShieldCheck size={15} /> Barrado antes do envio</button>
                <button role="tab" aria-selected={abaDir === "antes"} className={abaDir === "antes" ? "on" : ""} onClick={() => setAbaDir("antes")}>
                  <Target size={15} /> Antes × depois (n8n)</button>
              </div>
              {abaDir === "defeitos" ? (
                <>
                  <p className="pl-sub">Mensagens que uma regra automática achou estranhas. É um aviso para olhar, não um erro confirmado: os confirmados estão em "O que a IA está errando".{dados.aviso_defeitos ? ` ${dados.aviso_defeitos}` : ""}</p>
              <ul className="pl-defeitos">
                {dados.defeitos.map((d) => (
                  <li key={d.codigo} className={d.conversas ? "" : "zero"}>
                    <button onClick={() => setAberto(aberto === d.codigo ? null : d.codigo)} disabled={!d.exemplos.length}>
                      <span className="pl-def-nome">{d.nome}<small>{d.explicacao}</small></span>
                      <span className="pl-def-n">{d.resolvidos > 0 && <small className="ok">✓ {d.resolvidos} resolvido{d.resolvidos > 1 ? "s" : ""}</small>}
                        <b>{d.conversas}</b>
                        {d.exemplos.length > 0 && <ChevronDown size={15} className={aberto === d.codigo ? "vira" : ""} />}</span>
                    </button>
                    {aberto === d.codigo && (
                      <div className="pl-exemplos">
                        {d.exemplos.map((x) => (
                          <div key={x.id_lead} className="pl-exemplo">
                            <button className="pl-ex-msg" title="Ver a conversa com esta mensagem destacada"
                              onClick={() => setDefeitoAberto({ codigo: d.codigo, nome: d.nome, exemplo: x })}>
                              <b>{x.escritorio}</b>“{x.trecho}”</button>
                            <button className="btn sm" disabled={ocupado} onClick={() => resolver(d.codigo, [x.id_lead])} title="Já conferi e está corrigido">
                              <Check size={14} /> Resolvido</button>
                          </div>
                        ))}
                        {d.exemplos.length > 1 && (
                          <button className="btn sm ghost pl-todos" disabled={ocupado} onClick={() => resolver(d.codigo, d.exemplos.map((x) => x.id_lead))}>
                            <CheckCheck size={14} /> Marcar as {d.exemplos.length} como resolvidas</button>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
                </>
              ) : abaDir === "travas" ? (
                <>
                  <p className="pl-sub">Respostas que o sistema segurou e refez antes de mandar: o lead não viu nenhuma destas.</p>
                  {dados.travas.length ? <ul className="pl-lista">{dados.travas.slice(0, 20).map((x) => <li key={x.tipo}><span>{x.nome}</span><b>{num(x.vezes)}</b></li>)}</ul> : <p className="pl-vazio">Nada barrado neste período.</p>}
                </>
              ) : (
                <>
              <p className="pl-sub">Conversão no CRM nos 30 dias antes da IA em código assumir (n8n) contra os últimos 30 dias.</p>
              {dados.antes_depois.length ? (
                <ul className="pl-ad">{dados.antes_depois.map((a) => (
                  <li key={a.id}>
                    <div className="pl-ad-nome">{a.nome}<small>IA nova há {a.dias_com_ia} dias</small></div>
                    <div className="pl-ad-num"><span title={`${a.antes_assinados} de ${a.antes_leads}`}>{pct(a.antes_conversao)}</span>→
                      <b title={`${a.depois_assinados} de ${a.depois_leads}`}>{pct(a.depois_conversao)}</b>
                      {a.diferenca != null && <span className={`pl-var ${a.diferenca >= 0 ? "bom" : "ruim"}`}>{a.diferenca > 0 ? "+" : ""}{a.diferenca.toLocaleString("pt-BR")} pts</span>}
                    </div>
                  </li>))}</ul>
              ) : <p className="pl-vazio">Sem dados do CRM de antes da IA nova para comparar.</p>}
                </>
              )}
            </section>
          </div>

          <PlacarSupervisor escritorio={escritorio || undefined} />

          {/* 20/12 (dono): no fim do Placar, sem tanto destaque */}
          <section className="pl-card">
            <div className="pl-card-topo">
              <h3><ShieldAlert size={17} style={{ color: "#e5484d" }} /> O que a IA está errando</h3>
              {dados.erros.lidas > 0 && <button type="button" className="btn sm" onClick={() => setJanela({ qual: "erros" })}>Ver os {num(dados.erros.erros)} erros <ChevronRight size={14} /></button>}
            </div>
            {dados.erros.lidas ? (
              <>
                <p className="pl-sub">{num(dados.erros.lidas)} conversas lidas uma a uma · {num(dados.erros.com_erro)} com erro que pesou · {num(dados.erros.graves)} {dados.erros.graves === 1 ? "erro grave" : "erros graves"}. Clique num tipo para ver o que o lead disse, o que a IA disse e como corrigir.</p>
                <div className="pl-erros-duas">
                  <ul className="pl-causas">{dados.erros.causas.map((c) => (
                    <li key={c.causa}><button type="button" onClick={() => setJanela({ qual: "erros", causa: c.causa })}>
                      <span>{c.causa}</span><i><i style={{ width: `${(c.erros / Math.max(1, dados.erros.causas[0].erros)) * 100}%` }} /></i><b>{num(c.erros)}</b>
                      <small>{c.graves ? `${num(c.graves)} ${c.graves === 1 ? "grave" : "graves"}` : ""}</small></button></li>))}</ul>
                  <div><h4>Por que as conversas pararam</h4>
                    <ul className="pl-lista">{dados.erros.por_que_parou.map((m) => <li key={m.motivo}><span>{m.nome}</span><b>{num(m.n)} · {pct(m.pct, 0)}</b></li>)}</ul></div>
                </div>
              </>
            ) : <p className="pl-vazio">Nenhuma conversa deste período foi auditada ainda. Os erros entram aqui depois de cada auditoria.</p>}
          </section>
        </div>
      )}
    </div>
  );
}
