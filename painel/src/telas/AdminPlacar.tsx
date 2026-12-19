// Superadmin > Placar da IA: como a IA está indo, semana a semana, para acompanhar cada pequena vitória.
// Leads, contratos, funil, conversas sem defeito, o que o motor segurou, custo por lead, por escritório e o antes (n8n)
// contra o depois (IA em código). Backend: app/gestao/rotas_placar.py (só a equipe LawChat).
import { FiltroPilula } from "@/components/placar/FiltroPilula";
import { CartaoEquipeIA } from "@/components/dashboard/CartaoEquipeIA";
import { CasosEstudo } from "@/components/placar/CasosEstudo";
import { NaoResponderam } from "@/components/placar/NaoResponderam";
import { ListaContratos } from "@/components/placar/ListaContratos";
import { ConversaDoDefeito, type ExemploDefeito } from "@/components/placar/ConversaDoDefeito";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Package, AlertTriangle, ArrowDownRight, ArrowUpRight, BarChart3, Building2, Check, CheckCheck, ChevronDown, Info, Search, X, CircleDollarSign, ClipboardList, FileCheck2,
  Gauge, RefreshCw, ShieldCheck, Sparkles, Target, Trophy, TrendingUp, Zap,
} from "lucide-react";
import { api, geracaoAtual, guardarResposta, ultimaResposta } from "../api";
import { Cabecalho, Carregando, useAcao, useCarregar } from "../componentes/ui";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { IconeProduto, type ProdutoVisual } from "../componentes/IconeProduto";
import "./placar.css";

interface Kpis {
  leads: number; assinados: number; confeccionados: number; desqualificados: number; conversao: number | null;
  eficiencia: number | null; qualificados: number; qualificado_pct: number | null; conversas: number; com_defeito: number; com_defeito_aberto: number;
  sem_defeito_pct: number | null; custo_usd: number; custo_brl: number; tokens: number;
  custo_por_lead_brl: number | null; custo_por_contrato_brl: number | null;
  /** assinados no período por lead que entrou ANTES dele (18/12) */
  assinados_antes?: number; em_movimento?: number;
}
interface Etapa { fase: string; nome: string; chegaram: number; pct_total: number | null }
interface Defeito {
  codigo: string; nome: string; explicacao: string; conversas: number; antes: number | null; resolvidos: number; todas: number;
  exemplos: ExemploDefeito[];
}
interface Semana {
  semana: string; rotulo: string; atual: boolean; leads: number; assinados: number; conversas: number; com_defeito: number;
  sem_defeito_pct: number | null; custo_brl: number; custo_por_lead_brl: number | null;
}
interface Escritorio {
  id: string; nome: string; leads: number; assinados: number; desqualificados: number; conversao: number | null;
  conversas: number; sem_defeito_pct: number | null; custo_brl: number; custo_por_lead_brl: number | null;
  nota?: number;
}

/** Nota geral 0-100 de cada escritório: contratos (40) + conversão (30) + conversas sem erro da IA (30), contra o
 *  melhor do período. Com "Total" vira a nota de todo o tempo. */
