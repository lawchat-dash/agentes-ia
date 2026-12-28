import fotoLawChat from "@/assets/lawchat-perfil.jpg";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Bot, Building2, Check, CheckCircle2, ChevronDown, Clock, Copy, ExternalLink, KeyRound, Mail, Power, PowerOff, RefreshCw, Search, Send, ShieldCheck, XCircle } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { enviar, quando as quandoCurto } from "../api";
import { Alerta, Carregando, Modal, Situacao, Vazio, useAcao, useCarregar } from "../componentes/ui";
import { useSessao } from "../sessao";
import { useCelular } from "@/lib/celular";
import { BuscaCelular, Filtros, Segmentos } from "../componentes/celular/Filtros";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import "./adminContas.css";
import "./contaDetalhe.css";
import { reais, valorEmReais } from "./Carteira";

/** GET /api/admin/escritorios/primeiros-passos: os 7 primeiros passos de cada conta (app/gestao/primeiros_passos.py). */
interface Progresso { feitos: number; total: number; completo: boolean; faltam: string[] }

/** GET /api/admin/carteiras: uma linha por escritório (resumo da carteira e das recargas). */
interface ResumoCarteira { id_escritorio: string; id_plano: string | null; saldo_brl?: number; disponivel_brl?: number; bonus_brl?: number; pausado_por_saldo?: boolean; recarregado_brl?: number; recargas?: number; ultima_recarga_em?: string | null;
  infinito?: boolean; bonus_total_brl?: number; gasto_total_brl?: number; custo_real_total_brl?: number; markup_efetivo?: number; situacao?: string }
interface ContaEmpresa { criada_em?: string | null; nome?: string | null; razao_social?: string | null; documento?: string | null; documento_formatado?: string | null;
  tipo_pessoa?: string | null; administrador?: string | null; email_contato?: string | null; telefone?: string | null; ativa?: boolean; foto?: string | null;
  endereco?: { city?: string; state?: string } }
interface Linha { id: string; nome: string; situacao: string; ia_desligada: boolean; id_conta_helena: string | null; criado_em: string; agentes: number; agentes_ativos: number; erros_abertos: number; helena: string | null; id_responsavel: string | null; responsavel: string | null;
  gasto_mes_usd: number; limite_consumo: Limite | null; onboarding?: Onboarding | null; sincronizado_em?: string | null;
  conta_helena?: ContaEmpresa | null; sync_helena?: { situacao?: string; erro?: string | null } | null;
  conta_lawchat?: boolean; agente_habilitado?: boolean; webhook?: "synced" | "pending" | "error";
  /** 21/12: desabilitada pelo botão (cliente cancelado); o histórico continua. */
  desabilitada?: { em?: string; por?: string; motivo?: string } | null }
interface PassoOnboarding { codigo: string; titulo: string; situacao: string; detalhe: string; em?: string }
interface Onboarding { passos?: PassoOnboarding[]; concluido_em?: string | null; atualizado_em?: string }
/** Painel da conta como o conferir devolve: `padrao` = tem as 6 etapas fixas; `sugestao` = etapas ligadas por tipo. */
interface PainelDaConta { id: string; titulo: string; colunas: number; padrao?: boolean; etapas?: { id: string; titulo: string }[];
  sugestao?: Record<string, string> }
/** Usuários da conta na LawChat → logins do painel (app/gestao/usuarios_helena.py). */
interface ResultadoUsuarios { criados: number; atualizados: number; desativados: number; ignorados?: number; total: number;
  simulacao?: boolean; aviso?: string | null; texto?: string }
interface ResultadoOnboarding extends Onboarding { completo?: boolean; paineis?: PainelDaConta[]; painel_sugerido?: string;
  usuarios?: ResultadoUsuarios;
  painel_crm?: { criar_ligado: boolean; falta_configurar: string[] };
  sincronizado_em?: string | null; obrigatorios?: string[]; dados_helena?: DadosHelena; etapas_por_tipo?: Record<string, string> }
interface DadosHelena { conta?: { razao_social?: string | null; documento?: string | null; documento_formatado?: string | null; tipo_documento?: string | null;
  endereco?: { city?: string; state?: string }; recursos?: { includedAgents?: number; includedSessions?: number } };
  ids?: { id_painel?: string; etapas_por_tipo?: Record<string, string>; id_departamento?: string; id_assinatura?: string; etiquetas?: Record<string, string> } }
interface Sincronizacao { sincronizado_em: string | null; tipos: Record<string, { total: number; novos: number; sumiram: number }>; erros: Record<string, string>;
  usuarios?: ResultadoUsuarios | null }
/** "X criados, Y atualizados, Z desativados" (o mesmo texto do servidor). */
function textoUsuarios(u: ResultadoUsuarios): string {
  return `${u.criados} criados, ${u.atualizados} atualizados, ${u.desativados} desativados`
    + (u.ignorados ? `, ${u.ignorados} da equipe LawChat sem mudança` : "");
}
interface ResultadoSync { total: number; criadas: number; atualizadas: number; com_erro: number; erros: { nome?: string | null; id_conta_helena?: string | null; erro: string }[] }
interface ResultadoHabilitar { habilitado: boolean; passos: PassoOnboarding[] }
// O que trava o onboarding DA CONTA (o servidor devolve a mesma lista em `obrigatorios`; esta é a reserva).
const OBRIGATORIOS = ["token", "webhook", "etiquetas", "painel"];
// Só informação: o primeiro produto é da ativação do agente e não prende o Avançar nem o Habilitado.
const INFORMATIVOS = ["produto"];
// Números e ZapSign são da ativação do agente (lá o sistema sincroniza com a LawChat). O painel do CRM fica AQUI:
// a ativação não cria nem escolhe painel, só usa o escolhido (app/gestao/ativacao.py, passo "crm").
const FORA_DA_INTEGRACAO = ["canais", "zapsign"];
const NOME_ETAPA: Record<string, string> = { SDR: "SDR", COMERCIAL: "Comercial", ANALISE_MANUAL: "Análise Manual", CONTRATO: "Contrato em Elaboração",
  AGUARDANDO_ASSINATURA: "Aguardando Assinatura", CONTRATO_ASSINADO: "Contrato Assinado", DESQUALIFICADO: "Desqualificado" };
const PASSO_OK = (p?: { situacao: string }) => p?.situacao === "ok" || p?.situacao === "feito";
/** Painel sugerido: o "🤖 CRM COMERCIAL IA" (ou outro com "Comercial IA" no nome), quando existe na conta. */
function painelSugerido(paineis: { id: string; titulo: string; padrao?: boolean }[]): string {
  const padrao = paineis.filter((x) => x.padrao);
  if (padrao.length === 1) return padrao[0].id;                 // o único com as 6 etapas fixas
  if (padrao.length > 1) return "";                             // mais de um: o admin escolhe
  const chave = (t: string) => String(t ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  return (paineis.find((x) => chave(x.titulo).includes("crm comercial ia")) ?? paineis.find((x) => chave(x.titulo).includes("comercial ia")))?.id ?? "";
}
const TIPOS_ETAPA = ["SDR", "COMERCIAL", "ANALISE_MANUAL", "CONTRATO", "AGUARDANDO_ASSINATURA", "CONTRATO_ASSINADO", "DESQUALIFICADO"];
const NOME_TIPO: Record<string, string> = { canal: "números", painel: "painéis", coluna: "colunas", etiqueta: "etiquetas", equipe: "equipes", usuario: "usuários",
  usuarios_painel: "usuários do painel" };
const SITUACAO_PASSO: Record<string, [string, string]> = {
  ok: ["ok", "ok"], feito: ["ok", "feito agora"], aviso: ["aviso", "atenção"], erro: ["erro", "com erro"],
  pendente: ["pendente", "pendente"], pulado: ["desligada", "não se aplica"],
};
const quando = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "nunca");
interface Limite { mensal_usd: number | null; ao_estourar: "pausar" | "so_avisar"; avisar_em: number[]; }

/** O dono vende a LawChat com a marca LawChat: textos do servidor mostrados nesta tela trocam o nome. */
function marca(texto?: unknown): string {
  // Texto do servidor pode vir em outro formato (lista, objeto): vira texto em vez de derrubar a tela.
  const t = typeof texto === "string" ? texto : texto == null ? "" : typeof texto === "object" ? JSON.stringify(texto) : String(texto);
  return t.replace(/A LawChat/g, "O LawChat").replace(/a LawChat/g, "o LawChat").replace(/da LawChat/g, "do LawChat")
    .replace(/na LawChat/g, "no LawChat").replace(/LawChat/g, "LawChat");
}

/** "há quanto tempo", como a coluna Última sync do painel antigo. */
function haQuanto(iso?: string | null): string {
  if (!iso) return "nunca";
  const minutos = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutos < 1) return "agora";
  if (minutos < 60) return `${minutos}m`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24) return `${horas}h`;
  return new Date(iso).toLocaleDateString("pt-BR");
}

const SITUACAO_CONTA: Record<string, [string, string]> = { ativo: ["ok", "ativo"], suspenso: ["warn", "suspenso"], encerrado: ["", "cancelada"] };   // 12/12: encerrada = cancelada na LawChat (sincronização)
const situacaoDa = (l: Linha): [string, string] => (l.situacao === "encerrado" && l.desabilitada ? ["bad", "desabilitada"] : SITUACAO_CONTA[l.situacao] ?? ["", l.situacao]);
const WEBHOOK: Record<string, [string, string]> = { synced: ["ok", "synced"], pending: ["warn", "pending"], error: ["bad", "error"] };
type FiltroAgente = "todos" | "habilitado" | "desativado";
/** 16/12 (dono): a lista abre só com as contas ativas; "desativadas" = suspensas e canceladas. */
type FiltroSituacao = "ativas" | "desativadas" | "todas";

// --------------------------------------------------------------------------- conferência ao vivo das contas
interface ItemConferencia { codigo: string; nome: string; situacao: "ok" | "aviso" | "erro"; detalhe: string }
interface ContaConferida { id: string; nome: string | null; situacao: "ok" | "aviso" | "erro"; itens: ItemConferencia[] }
interface Conferencia { contas: ContaConferida[]; login_codigo: boolean | null; conferido_em: string }

const COR_SITUACAO = { ok: "var(--ok)", aviso: "var(--warn)", erro: "var(--bad)" } as const;
const ICONE_SITUACAO = { ok: CheckCircle2, aviso: AlertTriangle, erro: XCircle } as const;

