// Superadmin > Placar da IA > Performance dos escritórios (dono, 12/12): todos os escritórios de uma vez, em cartões
// (visualização rápida) ou ranking, com busca, nível de saúde e período; o clique abre o detalhe do escritório.
// Dados: GET /api/admin/placar/escritorios (app/gestao/rotas_placar_escritorios.py), os 6 períodos numa leitura só.
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowUpRight, Clock, Eye, LayoutGrid, RefreshCw, Search, Table2 } from "lucide-react";
import { api, escolherEscritorio } from "../api";
import { Cabecalho, Carregando, Modal, useCarregar } from "../componentes/ui";
import "./placar.css";

type Etapas = Record<"sdr" | "closer" | "confeccao" | "assinatura" | "assinado" | "desq", number>;
type Periodo = { leads: number; assinados: number; conversao: number | null; etapas: Etapas; parados_sdr_pct: number | null;
  cor: "verde" | "amarelo" | "vermelho" | "cinza"; diagnostico: string };
type Escritorio = { id: string; nome: string; foto: string | null; agentes: number; agentes_no_ar: number;
  ultimo_lead_em: string | null; nivel: number; nivel_motivo: string; desabilitada?: boolean; periodos: Record<string, Periodo> };
type Resposta = { escritorios: Escritorio[]; periodos: Record<string, string>; etapas: { codigo: keyof Etapas; nome: string }[];
  calculado_em: string };

const PERIODOS: [string, string][] = [["hoje", "Hoje"], ["ontem", "Ontem"], ["3d", "3 dias"], ["7d", "7 dias"], ["30d", "30 dias"], ["total", "Total"]];
const NIVEIS: { v: string; rotulo: string; cor: string }[] = [
  { v: "1", rotulo: "N1", cor: "#22c55e" }, { v: "2", rotulo: "N2", cor: "#eab308" }, { v: "3", rotulo: "N3", cor: "#ef4444" }];
const COR_NIVEL: Record<number, { fundo: string; texto: string; nome: string }> = {
  1: { fundo: "#e8f8ee", texto: "#0a8f35", nome: "Nível 1" }, 2: { fundo: "#fef6dc", texto: "#a16207", nome: "Nível 2" },
  3: { fundo: "#fdecec", texto: "#c0392b", nome: "Nível 3" }, 0: { fundo: "#f1f5f9", texto: "#64748b", nome: "Implantação" } };
const COR_DIAG: Record<string, string> = { verde: "#22c55e", amarelo: "#eab308", vermelho: "#ef4444", cinza: "#94a3b8" };
const COR_ETAPA: Record<string, string> = { sdr: "#3b82f6", closer: "#f97316", confeccao: "#f59e0b", assinatura: "#8b5cf6",
  assinado: "#16a34a", desq: "#ef4444" };
type Ordem = "nivel" | "assinados" | "leads" | "conversao" | "nome";

