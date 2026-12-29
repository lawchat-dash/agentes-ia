import { lazy, Suspense, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { BadgeDollarSign, Building2, Check, ChevronRight, Gift, Plus, Save, Search, TrendingUp, Wallet, X } from "lucide-react";
import { enviar, quando } from "../api";
import { Alerta, Cabecalho, Carregando, Modal, Painel, Vazio, useAcao, useCarregar, useConfirmar } from "../componentes/ui";
import { Extrato, reais, valorEmReais, type Movimento } from "./Carteira";
import "./financeiro.css";

const AdminPlanos = lazy(() => import("@/pages/admin/AdminPlanos"));

/*
 * Cobrança (equipe LawChat): carteiras de todos, lançamentos com motivo, recargas, planos, cotação e markup, e o
 * consumo por escritório com custo real × valor cobrado (margem).
 */

interface LinhaCarteira { id_escritorio: string; nome: string; modo: string; saldo_brl: number; disponivel_brl: number; bonus_brl: number; bonus_do_mes_brl: number;
  pausado_por_saldo: boolean; pausado_em: string | null; markup: number | null; id_plano: string | null; plano: string | null; pendente_brl: number;
  custo_usd: number; custo_brl_real: number; cobrado_brl: number; recargas_pendentes: number;
  situacao: string; foto: string | null; markup_efetivo: number; recarregado_brl: number; recargas: number; ultima_recarga_em: string | null;
  bonus_total_brl: number; gasto_total_brl: number; custo_real_total_brl: number; infinito?: boolean }
interface Plano { id: string; codigo: string; nome: string; descricao: string | null; preco_mensal_brl: number; bonus_mensal_brl: number;
  bonus_acumula: boolean; ativo: boolean; ordem: number; escritorios: number }
interface Config { vigente: { cotacao_usd_brl: number; markup: number; markup_percentual: number; vigente_desde: string | null };
  historico: { id: string; cotacao_usd_brl: number; markup: number; vigente_desde: string; motivo: string | null; usuario: string | null }[] }
interface RecargaAdmin { id: string; id_escritorio: string; escritorio: string; valor_brl: number; situacao: string; gateway: string; metodo: string | null;
  criado_em: string; paga_em: string | null; observacao: string | null; pedido_por: string | null; confirmada_por: string | null }
interface Soma { chamadas: number; tokens: number; custo_usd: number; custo_brl_real: number; cobrado_brl: number; margem_brl: number }
interface ConsumoAdmin { dias: number; total: { custo_usd: number; custo_brl_real: number; cobrado_brl: number; margem_brl: number };
  por_escritorio: (Soma & { id_escritorio: string; nome: string })[]; por_modelo: (Soma & { modelo: string; sem_preco: number })[];
  por_funcao?: (Soma & { papel: string; nome: string })[]; chamadas_sem_preco: number }

type Aba = "carteiras" | "recargas" | "faturamento" | "planos" | "cotacao" | "consumo";
const ABAS: [Aba, string][] = [["carteiras", "Visão geral"], ["recargas", "Recargas"], ["faturamento", "Faturamento"], ["planos", "Planos"],
  ["cotacao", "Cotação e markup"], ["consumo", "Consumo e margem"]];
const usd = (v: number | null | undefined) => `US$ ${(v ?? 0).toFixed(4)}`;

// 13/12 (dono): Financeiro e Recargas numa tela só, em abas — visão geral (saldos e recargas por conta), histórico de
// recargas (bônus não é recarga), faturamento pelos planos, o catálogo de planos, cotação/markup e consumo.
export function TelaAdminCobranca() {
  const [params, setParams] = useSearchParams();
  const pedida = params.get("aba") as Aba | null;
  const aba: Aba = pedida && ABAS.some(([id]) => id === pedida) ? pedida : "carteiras";
  const setAba = (nova: Aba) => setParams({ aba: nova });
  return (
    <>
      <Cabecalho eyebrow="Superadmin" titulo="Financeiro"
        texto="Saldos, recargas, faturamento dos planos e o preço da IA de todas as contas da plataforma." />
      <div className="seg" role="tablist" aria-label="Seções do financeiro" style={{ marginBottom: 16 }}>
        {ABAS.map(([id, nome]) => <button key={id} role="tab" aria-selected={aba === id} className={aba === id ? "on" : ""} onClick={() => setAba(id)}>{nome}</button>)}
      </div>
      {aba === "carteiras" && <Carteiras />}
      {aba === "recargas" && <HistoricoRecargas />}
      {aba === "faturamento" && <Faturamento />}
      {aba === "planos" && <Suspense fallback={<Carregando />}><AdminPlanos /></Suspense>}
      {aba === "cotacao" && <Cotacao />}
      {aba === "consumo" && <ConsumoMargem />}
    </>
  );
}

/** Foto (logo) da conta com o nome; sem foto, a inicial. */
export function ContaComFoto({ nome, foto }: { nome: string; foto?: string | null }) {
  const [falhou, setFalhou] = useState(false);
  return (
    <span className="fin-conta">
      {foto && !falhou ? <img src={foto} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setFalhou(true)} />
        : <span className="fin-ini">{(nome || "?").replace(/[^\p{L}\p{N}]/gu, "").charAt(0).toUpperCase()}</span>}
      <span className="fin-nome" title={nome}>{nome}</span>
    </span>
  );
}

function Kpi({ icone, cor, rotulo, valor, sub }: { icone: React.ReactNode; cor: string; rotulo: string; valor: string; sub: string }) {
  return (
    <div className="fin-kpi">
      <div className="fin-kpi-topo"><span className="fin-kpi-ic" style={{ background: `${cor}1a`, color: cor }}>{icone}</span>{rotulo}</div>
      <b>{valor}</b><span>{sub}</span>
    </div>
  );
}