/** Resultado da conferência: o login por código (geral) e, por conta, cada passo que o cliente usa. */
function ResultadoConferencia({ dados, aoFechar, aoEntrar }: { dados: Conferencia; aoFechar: () => void; aoEntrar: (id: string) => void }) {
  const erros = dados.contas.filter((c) => c.situacao === "erro").length;
  const avisos = dados.contas.filter((c) => c.situacao === "aviso").length;
  return (
    <Modal titulo="Conferência das contas" largura={760} aoFechar={aoFechar}
      texto={<>Conferido agora, conta por conta, do jeito que o cliente usa: conta ligada, chave, usuários com e-mail, entrada da aba Atendimento e mensagens chegando.</>}
      rodape={<button className="btn" onClick={aoFechar}>Fechar</button>}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
        <span className={`chip ${dados.login_codigo === false ? "bad" : "ok"}`}><span className="d" />
          Login por código: {dados.login_codigo === false ? "fora (use senha)" : dados.login_codigo ? "funcionando" : "ainda não conferido"}</span>
        <span className={`chip ${erros ? "bad" : "ok"}`}><span className="d" />{erros} com erro</span>
        <span className={`chip ${avisos ? "warn" : ""}`}><span className="d" />{avisos} com aviso</span>
        <span className="chip"><span className="d" />{dados.contas.length - erros - avisos} ok</span>
      </div>
      <div style={{ display: "grid", gap: 10, maxHeight: "60vh", overflowY: "auto" }}>
        {dados.contas.map((c) => {
          const Icone = ICONE_SITUACAO[c.situacao];
          return (
            <div key={c.id} style={{ border: "1px solid var(--line)", borderRadius: 12, padding: "10px 12px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                <Icone size={16} style={{ color: COR_SITUACAO[c.situacao], flex: "none" }} aria-hidden />
                <b style={{ fontSize: 14 }}>{c.nome || "Sem nome"}</b>
                <span style={{ flex: 1 }} />
                <button className="btn sm ghost" onClick={() => aoEntrar(c.id)}>Acessar</button>
              </div>
              <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 3 }}>
                {c.itens.map((i) => {
                  const I = ICONE_SITUACAO[i.situacao];
                  return (
                    <li key={i.codigo} style={{ display: "flex", gap: 7, alignItems: "baseline", fontSize: 12.5 }}>
                      <I size={12} style={{ color: COR_SITUACAO[i.situacao], flex: "none", position: "relative", top: 1 }} aria-hidden />
                      <span style={{ fontWeight: 600, color: "var(--ink-2)", minWidth: 150 }}>{i.nome}</span>
                      <span className="muted">{i.detalhe}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </div>
    </Modal>
  );
}

export function TelaAdminEscritorios() {
  const { trocarEscritorio, trocarVisao } = useSessao();
  const navegar = useNavigate();
  const { dados, erro, recarregar: recarregarContas } = useCarregar<Linha[]>("/admin/escritorios");
  const progresso = useCarregar<Record<string, Progresso>>("/admin/escritorios/primeiros-passos");
  const carteiras = useCarregar<ResumoCarteira[]>("/admin/carteiras");
  const planos = useCarregar<{ id: string; nome: string; selo?: string | null; ativo: boolean }[]>("/admin/planos");
  const recarregar = () => { recarregarContas(); progresso.recarregar(); carteiras.recarregar(); };
  const planoDe = (id: string) => carteiras.dados?.find((c) => c.id_escritorio === id)?.id_plano ?? "";
  const trocarPlano = (l: Linha, idPlano: string) => {
    setLinhaOcupada(l.id);
    void acaoLinha.executar(async () => {
      await enviar(`/admin/carteiras/${l.id}`, idPlano ? { id_plano: idPlano } : { tirar_plano: true }, "PATCH");
      carteiras.recarregar();
    }, idPlano ? `Plano de ${l.nome} trocado.` : `${l.nome} ficou sem plano (tudo liberado).`).finally(() => setLinhaOcupada(null));
  };
  const linhas = dados ?? [];
  const { ocupado: sincronizando, executar } = useAcao();
  const acaoLinha = useAcao();
  const [linhaOcupada, setLinhaOcupada] = useState<string | null>(null);
  const [sync, setSync] = useState<ResultadoSync | null>(null);
  const [busca, setBusca] = useState("");
  const [filtro, setFiltro] = useState<FiltroAgente>("todos");
  const [situacao, setSituacao] = useState<FiltroSituacao>("ativas");
  const [habilitar, setHabilitar] = useState<Linha | null>(null);
  const [passos, setPassos] = useState<Linha | null>(null);
  const [acesso, setAcesso] = useState<{ linha: Linha; email?: string; nome?: string } | null>(null);
  const [detalhe, setDetalhe] = useState<string | null>(null);
  const linhaDetalhe = detalhe ? linhas.find((x) => x.id === detalhe) ?? null : null;
  const [desabilitar, setDesabilitar] = useState<Linha | null>(null);
  const conferir = useAcao();
  const [conferencia, setConferencia] = useState<Conferencia | null>(null);
  const conferirContas = () => conferir.executar(async () => {
    setConferencia(await enviar<Conferencia>("/admin/escritorios/conferir", {}));
  });

  const entrar = (id: string, para = "/") => { trocarEscritorio(id); trocarVisao("lawchat"); navegar(para); };
  // "Primeiro produto" pendente: entra na conta (o mesmo Acessar da linha) e abre a Biblioteca para ativar o agente.
  const ativarPrimeiro = (id: string) => entrar(id, "/biblioteca");

  const filtradas = useMemo(() => {
    const b = busca.trim().toLowerCase();
    return linhas.filter((l) => {
      if (situacao === "ativas" && l.situacao !== "ativo") return false;
      if (situacao === "desativadas" && l.situacao === "ativo") return false;
      if (filtro === "habilitado" && !l.agente_habilitado) return false;
      if (filtro === "desativado" && l.agente_habilitado) return false;
      if (!b) return true;
      const c = l.conta_helena ?? {};
      return [l.nome, c.razao_social, c.documento, c.documento_formatado, c.email_contato]
        .some((v) => v && String(v).toLowerCase().includes(b));
    });
  }, [linhas, busca, filtro, situacao]);

  const status = useMemo(() => {
    const erros = linhas.filter((l) => l.webhook === "error").length;
    const pendentes = linhas.filter((l) => l.webhook === "pending").length;
    if (erros) return { cor: "var(--bad)", Icone: AlertTriangle, texto: `Erro de comunicação (${erros})` };
    if (pendentes) return { cor: "var(--warn)", Icone: Clock, texto: `Pendentes (${pendentes})` };
    return { cor: "var(--ok)", Icone: CheckCircle2, texto: linhas.length ? "Sincronizado" : "Nenhuma conta ainda" };
  }, [linhas]);

  const sincronizarTudo = () => executar(async () => {
    const r = await enviar<ResultadoSync>("/admin/escritorios/sincronizar-lawchat", {});
    setSync(r); setBusca(""); setFiltro("todos"); recarregar();
  }, "Sincronização com o LawChat concluída.");

  const sincronizarUma = (l: Linha) => {
    setLinhaOcupada(l.id);
    void acaoLinha.executar(async () => {
      await enviar(`/admin/escritorios/${l.id}/sincronizar-lawchat`, {});
      recarregar();
    }, `${l.nome} atualizada.`).finally(() => setLinhaOcupada(null));
  };

  const total = linhas.length;
  const celular = useCelular();
  const contar = (f: FiltroSituacao) => linhas.filter((l) => f === "todas" || (l.situacao === "ativo") === (f === "ativas")).length;
  return (
    <>
      {!celular && <div className="panel" style={{ padding: "14px 16px", display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 22 }}>
        <status.Icone size={20} style={{ color: status.cor, flex: "none" }} aria-hidden />
        <div>
          <div style={{ fontSize: 14, fontWeight: 600 }}>Status do Webhook</div>
          <div style={{ fontSize: 12, color: status.cor }}>{status.texto}</div>
        </div>
        <span className="sp" style={{ flex: 1 }} />
        <button className="btn" disabled={conferir.ocupado} onClick={() => void conferirContas()}>
          <ShieldCheck className={conferir.ocupado ? "animate-pulse" : ""} />{conferir.ocupado ? "Conferindo as contas…" : "Conferir contas"}
        </button>
        <button className="btn" disabled={sincronizando} onClick={sincronizarTudo}>
          <RefreshCw className={sincronizando ? "animate-spin" : ""} />{sincronizando ? "Sincronizando…" : "Sincronizar com LawChat"}
        </button>
      </div>}

      {sync && (
        <div style={{ marginBottom: 16 }}>
          <Alerta tipo={sync.com_erro ? "warn" : "ok"} titulo="Sincronização concluída">
            {sync.total} recebidas do LawChat · {sync.criadas} criadas · {sync.atualizadas} atualizadas · {sync.com_erro} com erro
            {sync.erros.length > 0 && (
              <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12 }}>
                {sync.erros.map((e, i) => <li key={i}>{e.nome ?? e.id_conta_helena ?? "sem id"}: {e.erro}</li>)}
              </ul>
            )}
          </Alerta>
        </div>
      )}

      <div className="ph" style={{ alignItems: "center" }}>
        <div>
          <h1 style={{ fontStyle: "normal", fontWeight: 700 }}>Contas</h1>
          <p>{filtradas.length === total ? `${total} ${total === 1 ? "conta" : "contas"} no total` : `${filtradas.length} de ${total} contas`}</p>
        </div>
        {!celular && <div className="act" style={{ alignItems: "center" }}>
          <select className="inp" style={{ width: "auto" }} value={situacao} onChange={(e) => setSituacao(e.target.value as FiltroSituacao)} aria-label="Filtrar por situação da conta">
            <option value="ativas">Contas: ativas ({linhas.filter((l) => l.situacao === "ativo").length})</option>
            <option value="desativadas">Contas: desativadas ({linhas.filter((l) => l.situacao !== "ativo").length})</option>
            <option value="todas">Contas: todas ({linhas.length})</option>
          </select>
          <select className="inp" style={{ width: "auto" }} value={filtro} onChange={(e) => setFiltro(e.target.value as FiltroAgente)} aria-label="Filtrar por Função de agente">
            <option value="todos">Função de agente: todos</option>
            <option value="habilitado">Função de agente: habilitado</option>
            <option value="desativado">Função de agente: desativado</option>
          </select>
          <div style={{ position: "relative" }}>
            <Search size={15} aria-hidden style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--ink-3)" }} />
            <input className="inp" style={{ paddingLeft: 32, width: 280 }} value={busca} onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar por nome, CNPJ, e-mail…" aria-label="Buscar contas" />
          </div>
          <button className="btn" onClick={recarregar}><RefreshCw />Atualizar</button>
        </div>}
      </div>
      {celular && total > 0 && <>
        <BuscaCelular valor={busca} aoMudar={setBusca} dica="Nome, CNPJ ou e-mail" acao={
          <Filtros soIcone ativos={filtro === "todos" ? 0 : 1} aoLimpar={() => setFiltro("todos")}>
            <div className="field"><label>Função de agente</label>
              <Segmentos rotulo="Função de agente" valor={filtro} aoMudar={setFiltro}
                opcoes={[{ valor: "todos", rotulo: "Todas" }, { valor: "habilitado", rotulo: "Habilitada" }, { valor: "desativado", rotulo: "Desativada" }]} /></div>
          </Filtros>} />
        <Segmentos rotulo="Situação da conta" valor={situacao} aoMudar={setSituacao}
          opcoes={[{ valor: "ativas", rotulo: `Ativas ${contar("ativas")}` }, { valor: "desativadas", rotulo: `Desativadas ${contar("desativadas")}` }, { valor: "todas", rotulo: "Todas" }]} />
      </>}

      {!dados ? <Carregando erro={erro} /> : total === 0 ? (
        <div className="panel"><Vazio icone={<Building2 />}>Nenhuma conta ainda. Clique em <b>Sincronizar com LawChat</b> para puxar as contas.</Vazio></div>
      ) : celular ? (
        <ListaNoCelular linhas={filtradas} carteiras={carteiras.dados} planos={planos.dados ?? []} progresso={progresso.dados} aoAbrir={setDetalhe} aoEntrar={entrar} />
      ) : (
        <div className="lst contas-lst"><table>
          <thead><tr>
            <th>Conta</th><th>Situação</th><th>Função de agente</th><th>Plano</th><th>Progresso</th>
            <th style={{ textAlign: "right" }}>Ações</th>
          </tr></thead>
          <tbody>
            {filtradas.length === 0 && <tr><td colSpan={6} className="muted" style={{ textAlign: "center", padding: 28 }}>Nenhuma conta encontrada.</td></tr>}
            {filtradas.map((l) => {
              const c = l.conta_helena ?? {};
              const [classeSit, textoSit] = situacaoDa(l);
              const [classeWh, textoWh] = WEBHOOK[l.webhook ?? "pending"];
              return (
                <tr key={l.id}>
                  <td style={{ paddingTop: 10, paddingBottom: 10 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <button type="button" className="cd-abrir" onClick={() => setDetalhe(l.id)} aria-label={`Ver detalhes de ${l.nome}`}>
                        <FotoConta nome={l.nome} foto={l.conta_lawchat && !c.foto ? fotoLawChat : c.foto} /></button>
                      <div style={{ minWidth: 0 }}>
                        <div className="t contas-nome cd-clicavel" role="button" tabIndex={0} title="Ver detalhes da conta"
                          onClick={() => setDetalhe(l.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setDetalhe(l.id); } }}>{l.nome}{l.conta_lawchat && <span className="chip ac" style={{ marginLeft: 6 }}>Conta admin LawChat</span>}</div>
                        <div className="s contas-sub">{c.razao_social ?? (l.id_conta_helena ? "—" : "sem conta no LawChat")}
                          {(c.documento_formatado ?? c.documento) && <span className="mono"> · {c.documento_formatado ?? c.documento}{c.tipo_pessoa ? ` ${c.tipo_pessoa}` : ""}</span>}</div>
                      </div>
                    </div>
                  </td>
                  <td><div className="contas-pilha"><span className={`chip ${classeSit}`}><span className="d" />{textoSit}</span>
                    <span className={`chip ${classeWh}`} title={l.sync_helena?.erro ?? "Webhook da conta"}><span className="d" />{textoWh}</span></div></td>
                  <td>
                    {l.agente_habilitado ? (
                        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <span className="chip ok"><span className="d" />Habilitado</span>
                          <ResumoOnboarding linha={l} aoAbrir={() => setPassos(l)} />
                        </div>
                      ) : (
                        <button className="btn sm" onClick={() => setHabilitar(l)} disabled={!l.id_conta_helena}
                          title={l.id_conta_helena ? "Habilitar a função de agente (integração inicial)" : "Sincronize com o LawChat antes"}>
                          Desativado
                        </button>
                      )}
                  </td>
                  <td>
                    <SeletorPlano planos={planos.dados ?? []} atual={planoDe(l.id)} nome={l.nome}
                      desativado={!carteiras.dados || !planos.dados || linhaOcupada === l.id} aoTrocar={(id) => trocarPlano(l, id)} />
                    <SaldoLinha carteira={carteiras.dados?.find((x) => x.id_escritorio === l.id)} />
                  </td>
                  <td><CelulaProgresso p={progresso.dados?.[l.id]} carregando={!progresso.dados && !progresso.erro} />
                    <div className="s contas-sync" title={quando(l.sincronizado_em)}>sync {haQuanto(l.sincronizado_em)}</div></td>
                  <td style={{ whiteSpace: "nowrap", textAlign: "right" }}>
                    <button className="btn sm ghost" onClick={() => sincronizarUma(l)} disabled={!l.id_conta_helena || linhaOcupada === l.id}
                      title="Sincronizar esta conta com o LawChat" aria-label={`Sincronizar ${l.nome} com o LawChat`}>
                      <RefreshCw className={linhaOcupada === l.id ? "animate-spin" : ""} />
                    </button>
                    <button className="btn sm ghost" onClick={() => setAcesso({ linha: l })} disabled={l.situacao !== "ativo" || !l.id_conta_helena}
                      title="Mandar ao cliente, pelo WhatsApp da LawChat, como entrar no painel" aria-label={`Enviar acesso de ${l.nome}`}>
                      <Send />
                    </button>
                    {!l.conta_lawchat && (l.situacao === "ativo" || l.desabilitada) && (
                      <button className={`btn sm ghost${l.desabilitada ? "" : " bad"}`} onClick={() => setDesabilitar(l)}
                        title={l.desabilitada ? "Reabilitar a conta" : "Desabilitar a conta (cliente cancelado): para tudo e mantém as métricas"}
                        aria-label={`${l.desabilitada ? "Reabilitar" : "Desabilitar"} ${l.nome}`}>{l.desabilitada ? <Power /> : <PowerOff />}</button>
                    )}
                    <button className="btn sm" onClick={() => entrar(l.id)}><ExternalLink />Acessar</button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table></div>
      )}
      {celular && (
        <section className="cel-grupo" style={{ marginTop: 24 }}>
          <h3>Manutenção</h3>
          <ul>
            <li><div className="cel-linha"><span className="cel-linha-ic" style={{ color: status.cor }}><status.Icone aria-hidden /></span><span className="cel-linha-t">Webhook</span><span className="cel-linha-v">{status.texto}</span></div></li>
            <li><button type="button" className="cel-linha" disabled={conferir.ocupado} onClick={() => void conferirContas()}><span className="cel-linha-ic"><ShieldCheck className={conferir.ocupado ? "animate-pulse" : ""} aria-hidden /></span>
              <span className="cel-linha-t">{conferir.ocupado ? "Conferindo as contas…" : "Conferir contas"}</span></button></li>
            <li><button type="button" className="cel-linha" disabled={sincronizando} onClick={sincronizarTudo}><span className="cel-linha-ic"><RefreshCw className={sincronizando ? "animate-spin" : ""} aria-hidden /></span>
              <span className="cel-linha-t">{sincronizando ? "Sincronizando…" : "Sincronizar com LawChat"}</span></button></li>
          </ul>
        </section>
      )}
      {habilitar && <HabilitarAgente linha={habilitar} aoFechar={() => setHabilitar(null)} aoMudar={recarregar}
        aoVerPassos={() => { setPassos(habilitar); setHabilitar(null); }} aoAtivarProduto={() => ativarPrimeiro(habilitar.id)} />}
      {conferencia && <ResultadoConferencia dados={conferencia} aoFechar={() => setConferencia(null)}
        aoEntrar={(id) => { setConferencia(null); entrar(id); }} />}
      {linhaDetalhe && <ContaDetalhe linha={linhaDetalhe} aoEnviarAcesso={(email, nome) => setAcesso({ linha: linhaDetalhe, email, nome })} carteira={carteiras.dados?.find((x) => x.id_escritorio === linhaDetalhe.id) ?? null}
        planos={planos.dados ?? []} planoAtual={planoDe(linhaDetalhe.id)}
        planoDesativado={!carteiras.dados || !planos.dados || linhaOcupada === linhaDetalhe.id}
        aoTrocarPlano={(id) => trocarPlano(linhaDetalhe, id)} aoEntrar={() => entrar(linhaDetalhe.id)}
        aoPassos={() => { setDetalhe(null); setPassos(linhaDetalhe); }} aoHabilitar={() => { setDetalhe(null); setHabilitar(linhaDetalhe); }}
        aoMudar={() => carteiras.recarregar()} aoFechar={() => setDetalhe(null)}
        sincronizando={linhaOcupada === linhaDetalhe.id} aoSincronizar={() => sincronizarUma(linhaDetalhe)} aoAcesso={() => setAcesso({ linha: linhaDetalhe })}
        aoDesabilitar={() => { setDetalhe(null); setDesabilitar(linhaDetalhe); }} />}
      {desabilitar && <DesabilitarConta linha={desabilitar} aoFechar={() => setDesabilitar(null)}
        aoMudar={() => { setDesabilitar(null); recarregar(); }} />}
      {acesso && <EnviarAcesso linha={acesso.linha} emailInicial={acesso.email} nomeInicial={acesso.nome} aoFechar={() => setAcesso(null)} />}
      {passos && <PassosDaConta linha={passos} aoFechar={() => { setPassos(null); recarregar(); }} aoAtivarProduto={() => ativarPrimeiro(passos.id)} />}
    </>
  );
}

/** Contas no celular: uma linha por conta. O nome abre os detalhes (plano, saldo, acesso, manutenção); Acessar entra nela. */
function ListaNoCelular({ linhas, carteiras, planos, progresso, aoAbrir, aoEntrar }: {
  linhas: Linha[]; carteiras?: ResumoCarteira[] | null; planos: PlanoOpcao[]; progresso?: Record<string, Progresso> | null;
  aoAbrir: (id: string) => void; aoEntrar: (id: string) => void;
}) {
  if (!linhas.length) return <p className="cel-vazio">Nenhuma conta encontrada.</p>;
  return (
    <ul className="cel-lista">
      {linhas.map((l) => {
        const c = l.conta_helena ?? {};
        const carteira = carteiras?.find((x) => x.id_escritorio === l.id);
        const plano = planos.find((p) => p.id === carteira?.id_plano)?.nome;
        const p = progresso?.[l.id];
        const saldo = carteira?.disponivel_brl ?? carteira?.saldo_brl ?? 0;
        // Só o que pede atenção vira aviso; o resto está nos detalhes.
        const avisos: [string, string][] = [];
        if (l.situacao !== "ativo") { const [classe, texto] = situacaoDa(l); avisos.push([classe, texto]); }
        else {
          if (carteira?.pausado_por_saldo) avisos.push(["bad", "IA pausada por saldo"]);
          if (l.webhook === "error") avisos.push(["bad", "webhook com erro"]);
          if (!l.agente_habilitado) avisos.push(["", "sem função de agente"]);
          else if (p && !p.completo) avisos.push(["", `${p.feitos} de ${p.total} passos`]);
        }
        return (
          <li key={l.id} className="cel-item">
            <button type="button" className="cel-item-abrir" onClick={() => aoAbrir(l.id)} aria-label={`Detalhes de ${l.nome}`}>
              <FotoConta nome={l.nome} foto={l.conta_lawchat && !c.foto ? fotoLawChat : c.foto} />
              <span className="cel-item-corpo">
                <span className="cel-item-tit">{l.nome}</span>
                <span className="cel-item-sub">{l.conta_lawchat ? "Conta da LawChat" : <>{plano ?? "Sem plano"}
                  {carteira && <> · <span className={!carteira.infinito && saldo < 0 ? "cd-neg" : ""}>{carteira.infinito ? "saldo ∞" : reais(saldo)}</span></>}</>}</span>
                {avisos.length > 0 && <span className="cel-item-chips">{avisos.map(([classe, texto]) => <span key={texto} className={`chip ${classe}`}>{texto}</span>)}</span>}
              </span>
            </button>
            <button type="button" className="btn sm" onClick={() => aoEntrar(l.id)} aria-label={`Acessar ${l.nome}`}>Acessar</button>
          </li>
        );
      })}
    </ul>
  );
}

interface FeitoDesabilitar { agentes: number; followups?: number; acoes?: number; agendadas?: number; pix_automatico_ativo?: boolean }
/** Dono, 21/12: cliente cancelado. Para tudo da conta e mantém o que ela fechou com a gente (Placar e relatórios). */
function DesabilitarConta({ linha: l, aoFechar, aoMudar }: { linha: Linha; aoFechar: () => void; aoMudar: () => void }) {
  const { ocupado, executar } = useAcao();
  const [motivo, setMotivo] = useState("");
  const [feito, setFeito] = useState<FeitoDesabilitar | null>(null);
  const reabilitando = !!l.desabilitada && !feito;
  const confirmar = () => void executar(async () => {
    if (reabilitando) { await enviar(`/admin/escritorios/${l.id}/reabilitar`, {}); aoMudar(); return; }
    setFeito(await enviar<FeitoDesabilitar>(`/admin/escritorios/${l.id}/desabilitar`, { motivo: motivo.trim() }));
  }, reabilitando ? `${l.nome} reabilitada.` : `${l.nome} desabilitada.`);
  if (feito) return (
    <Modal titulo="Conta desabilitada" largura={520} aoFechar={aoMudar} rodape={<><span className="sp" /><button className="btn pri" onClick={aoMudar}>Fechar</button></>}>
      <p style={{ margin: 0 }}><b>{l.nome}</b> parou por completo: {feito.agentes} agente(s) pausado(s), {feito.followups ?? 0} follow-up(s) e {(feito.acoes ?? 0) + (feito.agendadas ?? 0)} envio(s) na fila cancelados.</p>
      <p className="muted" style={{ marginBottom: 0 }}>As métricas continuam no Placar. Para achar a conta aqui, use o filtro "Contas: desativadas".</p>
      {feito.pix_automatico_ativo && <Alerta tipo="warn">Este cliente tem Pix automático ativo no Asaas. Cancele por lá para ele não ser mais cobrado.</Alerta>}
    </Modal>
  );
  return (
    <Modal titulo={reabilitando ? `Reabilitar ${l.nome}?` : `Desabilitar ${l.nome}?`} largura={520} aoFechar={aoFechar}
      rodape={<><span className="sp" /><button className="btn" onClick={aoFechar} disabled={ocupado}>Cancelar</button>
        <button className={`btn ${reabilitando ? "pri" : "bad"}`} onClick={confirmar} disabled={ocupado}>{reabilitando ? <Power /> : <PowerOff />}{reabilitando ? "Reabilitar conta" : "Desabilitar conta"}</button></>}>
      {reabilitando ? (
        <>
          <p style={{ margin: 0 }}>A conta volta a funcionar e os agentes que estavam ligados antes voltam ao ar. Follow-ups e mensagens cancelados não voltam.</p>
          <p className="muted" style={{ marginBottom: 0 }}>Desabilitada{l.desabilitada?.em ? ` em ${quandoCurto(l.desabilitada.em)}` : ""}{l.desabilitada?.por ? ` por ${l.desabilitada.por}` : ""}{l.desabilitada?.motivo ? `: ${l.desabilitada.motivo}` : "."}</p>
        </>
      ) : (
        <>
          <p style={{ margin: 0 }}><b>Para na hora:</b> agentes, webhooks, follow-ups, avisos, mensagens agendadas, recarga automática e o acesso do cliente ao painel.</p>
          <p style={{ marginBottom: 0 }}><b>Continua guardado:</b> leads, contratos e gastos, que seguem contando no Placar e nos relatórios. Dá para reabilitar depois.</p>
          <label style={{ display: "block", marginTop: 14 }}><span className="cd-lbl">Motivo (opcional)</span>
            <input className="inp" value={motivo} maxLength={300} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: cliente cancelou o contrato" /></label>
        </>
      )}
    </Modal>
  );
}

const NOME_MOVIMENTO: Record<string, string> = { recarga: "Recarga", bonus_plano: "Bônus do plano", bonus_manual: "Bônus LawChat", ajuste: "Ajuste" };
interface MovimentoCarteira { id: string; tipo: string; valor_brl: number; criado_em: string; motivo?: string | null }
/** Law IA · Analista de conversa: o que a conta gastou com as perguntas da equipe (separado do atendimento). */
interface GastoAnalista { mes_brl: number; total_brl: number; custo_real_total_brl: number; perguntas_mes: number; perguntas: number; tokens: number; ultima_em: string | null }
interface DetalheCarteira { infinito?: boolean; saldo_brl?: number; bonus_brl?: number; disponivel_brl?: number; modo?: string; pausado_por_saldo?: boolean; markup?: number | null;
  entradas?: MovimentoCarteira[]; analista?: GastoAnalista }

/** Linha "rótulo / valor" dos cartões do detalhe da conta. */
function CampoDetalhe({ rotulo, valor, mono }: { rotulo: string; valor?: string | null; mono?: boolean }) {
  return <div className="cd-campo"><span className="cd-lbl">{rotulo}</span><span className={`cd-val${mono ? " mono" : ""}`}>{valor || "—"}</span></div>;
}

/** Detalhes da conta (clique no nome ou na foto): empresa, plano, função de agente e saldo/recargas com a margem interna. */
function ContaDetalhe({ linha: l, carteira, planos, planoAtual, planoDesativado, aoTrocarPlano, aoEntrar, aoPassos, aoHabilitar, aoMudar, aoFechar, aoEnviarAcesso, sincronizando, aoSincronizar, aoAcesso, aoDesabilitar }: {
  aoEnviarAcesso: (email: string, nome: string) => void;
  /** No computador estas três ficam na linha da tabela; no celular, aqui. */
  sincronizando: boolean; aoSincronizar: () => void; aoAcesso: () => void; aoDesabilitar: () => void;
  linha: Linha; carteira: ResumoCarteira | null; planos: PlanoOpcao[]; planoAtual: string; planoDesativado: boolean;
  aoTrocarPlano: (id: string) => void; aoEntrar: () => void; aoPassos: () => void; aoHabilitar: () => void; aoMudar: () => void; aoFechar: () => void;
}) {
  const c = l.conta_helena ?? {};
  const celular = useCelular();
  const det = useCarregar<DetalheCarteira>(`/admin/carteiras/${l.id}`);
  const { ocupado, executar } = useAcao();
  const [lancando, setLancando] = useState<"bonus_manual" | "ajuste" | null>(null);
  const [valor, setValor] = useState("");
  const [motivo, setMotivo] = useState("");
  const [classeSit, textoSit] = situacaoDa(l);
  const [classeWh, textoWh] = WEBHOOK[l.webhook ?? "pending"];
  const foto = l.conta_lawchat && !c.foto ? fotoLawChat : c.foto;
  const cidade = c.endereco?.city ? `${c.endereco.city}${c.endereco.state ? `/${c.endereco.state}` : ""}` : null;
  const gasto = carteira?.gasto_total_brl ?? 0;
  const custo = carteira?.custo_real_total_brl ?? 0;
  const markup = carteira?.markup_efetivo != null ? Math.round((carteira.markup_efetivo - 1) * 1000) / 10 : null;
  const numero = valorEmReais(valor);
  const valido = valor.trim() !== "" && Number.isFinite(numero) && numero !== 0 && (lancando === "ajuste" || numero > 0) && motivo.trim().length >= 3;
  const movimentos = (det.dados?.entradas ?? []).filter((m) => m.tipo in NOME_MOVIMENTO);
  const abrirLancamento = (tipo: "bonus_manual" | "ajuste") => { setLancando(lancando === tipo ? null : tipo); setValor(""); setMotivo(""); };
  const lancar = () => executar(async () => {
    await enviar(`/admin/carteiras/${l.id}/lancamentos`, { tipo: lancando, valor_brl: numero, motivo: motivo.trim() });
    setLancando(null); setValor(""); setMotivo(""); det.recarregar(); aoMudar();
  }, lancando === "ajuste" ? "Ajuste lançado." : "Bônus creditado.");
  return (
    <Modal titulo={celular ? l.nome : `Conta · ${l.nome}`} largura={760} aoFechar={aoFechar}
      rodape={<><span className="sp" /><button className="btn" onClick={aoFechar}>Fechar</button>{celular && <button className="btn pri" onClick={aoEntrar}><ExternalLink />Acessar</button>}</>}>
      <div className="cd">
        <div className="cd-topo">
          <FotoGrande nome={l.nome} foto={foto} />
          <div className="cd-ident">
            <div className="cd-nome">{l.nome}</div>
            <div className="cd-razao">{c.razao_social ?? (l.id_conta_helena ? "—" : "sem conta no LawChat")}</div>
            <div className="cd-chips">
              <span className={`chip ${classeSit}`}><span className="d" />{textoSit}</span>
              <span className={`chip ${l.agente_habilitado ? "ok" : ""}`}><span className="d" />Agente: {l.agente_habilitado ? "habilitado" : "desativado"}</span>
              <span className={`chip ${classeWh}`} title={l.sync_helena?.erro ?? "Webhook da conta"}><span className="d" />Sync: {textoWh}</span>
            </div>
          </div>
          {!celular && <button className="btn pri" onClick={aoEntrar}><ExternalLink />Acessar como cliente</button>}
        </div>

        <div className="cd-tres">
          <div className="cd-card"><span className="cd-lbl">ID da conta (LawChat)</span>
            <span className="cd-val mono cd-trunca" title={l.id_conta_helena ?? ""}>{l.id_conta_helena ?? "—"}</span></div>
          <div className="cd-card"><span className="cd-lbl">Última sincronização</span><span className="cd-val">{quando(l.sincronizado_em)}</span></div>
          <div className="cd-card"><span className="cd-lbl">Criada em</span>
            <span className="cd-val">{new Date(c.criada_em ?? l.criado_em).toLocaleDateString("pt-BR")}</span></div>
        </div>

        <div className="cd-dois">
          <div className="cd-card">
            <div className="cd-tit">Empresa</div>
            <CampoDetalhe rotulo={c.tipo_pessoa === "PF" ? "CPF" : "CNPJ / CPF"} valor={c.documento_formatado ?? c.documento} mono />
            <CampoDetalhe rotulo="E-mail" valor={c.email_contato} />
            <CampoDetalhe rotulo="Telefone" valor={c.telefone} />
            {cidade && <CampoDetalhe rotulo="Cidade" valor={cidade} />}
            <CampoDetalhe rotulo="Situação" valor={textoSit} />
          </div>
          <div className="cd-card">
            <div className="cd-tit">Administrador</div>
            <CampoDetalhe rotulo="Nome" valor={c.administrador ?? c.razao_social} />
            {c.administrador && c.razao_social && <CampoDetalhe rotulo="Razão social" valor={c.razao_social} />}
          </div>
        </div>

        <div className="cd-dois">
          <div className="cd-card">
            <div className="cd-tit">Plano</div>
            <SeletorPlano planos={planos} atual={planoAtual} nome={l.nome} desativado={planoDesativado} aoTrocar={aoTrocarPlano} />
          </div>
          <div className="cd-card">
            <div className="cd-tit">Funções</div>
            {l.agente_habilitado ? (
              <div className="cd-funcao">
                <span className="cd-ok"><CheckCircle2 size={16} aria-hidden />Função de agente habilitada</span>
                <button className="btn sm ghost" onClick={aoPassos}>Ver passos da integração</button>
              </div>
            ) : (
              <button className="btn sm" onClick={aoHabilitar} disabled={!l.id_conta_helena}
                title={l.id_conta_helena ? "Habilitar a função de agente (integração inicial)" : "Sincronize com o LawChat antes"}><Bot />Habilitar função de agente</button>
            )}
          </div>
        </div>

        <AcessoAoPainel idEscritorio={l.id} aoEnviar={aoEnviarAcesso} />

        <div className="cd-card">
          <div className="cd-tit">Saldo &amp; recargas</div>
          <div className="cd-kpis">
            <div><span className="cd-lbl">Saldo atual</span><span className="cd-kpi">{!det.dados ? "…" : det.dados.infinito ? "∞" : reais(det.dados.disponivel_brl ?? det.dados.saldo_brl)}</span>
              {det.dados?.infinito ? <span className="cd-sub">infinito: o cliente não vê créditos</span> : det.dados?.pausado_por_saldo && <span className="chip bad">IA pausada</span>}</div>
            <div><span className="cd-lbl">Recarregado total</span><span className="cd-kpi">{carteira ? reais(carteira.recarregado_brl) : "—"}</span>
              <span className="cd-sub">{carteira?.recargas ?? 0} {carteira?.recargas === 1 ? "recarga" : "recargas"}{carteira?.ultima_recarga_em ? ` · última ${quandoCurto(carteira.ultima_recarga_em)}` : ""}</span></div>
            <div><span className="cd-lbl">Gasto total</span><span className="cd-kpi">{carteira ? reais(gasto) : "—"}</span></div>
          </div>
          {det.dados?.analista && (
            <div className="cd-analista" title="Perguntas da equipe pelo botão do CRM (modelo GPT-6 Luna), cobradas do saldo como as do atendimento">
              <span className="cd-lbl">Law IA · Analista de conversa</span>
              <span className="cd-analista-val"><b>{reais(det.dados.analista.total_brl)}</b> gastos em tokens
                · {reais(det.dados.analista.mes_brl)} este mês</span>
              <span className="cd-sub">{det.dados.analista.perguntas} {det.dados.analista.perguntas === 1 ? "pergunta" : "perguntas"}
                · {det.dados.analista.tokens.toLocaleString("pt-BR")} tokens
                {det.dados.analista.ultima_em ? ` · última ${quandoCurto(det.dados.analista.ultima_em)}` : ""}</span>
            </div>
          )}
          <div className="cd-interno">
            <div className="cd-interno-tit">Interno · controle de margem (o cliente não vê)</div>
            <div className="cd-interno-grid">
              <div><span className="cd-lbl">Bônus concedido</span><b>{reais(carteira?.bonus_total_brl)}</b></div>
              <div><span className="cd-lbl">Custo real (tokens)</span><b>{reais(custo)}</b></div>
              <div><span className="cd-lbl">Lucro</span><b className={gasto - custo < 0 ? "cd-neg" : ""}>{reais(gasto - custo)}</b></div>
              <div><span className="cd-lbl">Markup</span><b>{markup == null ? "—" : `Markup +${markup.toLocaleString("pt-BR")}%`}</b></div>
            </div>
            <div className="cd-acoes">
              <button className={`btn sm${lancando === "bonus_manual" ? " pri" : ""}`} onClick={() => abrirLancamento("bonus_manual")}>Creditar bônus</button>
              <button className={`btn sm${lancando === "ajuste" ? " pri" : ""}`} onClick={() => abrirLancamento("ajuste")}>Ajustar (±)</button>
              {det.dados && <button className={`btn sm${det.dados.infinito ? " pri" : ""}`} disabled={ocupado} aria-pressed={!!det.dados.infinito}
                title="Conta sem limite: mostra ∞ no topo, nunca pausa por saldo e esconde do cliente toda a área de Créditos da IA. O gasto continua registrado aqui."
                onClick={() => void executar(async () => {
                  await enviar(`/admin/carteiras/${l.id}`, { saldo_infinito: !det.dados?.infinito }, "PATCH");
                  det.recarregar(); aoMudar();
                }, det.dados?.infinito ? "Saldo infinito desligado." : "Saldo infinito ligado: o cliente não vê mais os créditos.")}>
                {det.dados.infinito ? "∞ Saldo infinito ligado" : "∞ Saldo infinito"}</button>}
            </div>
            {lancando && (
              <div className="cd-form">
                <label className="field"><span className="lbl">{lancando === "ajuste" ? "Valor (R$, use - para tirar)" : "Valor do bônus (R$)"}</span>
                  <input className="inp" inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} placeholder={lancando === "ajuste" ? "ex.: -10,00" : "ex.: 50,00"} /></label>
                <label className="field cd-motivo"><span className="lbl">Motivo</span>
                  <input className="inp" value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="mínimo 3 letras" /></label>
                <button className="btn sm pri" disabled={!valido || ocupado} onClick={() => void lancar()}>{ocupado ? "Lançando…" : "Lançar"}</button>
                <button className="btn sm ghost" disabled={ocupado} onClick={() => setLancando(null)}>Cancelar</button>
              </div>
            )}
          </div>
          {!det.dados ? <Carregando erro={det.erro} /> : movimentos.length === 0 ? (
            <p className="muted cd-vazio">Nenhuma recarga ou bônus ainda.</p>
          ) : (
            <div className="lst cd-tabela"><table>
              <thead><tr><th>Data</th><th>Valor</th><th>Tipo</th></tr></thead>
              <tbody>{movimentos.map((m) => (
                <tr key={m.id}>
                  <td title={m.motivo ?? ""}>{quandoCurto(m.criado_em)}</td>
                  <td className={`num${m.valor_brl < 0 ? " cd-neg" : ""}`}>{reais(m.valor_brl)}</td>
                  <td>{NOME_MOVIMENTO[m.tipo]}{m.motivo ? <span className="muted"> · {m.motivo}</span> : null}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </div>
        {celular && (
          <section className="cel-grupo">
            <h3>Manutenção</h3>
            <ul>
              <li><button type="button" className="cel-linha" onClick={aoAcesso} disabled={l.situacao !== "ativo" || !l.id_conta_helena}><span className="cel-linha-ic"><Send aria-hidden /></span><span className="cel-linha-t">Enviar acesso pelo WhatsApp</span></button></li>
              <li><button type="button" className="cel-linha" onClick={aoSincronizar} disabled={!l.id_conta_helena || sincronizando}><span className="cel-linha-ic"><RefreshCw className={sincronizando ? "animate-spin" : ""} aria-hidden /></span><span className="cel-linha-t">Sincronizar com o LawChat</span></button></li>
              {!l.conta_lawchat && (l.situacao === "ativo" || l.desabilitada) && (
                <li><button type="button" className={`cel-linha${l.desabilitada ? "" : " cel-perigo"}`} onClick={aoDesabilitar}><span className="cel-linha-ic">{l.desabilitada ? <Power aria-hidden /> : <PowerOff aria-hidden />}</span><span className="cel-linha-t">{l.desabilitada ? "Reabilitar conta" : "Desabilitar conta"}</span></button></li>
              )}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  );
}

/** Saldo da carteira na linha da tabela: vermelho quando negativo; "IA pausada" quando o saldo travou a IA. */
function SaldoLinha({ carteira }: { carteira?: ResumoCarteira }) {
  if (!carteira) return null;
  // 14/12: o saldo de verdade (recargas + bônus - consumo pendente), o mesmo que o cliente vê e que pausa a IA.
  const saldo = carteira.disponivel_brl ?? carteira.saldo_brl ?? 0;
  if (carteira.infinito) return (
    <div className="cd-saldo-linha" title="Saldo infinito: não recarrega, não pausa e o cliente não vê os créditos">
      <span className="cd-saldo-lbl">Saldo</span><b style={{ fontSize: 18, lineHeight: 1 }}>∞</b>
    </div>
  );
  return (
    <div className="cd-saldo-linha" title={`Recargas ${reais(carteira.saldo_brl ?? 0)} + bônus ${reais(carteira.bonus_brl ?? 0)}`}>
      <span className="cd-saldo-lbl">Saldo</span>
      <b className={saldo < 0 ? "cd-neg" : ""}>{reais(saldo)}</b>
      {carteira.pausado_por_saldo && <span className="chip bad">IA pausada</span>}
    </div>
  );
}

/** Logo grande do cabeçalho do detalhe; sem foto (ou se não carregar), a inicial num quadrado verde. */
function FotoGrande({ nome, foto }: { nome: string; foto?: string | null }) {
  const [falhou, setFalhou] = useState(false);
  if (foto && (foto.startsWith("https://") || foto.startsWith("/")) && !falhou) {
    return <img className="cd-foto" src={foto} alt="" aria-hidden referrerPolicy="no-referrer" onError={() => setFalhou(true)} />;
  }
  return <span className="cd-foto cd-inicial" aria-hidden>{(nome || "?").charAt(0).toUpperCase()}</span>;
}

type PlanoOpcao = { id: string; nome: string; selo?: string | null; ativo: boolean };

/** Escolha do plano da conta: pílula com a medalha e o nome; abre uma lista com cada plano. */
function SeletorPlano({ planos, atual, nome, desativado, aoTrocar }: {
  planos: PlanoOpcao[]; atual: string; nome: string; desativado: boolean; aoTrocar: (id: string) => void;
}) {
  const escolhido = planos.find((p) => p.id === atual);
  const opcoes = planos.filter((p) => p.ativo || p.id === atual);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={desativado}>
        <button type="button" className={`plano-pilula${escolhido ? " tem" : ""}`} aria-label={`Plano de ${nome}`}
          title="Sem plano = tudo liberado (conta antiga). Com plano, a Biblioteca segue o plano.">
          <span className="plano-selo">{escolhido ? (escolhido.selo || "📦") : "∞"}</span>
          <span className="plano-nome">{escolhido ? escolhido.nome : "Sem plano"}</span>
          <ChevronDown size={14} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="plano-menu">
        <DropdownMenuItem onSelect={() => atual !== "" && aoTrocar("")}>
          <span className="plano-selo">∞</span><span className="plano-op"><b>Sem plano</b><small>Tudo liberado (conta antiga)</small></span>
          {atual === "" && <Check size={15} className="plano-ok" />}
        </DropdownMenuItem>
        {opcoes.map((p) => (
          <DropdownMenuItem key={p.id} onSelect={() => p.id !== atual && aoTrocar(p.id)}>
            <span className="plano-selo">{p.selo || "📦"}</span><span className="plano-op"><b>{p.nome}</b></span>
            {p.id === atual && <Check size={15} className="plano-ok" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** "4/7" com a barrinha; a dica lista os passos que faltam (os mesmos do cartão "Primeiros passos" do cliente). */
function CelulaProgresso({ p, carregando }: { p?: Progresso; carregando: boolean }) {
  if (!p) return <span className="muted">{carregando ? "…" : "—"}</span>;
  const pct = Math.round((p.feitos / Math.max(1, p.total)) * 100);
  const cor = p.completo ? "var(--ok)" : pct >= 50 ? "var(--warn)" : "var(--bad)";
  const marca = (
    <span tabIndex={0} aria-label={`${p.feitos} de ${p.total} primeiros passos`}
      style={{ display: "inline-flex", alignItems: "center", gap: 6, whiteSpace: "nowrap", cursor: p.completo ? "default" : "help" }}>
      <span aria-hidden style={{ width: 44, height: 5, borderRadius: 3, background: "var(--surface-2, #eef1f5)", overflow: "hidden", display: "inline-block" }}>
        <span style={{ display: "block", height: "100%", width: `${Math.max(6, pct)}%`, background: cor }} />
      </span>
      <b className="num" style={{ fontSize: 12.5 }}>{p.feitos}/{p.total}</b>
    </span>
  );
  if (p.completo) return marca;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{marca}</TooltipTrigger>
      <TooltipContent side="top" className="max-w-[320px]">
        <b>Faltam:</b>
        <ul style={{ margin: "4px 0 0", paddingLeft: 16 }}>{p.faltam.map((f) => <li key={f}>{f}</li>)}</ul>
      </TooltipContent>
    </Tooltip>
  );
}

/** Foto da empresa (pictureUrl, só https) num círculo; sem foto ou se ela não carregar, a inicial no verde-claro. */
function FotoConta({ nome, foto }: { nome: string; foto?: string | null }) {
  const [falhou, setFalhou] = useState(false);
  const base = { width: 34, height: 34, borderRadius: "50%", flex: "none" } as const;
  if (foto && (foto.startsWith("https://") || foto.startsWith("/")) && !falhou) {
    return <img src={foto} alt="" aria-hidden referrerPolicy="no-referrer" loading="lazy" onError={() => setFalhou(true)}
      style={{ ...base, objectFit: "cover", background: "var(--surface-2)" }} />;
  }
  return <span aria-hidden style={{ ...base, display: "grid", placeItems: "center", background: "var(--acento-suave)",
    color: "var(--acento-forte)", fontWeight: 700 }}>{(nome || "?").charAt(0).toUpperCase()}</span>;
}

/** Confirmação e resultado do "Função de agente: Habilitar" (integração inicial da conta). */
function HabilitarAgente({ linha, aoFechar, aoMudar, aoVerPassos, aoAtivarProduto }: { linha: Linha; aoFechar: () => void; aoMudar: () => void;
  aoVerPassos: () => void; aoAtivarProduto: () => void }) {
  const { ocupado, executar } = useAcao();
  const [criarEquipe, setCriarEquipe] = useState(false);
  const [resultado, setResultado] = useState<ResultadoHabilitar | null>(null);
  useEffect(() => { setResultado(null); }, [linha.id]);
  const habilitar = () => executar(async () => {
    setResultado(await enviar<ResultadoHabilitar>(`/admin/escritorios/${linha.id}/habilitar-agente`, { criar_equipe_ia: criarEquipe }));
    aoMudar();
  });
  return (
    <Modal titulo={resultado ? `Função de agente · ${linha.nome}` : "Habilitar a função de agente?"} largura={560} aoFechar={aoFechar}
      texto={resultado ? undefined : <>Libera <b>{linha.nome}</b> para usar o agente de IA. Isto age na conta do cliente no LawChat:
        gera o token "IA LawChat", salva e testa, lê os números, cria as etiquetas padrão que faltam e conecta o webhook.</>}
      rodape={resultado ? <>
        <button className="btn" onClick={aoVerPassos}>Ver passos da integração</button>
        <span className="sp" /><button className="btn pri" onClick={aoFechar}>Fechar</button></> : <>
        <span className="sp" /><button className="btn ghost" onClick={aoFechar} disabled={ocupado}>Cancelar</button>
        <button className="btn pri" onClick={habilitar} disabled={ocupado} data-autofocus="">
          {ocupado ? <RefreshCw className="animate-spin" /> : <Bot />}{ocupado ? "Habilitando…" : "Habilitar"}</button></>}>
      {resultado ? (
        <div className="form">
          <Alerta tipo={resultado.habilitado ? "ok" : "bad"}>
            {resultado.habilitado ? "Função de agente habilitada." : "Não deu para habilitar: o token da conta não ficou de pé. Veja os passos abaixo."}
          </Alerta>
          <div className="lst"><table><tbody>{resultado.passos.filter((p) => !FORA_DA_INTEGRACAO.includes(p.codigo)).map((p) => {
            const [valor, texto] = SITUACAO_PASSO[p.situacao] ?? ["", p.situacao];
            return <tr key={p.codigo}><td className="t">{marca(p.titulo)}</td><td><Situacao valor={valor} texto={texto} /></td><td className="s">{marca(p.detalhe)}</td></tr>;
          })}</tbody></table></div>
          {resultado.habilitado && !PASSO_OK(resultado.passos.find((p) => p.codigo === "painel")) && (
            <Alerta tipo="warn">Falta escolher o painel do CRM.{" "}
              <button className="btn sm" onClick={aoVerPassos}>Abrir os passos e escolher o painel</button></Alerta>
          )}
          {resultado.habilitado && !PASSO_OK(resultado.passos.find((p) => p.codigo === "produto")) && (
            <button className="btn sm pri" style={{ alignSelf: "flex-start" }} onClick={aoAtivarProduto}><ExternalLink />Acessar e ativar o primeiro agente</button>
          )}
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>O número entra quando você ativar o primeiro agente (Acessar › Biblioteca).</p>
        </div>
      ) : (
        <label className="check" style={{ fontSize: 13 }}>
          <input type="checkbox" checked={criarEquipe} onChange={(e) => setCriarEquipe(e.target.checked)} />
          Criar também a equipe "🤖 Comercial IA" no LawChat, como equipe PADRÃO da conta
        </label>
      )}
    </Modal>
  );
}

function DadosDaConta({ dados }: { dados?: DadosHelena }) {
  if (!dados || (!dados.conta && !dados.ids)) return null;
  const { conta, ids } = dados;
  const ligados = TIPOS_ETAPA.filter((t) => ids?.etapas_por_tipo?.[t]);
  return (
    <div className="muted" style={{ fontSize: 12, display: "grid", gap: 2 }}>
      {conta && <span>{conta.razao_social ?? "—"} · {conta.tipo_documento ?? "documento"} {conta.documento_formatado ?? conta.documento ?? "—"}
        {conta.endereco?.city ? ` · ${conta.endereco.city}/${conta.endereco.state ?? ""}` : ""}
        {conta.recursos?.includedAgents != null ? ` · ${conta.recursos.includedAgents} usuários no plano` : ""}</span>}
      {ids && <span>Etiquetas padrão: {Object.keys(ids.etiquetas ?? {}).length}/7 · equipe da IA: {ids.id_departamento ? "sim" : "não"} · webhook: {ids.id_assinatura ? "sim" : "não"}</span>}
      {ids && <span>Etapas do painel ligadas: {ligados.length}/{TIPOS_ETAPA.length}{ligados.length < TIPOS_ETAPA.length && ids.id_painel ? ` · sem coluna: ${TIPOS_ETAPA.filter((t) => !ligados.includes(t)).join(", ")}` : ""}{!ids.id_painel ? " · nenhum painel escolhido" : ""}</span>}
    </div>
  );
}

interface PassoPainel { passo: string; situacao: string; detalhe: string }
interface EstadoPainel { estado: string; passos: PassoPainel[]; erro?: string | null; ja_tem_painel: boolean; falta_configurar: string[];
  simulacao?: { quando: string; empresa: { id: string; nome: string }; usuario: { id: string; nome: string; email: string } } | null }
interface RespostaPainel { ok: boolean; simulacao?: boolean; estado?: string; parou_em?: string; erro?: string; passos?: PassoPainel[];
  painel?: { titulo: string; etapas: string[] }; divergencias?: string[]; enviado?: boolean; para?: string }
const BLOQUEIOS_PAINEL = ["incerto", "em_andamento", "criado", "divergente"];

/** Ações do painel padrão do CRM: levam o cabeçalho anti-CSRF (X-LawChat-Acao) que o servidor exige. */
async function acaoPainelCrm<T>(caminho: string, corpo?: unknown, metodo = "POST"): Promise<T> {
  const resposta = await fetch(`/api${caminho}`, {
    method: metodo, credentials: "same-origin",
    headers: { Accept: "application/json", "Content-Type": "application/json", "X-LawChat-Acao": "painel-crm" },
    body: corpo === undefined ? undefined : JSON.stringify(corpo),
  });
  const dados = await resposta.json().catch(() => null);
  if (!resposta.ok) {
    const erro = new Error(typeof dados?.detail === "string" ? dados.detail : `Erro ${resposta.status}`) as Error & { status?: number };
    erro.status = resposta.status;
    throw erro;
  }
  return dados as T;
}

/** Uma linha dizendo o que falta no servidor para ligar "Criar painel padrão" (só nomes de variáveis, nunca valores). */
function faltaParaCriar(config?: { criar_ligado: boolean; falta_configurar: string[] } | null): string[] {
  if (!config) return [];
  return [...(config.criar_ligado ? [] : ["AGENTESIA_PAINEL_CRM_LIGADO=1"]), ...config.falta_configurar];
}

function CriarPainelPadrao({ idEscritorio, aoMudar, config }: { idEscritorio: string; aoMudar: () => void;
  config?: { criar_ligado: boolean; falta_configurar: string[] } | null }) {
  const base = `/admin/escritorios/${idEscritorio}/painel-crm`;
  const [estado, setEstado] = useState<EstadoPainel | null>(null);
  const [desligado, setDesligado] = useState(config ? !config.criar_ligado : false);
  const [codigo, setCodigo] = useState("");
  const [resposta, setResposta] = useState<RespostaPainel | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const carregar = async () => {
    try { setEstado(await acaoPainelCrm<EstadoPainel>(base, undefined, "GET")); }
    catch (e) { if ((e as { status?: number }).status === 404) setDesligado(true); else setAviso((e as Error).message); }
  };
  useEffect(() => { if (!desligado) void carregar(); }, [idEscritorio, desligado]);  // eslint-disable-line react-hooks/exhaustive-deps
  const rodar = async (fn: () => Promise<void>) => {
    if (ocupado) return;                                       // uma tentativa por clique, sem repetir sozinho
    setOcupado(true); setAviso(null);
    try { await fn(); } catch (e) { setAviso((e as Error).message); } finally { setOcupado(false); void carregar(); aoMudar(); }
  };
  const pedirCodigo = () => rodar(async () => {
    const r = await acaoPainelCrm<RespostaPainel>(`${base}/codigo`, {});
    setAviso(`Código enviado para ${r.para}. Digite abaixo.`); setCodigo("");
  });
  const simular = () => rodar(async () => {
    setResposta(await acaoPainelCrm<RespostaPainel>(`${base}?simular=true`, { codigo: codigo.trim() })); setCodigo("");
  });
  const criar = () => rodar(async () => {
    const sim = estado?.simulacao;
    if (!window.confirm(`Criar o painel "🤖 CRM COMERCIAL IA" na conta ${sim?.empresa.id ?? ""} (empresa ${sim?.empresa.nome ?? ""}), com o usuário admin ${sim?.usuario.nome ?? ""} (${sim?.usuario.email ?? ""})? Esta ação age dentro da conta do cliente.`)) return;
    setResposta(await acaoPainelCrm<RespostaPainel>(base, { codigo: codigo.trim() })); setCodigo("");
  });
  const conferido = () => rodar(async () => {
    if (!window.confirm("Você conferiu no LawChat se o painel foi criado? Se foi, escolha-o no passo do painel em vez de criar outro.")) return;
    await acaoPainelCrm(`${base}/conferido`, {});
  });
  const falta = desligado ? (faltaParaCriar(config).length ? faltaParaCriar(config) : ["AGENTESIA_PAINEL_CRM_LIGADO=1"]) : faltaParaCriar(config);
  if (falta.length) return <p className="muted" style={{ margin: 0, fontSize: 12 }}>Criar painel padrão está desligado no servidor (falta {falta.join(", ")}): escolha acima um painel que já existe.</p>;
  if (!estado) return null;
  const simulacaoValida = Boolean(estado.simulacao && Date.now() - new Date(estado.simulacao.quando).getTime() < 30 * 60 * 1000);
  const passos = resposta?.passos ?? estado.passos ?? [];
  const podeCriar = !estado.ja_tem_painel && !BLOQUEIOS_PAINEL.includes(estado.estado);
  return (
    <div className="panel" style={{ padding: 12, display: "grid", gap: 8 }}>
      <div className="t">Ou criar painel padrão (🤖 CRM COMERCIAL IA, com as 6 etapas fixas)</div>
      {estado.falta_configurar.length > 0 && <Alerta tipo="warn">Falta configurar no servidor: {estado.falta_configurar.join(", ")}</Alerta>}
      {estado.ja_tem_painel && <Alerta tipo="info">Este escritório já tem painel gravado: não é possível criar outro.</Alerta>}
      {(estado.estado === "incerto" || estado.estado === "em_andamento") && (
        <Alerta tipo="bad">Resultado {estado.estado === "incerto" ? "incerto" : "em andamento"}: {estado.erro ?? "confira no LawChat"}{" "}
          <button className="btn sm" disabled={ocupado} onClick={conferido}>Marcar como conferido</button></Alerta>
      )}
      {estado.estado === "divergente" && <Alerta tipo="warn">Painel criado com divergência: {estado.erro}. Confira no LawChat.</Alerta>}
      {estado.estado === "criado" && <Alerta tipo="ok">Painel padrão criado e gravado.</Alerta>}
      {podeCriar && (
        <>
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>1) Enviar código (chega no e-mail do parceiro) · 2) Simular (só leitura: confere conta, empresa e usuário admin) · 3) Enviar novo código · 4) Criar painel padrão.</p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button className="btn sm" disabled={ocupado} onClick={pedirCodigo}>Enviar código</button>
            <input className="inp mono" style={{ width: 120 }} inputMode="numeric" autoComplete="one-time-code" placeholder="Código"
              value={codigo} onChange={(e) => setCodigo(e.target.value)} aria-label="Código recebido por e-mail" />
            <button className="btn sm" disabled={ocupado || codigo.trim().length < 4} onClick={simular}>Simular</button>
            <button className="btn sm pri" disabled={ocupado || codigo.trim().length < 4 || !simulacaoValida} onClick={criar}
              title={simulacaoValida ? "" : "Faça a simulação antes (vale 30 minutos)"}>Criar painel padrão</button>
          </div>
          {estado.simulacao && simulacaoValida && (
            <p style={{ margin: 0, fontSize: 12 }}>Simulação: conta {estado.simulacao.empresa.id} · empresa {estado.simulacao.empresa.nome} · usuário admin {estado.simulacao.usuario.nome} ({estado.simulacao.usuario.email})</p>
          )}
        </>
      )}
      {aviso && <Alerta tipo="warn">{aviso}</Alerta>}
      {resposta && !resposta.ok && resposta.erro && <Alerta tipo="bad">{resposta.erro}</Alerta>}
      {resposta?.simulacao && resposta.painel && <p className="muted" style={{ margin: 0, fontSize: 12 }}>Seria criado: {resposta.painel.titulo} com {resposta.painel.etapas.join(" · ")}</p>}
      {passos.length > 0 && (
        <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
          {passos.map((p, i) => <li key={i}><Situacao valor={p.situacao === "ok" ? "ok" : p.situacao === "incerto" ? "aviso" : "erro"} texto={p.passo} /> {marca(p.detalhe)}</li>)}
        </ol>
      )}
    </div>
  );
}

function ResumoOnboarding({ linha, aoAbrir }: { linha: Linha; aoAbrir: () => void }) {
  const passos = (linha.onboarding?.passos ?? []).filter((p) => OBRIGATORIOS.includes(p.codigo));
  const prontos = passos.filter((p) => p.situacao === "ok" || p.situacao === "feito").length;
  const temErro = passos.some((p) => p.situacao === "erro");
  return (
    <button className="btn sm ghost" onClick={aoAbrir} title="Passos da primeira criação e cópia da conta do LawChat">
      {linha.onboarding?.concluido_em ? <Situacao valor="ok" texto="concluído" />
        : passos.length ? <Situacao valor={temErro ? "erro" : "pendente"} texto={`${prontos}/${OBRIGATORIOS.length} passos`} />
        : <Situacao valor="pendente" texto="não conferido" />}
    </button>
  );
}

/** Escolha do painel do CRM: o painel e, quando ele não tem as etapas fixas, qual coluna é cada tipo.
 *  Aplica na hora: cada escolha chama o avançar só do passo "painel" (`aoEscolher`). */
function EscolherPainel({ paineis, painel, etapas, aoEscolher, ocupado, passo }: { paineis: PainelDaConta[]; painel: string;
  etapas: Record<string, string>; aoEscolher: (id: string, etapas: Record<string, string>) => void; ocupado: boolean;
  passo?: PassoOnboarding }) {
  const escolhido = paineis.find((x) => x.id === painel);
  const candidatos = paineis.filter((x) => x.padrao).length;
  const [valor, texto] = passo ? SITUACAO_PASSO[passo.situacao] ?? ["", String(passo.situacao ?? "")] : ["", ""];
  return (
    <div className="field" style={{ display: "grid", gap: 6 }}>
      <label className="field"><span className="lbl">Painel do CRM</span>
        <select className="inp" value={painel} disabled={ocupado} onChange={(e) => {
          const id = e.target.value;
          aoEscolher(id, { ...(paineis.find((x) => x.id === id)?.sugestao ?? {}) });
        }}>
          <option value="">Escolher…</option>
          {paineis.map((x) => <option key={x.id} value={x.id}>{x.titulo} · {x.colunas} colunas{x.padrao ? " · etapas padrão" : ""}</option>)}
        </select>
        <span className="ajuda">{candidatos === 1 ? "O painel com as etapas padrão já vem escolhido. " : candidatos > 1 ? `${candidatos} painéis têm as etapas padrão: escolha qual a IA usa. ` : ""}
          Vale assim que você escolhe. A ativação do agente usa este painel para mover os cards.</span>
      </label>
      {passo && painel && (
        <div style={{ fontSize: 12 }}><Situacao valor={valor} texto={texto} /> {marca(passo.detalhe)}</div>
      )}
      {escolhido && !escolhido.padrao && (escolhido.etapas?.length ?? 0) > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 6 }}>
          {TIPOS_ETAPA.map((tipo) => (
            <label key={tipo} className="field"><span className="lbl" style={{ fontSize: 12 }}>{NOME_ETAPA[tipo] ?? tipo}</span>
              <select className="inp" value={etapas[tipo] ?? ""} disabled={ocupado} onChange={(e) => {
                const novo = { ...etapas };
                if (e.target.value) novo[tipo] = e.target.value; else delete novo[tipo];
                aoEscolher(painel, novo);
              }}>
                <option value="">Sem coluna</option>
                {(escolhido.etapas ?? []).map((c) => <option key={c.id} value={c.id}>{c.titulo || "(sem nome)"}</option>)}
              </select>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

/** Quanto o modal espera o servidor antes de dizer que está demorando (o pedido segue; a resposta tardia entra). */
const PRAZO_MS = 20000;
const DEMOROU = "O LawChat está demorando mais de 20 s para responder. O que já foi feito fica salvo: " +
  "esta janela se atualiza sozinha quando a resposta chegar, ou clique em Conferir daqui a pouco.";
function comPrazo<T>(pedido: Promise<T>, aoChegarTarde: (v: T) => void): Promise<T> {
  let venceu = false;
  return new Promise<T>((ok, falha) => {
    const relogio = setTimeout(() => { venceu = true; falha(new Error(DEMOROU)); }, PRAZO_MS);
    pedido.then((v) => { clearTimeout(relogio); if (venceu) aoChegarTarde(v); else ok(v); },
      (e) => { clearTimeout(relogio); if (!venceu) falha(e); });
  });
}

function PassosDaConta({ linha, aoFechar, aoAtivarProduto }: { linha: Linha; aoFechar: () => void; aoAtivarProduto: () => void }) {
  const base = `/admin/escritorios/${linha.id}`;
  const { dados, erro, recarregar } = useCarregar<ResultadoOnboarding>(`${base}/onboarding`);
  const { ocupado, executar } = useAcao();
  const [acao, setAcao] = useState<string | null>(null);
  const [ultimo, setUltimo] = useState<ResultadoOnboarding | null>(null);
  const [sinc, setSinc] = useState<Sincronizacao | null>(null);
  const [painel, setPainel] = useState("");
  const [etapas, setEtapas] = useState<Record<string, string>>({});
  const [criarEquipe, setCriarEquipe] = useState(false);
  const [falha, setFalha] = useState<string | null>(null);
  const atual = ultimo ?? dados;
  const paineis = Array.isArray(ultimo?.paineis) ? ultimo!.paineis : [];
  const obrigatorios = Array.isArray(atual?.obrigatorios) && atual!.obrigatorios.length ? atual!.obrigatorios : OBRIGATORIOS;
  // Resposta que chegou depois do prazo: entra na tela sem aviso de erro.
  const tardia = (r: ResultadoOnboarding) => { setFalha(null); setUltimo(r); recarregar(); };
  // Erro do servidor fica DENTRO do modal (legível), além do aviso no canto.
  const rodar = (qual: string, fn: () => Promise<void>, sucesso: string) => {
    setAcao(qual);
    return executar(async () => {
      setFalha(null);
      try { await fn(); } catch (e) { setFalha((e as Error).message || "Falha inesperada."); throw e; }
    }, sucesso).finally(() => setAcao(null));
  };
  const pedirOnboarding = (caminho: string, corpo: Record<string, unknown>) =>
    comPrazo(enviar<ResultadoOnboarding>(`${base}/onboarding/${caminho}`, corpo), tardia);
  const conferirEmSilencio = () => pedirOnboarding("conferir", {}).then(setUltimo)
    .catch((e) => setFalha((e as Error).message || "Não deu para conferir."));
  const conferir = () => rodar("conferir", async () => { setUltimo(await pedirOnboarding("conferir", {})); recarregar(); }, "Passos conferidos.");
  // Ao abrir, confere sozinho (só lê a conta): é o que traz a lista de painéis para escolher.
  useEffect(() => {
    let vivo = true;
    comPrazo(enviar<ResultadoOnboarding>(`${base}/onboarding/conferir`, {}), (r) => { if (vivo) { setFalha(null); setUltimo(r); } })
      .then((r) => { if (vivo) setUltimo(r); })
      .catch((e) => { if (vivo) setFalha((e as Error).message || "Não deu para conferir."); });
    return () => { vivo = false; };
  }, [base]);
  // Pré-seleciona: o painel já gravado; senão o único com as etapas padrão (ou "CRM Comercial IA" pelo nome).
  useEffect(() => {
    if (painel || !paineis.length) return;
    const gravado = ultimo?.dados_helena?.ids?.id_painel;
    const id = (gravado && paineis.some((x) => x.id === gravado) ? gravado : "") || ultimo?.painel_sugerido || painelSugerido(paineis);
    if (!id) return;
    setPainel(id);
    setEtapas({ ...(paineis.find((x) => x.id === id)?.sugestao ?? {}), ...(id === gravado ? ultimo?.dados_helena?.ids?.etapas_por_tipo ?? {} : {}) });
  }, [paineis, painel, ultimo]);
  const corpoDoPainel = (id: string, mapa: Record<string, string>) => {
    const corpo: Record<string, unknown> = { id_painel: id };
    const escolhido = paineis.find((x) => x.id === id);
    if (escolhido && !escolhido.padrao && Object.keys(mapa).length) corpo.etapas_por_tipo = mapa;
    return corpo;
  };
  // Escolher no select já aplica: o avançar só do passo "painel" (o resto só é conferido).
  const escolherPainel = (id: string, mapa: Record<string, string>) => {
    setPainel(id);
    setEtapas(mapa);
    if (!id) return;
    void rodar("painel", async () => {
      setUltimo(await pedirOnboarding("avancar", { passos: ["painel"], ...corpoDoPainel(id, mapa) })); recarregar();
    }, "Painel do CRM aplicado.");
  };
  const avancar = () => rodar("avancar", async () => {
    const corpo: Record<string, unknown> = { criar_equipe_ia: criarEquipe, ...(painel ? corpoDoPainel(painel, etapas) : {}) };
    setUltimo(await pedirOnboarding("avancar", corpo)); recarregar();
  }, "Passos aplicados.");
  const sincronizar = () => rodar("sincronizar", async () => {
    setSinc(await comPrazo(enviar<Sincronizacao>(`${base}/sincronizar`, {}), (r) => { setFalha(null); setSinc(r); recarregar(); }));
    recarregar();
  }, "Conta sincronizada.");
  const passos = Array.isArray(atual?.passos) ? atual!.passos : [];
  const passoPainel = passos.find((p) => p.codigo === "painel");
  const passoEquipe = passos.find((p) => p.codigo === "equipe");
  // Conta pronta: todos os obrigatórios ok (o primeiro produto é só informativo e não entra aqui).
  const pronta = passos.length > 0 && obrigatorios.every((c) => PASSO_OK(passos.find((p) => p.codigo === c)));
  const feitosAgora = ultimo ? passos.filter((p) => p.situacao === "feito").map((p) => marca(p.titulo)) : [];
  const textoBotao = ocupado ? (acao === "conferir" ? "Conferindo…" : "Aplicando…") : pronta ? "Concluir" : "Avançar";
  return (
    <Modal titulo={`Onboarding · ${linha.nome}`} largura={720} aoFechar={aoFechar}
      texto="Conferir só lê a conta na LawChat. Avançar faz só o que falta: conecta o webhook, cria as etiquetas padrão que faltam e copia a conta; o que já está ok não é refeito (Sincronizar conta copia de novo). O painel do CRM vale assim que você escolhe. O número entra na ativação do agente."
      rodape={<>
        <button className="btn" disabled={ocupado} onClick={sincronizar}>Sincronizar conta</button>
        <span className="sp" />
        <button className="btn" disabled={ocupado} onClick={conferir}>Conferir</button>
        {pronta && criarEquipe && !PASSO_OK(passoEquipe) && <button className="btn" disabled={ocupado} onClick={avancar}>Criar a equipe</button>}
        <button className="btn pri" disabled={ocupado} aria-busy={ocupado} onClick={pronta ? aoFechar : avancar}>
          {ocupado ? <RefreshCw className="animate-spin" /> : pronta ? <CheckCircle2 /> : null}{textoBotao}</button></>}>
      {!atual ? <Carregando erro={erro} /> : (
        <div className="form">
          {falha && <Alerta tipo={falha === DEMOROU ? "warn" : "bad"}>{marca(falha)}</Alerta>}
          {pronta && (
            <Alerta tipo="ok" titulo="Conta pronta">
              {feitosAgora.length > 0 && <>Feito agora: {feitosAgora.join(" · ")}. </>}
              {atual.concluido_em && <>Concluída em {quando(atual.concluido_em)}. </>}
              <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
                {obrigatorios.map((c) => passos.find((p) => p.codigo === c)).filter(Boolean).map((p) => (
                  <li key={p!.codigo}>{marca(p!.titulo)}: {marca(p!.detalhe)}</li>
                ))}
              </ul>
              Clique em Concluir para fechar: a conta aparece como Habilitado na lista.
            </Alerta>
          )}
          <div className="lst"><table><tbody>{passos.filter((p) => !FORA_DA_INTEGRACAO.includes(p.codigo)).map((p) => {
            const [valor, texto] = SITUACAO_PASSO[p.situacao] ?? ["", String(p.situacao ?? "")];
            return (
              <tr key={p.codigo}>
                <td className="t">{marca(p.titulo)}
                  {INFORMATIVOS.includes(p.codigo) ? <span className="muted"> · informativo (ativação do agente)</span>
                    : !obrigatorios.includes(p.codigo) && <span className="muted"> · opcional</span>}</td>
                <td><Situacao valor={valor} texto={texto} /></td>
                <td className="s">{marca(p.detalhe)}
                  {p.codigo === "produto" && !PASSO_OK(p) && (
                    <div style={{ marginTop: 6 }}><button className="btn sm pri" onClick={aoAtivarProduto}><ExternalLink />Acessar e ativar o primeiro agente</button></div>
                  )}
                </td>
              </tr>
            );
          })}</tbody></table></div>
          {paineis.length > 0 && <EscolherPainel paineis={paineis} painel={painel} etapas={etapas} aoEscolher={escolherPainel}
            ocupado={ocupado} passo={passoPainel} />}
          {!ultimo && !falha && <p className="muted" style={{ margin: 0, fontSize: 12 }}>Lendo os painéis da conta…</p>}
          {ultimo && !PASSO_OK(passoPainel) && passoPainel?.situacao !== "aviso" && (
            <CriarPainelPadrao idEscritorio={linha.id} config={ultimo.painel_crm} aoMudar={() => { recarregar(); void conferirEmSilencio(); }} />
          )}
          {!PASSO_OK(passoEquipe) && (
            <label className="check" style={{ fontSize: 13 }}>
              <input type="checkbox" checked={criarEquipe} onChange={(e) => setCriarEquipe(e.target.checked)} />
              Criar também a equipe "🤖 Comercial IA" ao avançar, como equipe PADRÃO da conta
            </label>
          )}
          {ultimo?.usuarios && !ultimo.usuarios.simulacao && (
            <Alerta tipo={ultimo.usuarios.aviso ? "warn" : "ok"}>
              Usuários da LawChat: {textoUsuarios(ultimo.usuarios)}{ultimo.usuarios.aviso ? ` · ${ultimo.usuarios.aviso}` : ""}. Eles entram pelo login da LawChat, sem senha.
            </Alerta>
          )}
          <DadosDaConta dados={ultimo?.dados_helena ?? dados?.dados_helena} />
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>Cópia da conta do LawChat: {quando(sinc?.sincronizado_em ?? dados?.sincronizado_em ?? linha.sincronizado_em)}</p>
          {sinc && (
            <Alerta tipo={Object.keys(sinc.erros ?? {}).length ? "warn" : "ok"}>
              {Object.entries(sinc.tipos ?? {}).map(([t, v]) => `${v.total} ${NOME_TIPO[t] ?? t}${v.novos ? ` (+${v.novos})` : ""}${v.sumiram ? ` (${v.sumiram} sumiram)` : ""}`).join(" · ")}
              {sinc.usuarios && <> · usuários do painel: {textoUsuarios(sinc.usuarios)}</>}
              {Object.keys(sinc.erros ?? {}).length > 0 && <> · não deu para ler: {Object.entries(sinc.erros).map(([t, m]) => `${NOME_TIPO[t] ?? t} (${marca(m)})`).join(", ")}</>}
            </Alerta>
          )}
        </div>
      )}
    </Modal>
  );
}

function Consumo({ linha, aoEditar }: { linha: Linha; aoEditar: () => void }) {
  const teto = linha.limite_consumo?.mensal_usd ?? null;
  const pct = teto ? Math.min(100, (linha.gasto_mes_usd / teto) * 100) : 0;
  const cor = pct >= 100 ? "var(--bad)" : pct >= 80 ? "var(--warn)" : "var(--ok)";
  return (
    <button className="consumo" onClick={aoEditar} title="Definir o limite mensal de consumo da IA">
      <span className="num">US$ {linha.gasto_mes_usd.toFixed(2)}{teto ? <span className="muted"> / {teto.toFixed(0)}</span> : <span className="muted"> · sem limite</span>}</span>
      {teto ? <span className="barra"><i style={{ width: `${pct}%`, background: cor }} /></span> : null}
    </button>
  );
}

function EditarLimite({ linha, aoFechar, aoSalvar }: { linha: Linha; aoFechar: () => void; aoSalvar: () => void }) {
  const { ocupado, executar } = useAcao();
  const atual = linha.limite_consumo;
  const [valor, setValor] = useState(atual?.mensal_usd ? String(atual.mensal_usd) : "");
  const [aoEstourar, setAoEstourar] = useState<"pausar" | "so_avisar">(atual?.ao_estourar ?? "pausar");
  const [faixas, setFaixas] = useState((atual?.avisar_em ?? [80, 100]).join(", "));
  const salvar = () => executar(async () => {
    const avisar_em = faixas.split(/[,; ]+/).map((f) => parseInt(f, 10)).filter((f) => f > 0);
    await enviar(`/admin/escritorios/${linha.id}/limite`, { mensal_usd: valor.trim() ? Number(valor.replace(",", ".")) : null, ao_estourar: aoEstourar, avisar_em }, "PUT");
    aoSalvar();
  }, "Limite salvo.");
  return (
    <Modal titulo={`Limite de consumo · ${linha.nome}`} aoFechar={aoFechar}
      texto={`Gasto deste mês até agora: US$ ${linha.gasto_mes_usd.toFixed(2)}. O mês vira no dia 1 (horário de Brasília).`}
      rodape={<><button className="btn ghost" onClick={aoFechar}>Cancelar</button><button className="btn pri" disabled={ocupado} onClick={salvar}>Salvar</button></>}>
      <div className="form">
        <label className="field"><span className="lbl">Limite mensal (US$)</span>
          <input className="inp" inputMode="decimal" value={valor} onChange={(e) => setValor(e.target.value)} placeholder="Vazio = sem limite" />
        </label>
        <div className="field"><span className="lbl">Ao chegar em 100%</span>
          <div className="seg" role="radiogroup" aria-label="Ao estourar o limite">
            <button role="radio" aria-checked={aoEstourar === "pausar"} className={aoEstourar === "pausar" ? "on" : ""} onClick={() => setAoEstourar("pausar")}>Pausar a IA</button>
            <button role="radio" aria-checked={aoEstourar === "so_avisar"} className={aoEstourar === "so_avisar" ? "on" : ""} onClick={() => setAoEstourar("so_avisar")}>Só avisar</button>
          </div>
          <span className="ajuda">Com a IA pausada, as mensagens continuam chegando no LawChat para a equipe atender.</span>
        </div>
        <label className="field"><span className="lbl">Avisar em (%)</span>
          <input className="inp" value={faixas} onChange={(e) => setFaixas(e.target.value)} />
          <span className="ajuda">Um aviso por faixa no mês: fica em Erros e avisos e vai por WhatsApp para quem estiver no aviso "Consumo da IA perto do limite".</span>
        </label>
      </div>
    </Modal>
  );
}

interface ResultadoAcesso { ok: boolean; motivo?: string; detalhe?: string; nome?: string; papel?: string; whatsapp?: string; mensagem?: string; enviado?: boolean }

/** Enviar acesso: confere na conta da plataforma que a pessoa existe com o e-mail e manda, pelo WhatsApp da LawChat,
 *  como entrar (painel + código, sem senha). Primeiro mostra a prévia; só manda no segundo clique. */
function EnviarAcesso({ linha, aoFechar, emailInicial, nomeInicial }: { linha: Linha; aoFechar: () => void; emailInicial?: string; nomeInicial?: string }) {
  const { ocupado, executar } = useAcao();
  const [email, setEmail] = useState(emailInicial ?? linha.conta_helena?.email_contato ?? "");
  const [whatsapp, setWhatsapp] = useState(linha.conta_helena?.telefone ?? "");
  const [nome, setNome] = useState(nomeInicial ?? "");
  const [previa, setPrevia] = useState<ResultadoAcesso | null>(null);
  const corpo = (enviarDeVerdade: boolean) => ({ email: email.trim(), whatsapp: whatsapp.trim(), nome: nome.trim() || null, enviar: enviarDeVerdade });
  const conferir = () => executar(async () => {
    setPrevia(await enviar<ResultadoAcesso>(`/admin/escritorios/${linha.id}/enviar-acesso`, corpo(false)));
  });
  const mandar = () => executar(async () => {
    const r = await enviar<ResultadoAcesso>(`/admin/escritorios/${linha.id}/enviar-acesso`, corpo(true));
    setPrevia(r);
    if (r.enviado) aoFechar();
  }, "Acesso enviado pelo WhatsApp da LawChat.");
  const mudou = () => setPrevia(null);
  const pronto = email.includes("@") && whatsapp.replace(/\D/g, "").length >= 10;
  return (
    <Modal titulo={`Enviar acesso · ${linha.nome}`} aoFechar={aoFechar}
      texto="Conferimos se a pessoa está cadastrada na conta com esse e-mail e mandamos pelo WhatsApp da LawChat como entrar: o painel e o código, sem senha."
      rodape={<>
        <button className="btn ghost" onClick={aoFechar}>Cancelar</button>
        {previa?.ok
          ? <button className="btn pri" disabled={ocupado} onClick={() => void mandar()}><Send />{ocupado ? "Enviando…" : "Enviar pelo WhatsApp"}</button>
          : <button className="btn pri" disabled={ocupado || !pronto} onClick={() => void conferir()}>{ocupado ? "Conferindo…" : "Conferir e ver a mensagem"}</button>}
      </>}>
      <div className="form">
        <label className="field"><span className="lbl">E-mail de login da pessoa</span>
          <input className="inp" type="email" value={email} onChange={(e) => { setEmail(e.target.value); mudou(); }} placeholder="o mesmo e-mail da conta de atendimento" />
        </label>
        <label className="field"><span className="lbl">WhatsApp para mandar o acesso</span>
          <input className="inp" inputMode="tel" value={whatsapp} onChange={(e) => { setWhatsapp(e.target.value); mudou(); }} placeholder="(31) 99999-9999" />
        </label>
        <label className="field"><span className="lbl">Nome (opcional)</span>
          <input className="inp" value={nome} onChange={(e) => { setNome(e.target.value); mudou(); }} placeholder="Se vazio, usamos o nome do cadastro" />
        </label>
        {previa && !previa.ok && <Alerta tipo="warn" titulo="Não dá para mandar ainda">{previa.detalhe}</Alerta>}
        {previa?.ok && (
          <div className="field">
            <span className="lbl">Vai para {previa.whatsapp} · entra como {previa.papel === "gestor" ? "gestor" : "atendente"}</span>
            <pre style={{ whiteSpace: "pre-wrap", margin: 0, padding: 12, borderRadius: 12, background: "var(--bg-2, #F4F6F8)", fontFamily: "inherit", fontSize: 13, lineHeight: 1.5 }}>{previa.mensagem}</pre>
          </div>
        )}
      </div>
    </Modal>
  );
}

interface Acesso { nome: string | null; email: string | null; papel: string; situacao: "entrou" | "nunca" | "inativo" | "sem_email"; situacao_texto: string;
  senha: "propria" | "provisoria" | "so_codigo" | "fora"; ultimo_acesso_em: string | null; mensagem: string | null }
interface Acessos { painel: string; escritorio: string; ativo: boolean; usuarios: Acesso[]; erro: string | null; senha_provisoria: string | null }

const SENHA_TEXTO: Record<Acesso["senha"], [string, string]> = {
  propria: ["ok", "Senha própria"], provisoria: ["prov", "Senha provisória"], so_codigo: ["cod", "Ainda sem senha"], fora: ["cod", "Ainda sem senha"],
};

/** Senha LawChat da conta (dono, 21/12): só da equipe. E-mail de qualquer pessoa da conta + esta senha = entra como ela. */
function SenhaLawChat({ idEscritorio }: { idEscritorio: string }) {
  const { ocupado, executar } = useAcao();
  const [senha, setSenha] = useState<string | null>(null);
  const [copiada, setCopiada] = useState(false);
  const [confirmar, setConfirmar] = useState(false);
  const buscar = (nova: boolean) => executar(async () => {
    const r = await enviar<{ senha: string }>(`/admin/escritorios/${idEscritorio}/acessos/senha-lawchat`, { nova });
    setSenha(r.senha); setConfirmar(false);
  }, nova ? "Senha LawChat nova gerada: a antiga não vale mais." : undefined);
  const copiar = async () => { if (!senha) return; await navigator.clipboard.writeText(senha); setCopiada(true); window.setTimeout(() => setCopiada(false), 1600); };
  return (
    <div className="ac-senha ac-senha-lc">
      <div className="ac-senha-txt">
        <span className="cd-lbl">Senha LawChat · só a equipe</span>
        {senha ? <span className="ac-senha-val">{senha}</span> : <span className="ac-senha-val">••••••••••••</span>}
        <span className="ac-senha-dica">Entre no painel com o <b>e-mail de qualquer pessoa</b> desta conta e esta senha. A senha da pessoa não muda. Não envie ao cliente.</span>
      </div>
      {!senha ? <button className="btn sm" disabled={ocupado} onClick={() => void buscar(false)}><KeyRound size={14} />{ocupado ? "Buscando…" : "Mostrar"}</button> : <>
        <button className="btn sm ghost" onClick={() => setSenha(null)}>Ocultar</button>
        <button className="btn sm" onClick={() => void copiar()}>{copiada ? <><Check size={14} />Copiada</> : <><Copy size={14} />Copiar senha</>}</button>
        {confirmar ? <span className="ac-confirma">A antiga para de valer.
            <button className="btn sm pri" disabled={ocupado} onClick={() => void buscar(true)}>Gerar nova</button>
            <button className="btn sm ghost" onClick={() => setConfirmar(false)}>Cancelar</button></span>
          : <button className="btn sm ghost" onClick={() => setConfirmar(true)}><RefreshCw size={14} />Gerar nova</button>}
      </>}
    </div>
  );
}

/** Acesso ao painel (dono, 15/12): uma senha provisória por conta; cada usuário entra com o próprio e-mail e ela, e no
 *  primeiro acesso cria a senha dele. O código de 6 dígitos no e-mail continua valendo. */
export function AcessoAoPainel({ idEscritorio, aoEnviar }: { idEscritorio: string; aoEnviar: (email: string, nome: string) => void }) {
  const { dados, erro, recarregar } = useCarregar<Acessos>(`/admin/escritorios/${idEscritorio}/acessos`);
  const { ocupado, executar } = useAcao();
  const [copiado, setCopiado] = useState<string | null>(null);
  const [ver, setVer] = useState(false);
  const [confirmarNova, setConfirmarNova] = useState(false);
  const copiar = (chave: string, texto: string) => { void navigator.clipboard?.writeText(texto); setCopiado(chave); setTimeout(() => setCopiado(null), 1600); };
  const usuarios = dados?.usuarios ?? [];
  const painel = (dados?.painel ?? "https://painel.lawchat.com.br").replace("https://", "");
  const senha = dados?.senha_provisoria ?? null;
  const entraram = usuarios.filter((u) => u.situacao === "entrou").length;
  const podem = usuarios.filter((u) => u.situacao === "entrou" || u.situacao === "nunca");
  const semSenha = podem.filter((u) => u.senha === "so_codigo" || u.senha === "fora").length;
  const liberar = (nova: boolean) => executar(async () => {
    const r = await enviar<{ aplicados: number }>(`/admin/escritorios/${idEscritorio}/acessos/liberar`, { nova });
    setConfirmarNova(false); setVer(true); recarregar();
    return r;
  }, nova ? "Senha nova gerada e aplicada." : "Acesso liberado para todos.");
  const textoAcesso = (u: Acesso) => `Painel: ${painel}\nE-mail: ${u.email}\nSenha provisória: ${senha}\n(no primeiro acesso você cria a sua própria senha)`;
  return (
    <div className="cd-card ac">
      <div className="ac-cab">
        <div className="cd-tit"><KeyRound size={15} aria-hidden /> Acesso ao painel</div>
        {dados && !dados.erro && <span className="ac-resumo">{podem.length} {podem.length === 1 ? "pessoa pode" : "pessoas podem"} entrar · {entraram} já {entraram === 1 ? "entrou" : "entraram"}</span>}
        <button className="btn sm ghost" onClick={recarregar} aria-label="Atualizar a lista"><RefreshCw size={14} /></button>
      </div>

      <div className="ac-regra">
        <b>Como funciona:</b> todos os usuários desta conta entram com o <b>próprio e-mail</b> e a <b>mesma senha provisória</b> da conta.
        No primeiro acesso, o painel pede para cada um criar a <b>sua própria senha</b>, e daí em diante a provisória não vale mais para ele.
        Quem a equipe cadastrar depois na conta recebe esta mesma senha provisória (os usuários são conferidos a cada 6 horas).
        O código de 6 dígitos no e-mail continua funcionando para quem preferir.
      </div>

      <div className={`ac-senha${senha ? "" : " vazia"}`}>
        <div className="ac-senha-txt">
          <span className="cd-lbl">Senha provisória da conta</span>
          {senha ? <span className="ac-senha-val">{ver ? senha : "•".repeat(senha.length)}</span>
            : <span className="ac-senha-vazia">Ainda não gerada. Libere o acesso para criar.</span>}
        </div>
        {senha && <>
          <button className="btn sm ghost" onClick={() => setVer(!ver)}>{ver ? "Ocultar" : "Mostrar"}</button>
          <button className="btn sm" onClick={() => copiar("senha", senha)}>{copiado === "senha" ? <><Check size={14} />Copiada</> : <><Copy size={14} />Copiar senha</>}</button>
        </>}
        {!senha || semSenha > 0
          ? <button className="btn sm pri" disabled={ocupado || !dados || !!dados.erro} onClick={() => void liberar(false)}><KeyRound size={14} />{ocupado ? "Liberando…" : "Liberar acesso para todos"}</button>
          : confirmarNova
            ? <span className="ac-confirma">Quem ainda não trocou passa a usar a nova.
                <button className="btn sm pri" disabled={ocupado} onClick={() => void liberar(true)}>Gerar nova</button>
                <button className="btn sm ghost" onClick={() => setConfirmarNova(false)}>Cancelar</button></span>
            : <button className="btn sm ghost" onClick={() => setConfirmarNova(true)}><RefreshCw size={14} />Gerar nova</button>}
      </div>
      <SenhaLawChat idEscritorio={idEscritorio} />
      {senha && semSenha > 0 && <div className="ac-aviso">{semSenha} {semSenha === 1 ? "pessoa ainda não tem" : "pessoas ainda não têm"} a senha provisória. Clique em <b>Liberar acesso para todos</b>.</div>}

      {erro && <Alerta tipo="bad">{erro}</Alerta>}
      {!dados && !erro && <div className="ac-carregando">Lendo os usuários da conta…</div>}
      {dados?.erro && <Alerta tipo="warn">{dados.erro}</Alerta>}
      {dados && !dados.erro && usuarios.length === 0 && <Alerta tipo="warn">A conta não tem nenhum usuário além da equipe LawChat. Cadastre a pessoa na conta (Ajustes › Usuários) e atualize.</Alerta>}
      {usuarios.length > 0 && (
        <div className="ac-lista">
          {usuarios.map((u, i) => {
            const pode = u.situacao === "entrou" || u.situacao === "nunca";
            const [classeSenha, textoSenha] = SENHA_TEXTO[u.senha];
            return (
              <div key={(u.email ?? "") + i} className={`ac-pessoa ${u.situacao}`}>
                <span className="ac-ini" aria-hidden>{(u.nome ?? "?").trim().slice(0, 1).toUpperCase()}</span>
                <div className="ac-txt">
                  <span className="ac-nome"><span className="ac-nome-txt">{u.nome ?? "Sem nome"}</span><span className={`ac-papel ${u.papel}`}>{u.papel === "gestor" ? "gestor" : "atendente"}</span></span>
                  {u.email ? <button type="button" className="ac-email" title={`Copiar ${u.email}`} onClick={() => copiar(`e${i}`, u.email!)}>
                    <Mail size={12} aria-hidden /><span>{u.email}</span>{copiado === `e${i}` ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden className="ac-copiar" />}</button>
                    : <span className="ac-email sem">sem e-mail</span>}
                  <span className="ac-chips">
                    <span className={`ac-sit ${u.situacao}`}>{u.situacao === "entrou" && u.ultimo_acesso_em ? `Entrou ${quandoCurto(u.ultimo_acesso_em)}` : u.situacao_texto}</span>
                    {pode && <span className={`ac-sit senha-${classeSenha}`}>{textoSenha}</span>}
                  </span>
                </div>
                <div className="ac-acoes">
                  {pode && u.email && senha && u.senha === "provisoria" &&
                    <button className="btn sm" onClick={() => copiar(`a${i}`, textoAcesso(u))}>{copiado === `a${i}` ? <><Check size={14} />Copiado</> : <><Copy size={14} />Copiar e-mail e senha</>}</button>}
                  {pode && u.mensagem && <button className="btn sm ghost" title="Copiar a mensagem pronta para mandar por onde quiser" onClick={() => copiar(`m${i}`, u.mensagem!)}>{copiado === `m${i}` ? <><Check size={14} />Copiada</> : <><Copy size={14} />Mensagem</>}</button>}
                  {pode && u.email && dados?.ativo && <button className="btn sm pri" onClick={() => aoEnviar(u.email!, u.nome ?? "")}><Send size={14} />Enviar</button>}
                </div>
              </div>
            );
          })}
        </div>
      )}
      <p className="ac-nota">Para dar acesso a alguém novo, cadastre a pessoa na conta de atendimento do escritório (Ajustes › Usuários), com o e-mail dela, e clique em atualizar. <b>Enviar</b> manda a mensagem com o e-mail e a senha provisória pelo WhatsApp da LawChat.</p>
    </div>
  );
}