const num = (n: number) => n.toLocaleString("pt-BR");
const pct = (n: number | null) => `${(n ?? 0).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;

function haQuanto(iso: string | null): string {
  if (!iso) return "sem lead";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  if (h < 48) return `há ${h}h`;
  return `há ${Math.round(h / 24)}d`;
}

function iniciais(nome: string): string {
  const p = nome.replace(/[^\p{L}\p{N}& ]/gu, " ").split(/\s+/).filter(Boolean);
  return ((p[0]?.[0] ?? "?") + (p[1]?.[0] ?? "")).toUpperCase();
}

function Avatar({ e, grande }: { e: Escritorio; grande?: boolean }) {
  const [falhou, setFalhou] = useState(false);
  const c = COR_NIVEL[e.nivel] ?? COR_NIVEL[0];
  const cls = `pe-av${grande ? " grande" : ""}`;
  if (e.foto && !falhou) return <img className={cls} src={e.foto} alt="" referrerPolicy="no-referrer" loading="lazy" onError={() => setFalhou(true)} />;
  return <span className={cls} style={{ background: c.fundo, color: c.texto }}>{iniciais(e.nome)}</span>;
}

function SeloNivel({ nivel, titulo, desabilitada }: { nivel: number; titulo?: string; desabilitada?: boolean }) {
  if (desabilitada) return <span className="pe-nivel" style={{ background: "#f1f5f9", color: "#64748b" }} title="Conta desabilitada: o histórico continua aqui">Desabilitada</span>;
  const c = COR_NIVEL[nivel] ?? COR_NIVEL[0];
  return <span className="pe-nivel" style={{ background: c.fundo, color: c.texto }} title={titulo}>{nivel ? `N${nivel}` : "Impl."}</span>;
}

export function TelaAdminPlacarEscritorios() {
  const { dados, erro, carregando, setDados } = useCarregar<Resposta>("/admin/placar/escritorios", [], { guardar: true });
  const [periodo, setPeriodo] = useState("7d");
  const [busca, setBusca] = useState("");
  const [nivel, setNivel] = useState("todos");
  const [ordem, setOrdem] = useState<Ordem>("nivel");
  const [vista, setVista] = useState<"cartoes" | "ranking">("cartoes");
  const [aberto, setAberto] = useState<Escritorio | null>(null);
  const [atualizando, setAtualizando] = useState(false);

  const atualizar = async () => {
    setAtualizando(true);
    try { setDados(await api<Resposta>("/admin/placar/escritorios?fresco=1")); } finally { setAtualizando(false); }
  };

  // Em implantação (sem agente no ar) não entra nesta tela (dono, 13/12): só quem já está atendendo.
  // 21/12 (dono): a conta desabilitada que atendeu com a gente continua aqui, com o que fechou.
  const todos = useMemo(() => (dados?.escritorios ?? []).filter((e) => e.nivel !== 0 || (e.desabilitada && (e.periodos.total?.leads ?? 0) > 0)), [dados]);
  const contagem = useMemo(() => {
    const c: Record<string, number> = { todos: todos.length, "0": 0, "1": 0, "2": 0, "3": 0 };
    for (const e of todos) c[String(e.nivel)] = (c[String(e.nivel)] ?? 0) + 1;
    return c;
  }, [todos]);
  const lista = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const filtrados = todos.filter((e) => (nivel === "todos" || String(e.nivel) === nivel) && (!termo || e.nome.toLowerCase().includes(termo)));
    const p = (e: Escritorio) => e.periodos[periodo];
    const ordens: Record<Ordem, (a: Escritorio, b: Escritorio) => number> = {
      nivel: (a, b) => (a.nivel || 9) - (b.nivel || 9) || p(b).assinados - p(a).assinados || p(b).leads - p(a).leads,
      assinados: (a, b) => p(b).assinados - p(a).assinados || p(b).leads - p(a).leads,
      leads: (a, b) => p(b).leads - p(a).leads,
      conversao: (a, b) => (p(b).conversao ?? -1) - (p(a).conversao ?? -1) || p(b).assinados - p(a).assinados,
      nome: (a, b) => a.nome.localeCompare(b.nome, "pt-BR"),
    };
    return [...filtrados].sort(ordens[ordem]);
  }, [todos, busca, nivel, ordem, periodo]);

  const noAr = todos.filter((e) => e.agentes_no_ar > 0).length;
  const comContrato = todos.filter((e) => e.periodos[periodo]?.assinados > 0).length;
  const rotuloPeriodo = PERIODOS.find(([v]) => v === periodo)?.[1] ?? "";

  const acoes = (
    <div className="pl-acoes">
      {dados && <>
        <span className="pl-pill"><i style={{ background: "#16a34a" }} />{noAr} com IA no ar</span>
        <span className="pl-pill"><i style={{ background: "#f59e0b" }} />{comContrato} com contrato · {rotuloPeriodo.toLowerCase()}</span>
      </>}
      <Link className="btn" to="/admin/placar"><ArrowLeft size={15} /> Placar</Link>
      <button className="btn" onClick={() => void atualizar()} disabled={atualizando || (carregando && !dados)}>
        <RefreshCw size={15} className={atualizando || (carregando && !dados) ? "gira" : ""} /> Atualizar</button>
    </div>
  );

  return (
    <div className="page pl">
      <Cabecalho eyebrow="Resultados · Placar da IA" titulo="Performance dos escritórios."
        texto="Leads, funil e saúde de cada escritório — mesma regra do Dashboard (leads que chegaram no período)." acoes={acoes} />
      {!dados ? <Carregando erro={erro} /> : (
        <>
          <div className="pl-filtros">
            <label className="pe-busca"><Search size={15} /><input value={busca} onChange={(ev) => setBusca(ev.target.value)} placeholder="Buscar escritório..." /></label>
            <div className="pl-seg" role="group" aria-label="Nível">
              <button className={nivel === "todos" ? "on" : ""} onClick={() => setNivel("todos")}>Todos ({contagem.todos})</button>
              {NIVEIS.map((n) => (
                <button key={n.v} className={nivel === n.v ? "on" : ""} onClick={() => setNivel(n.v)}
                  title={n.v === "1" ? "Contrato nos últimos 7 dias e conversão de 30 dias de 3% ou mais" : n.v === "2" ? "Tem leads, mas fecha pouco"
                    : "Sem lead nos últimos 3 dias ou sem contrato em 30 dias"}>
                  <i className="pe-bola" style={{ background: n.cor }} />{n.rotulo} ({contagem[n.v] ?? 0})</button>
              ))}
            </div>
            <div className="pl-seg" role="group" aria-label="Período">
              {PERIODOS.map(([v, r]) => <button key={v} className={periodo === v ? "on" : ""} onClick={() => setPeriodo(v)}>{r}</button>)}
            </div>
            <select className="pl-sel pe-ordem" value={ordem} onChange={(ev) => setOrdem(ev.target.value as Ordem)} aria-label="Ordenar">
              <option value="nivel">Ordenar: nível</option><option value="assinados">Mais contratos</option>
              <option value="leads">Mais leads</option><option value="conversao">Maior conversão</option><option value="nome">Nome</option>
            </select>
            <span className="pe-conta">{lista.length} de {todos.length} escritórios</span>
          </div>

          <div className="pe-barra">
            <b>Escritórios ({lista.length})</b>
            {vista === "cartoes" && <span className="pe-legenda">{dados.etapas.map((et) => <span key={et.codigo}><i style={{ background: COR_ETAPA[et.codigo] }} />{et.nome}</span>)}</span>}
            <div className="pl-seg" role="group" aria-label="Visualização">
              <button className={vista === "ranking" ? "on" : ""} onClick={() => setVista("ranking")}><Table2 size={14} /> Ranking</button>
              <button className={vista === "cartoes" ? "on" : ""} onClick={() => setVista("cartoes")}><Eye size={14} /> Visualização rápida</button>
            </div>
          </div>

          {lista.length === 0 ? <div className="pe-vazio">Nenhum escritório com esse filtro.</div> : vista === "cartoes" ? (
            <div className="pe-grade">
              {lista.map((e) => {
                const p = e.periodos[periodo];
                return (
                  <button key={e.id} className={`pe-cartao n${e.nivel}`} onClick={() => setAberto(e)}>
                    <div className="pe-capa">
                      <SeloNivel nivel={e.nivel} titulo={e.nivel_motivo} desabilitada={e.desabilitada} />
                      <span className="pe-capa-quando"><Clock size={12} /> {haQuanto(e.ultimo_lead_em)}</span>
                    </div>
                    <div className="pe-ident">
                      <Avatar e={e} grande />
                      <b className="pe-titulo" title={e.nome}>{e.nome}</b>
                      <span className="pe-agentes">{e.desabilitada ? "Cliente encerrado" : e.agentes_no_ar ? `${e.agentes_no_ar} ${e.agentes_no_ar === 1 ? "agente no ar" : "agentes no ar"}` : "Sem agente no ar"}</span>
                    </div>
                    <div className="pe-resultado">
                      <div className="pe-res-principal">
                        <b>{num(p.assinados)}</b>
                        <span>{p.assinados === 1 ? "contrato fechado" : "contratos fechados"}</span>
                      </div>
                      <div className="pe-res-lado">
                        <div><b>{num(p.leads)}</b><span>leads</span></div>
                        <div><b>{pct(p.conversao)}</b><span>conversão</span></div>
                      </div>
                    </div>
                    <div className="pe-mini-funil" title={dados.etapas.map((et) => `${et.nome}: ${p.etapas[et.codigo]}`).join(" · ")}>
                      {p.leads ? dados.etapas.map((et) => p.etapas[et.codigo] ? (
                        <i key={et.codigo} style={{ flexGrow: p.etapas[et.codigo], background: COR_ETAPA[et.codigo] }} />) : null)
                        : <i style={{ flexGrow: 1, background: "#e5ebe8" }} />}
                    </div>
                    <p className="pe-diag" title={p.diagnostico}><i style={{ background: COR_DIAG[p.cor] }} />{p.diagnostico}</p>
                    <span className="pe-abrir">Ver detalhes <ArrowUpRight size={13} /></span>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="pe-tabela-caixa">
              <table className="pe-tabela">
                <thead><tr><th>#</th><th>Escritório</th><th>Nível</th><th>Leads</th><th>SDR</th><th>Closer</th><th>Confecção</th>
                  <th>Assinatura</th><th>Assinados</th><th>Desq.</th><th>Conversão</th><th>Último lead</th></tr></thead>
                <tbody>
                  {lista.map((e, i) => {
                    const p = e.periodos[periodo];
                    return (
                      <tr key={e.id} onClick={() => setAberto(e)} tabIndex={0} onKeyDown={(ev) => { if (ev.key === "Enter") setAberto(e); }}>
                        <td className="pe-pos">{i + 1}</td>
                        <td><span className="pe-celula-nome"><Avatar e={e} /><span title={e.nome}>{e.nome}</span></span></td>
                        <td><SeloNivel nivel={e.nivel} titulo={e.nivel_motivo} desabilitada={e.desabilitada} /></td>
                        <td>{num(p.leads)}</td><td>{num(p.etapas.sdr)}</td><td>{num(p.etapas.closer)}</td><td>{num(p.etapas.confeccao)}</td>
                        <td>{num(p.etapas.assinatura)}</td><td className="ok">{num(p.assinados)}</td><td className="ruim">{num(p.etapas.desq)}</td>
                        <td><b>{pct(p.conversao)}</b></td><td className="pe-quando">{haQuanto(e.ultimo_lead_em)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {aberto && dados && <DetalheEscritorio e={aberto} etapas={dados.etapas} periodoInicial={periodo} aoFechar={() => setAberto(null)} />}
    </div>
  );
}

function DetalheEscritorio({ e, etapas, periodoInicial, aoFechar }: { e: Escritorio; etapas: Resposta["etapas"]; periodoInicial: string; aoFechar: () => void }) {
  const [periodo, setPeriodo] = useState(periodoInicial);
  const p = e.periodos[periodo];
  const rotulo = PERIODOS.find(([v]) => v === periodo)?.[1] ?? "";
  const maior = Math.max(1, ...etapas.map((x) => p.etapas[x.codigo]));
  const abrir = (destino: string) => { escolherEscritorio(e.id); window.location.assign(destino); };
  return (
    <Modal titulo={e.nome} largura={760} aoFechar={aoFechar}
      texto={<span className="pe-sub"><SeloNivel nivel={e.nivel} desabilitada={e.desabilitada} /> {e.nivel_motivo} · <Clock size={13} /> último lead {haQuanto(e.ultimo_lead_em)}
        · {e.agentes_no_ar} de {e.agentes} {e.agentes === 1 ? "agente" : "agentes"} no ar</span>}
      rodape={<>
        <button className="btn" onClick={() => abrir("/")}><LayoutGrid size={15} /> Abrir o Início do escritório</button>
        <button className="btn pri" onClick={() => abrir("/relatorios/dashboard")}><ArrowUpRight size={15} /> Ver análise de leads completa</button>
      </>}>
      <div className="pe-det">
        <div className="pl-seg" role="group" aria-label="Período do detalhe">
          {PERIODOS.map(([v, r]) => <button key={v} className={periodo === v ? "on" : ""} onClick={() => setPeriodo(v)}>{r}</button>)}
        </div>
        <div className="pe-det-kpis">
          <div><b style={{ color: "#2563eb" }}>{num(p.leads)}</b><span>Leads</span></div>
          <div><b style={{ color: "#0a8f35" }}>{num(p.assinados)}</b><span>Contratos</span></div>
          <div><b style={{ color: "#7c3aed" }}>{pct(p.conversao)}</b><span>Conversão</span></div>
          <div><b style={{ color: "#c2410c" }}>{p.parados_sdr_pct == null ? "—" : `${Math.round(p.parados_sdr_pct)}%`}</b><span>Parados no SDR</span></div>
        </div>
        <div className="pe-funil">
          <div className="pe-funil-tit">Onde os leads estão agora — {rotulo}</div>
          {etapas.map((x) => (
            <div key={x.codigo} className="pe-funil-linha">
              <span><i style={{ background: COR_ETAPA[x.codigo] }} />{x.nome}</span>
              <div className="pe-funil-trilho"><div style={{ width: `${(100 * p.etapas[x.codigo]) / maior}%`, background: COR_ETAPA[x.codigo] }} /></div>
              <b>{num(p.etapas[x.codigo])}</b>
            </div>
          ))}
        </div>
        <p className="pe-det-diag"><i style={{ background: COR_DIAG[p.cor] }} /><span><b>Diagnóstico:</b> {p.diagnostico}</span></p>
        <table className="pe-tabela pe-tabela-det">
          <thead><tr><th>Período</th><th>Leads</th><th>SDR</th><th>Closer</th><th>Assin.</th><th>Desq.</th><th>Conv.</th></tr></thead>
          <tbody>
            {PERIODOS.map(([v, r]) => {
              const q = e.periodos[v];
              return (
                <tr key={v} className={v === periodo ? "on" : ""} onClick={() => setPeriodo(v)}>
                  <td>{r}</td><td>{num(q.leads)}</td><td>{num(q.etapas.sdr)}</td><td>{num(q.etapas.closer)}</td>
                  <td className="ok">{num(q.assinados)}</td><td className="ruim">{num(q.etapas.desq)}</td><td>{pct(q.conversao)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Modal>
  );
}