function comNota(escritorios: Escritorio[]): Escritorio[] {
  const ativos = escritorios.filter((e) => e.leads > 0 || e.conversas > 0);
  const maxAssin = Math.max(1, ...ativos.map((e) => e.assinados));
  const maxConv = Math.max(1, ...ativos.map((e) => e.conversao ?? 0));
  return escritorios.map((e) => ({ ...e, nota: e.leads > 0 || e.conversas > 0
    ? Math.round(40 * (e.assinados / maxAssin) + 30 * ((e.conversao ?? 0) / maxConv) + 30 * ((e.sem_defeito_pct ?? 50) / 100)) : 0 }));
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
  funil: Etapa[]; funil_desq?: number; defeitos: Defeito[]; travas: { tipo: string; nome: string; vezes: number }[]; travas_total: number;
  semanas: Semana[]; escritorios: Escritorio[]; antes_depois: AntesDepois[]; vitorias: { tipo: string; texto: string }[];
  aviso_defeitos: string | null; opcoes_escritorios?: OpcaoEscritorio[];
  produtos?: ProdutoLinha[]; opcoes_produtos?: string[]; produto?: string | null;
  sistema?: string; opcoes_sistema?: string[];
}
interface OpcaoEscritorio { id: string; nome: string; tem_agente: boolean }
interface ProdutoLinha {
  nome: string; agentes_no_ar: number; agentes_em_teste: number; escritorios: number; leads: number; assinados: number;
  desqualificados: number; conversao: number | null; conversas: number; sem_defeito_pct: number | null;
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
                  <span><small>Sem erro</small><b>{pct(p.sem_defeito_pct, 0)}</b></span>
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
    <Popover open={aberto} onOpenChange={setAberto}>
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

const PERIODOS = [["hoje", "Hoje"], ["ontem", "Ontem"], ["3d", "3 dias"], ["7d", "7 dias"], ["30d", "30 dias"], ["total", "Total"]] as const;
const num = (v: number | null | undefined) => v == null ? "—" : v.toLocaleString("pt-BR");
const pct = (v: number | null | undefined, casas = 1) => v == null ? "—" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: casas })}%`;
const reais = (v: number | null | undefined) => v == null ? "—" : v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

/** Variação contra o período anterior. `menorMelhor`: custo e defeitos (cair é bom). */
function Variacao({ valor, menorMelhor = false }: { valor: number | null | undefined; menorMelhor?: boolean }) {
  if (valor == null || valor === 0) return null;
  const bom = menorMelhor ? valor < 0 : valor > 0;
  const Icone = valor > 0 ? ArrowUpRight : ArrowDownRight;
  return <span className={`pl-var ${bom ? "bom" : "ruim"}`}><Icone size={12} />{Math.abs(valor)}%</span>;
}

/** 19/12 (dono): de quem são os contratos do período. Lead novo = entrou no período; anterior = entrou antes e assinou agora. */
function origemDosContratos(total: number, antes: number): string[] | undefined {
  const novos = total - antes;
  if (!total) return undefined;
  return [`${num(novos)} de ${novos === 1 ? "lead novo" : "leads novos"}`, `${num(antes)} de ${antes === 1 ? "lead anterior" : "leads anteriores"}`];
}

function Kpi({ rotulo, valor, detalhe, sub, icone: Icone, cor, variacao, menorMelhor, aoClicar, dica }: {
  rotulo: string; valor: string; detalhe?: string[]; sub?: string; icone: typeof Trophy; cor: string; variacao?: number | null; menorMelhor?: boolean;
  aoClicar?: () => void;
  /** 18/12 (dono): de onde vem o número, ao passar o mouse */
  dica?: string;
}) {
  // aoClicar (11/12): o cartão abre a lista por trás do número (Contratos assinados)
  const clicavel = aoClicar ? { role: "button", tabIndex: 0, onClick: aoClicar, title: "Ver a lista",
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); aoClicar(); } },
    style: { cursor: "pointer" } } : {};
  return (
    <div className={`pl-kpi${aoClicar ? " pl-kpi-clicavel" : ""}`} {...clicavel}>
      <div className="pl-kpi-topo"><span title={dica}>{rotulo}{dica ? <Info size={12} className="pl-kpi-dica" aria-label={dica} /> : null}</span><Icone size={18} style={{ color: cor }} /></div>
      <div className="pl-kpi-valor" style={{ color: rotulo === "Desqualificados" ? "#c0392b" : undefined }}>{valor}</div>
      {detalhe ? <div className="pl-kpi-detalhe">{detalhe.map((d) => <span key={d}>{d}</span>)}</div> : null}
      <div className="pl-kpi-sub">{sub}<Variacao valor={variacao} menorMelhor={menorMelhor} /></div>
    </div>
  );
}

const CORES_FUNIL = ["#3b82f6", "#f26b1d", "#f59e0b", "#8b5cf6", "#16a34a", "#e5484d"];

/** Funil em curva, como o dashboard de resultados: SDR > Closer > Contratos > Assinatura > Assinado > Desqual. */
function Funil({ etapas, desq }: { etapas: Etapa[]; desq: number }) {
  const pontos = [...etapas.map((e) => ({ nome: e.fase === "assinado" ? "Assinado" : e.nome, n: e.chegaram })), { nome: "Desqual.", n: desq }];
  const total = etapas[0]?.chegaram || 0;
  const L = 900, A = 230, topo = 30, base = 200;
  const max = Math.max(1, ...pontos.map((p) => p.n));
  const xy = pontos.map((p, i) => ({ ...p, x: 30 + (i * (L - 60)) / (pontos.length - 1), y: base - ((base - topo) * p.n) / max }));
  let d = `M ${xy[0].x} ${xy[0].y}`;
  for (let i = 1; i < xy.length; i++) {
    const a = xy[i - 1], b = xy[i], meio = (a.x + b.x) / 2;
    d += ` C ${meio} ${a.y}, ${meio} ${b.y}, ${b.x} ${b.y}`;
  }
  return (
    <div>
      <svg viewBox={`0 0 ${L} ${A + 20}`} className="pl-funil-svg" role="img" aria-label="Funil do período">
        <defs>
          <linearGradient id="plf-linha" x1="0" x2="1">{CORES_FUNIL.map((c, i) => <stop key={c} offset={i / (CORES_FUNIL.length - 1)} stopColor={c} />)}</linearGradient>
          <linearGradient id="plf-area" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="#3b82f6" stopOpacity=".16" /><stop offset="1" stopColor="#3b82f6" stopOpacity="0" /></linearGradient>
        </defs>
        {[0, 1, 2, 3].map((i) => <line key={i} x1="30" x2={L - 30} y1={topo + i * ((base - topo) / 3)} y2={topo + i * ((base - topo) / 3)} className="pl-grade" />)}
        <path d={`${d} L ${xy[xy.length - 1].x} ${base} L ${xy[0].x} ${base} Z`} fill="url(#plf-area)" />
        <path d={d} fill="none" stroke="url(#plf-linha)" strokeWidth="3" strokeLinecap="round" />
        {xy.map((p, i) => (
          <g key={p.nome}>
            <circle cx={p.x} cy={p.y} r="5" fill={CORES_FUNIL[i]} stroke="#fff" strokeWidth="2" />
            <text x={p.x} y={p.y - 12} textAnchor="middle" className="pl-funil-n">{p.n}</text>
            <text x={p.x} y={A + 12} textAnchor="middle" className="pl-funil-rot">{p.nome}</text>
          </g>
        ))}
      </svg>
      <div className="pl-chips">
        {pontos.map((p, i) => (
          <span key={p.nome} className="pl-chip"><i style={{ background: CORES_FUNIL[i] }} />{p.nome} <b>{p.n}</b>
            <small>· {total ? Math.round((p.n / total) * 100) : 0}%</small></span>
        ))}
      </div>
      {/* Passagem de uma etapa para a seguinte: onde os leads param (pedido do dono, 09/12: o funil tinha espaço vazio). */}
      <div className="pl-passos">
        {xy.slice(0, -2).map((p, i) => {
          const prox = xy[i + 1];
          const taxa = p.n ? Math.round((prox.n / p.n) * 100) : null;
          return (
            <div key={p.nome} className="pl-passo">
              <span className="pl-passo-de"><i style={{ background: CORES_FUNIL[i] }} />{p.nome} → {prox.nome}</span>
              <b className={taxa == null ? "" : taxa >= 50 ? "bom" : taxa >= 25 ? "medio" : "ruim"}>{taxa == null ? "—" : `${taxa}%`}</b>
              <small>{prox.n} de {p.n}</small>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Semana a semana: uma coluna por semana (verde = conversas sem erro, rosa = com erro) e o % sem erro em cima.
 * As semanas vazias do começo (antes da IA atender) somem; ficam no mínimo 4. */
function Semanas({ semanas }: { semanas: Semana[] }) {
  const primeira = semanas.findIndex((s) => s.conversas > 0 || s.leads > 0);
  const lista = primeira < 0 ? semanas.slice(-4) : semanas.slice(Math.min(primeira, Math.max(0, semanas.length - 4)));
  const max = Math.max(1, ...lista.map((s) => s.conversas));
  return (
    <div className="pl-sem" style={{ gridTemplateColumns: `repeat(${lista.length}, minmax(0, 1fr))` }}>
      {lista.map((s, i) => {
        const ant = i > 0 ? lista[i - 1].sem_defeito_pct : null;
        const subiu = s.sem_defeito_pct != null && ant != null ? s.sem_defeito_pct - ant : null;
        return (
          <div key={s.semana} className={`pl-sem-col${s.atual ? " atual" : ""}`}>
            <div className="pl-sem-pct">
              {s.sem_defeito_pct == null ? <span className="vazio">—</span> : <b>{Math.round(s.sem_defeito_pct)}%</b>}
              {subiu != null && Math.round(subiu) !== 0 && <small className={subiu > 0 ? "bom" : "ruim"}>{subiu > 0 ? "▲" : "▼"} {Math.abs(Math.round(subiu))}</small>}
            </div>
            <div className="pl-sem-barra" title={`${s.conversas} conversas: ${s.conversas - s.com_defeito} sem erro, ${s.com_defeito} com erro`}>
              {s.conversas > 0 ? (
                <div className="pl-sem-pilha" style={{ height: `${Math.max(6, (s.conversas / max) * 100)}%` }}>
                  <i className="def" style={{ flex: s.com_defeito }} /><i className="bom" style={{ flex: s.conversas - s.com_defeito }} />
                </div>
              ) : <span className="pl-sem-nada">sem conversas</span>}
            </div>
            <div className="pl-sem-rot">{s.atual ? "Esta semana" : s.rotulo}</div>
            <div className="pl-sem-info">{num(s.conversas)} conv. · {num(s.leads)} leads{s.assinados ? <> · <b>🏆 {s.assinados}</b></> : null}</div>
          </div>
        );
      })}
    </div>
  );
}


const ABAS_TOP = [
  { id: "geral", rotulo: "Geral", icone: "🏅", cor: "#0f766e", valor: (e: Escritorio) => e.nota ?? 0, txt: (e: Escritorio) => `${e.nota ?? 0} pts` },
  { id: "contratos", rotulo: "Top Contratos", icone: "🏆", cor: "#f59e0b", valor: (e: Escritorio) => e.assinados, txt: (e: Escritorio) => num(e.assinados) },
  { id: "qualidade", rotulo: "Top Qualidade", icone: "✨", cor: "#8b5cf6", valor: (e: Escritorio) => e.conversas >= 3 ? e.sem_defeito_pct ?? 0 : 0, txt: (e: Escritorio) => pct(e.sem_defeito_pct, 0) },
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
  const detalhe = (e: Escritorio) => aba === "geral" ? `${num(e.assinados)} contratos · ${pct(e.conversao)} conversão · ${pct(e.sem_defeito_pct, 0)} sem erro`
    : aba === "contratos" ? `${num(e.leads)} leads · ${pct(e.conversao)} conversão`
    : aba === "qualidade" ? `${num(e.conversas)} conversas` : `${num(e.assinados)} contratos`;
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
  const [abaDir, setAbaDir] = useState<"defeitos" | "antes">("defeitos");
  const caminho = `/admin/placar?periodo=${periodo}${escritorio ? `&escritorio=${escritorio}` : ""}${produto ? `&produto=${encodeURIComponent(produto)}` : ""}${origem ? `&origem=${origem}` : ""}${sistema !== "todos" ? `&sistema=${sistema}` : ""}${atendimento ? `&atendimento=${atendimento}` : ""}`;
  const { dados: resposta, erro, carregando, recarregar, setDados } = useCarregar<Placar>(caminho, [], { guardar: true });
  // 18/12: logo depois de subir uma versão o servidor ainda lê a base (1 a 2 min): mostra o andamento e pergunta de novo.
  const dados = resposta && !resposta.preparando ? resposta : null;
  useEffect(() => {
    if (!resposta?.preparando) return;
    const t = window.setTimeout(() => void recarregar(), 4000);
    return () => window.clearTimeout(t);
  }, [resposta, recarregar]);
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
    setAtualizando(true);
    try { setDados(await api<Placar>(`${caminho}&fresco=1`)); } catch { await recarregar(); } finally { setAtualizando(false); }
  };
  // a lista de escritórios do filtro: todos (o servidor manda), guardada para não sumir ao filtrar
  const [opcoes, setOpcoes] = useState<OpcaoEscritorio[]>([]);
  useEffect(() => { if (dados?.opcoes_escritorios?.length) setOpcoes(dados.opcoes_escritorios); }, [dados]);
  // produtos: a lista (cartões e opções) vem da visão sem filtro de produto, para não sumir ao escolher um
  const [produtosTodos, setProdutosTodos] = useState<ProdutoLinha[]>([]);
  useEffect(() => { if (dados && !dados.produto && dados.produtos) setProdutosTodos(dados.produtos); }, [dados]);
  const [atualizado, setAtualizado] = useState("");
  // a hora em que o servidor calculou (o Placar fica guardado e se renova sozinho a cada 10 min)
  useEffect(() => { if (dados) setAtualizado(new Date(dados.calculado_em ?? Date.now()).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })); }, [dados]);
  const { ocupado, executar } = useAcao();
  const resolver = (codigo: string, leads: string[]) => executar(async () => {
    await api("/admin/placar/defeitos/resolver", { metodo: "POST", corpo: { codigo, leads } });
    await recarregar();
  }, leads.length > 1 ? "Defeitos marcados como resolvidos." : "Defeito marcado como resolvido.");

  const acoes = (
    <div className="pl-acoes">
      {dados && <span className="pl-pill"><i style={{ background: "#3b82f6" }} />{dados.periodo.rotulo}{atualizado ? ` · atualizado às ${atualizado}` : ""}</span>}
      {dados && <span className="pl-pill"><i style={{ background: "#16a34a" }} />{num(dados.kpis.conversas)} conversas · {pct(dados.kpis.sem_defeito_pct, 0)} sem erro da IA</span>}
      {dados && <span className="pl-pill"><i style={{ background: "#f59e0b" }} />{num(dados.kpis.assinados)} {dados.kpis.assinados === 1 ? "contrato" : "contratos"}</span>}
      <Link className="btn" to="/admin/placar/escritorios"><Building2 size={15} /> Escritórios</Link>
      <button className="btn" onClick={() => void atualizarAgora()} disabled={atualizando || (carregando && !dados)}><RefreshCw size={15} className={atualizando || (carregando && !dados) ? "gira" : ""} /> Atualizar</button>
    </div>
  );

  return (
    <div className="page pl">
      <Cabecalho eyebrow="Resultados · Placar da IA" titulo="Placar da IA."
        texto="Como a IA está indo: leads, contratos, qualidade das conversas e custo, semana a semana." acoes={acoes} />

      <div className="pl-filtros">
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
        <div className="pl-seg" role="tablist">
          {PERIODOS.map(([v, r]) => <button key={v} role="tab" aria-selected={periodo === v} className={periodo === v ? "on" : ""} onClick={() => setPeriodo(v)}>{r}</button>)}
        </div>
      </div>

      {!dados ? (resposta?.preparando
        ? <div className="pl-card pl-preparando"><RefreshCw size={16} className="gira" /> Preparando o Placar ({resposta.progresso})… abre sozinho em instantes.</div>
        : <Carregando erro={erro} />) : (
        <>
          <div className="pl-kpis">
            <Kpi rotulo="Total de leads" valor={num(dados.kpis.leads)} sub="entraram no período" icone={BarChart3} cor="#3b82f6" variacao={dados.variacoes.leads}
              dica="Leads que chegaram no período (data de entrada). Não conta teste, número da LawChat nem lead sem IA." />
            <Kpi rotulo="Contratos assinados" valor={num(dados.kpis.assinados)} detalhe={origemDosContratos(dados.kpis.assinados, dados.kpis.assinados_antes ?? 0)} sub={`${num(dados.kpis.confeccionados)} confeccionados · ver lista`} icone={FileCheck2} cor="#16a34a" variacao={dados.variacoes.assinados}
              dica="Assinados no período, no dia da assinatura. Lead novo entrou no período; lead anterior entrou antes e assinou agora. Conta: contrato assinado na ZapSign, card em Contrato assinado no CRM, card que a equipe moveu para contrato, ou conferido. 'Já assinei' na conversa só conta com o card em Assinatura." 
              aoClicar={() => setVerContratos(true)} />
            <Kpi rotulo="Desqualificados" valor={num(dados.kpis.desqualificados)} sub="fora do perfil" icone={AlertTriangle} cor="#e5484d"
              dica="Leads desqualificados no período (dia em que a IA ou a equipe tirou do perfil)." />
            <Kpi rotulo="Taxa de conversão" valor={pct(dados.kpis.conversao)} sub="assinados / leads" icone={TrendingUp} cor="#8b5cf6" variacao={dados.variacoes.conversao}
              dica="Contratos assinados no período ÷ leads que entraram no período." />
            <Kpi rotulo="Eficiência" valor={pct(dados.kpis.eficiencia)} sub={`${pct(dados.kpis.qualificado_pct)} qualificados`} icone={Gauge} cor="#0f766e"
              dica="Dos leads que entraram no período e passaram do SDR (sem os desqualificados), quantos assinaram." />
            <Kpi rotulo="Conversas sem erro da IA" valor={pct(dados.kpis.sem_defeito_pct, 0)} sub={`${num(dados.kpis.conversas - dados.kpis.com_defeito)} de ${num(dados.kpis.conversas)} conversas limpas`} icone={ShieldCheck} cor="#16a34a" variacao={dados.variacoes.sem_defeito_pct} />
            <Kpi rotulo="Custo por lead" valor={reais(dados.kpis.custo_por_lead_brl)} sub={`${reais(dados.kpis.custo_brl)} no período`} icone={CircleDollarSign} cor="#d97706" variacao={dados.variacoes.custo_por_lead_brl} menorMelhor />
          </div>

          <div className="pl-linha2">
            <section className="pl-card">
              <h3><Zap size={17} style={{ color: "#f26b1d" }} /> Funil — {dados.periodo.rotulo}</h3>
              <p className="pl-sub" style={{ marginTop: -4 }}>Dos {num(dados.funil[0]?.chegaram ?? 0)} leads que entraram no período, até onde cada um chegou.</p>
              <Funil etapas={dados.funil} desq={dados.funil_desq ?? dados.kpis.desqualificados} />
            </section>
            <div className="pl-coluna">
              <section className="pl-card">
                <h3><Sparkles size={17} style={{ color: "#d97706" }} /> Pequenas vitórias</h3>
                {dados.vitorias.length ? (
                  <ul className="pl-vitorias">{dados.vitorias.map((v) => <li key={v.texto}><span>{ICONE_VITORIA[v.tipo] ?? "⭐"}</span>{v.texto}</li>)}</ul>
                ) : <p className="pl-vazio">Nenhuma vitória nova neste período ainda. Elas aparecem quando um número melhora em relação ao período anterior.</p>}
              </section>
              <section className="pl-card">
                <h3><ShieldCheck size={17} style={{ color: "#0f766e" }} /> O motor segurou</h3>
                <div className="pl-grande">{num(dados.travas_total)}</div>
                <p className="pl-sub">erros barrados antes de chegar ao lead</p>
                <ul className="pl-lista">{dados.travas.slice(0, 4).map((t) => <li key={t.tipo}><span>{t.nome}</span><b>{num(t.vezes)}</b></li>)}</ul>
              </section>
            </div>
          </div>

          <Produtos produtos={produto ? (dados.produtos ?? []) : produtosTodos} ativo={produto} aoEscolher={setProduto} />
          {/* 18/12: % de leads que não responderam (nunca responderam ou pararam), onde pararam e por escritório */}
          <NaoResponderam filtros={caminho.split("?")[1] ?? ""} aoEscolher={escritorio ? undefined : setEscritorio} />
          {/* 10/12: equipe × IA (onde a equipe entra, contratos da equipe com ajuda da IA, cards movidos) */}
          <CartaoEquipeIA admin escritorio={escritorio || null} produtos={produtosTodos} />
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
              <span className="pl-legenda"><i className="bom" />conversa sem erro da IA <i className="def" />com algum erro · em cima: % sem erro</span>
            </div>
            <Semanas semanas={dados.semanas} />
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Semana</th><th>Leads</th><th>Contratos</th><th>Conversas</th><th title="Conversas em que a IA não cometeu nenhum dos erros da lista (pergunta repetida, fala de robô, mensagens demais, acento quebrado, mensagem que não chegou, erro na resposta)">Sem erro da IA</th><th>Custo da IA</th><th>Custo por lead</th></tr></thead>
                <tbody>{[...dados.semanas].reverse().map((s) => (
                  <tr key={s.semana} className={s.atual ? "atual" : ""}>
                    <td>{s.atual ? "Esta semana" : `Semana de ${s.rotulo}`}</td><td>{num(s.leads)}</td><td className="verde">{num(s.assinados)}</td>
                    <td>{num(s.conversas)}</td><td>{pct(s.sem_defeito_pct, 0)}</td><td>{reais(s.custo_brl)}</td><td>{reais(s.custo_por_lead_brl)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          </section>

          <section className="pl-card">
            <h3><Trophy size={17} style={{ color: "#d97706" }} /> Escritórios — {dados.periodo.rotulo}</h3>
            <div className="pl-tabela-wrap">
              <table className="pl-tabela">
                <thead><tr><th>Escritório</th><th>Leads</th><th>Contratos</th><th>Conversão</th><th>Desqual.</th><th>Conversas</th><th title="Conversas em que a IA não cometeu nenhum dos erros da lista (pergunta repetida, fala de robô, mensagens demais, acento quebrado, mensagem que não chegou, erro na resposta)">Sem erro da IA</th><th>Custo da IA</th><th>Por lead</th></tr></thead>
                <tbody>{(verTodos ? dados.escritorios : dados.escritorios.slice(0, 10)).map((e, i) => (
                  <tr key={e.id}>
                    <td>{i < 3 && e.assinados ? ["🥇", "🥈", "🥉"][i] + " " : ""}{e.nome}</td><td>{num(e.leads)}</td><td className="verde">{num(e.assinados)}</td>
                    <td>{pct(e.conversao)}</td><td>{num(e.desqualificados)}</td><td>{num(e.conversas)}</td>
                    <td><span className={`pl-nota ${e.sem_defeito_pct == null ? "" : e.sem_defeito_pct >= 80 ? "bom" : e.sem_defeito_pct >= 60 ? "medio" : "ruim"}`}>{pct(e.sem_defeito_pct, 0)}</span></td>
                    <td>{reais(e.custo_brl)}</td><td>{reais(e.custo_por_lead_brl)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
            {dados.escritorios.length > 10 && <button className="pl-ver-todos" onClick={() => setVerTodos(!verTodos)}>{verTodos ? "Ver menos" : `Ver todos (${dados.escritorios.length})`}</button>}
          </section>

          <div className="pl-linha-def">
            <section className="pl-card">
              <div className="pl-abas2" role="tablist">
                <button role="tab" aria-selected={abaDir === "defeitos"} className={abaDir === "defeitos" ? "on" : ""} onClick={() => setAbaDir("defeitos")}>
                  <ClipboardList size={15} /> Defeitos <span className="pl-badge">{num(dados.kpis.com_defeito_aberto)}</span></button>
                <button role="tab" aria-selected={abaDir === "antes"} className={abaDir === "antes" ? "on" : ""} onClick={() => setAbaDir("antes")}>
                  <Target size={15} /> Antes × depois (n8n)</button>
              </div>
              {abaDir === "defeitos" ? (
                <>
                  <div className={`pl-grande ${dados.kpis.com_defeito_aberto ? "vermelho" : ""}`}>{num(dados.kpis.com_defeito_aberto)}</div>
                  <p className="pl-sub">conversas com defeito em aberto · {dados.periodo.rotulo}
                    {dados.kpis.com_defeito > dados.kpis.com_defeito_aberto ? ` · ${num(dados.kpis.com_defeito - dados.kpis.com_defeito_aberto)} já conferidas e resolvidas` : ""}</p>
              <p className="pl-sub">Achados automaticamente nas mensagens que a IA mandou. Clique para ver as conversas e marque como resolvido o que já foi conferido e corrigido.{dados.aviso_defeitos ? ` ${dados.aviso_defeitos}` : ""}</p>
              <ul className="pl-defeitos">
                {dados.defeitos.map((d) => (
                  <li key={d.codigo} className={d.conversas ? "" : "zero"}>
                    <button onClick={() => setAberto(aberto === d.codigo ? null : d.codigo)} disabled={!d.exemplos.length}>
                      <span className="pl-def-nome">{d.nome}<small>{d.explicacao}</small></span>
                      <span className="pl-def-n">{d.resolvidos > 0 && <small className="ok">✓ {d.resolvidos} resolvido{d.resolvidos > 1 ? "s" : ""}</small>}
                        {d.antes != null && d.antes !== d.todas && <small className={d.todas < d.antes ? "bom" : "ruim"}>antes {d.antes}</small>}<b>{d.conversas}</b>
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
        </>
      )}
    </div>
  );
}