// ---------------------------------------------------------------------------- visão geral (carteiras)
type Ordem = "saldo" | "recarregado" | "gasto" | "lucro" | "nome";
function Carteiras() {
  const { dados, erro, recarregar } = useCarregar<LinhaCarteira[]>("/admin/carteiras", [], { guardar: false });
  const planos = useCarregar<Plano[]>("/admin/planos");
  const [aberta, setAberta] = useState<LinhaCarteira | null>(null);
  const [busca, setBusca] = useState("");
  const [filtro, setFiltro] = useState("ativas");
  const [plano, setPlano] = useState("");
  const [ordem, setOrdem] = useState<Ordem>("saldo");
  const lista = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const lucro = (c: LinhaCarteira) => c.gasto_total_brl - c.custo_real_total_brl;
    const f = (dados ?? []).filter((c) => (!termo || c.nome.toLowerCase().includes(termo))
      && (!plano || (plano === "sem" ? !c.id_plano : c.id_plano === plano))
      && (filtro === "todas" || (filtro === "ativas" ? c.situacao === "ativo" : filtro === "encerradas" ? c.situacao !== "ativo"
        : filtro === "negativo" ? !c.infinito && c.disponivel_brl < 0 : filtro === "pausadas" ? c.pausado_por_saldo : filtro === "recarregaram" ? c.recarregado_brl > 0 : true)));
    const ord: Record<Ordem, (a: LinhaCarteira, b: LinhaCarteira) => number> = {
      saldo: (a, b) => b.disponivel_brl - a.disponivel_brl, recarregado: (a, b) => b.recarregado_brl - a.recarregado_brl,
      gasto: (a, b) => b.gasto_total_brl - a.gasto_total_brl, lucro: (a, b) => lucro(b) - lucro(a), nome: (a, b) => a.nome.localeCompare(b.nome, "pt-BR") };
    return [...f].sort(ord[ordem]);
  }, [dados, busca, filtro, plano, ordem]);
  if (!dados) return <Carregando erro={erro} />;
  if (dados.length === 0) return <div className="panel"><Vazio icone={<Wallet />}>Nenhum escritório.</Vazio></div>;
  const ativas = dados.filter((c) => c.situacao === "ativo");
  const soma = (k: (c: LinhaCarteira) => number) => ativas.reduce((t, c) => t + k(c), 0);
  const recargasPagas = soma((c) => c.recargas);
  return (
    <>
      <div className="fin-kpis">
        <Kpi icone={<Wallet size={16} />} cor="#16a34a" rotulo="Saldo na plataforma" valor={reais(soma((c) => c.infinito ? 0 : c.disponivel_brl))} sub={`${ativas.filter((c) => !c.infinito && c.disponivel_brl > 0).length} contas com saldo`} />
        <Kpi icone={<TrendingUp size={16} />} cor="#0ea5e9" rotulo="Total recarregado" valor={reais(soma((c) => c.recarregado_brl))} sub={`${recargasPagas} ${recargasPagas === 1 ? "recarga paga" : "recargas pagas"}`} />
        <Kpi icone={<Gift size={16} />} cor="#8b5cf6" rotulo="Bônus concedido" valor={reais(soma((c) => c.bonus_total_brl))} sub="não conta como recarga" />
        <Kpi icone={<BadgeDollarSign size={16} />} cor="#16a34a" rotulo="Cobrado (clientes)" valor={reais(soma((c) => c.gasto_total_brl))} sub="consumo de IA cobrado" />
        <Kpi icone={<BadgeDollarSign size={16} />} cor="#0a8f35" rotulo="Lucro" valor={reais(soma((c) => c.gasto_total_brl - c.custo_real_total_brl))} sub="cobrado − custo real" />
        <Kpi icone={<Building2 size={16} />} cor="#f59e0b" rotulo="Contas" valor={String(ativas.length)} sub={`${ativas.filter((c) => c.pausado_por_saldo).length} com a IA pausada por saldo`} />
      </div>
      <div className="fin-filtros">
        <label className="fin-busca"><Search size={15} /><input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar conta..." /></label>
        <div className="seg" role="group" aria-label="Filtro">
          {[["ativas", "Ativas"], ["recarregaram", "Já recarregaram"], ["negativo", "Saldo negativo"], ["pausadas", "IA pausada"], ["encerradas", "Encerradas"], ["todas", "Todas"]].map(([v, n]) =>
            <button key={v} className={filtro === v ? "on" : ""} onClick={() => setFiltro(v)}>{n}</button>)}
        </div>
        <select value={plano} onChange={(e) => setPlano(e.target.value)} aria-label="Plano">
          <option value="">Todos os planos</option><option value="sem">Sem plano</option>
          {(planos.dados ?? []).map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}
        </select>
        <select value={ordem} onChange={(e) => setOrdem(e.target.value as Ordem)} aria-label="Ordenar">
          <option value="saldo">Maior saldo</option><option value="recarregado">Mais recarregado</option><option value="gasto">Mais gasto</option>
          <option value="lucro">Mais lucro</option><option value="nome">Nome</option>
        </select>
        <span className="fin-conta-n">{lista.length} de {dados.length}</span>
      </div>
      <div className="lst fin-tabela densa"><table>
        <thead><tr><th>Conta</th><th>Plano</th><th className="num">Saldo</th><th className="num">Recarregado</th><th className="num">Bônus</th>
          <th className="num">Gasto</th><th className="num">Lucro</th><th className="num">Markup</th><th>Status</th><th /></tr></thead>
        <tbody>{lista.map((c) => {
          const lucro = c.gasto_total_brl - c.custo_real_total_brl;
          return (
            <tr key={c.id_escritorio} onClick={() => setAberta(c)} style={{ cursor: "pointer" }}>
              <td><ContaComFoto nome={c.nome} foto={c.foto} />{c.recargas_pendentes > 0 && <span className="chip warn" style={{ marginLeft: 6 }}>{c.recargas_pendentes} pendente(s)</span>}</td>
              <td className="s">{c.plano ?? "—"}</td>
              <td className={`num fin-forte${!c.infinito && c.disponivel_brl < 0 ? " fin-neg" : ""}`} title={`Recargas ${reais(c.saldo_brl)} + bônus ${reais(c.bonus_brl)}`}>{c.infinito ? "∞" : reais(c.disponivel_brl)}</td>
              <td className="num" title={c.ultima_recarga_em ? `Última recarga: ${quando(c.ultima_recarga_em)}` : "Nunca recarregou"}>
                <span className={c.recarregado_brl > 0 ? "fin-recarga" : "muted"}>{reais(c.recarregado_brl)}</span>
                {c.recargas > 0 && <span className="fin-sub">{c.recargas}×</span>}</td>
              <td className="num fin-bonus">{reais(c.bonus_total_brl)}</td>
              <td className="num">{reais(c.gasto_total_brl)}</td>
              <td className="num fin-lucro">{reais(lucro)}</td>
              <td className="num">{Math.round((c.markup_efetivo - 1) * 100)}%</td>
              <td>{c.situacao !== "ativo" ? <span className="chip">encerrada</span> : c.pausado_por_saldo ? <span className="chip bad">IA pausada</span> : <span className="chip ok">ativa</span>}</td>
              <td><ChevronRight size={16} className="muted" /></td>
            </tr>
          );
        })}</tbody>
      </table></div>
      {aberta && <CarteiraDetalhe linha={aberta} planos={planos.dados ?? []} aoFechar={() => { setAberta(null); recarregar(); }} />}
    </>
  );
}

// ---------------------------------------------------------------------------- histórico de recargas (13/12)
interface RecargaHist { id: string; id_escritorio: string; escritorio: string; foto: string | null; valor_brl: number; situacao: string;
  origem: string; metodo: string | null; data: string; motivo: string | null }
const NOME_ORIGEM: Record<string, string> = { asaas: "Asaas", manual: "Lançada à mão" };

function HistoricoRecargas() {
  const { dados, erro, recarregar } = useCarregar<RecargaHist[]>("/admin/recargas/historico", [], { guardar: false });
  const { ocupado, executar } = useAcao();
  const [confirmar, modal] = useConfirmar();
  const [busca, setBusca] = useState("");
  const [situacao, setSituacao] = useState("");
  const [origem, setOrigem] = useState("");
  const [dias, setDias] = useState("0");
  const lista = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const desde = Number(dias) ? Date.now() - Number(dias) * 86400000 : 0;
    return (dados ?? []).filter((r) => (!termo || r.escritorio.toLowerCase().includes(termo)) && (!situacao || r.situacao === situacao)
      && (!origem || r.origem === origem) && (!desde || new Date(r.data).getTime() >= desde));
  }, [dados, busca, situacao, origem, dias]);
  if (!dados) return <Carregando erro={erro} />;
  const pagas = lista.filter((r) => r.situacao === "paga");
  const pendentes = lista.filter((r) => r.situacao === "pendente");
  const confirmarPagamento = async (r: RecargaHist) => {
    if (!await confirmar({ titulo: "Confirmar pagamento", texto: `Creditar ${reais(r.valor_brl)} para ${r.escritorio}? Confira se o valor caiu na conta.`, confirmar: "Confirmar e creditar" })) return;
    executar(async () => { await enviar(`/admin/recargas/${r.id}/confirmar`, {}); recarregar(); }, "Recarga creditada.");
  };
  const origens = [...new Set(dados.map((r) => r.origem))];
  return (
    <>
      {modal}
      <div className="fin-kpis fin-kpis-3">
        <Kpi icone={<TrendingUp size={16} />} cor="#0ea5e9" rotulo="Recebido em recargas" valor={reais(pagas.reduce((t, r) => t + r.valor_brl, 0))} sub={`${pagas.length} paga(s) no filtro`} />
        <Kpi icone={<Wallet size={16} />} cor="#f59e0b" rotulo="Aguardando pagamento" valor={reais(pendentes.reduce((t, r) => t + r.valor_brl, 0))} sub={`${pendentes.length} pedido(s)`} />
        <Kpi icone={<Building2 size={16} />} cor="#16a34a" rotulo="Contas que recarregaram" valor={String(new Set(pagas.map((r) => r.id_escritorio)).size)} sub="bônus não entra aqui" />
      </div>
      <div className="fin-filtros">
        <label className="fin-busca"><Search size={15} /><input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar conta..." /></label>
        <div className="seg" role="group" aria-label="Situação">
          {[["", "Todas"], ["paga", "Pagas"], ["pendente", "Pendentes"], ["cancelada", "Canceladas"]].map(([v, n]) =>
            <button key={v} className={situacao === v ? "on" : ""} onClick={() => setSituacao(v)}>{n}</button>)}
        </div>
        <div className="seg" role="group" aria-label="Período">
          {[["7", "7 dias"], ["30", "30 dias"], ["90", "90 dias"], ["0", "Tudo"]].map(([v, n]) =>
            <button key={v} className={dias === v ? "on" : ""} onClick={() => setDias(v)}>{n}</button>)}
        </div>
        <select value={origem} onChange={(e) => setOrigem(e.target.value)} aria-label="Origem">
          <option value="">Todas as origens</option>{origens.map((o) => <option key={o} value={o}>{NOME_ORIGEM[o] ?? o}</option>)}
        </select>
        <span className="fin-conta-n">{lista.length} recarga(s)</span>
      </div>
      {lista.length === 0 ? <div className="panel"><Vazio icone={<Wallet />}>Nenhuma recarga com esse filtro.<br />
        <span className="muted" style={{ fontSize: 12 }}>Os escritórios recarregam em Créditos (Pix, cartão ou boleto pelo Asaas). Bônus do plano não é recarga.</span></Vazio></div> : (
        <div className="lst fin-tabela densa"><table>
          <thead><tr><th>Data</th><th>Conta</th><th>Método</th><th className="num">Valor</th><th>Status</th><th>Origem</th><th /></tr></thead>
          <tbody>{lista.map((r) => (
            <tr key={r.id}>
              <td className="s num">{quando(r.data)}</td>
              <td><ContaComFoto nome={r.escritorio} foto={r.foto} /></td>
              <td className="s">{(r.metodo ?? "—").toUpperCase()}</td>
              <td className="num fin-forte">{reais(r.valor_brl)}</td>
              <td><span className={`chip ${r.situacao === "paga" ? "ok" : r.situacao === "pendente" ? "warn" : ""}`}>{r.situacao}</span></td>
              <td className="s" title={r.motivo ?? ""}>{NOME_ORIGEM[r.origem] ?? r.origem}</td>
              {/* "Pedir recarga" (gateway manual) também espera confirmação; o crédito lançado à mão já nasce pago. */}
              <td style={{ whiteSpace: "nowrap" }}>{r.situacao === "pendente" && <>
                <button className="btn sm pri" disabled={ocupado} onClick={() => confirmarPagamento(r)}><Check />Confirmar</button>{" "}
                <button className="btn sm" disabled={ocupado} onClick={() => executar(async () => { await enviar(`/admin/recargas/${r.id}/cancelar`, {}); recarregar(); }, "Recarga cancelada.")}><X />Cancelar</button>
              </>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------- faturamento pelos planos (13/12)
interface DadosFaturamento { mrr_brl: number; arr_brl: number; sem_plano: number; sob_proposta: number; recargas_mes_brl: number; consumo_mes_brl: number;
  custo_real_mes_brl: number; por_plano: { plano: string; selo: string | null; contas: number; mensal_brl: number; sob_proposta: boolean; total_brl: number }[];
  contas: { id_escritorio: string; nome: string; foto: string | null; plano: string | null; selo: string | null; mensal_brl: number; sob_proposta: boolean;
    recargas_mes_brl: number; consumo_mes_brl: number; custo_real_mes_brl: number }[] }

function Faturamento() {
  const { dados, erro } = useCarregar<DadosFaturamento>("/admin/faturamento", [], { guardar: false });
  const [busca, setBusca] = useState("");
  const [plano, setPlano] = useState("");
  const lista = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return (dados?.contas ?? []).filter((c) => (!termo || c.nome.toLowerCase().includes(termo)) && (!plano || (c.plano ?? "Sem plano") === plano));
  }, [dados, busca, plano]);
  if (!dados) return <Carregando erro={erro} />;
  const maior = Math.max(1, ...dados.por_plano.map((p) => p.total_brl));
  return (
    <>
      <div className="fin-kpis">
        <Kpi icone={<TrendingUp size={16} />} cor="#16a34a" rotulo="Faturamento mensal (planos)" valor={reais(dados.mrr_brl)} sub="contas ativas × preço do plano" />
        <Kpi icone={<TrendingUp size={16} />} cor="#0ea5e9" rotulo="Projeção em 12 meses" valor={reais(dados.arr_brl)} sub="mensal × 12" />
        <Kpi icone={<Wallet size={16} />} cor="#8b5cf6" rotulo="Recargas no mês" valor={reais(dados.recargas_mes_brl)} sub="crédito de IA pago" />
        <Kpi icone={<BadgeDollarSign size={16} />} cor="#0a8f35" rotulo="Lucro da IA no mês" valor={reais(dados.consumo_mes_brl - dados.custo_real_mes_brl)} sub={`cobrado ${reais(dados.consumo_mes_brl)}`} />
        <Kpi icone={<Building2 size={16} />} cor="#f59e0b" rotulo="Sem plano" valor={String(dados.sem_plano)} sub="contas ativas sem plano escolhido" />
        <Kpi icone={<Building2 size={16} />} cor="#64748b" rotulo="Sob proposta" valor={String(dados.sob_proposta)} sub="Diamante (fora da soma)" />
      </div>
      <div className="panel fin-planos">
        <div className="fin-planos-tit">Faturamento por plano</div>
        {dados.por_plano.map((p) => (
          <button key={p.plano} className={`fin-plano-linha${plano === p.plano ? " on" : ""}`} onClick={() => setPlano(plano === p.plano ? "" : p.plano)}>
            <span className="fin-plano-nome">{p.selo ?? "📦"} {p.plano}</span>
            <span className="fin-plano-qtd">{p.contas} {p.contas === 1 ? "conta" : "contas"}{!p.sob_proposta && p.mensal_brl ? ` × ${reais(p.mensal_brl)}` : ""}</span>
            <span className="fin-plano-trilho"><i style={{ width: `${(p.total_brl / maior) * 100}%` }} /></span>
            <b>{p.sob_proposta ? "Sob proposta" : reais(p.total_brl)}</b>
          </button>
        ))}
      </div>
      <div className="fin-filtros">
        <label className="fin-busca"><Search size={15} /><input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar conta..." /></label>
        <select value={plano} onChange={(e) => setPlano(e.target.value)} aria-label="Plano">
          <option value="">Todos os planos</option>{dados.por_plano.map((p) => <option key={p.plano} value={p.plano}>{p.plano}</option>)}
        </select>
        <span className="fin-conta-n">{lista.length} conta(s)</span>
      </div>
      <div className="lst fin-tabela densa"><table>
        <thead><tr><th>Conta</th><th>Plano</th><th className="num">Mensalidade</th><th className="num">Recargas no mês</th><th className="num">IA cobrada no mês</th><th className="num">Custo real</th></tr></thead>
        <tbody>{lista.map((c) => (
          <tr key={c.id_escritorio}>
            <td><ContaComFoto nome={c.nome} foto={c.foto} /></td>
            <td>{c.plano ? `${c.selo ?? ""} ${c.plano}` : <span className="chip warn">sem plano</span>}</td>
            <td className="num fin-forte">{c.sob_proposta ? "Sob proposta" : reais(c.mensal_brl)}</td>
            <td className="num">{reais(c.recargas_mes_brl)}</td>
            <td className="num">{reais(c.consumo_mes_brl)}</td>
            <td className="num muted">{reais(c.custo_real_mes_brl)}</td>
          </tr>
        ))}</tbody>
      </table></div>
    </>
  );
}

function CarteiraDetalhe({ linha, planos, aoFechar }: { linha: LinhaCarteira; planos: Plano[]; aoFechar: () => void }) {
  const detalhe = useCarregar<any>(`/admin/carteiras/${linha.id_escritorio}`);
  const { ocupado, executar } = useAcao();
  const [confirmar, modalConfirmar] = useConfirmar();
  const [tipo, setTipo] = useState("bonus_manual");
  const [valor, setValor] = useState("");
  const [motivo, setMotivo] = useState("");
  const [plano, setPlano] = useState(linha.id_plano ?? "");
  const [markup, setMarkup] = useState(linha.markup ? String(Math.round((linha.markup - 1) * 10000) / 100) : "");
  const d = detalhe.dados;
  const lancar = () => executar(async () => {
    await enviar(`/admin/carteiras/${linha.id_escritorio}/lancamentos`, { tipo, valor_brl: valorEmReais(valor), motivo: motivo.trim() });
    setValor(""); setMotivo(""); detalhe.recarregar();
  }, "Lançado no livro.");
  const alterar = (corpo: Record<string, unknown>, aviso: string) => executar(async () => {
    await enviar(`/admin/carteiras/${linha.id_escritorio}`, corpo, "PATCH"); detalhe.recarregar();
  }, aviso);
  const ligarPrePago = async () => {
    const negativo = (d?.saldo_brl ?? 0) < 0;
    const perdoar = negativo && await confirmar({ titulo: "Saldo negativo do período só registrar",
      texto: `O escritório consumiu ${reais(-(d?.saldo_brl ?? 0))} sem cobrança. Perdoar (ajuste no livro) antes de ligar o pré-pago?`,
      confirmar: "Perdoar e ligar", cancelar: "Ligar sem perdoar" });
    alterar({ modo: "pre_pago", perdoar_negativo: perdoar }, "Pré-pago ligado.");
  };
  return (
    <Modal titulo={`Carteira · ${linha.nome}`} aoFechar={aoFechar} largura={900}
      rodape={<><span className="sp" /><button className="btn" onClick={aoFechar}>Fechar</button></>}>
      {modalConfirmar}
      {!d ? <Carregando erro={detalhe.erro} /> : (
        <div className="stack">
          {Math.abs(d.conferencia?.diferenca ?? 0) > 0.000001 && <Alerta tipo="bad">Carteira diferente da soma do livro: {d.conferencia.diferenca}</Alerta>}
          <div className="grid2 g-resumo">
            <div><span className="lbl">Disponível</span><b>{d.infinito ? "∞ (saldo infinito)" : reais(d.disponivel_brl)}</b></div>
            <div><span className="lbl">Saldo</span><b>{reais(d.saldo_brl)}</b></div>
            <div><span className="lbl">Bônus do mês</span><b>{reais(d.bonus_brl)}</b> <span className="ajuda">de {reais(d.bonus_do_mes_brl)}</span></div>
            <div><span className="lbl">Modo</span><b>{d.modo === "pre_pago" ? "pré-pago" : "só registrar"}</b>{d.pausado_por_saldo && <span className="chip bad" style={{ marginLeft: 6 }}>pausada</span>}</div>
          </div>
          <Painel titulo="Plano, modo e markup">
            <div className="form">
              <div className="grid2">
                <label className="field"><span className="lbl">Plano</span>
                  <div style={{ display: "flex", gap: 8 }}>
                    <select value={plano} onChange={(e) => setPlano(e.target.value)}>
                      <option value="">Sem plano</option>
                      {planos.filter((p) => p.ativo || p.id === plano).map((p) => <option key={p.id} value={p.id}>{p.nome} · {reais(p.preco_mensal_brl)} · bônus {reais(p.bonus_mensal_brl)}</option>)}
                    </select>
                    <button className="btn" disabled={ocupado || plano === (d.id_plano ?? "")} onClick={() => alterar(plano ? { id_plano: plano } : { tirar_plano: true }, "Plano salvo.")}><Save />Salvar</button>
                  </div>
                  <span className="ajuda">Ao escolher um plano, o bônus do mês entra na hora (se ainda não entrou neste mês).</span>
                </label>
                <label className="field"><span className="lbl">Markup só deste escritório (% sobre o custo)</span>
                  <div style={{ display: "flex", gap: 8 }}>
                    <input inputMode="decimal" value={markup} onChange={(e) => setMarkup(e.target.value)} placeholder="vazio = markup global" />
                    <button className="btn" disabled={ocupado} onClick={() => alterar(markup.trim() ? { markup_percentual: Number(markup.replace(",", ".")) } : { usar_markup_global: true }, "Markup salvo.")}><Save />Salvar</button>
                  </div>
                </label>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                {d.modo !== "pre_pago"
                  ? <button className="btn pri" disabled={ocupado} onClick={ligarPrePago}>Ligar pré-pago (pausa sem saldo)</button>
                  : <button className="btn" disabled={ocupado} onClick={() => alterar({ modo: "so_registrar" }, "Voltou para só registrar.")}>Voltar para só registrar</button>}
              </div>
            </div>
          </Painel>
          <Painel titulo="Lançar crédito, bônus ou ajuste">
            <div className="form">
              <div className="grid2 g-lancar">
                <select className="inp" value={tipo} onChange={(e) => setTipo(e.target.value)} aria-label="Tipo">
                  <option value="bonus_manual">Bônus LawChat</option><option value="recarga">Crédito de recarga (pago por fora)</option><option value="ajuste">Ajuste (+ ou −)</option>
                </select>
                <input className="inp" inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} placeholder="Valor em R$" aria-label="Valor" />
                <input className="inp" value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Motivo (obrigatório)" aria-label="Motivo" />
                <button className="btn pri" disabled={ocupado || !valorEmReais(valor) || motivo.trim().length < 3} onClick={lancar}><Plus />Lançar</button>
              </div>
              <span className="ajuda">Bônus LawChat e crédito entram no saldo e não expiram. O bônus do plano é mensal e fica separado.</span>
            </div>
          </Painel>
          <Painel titulo="Livro (extrato completo)"><Extrato movimentos={d.extrato as Movimento[]} admin /></Painel>
        </div>
      )}
    </Modal>
  );
}

// ---------------------------------------------------------------------------- recargas
function Recargas() {
  const [situacao, setSituacao] = useState("pendente");
  const { dados, erro, recarregar } = useCarregar<RecargaAdmin[]>(`/admin/recargas${situacao ? `?situacao=${situacao}` : ""}`, [situacao]);
  const { ocupado, executar } = useAcao();
  const [confirmar, modal] = useConfirmar();
  const confirmarPagamento = async (r: RecargaAdmin) => {
    if (!await confirmar({ titulo: "Confirmar pagamento", texto: `Creditar ${reais(r.valor_brl)} para ${r.escritorio}? Confira se o valor caiu na conta.`, confirmar: "Confirmar e creditar" })) return;
    executar(async () => { await enviar(`/admin/recargas/${r.id}/confirmar`, {}); recarregar(); }, "Recarga creditada.");
  };
  return (
    <>
      {modal}
      <Painel titulo={<>Pedidos de recarga{dados ? <span className="muted" style={{ fontWeight: 400 }}> · {dados.length}</span> : null}</>}
        acoes={<div className="seg" role="radiogroup" aria-label="Situação">
          {[["pendente", "Pendentes"], ["paga", "Pagas"], ["", "Todas"]].map(([v, n]) => <button key={v} role="radio" aria-checked={situacao === v} className={situacao === v ? "on" : ""} onClick={() => setSituacao(v)}>{n}</button>)}
        </div>}>
      {!dados ? <Carregando erro={erro} /> : dados.length === 0 ? (
        <Vazio icone={<Wallet />}>{situacao === "pendente" ? "Nenhum pedido esperando pagamento." : situacao === "paga" ? "Nenhuma recarga paga ainda." : "Nenhuma recarga ainda."}
          <br /><span className="muted" style={{ fontSize: 12 }}>Os escritórios pedem recarga em Créditos › Pedir recarga.</span></Vazio>
      ) : (
        <div className="lst"><table>
          <thead><tr><th>Pedido em</th><th>Escritório</th><th className="num">Valor</th><th>Situação</th><th>Gateway</th><th>Quem pediu</th><th>Obs.</th><th /></tr></thead>
          <tbody>{dados.map((r) => (
            <tr key={r.id}>
              <td className="s num">{quando(r.criado_em)}</td><td>{r.escritorio}</td><td className="num">{reais(r.valor_brl)}</td>
              <td><span className={`chip ${r.situacao === "paga" ? "ok" : r.situacao === "pendente" ? "warn" : ""}`}>{r.situacao}</span>{r.confirmada_por && <span className="ajuda"> · {r.confirmada_por}</span>}</td>
              <td>{r.gateway}</td><td>{r.pedido_por ?? "—"}</td><td className="s">{r.observacao ?? ""}</td>
              <td style={{ whiteSpace: "nowrap" }}>{r.situacao === "pendente" && <>
                <button className="btn pri" disabled={ocupado} onClick={() => confirmarPagamento(r)}><Check />Confirmar pagamento</button>{" "}
                <button className="btn" disabled={ocupado} onClick={() => executar(async () => { await enviar(`/admin/recargas/${r.id}/cancelar`, {}); recarregar(); }, "Recarga cancelada.")}><X />Cancelar</button>
              </>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      </Painel>
    </>
  );
}

// ---------------------------------------------------------------------------- planos
function Planos() {
  const { dados, erro, recarregar } = useCarregar<Plano[]>("/admin/planos");
  const [editar, setEditar] = useState<Partial<Plano> | null>(null);
  return (
    <>
      <div style={{ marginBottom: 12 }}><button className="btn pri" onClick={() => setEditar({ codigo: "", nome: "", preco_mensal_brl: 0, bonus_mensal_brl: 0, bonus_acumula: false, ativo: true, ordem: 0 })}><Plus />Novo plano</button></div>
      {!dados ? <Carregando erro={erro} /> : dados.length === 0 ? <div className="panel"><Vazio>Nenhum plano. Crie o primeiro.</Vazio></div> : (
        <div className="lst"><table>
          <thead><tr><th>Plano</th><th className="num">Preço mensal</th><th className="num">Bônus mensal</th><th>Sobra do bônus</th><th className="num">Escritórios</th><th>Situação</th><th /></tr></thead>
          <tbody>{dados.map((p) => (
            <tr key={p.id}><td>{p.nome} <span className="ajuda">{p.codigo}</span></td><td className="num">{reais(p.preco_mensal_brl)}</td><td className="num">{reais(p.bonus_mensal_brl)}</td>
              <td>{p.bonus_acumula ? "acumula" : "expira no fim do mês"}</td><td className="num">{p.escritorios}</td>
              <td><span className={`chip ${p.ativo ? "ok" : ""}`}>{p.ativo ? "ativo" : "inativo"}</span></td>
              <td><button className="btn" onClick={() => setEditar(p)}>Editar</button></td></tr>
          ))}</tbody>
        </table></div>
      )}
      {editar && <EditarPlano plano={editar} aoFechar={() => { setEditar(null); recarregar(); }} />}
    </>
  );
}

function EditarPlano({ plano, aoFechar }: { plano: Partial<Plano>; aoFechar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [p, setP] = useState<Partial<Plano>>(plano);
  const novo = !plano.id;
  const salvar = () => executar(async () => {
    const corpo = { nome: p.nome, descricao: p.descricao ?? null, preco_mensal_brl: Number(p.preco_mensal_brl), bonus_mensal_brl: Number(p.bonus_mensal_brl),
      bonus_acumula: Boolean(p.bonus_acumula), ativo: Boolean(p.ativo), ordem: Number(p.ordem ?? 0) };
    if (novo) await enviar("/admin/planos", { ...corpo, codigo: p.codigo });
    else await enviar(`/admin/planos/${plano.id}`, corpo, "PATCH");
    aoFechar();
  }, "Plano salvo.");
  return (
    <Modal titulo={novo ? "Novo plano" : `Plano ${plano.nome}`} aoFechar={aoFechar}
      texto="O bônus mensal é renovado todo mês. Mudança de bônus vale a partir do próximo mês."
      rodape={<><span className="sp" /><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado || !p.nome || (novo && !p.codigo)} onClick={salvar}><Save />Salvar</button></>}>
      <div className="form">
        <div className="grid2">
          <label className="field"><span className="lbl">Código</span><input value={p.codigo ?? ""} disabled={!novo} onChange={(e) => setP({ ...p, codigo: e.target.value.toLowerCase() })} placeholder="basico" /></label>
          <label className="field"><span className="lbl">Nome</span><input value={p.nome ?? ""} onChange={(e) => setP({ ...p, nome: e.target.value })} /></label>
          <label className="field"><span className="lbl">Preço mensal (R$)</span><input inputMode="decimal" value={String(p.preco_mensal_brl ?? 0)} onChange={(e) => setP({ ...p, preco_mensal_brl: Number(e.target.value.replace(",", ".")) || 0 })} /></label>
          <label className="field"><span className="lbl">Bônus mensal de IA (R$)</span><input inputMode="decimal" value={String(p.bonus_mensal_brl ?? 0)} onChange={(e) => setP({ ...p, bonus_mensal_brl: Number(e.target.value.replace(",", ".")) || 0 })} /></label>
        </div>
        <label className="field"><span className="lbl">Descrição</span><input value={p.descricao ?? ""} onChange={(e) => setP({ ...p, descricao: e.target.value })} /></label>
        <label style={{ display: "flex", gap: 8, alignItems: "center" }}><input type="checkbox" checked={Boolean(p.bonus_acumula)} onChange={(e) => setP({ ...p, bonus_acumula: e.target.checked })} />O bônus que sobra passa para o mês seguinte (acumula)</label>
        <label style={{ display: "flex", gap: 8, alignItems: "center" }}><input type="checkbox" checked={Boolean(p.ativo)} onChange={(e) => setP({ ...p, ativo: e.target.checked })} />Ativo (pode ser escolhido)</label>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------- cotação e markup
function Cotacao() {
  const { dados, erro, recarregar } = useCarregar<Config>("/admin/cobranca/config");
  const { ocupado, executar } = useAcao();
  const [cotacao, setCotacao] = useState("");
  const [percentual, setPercentual] = useState("");
  const [motivo, setMotivo] = useState("");
  if (!dados) return <Carregando erro={erro} />;
  const v = dados.vigente;
  const c = Number((cotacao || String(v.cotacao_usd_brl)).replace(",", "."));
  const m = 1 + Number((percentual || String(v.markup_percentual)).replace(",", ".")) / 100;
  return (
    <div className="stack">
      <Painel titulo="Valendo agora">
        <p>R$ {v.cotacao_usd_brl.toFixed(4)} por US$ · markup {v.markup.toFixed(4)}x ({v.markup_percentual}% sobre o custo){v.vigente_desde && <span className="ajuda"> · desde {quando(v.vigente_desde)}</span>}</p>
        <p className="ajuda">Exemplo: uma chamada de US$ 0,0100 custa R$ {(0.01 * v.cotacao_usd_brl).toFixed(4)} e é cobrada R$ {(0.01 * v.cotacao_usd_brl * v.markup).toFixed(4)}.</p>
      </Painel>
      <Painel titulo="Mudar">
        <div className="form">
          <div className="grid2 g-cotacao">
            <label className="field"><span className="lbl">Cotação (R$ por US$)</span><input inputMode="decimal" value={cotacao} placeholder={String(v.cotacao_usd_brl)} onChange={(e) => setCotacao(e.target.value)} /></label>
            <label className="field"><span className="lbl">Markup (% sobre o custo)</span><input inputMode="decimal" value={percentual} placeholder={String(v.markup_percentual)} onChange={(e) => setPercentual(e.target.value)} /></label>
            <label className="field"><span className="lbl">Motivo</span><input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: dólar subiu" /></label>
          </div>
          <span className="ajuda">Prévia: US$ 0,0100 → R$ {(0.01 * c).toFixed(4)} de custo → R$ {(0.01 * c * m).toFixed(4)} cobrado. Vale para as chamadas de agora em diante; as já gravadas guardam a cotação e o markup delas.</span>
          <button className="btn pri" style={{ alignSelf: "flex-start" }} disabled={ocupado || !(c > 0) || !(m > 0)}
            onClick={() => executar(async () => { await enviar("/admin/cobranca/config", { cotacao_usd_brl: c, markup_percentual: Number((percentual || String(v.markup_percentual)).replace(",", ".")), motivo: motivo || null }); setCotacao(""); setPercentual(""); setMotivo(""); recarregar(); }, "Cotação e markup salvos.")}><Save />Salvar</button>
        </div>
      </Painel>
      <Painel titulo="Histórico">
        <div className="lst"><table>
          <thead><tr><th>Desde</th><th className="num">Cotação</th><th className="num">Markup</th><th>Motivo</th><th>Quem</th></tr></thead>
          <tbody>{dados.historico.map((h) => <tr key={h.id}><td className="s num">{quando(h.vigente_desde)}</td><td className="num">{h.cotacao_usd_brl.toFixed(4)}</td><td className="num">{h.markup.toFixed(4)}x</td><td>{h.motivo ?? ""}</td><td>{h.usuario ?? "sistema"}</td></tr>)}</tbody>
        </table></div>
      </Painel>
    </div>
  );
}

// ---------------------------------------------------------------------------- consumo e margem
function ConsumoMargem() {
  const [dias, setDias] = useState(30);
  const { dados, erro } = useCarregar<ConsumoAdmin>(`/admin/cobranca/consumo?dias=${dias}`, [dias]);
  return (
    <div className="stack">
      <div className="seg" role="radiogroup" aria-label="Período">
        {[7, 30, 90].map((d) => <button key={d} role="radio" aria-checked={dias === d} className={dias === d ? "on" : ""} onClick={() => setDias(d)}>{d} dias</button>)}
      </div>
      {!dados ? <Carregando erro={erro} /> : <>
        {erro && <Alerta tipo="bad">Não deu para ler os {dias} dias ({erro}). Os números abaixo são de {dados.dias} dias.</Alerta>}
        {dados.chamadas_sem_preco > 0 && <Alerta tipo="warn">{dados.chamadas_sem_preco} chamada(s) com tokens e custo zero: modelo fora da tabela de preços (app/modelo.py). Essas não foram cobradas.</Alerta>}
        <Painel titulo={`Total em ${dados.dias} dias`}>
          <p>Custo real {usd(dados.total.custo_usd)} = {reais(dados.total.custo_brl_real)} · cobrado {reais(dados.total.cobrado_brl)} · margem <b>{reais(dados.total.margem_brl)}</b></p>
        </Painel>
        <Painel titulo="Por escritório"><TabelaSoma linhas={dados.por_escritorio.map((l) => ({ ...l, rotulo: l.nome }))} /></Painel>
        {dados.por_funcao && <Painel titulo="Por função (atendimento, follow-up, Law IA · Analista de conversa…)">
          <TabelaSoma linhas={dados.por_funcao.map((l) => ({ ...l, rotulo: l.nome }))} /></Painel>}
        <Painel titulo="Por modelo"><TabelaSoma linhas={dados.por_modelo.map((l) => ({ ...l, rotulo: l.modelo + (l.sem_preco ? ` (${l.sem_preco} sem preço)` : "") }))} /></Painel>
      </>}
    </div>
  );
}

function TabelaSoma({ linhas }: { linhas: (Soma & { rotulo: string })[] }) {
  if (linhas.length === 0) return <Vazio>Sem consumo no período.</Vazio>;
  return (
    <div className="lst"><table>
      <thead><tr><th /><th className="num">Chamadas</th><th className="num">Tokens</th><th className="num">Custo US$</th><th className="num">Custo R$</th><th className="num">Cobrado</th><th className="num">Margem</th></tr></thead>
      <tbody>{linhas.map((l) => (
        <tr key={l.rotulo}><td>{l.rotulo}</td><td className="num">{l.chamadas}</td><td className="num">{(l.tokens ?? 0).toLocaleString("pt-BR")}</td><td className="num">{usd(l.custo_usd)}</td>
          <td className="num">{reais(l.custo_brl_real)}</td><td className="num">{reais(l.cobrado_brl)}</td><td className="num">{reais(l.margem_brl)}</td></tr>
      ))}</tbody>
    </table></div>
  );
}
