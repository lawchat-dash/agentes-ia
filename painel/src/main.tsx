import { Component, StrictMode, Suspense, lazy as lazyReact, useEffect, useState, type ComponentType, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import "./index.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import "./estilo.css";
import "./estilo-navegacao.css";

// Depois de um deploy, uma aba aberta antes ainda pede os arquivos da versão antiga (que não existem mais) ao abrir
// uma tela: a página ficava em branco. Quando isso acontece, recarrega uma vez para pegar a versão nova.
function recarregarParaVersaoNova() {
  try {
    const ultima = Number(sessionStorage.getItem("agentesia_recarga_versao") || 0);
    if (Date.now() - ultima < 30_000) return false;
    sessionStorage.setItem("agentesia_recarga_versao", String(Date.now()));
  } catch { /* sem sessionStorage: recarrega mesmo assim */ }
  window.location.reload();
  return true;
}
window.addEventListener("vite:preloadError", (e) => { if (recarregarParaVersaoNova()) e.preventDefault(); });

// Baixar o arquivo de uma tela pode falhar por um instante (deploy trocando a versão, rede piscando): tenta de novo
// antes de desistir. Se continuar falhando, a CaixaDeErroDaTela mostra um aviso com "Recarregar" em vez de deixar a
// tela presa no carregamento.
function lazy<T extends ComponentType<any>>(importar: () => Promise<{ default: T }>) {
  return lazyReact(async () => {
    let ultimoErro: unknown;
    for (const espera of [0, 1000, 3000]) {
      if (espera) await new Promise((ok) => window.setTimeout(ok, espera));
      try {
        const m = await importar();
        if (m && m.default) return m;
      } catch (erro) { ultimoErro = erro; }
    }
    throw ultimoErro ?? new Error("Não deu para abrir esta tela.");
  });
}

class CaixaDeErroDaTela extends Component<{ chave: string; children: ReactNode }, { erro: boolean; chave: string }> {
  state = { erro: false, chave: this.props.chave };
  static getDerivedStateFromError() { return { erro: true }; }
  static getDerivedStateFromProps(p: { chave: string }, s: { erro: boolean; chave: string }) {
    return p.chave !== s.chave ? { erro: false, chave: p.chave } : null;   // mudou de tela: tenta de novo
  }
  componentDidCatch(erro: unknown) { console.error("tela falhou ao abrir", erro); }
  render() {
    if (!this.state.erro) return this.props.children;
    return (
      <div className="card" style={{ padding: 24, maxWidth: 520, margin: "40px auto", textAlign: "center" }}>
        <h3 style={{ margin: "0 0 6px" }}>Não deu para abrir esta tela</h3>
        <p className="muted" style={{ margin: "0 0 16px" }}>Pode ser uma atualização do painel ou a internet oscilando. Recarregue para tentar de novo.</p>
        <button className="btn primary" onClick={() => window.location.reload()}>Recarregar</button>
      </div>
    );
  }
}
import { enviar } from "./api";
import { Estrutura } from "./componentes/Estrutura";
import { Alerta, Carregando, Modal, ProvedorAvisos, useAcao } from "./componentes/ui";
import { ProvedorSessao, useSessao } from "./sessao";
import { PortaoGuia } from "@/components/dashboard/PortaoGuia";
import { PortaoCarregamento } from "./componentes/TelaCarregamento";
import { TelaEntrando } from "./telas/Atendimento";
import { CarregandoEntrada, Entrar } from "./telas/Entrar";
// Cada tela vira um arquivo JS próprio, baixado só quando a pessoa abre a tela (antes era um bundle único de ~2,5 MB).
const TelaAdminEscritorios = lazy(() => import("./telas/AdminEscritorios").then((m) => ({ default: m.TelaAdminEscritorios })));
const TelaAdminLogs = lazy(() => import("./telas/AdminLogs").then((m) => ({ default: m.TelaAdminLogs })));
const TelaAdminPlacar = lazy(() => import("./telas/AdminPlacar").then((m) => ({ default: m.TelaAdminPlacar })));
/** A tela Tempo real ocupa a área toda: enquanto o arquivo dela baixa, o carregamento da plataforma em vez do esqueleto. */
function AbrindoTela() {
  if (!/\/tempo-real$/.test(window.location.pathname)) return <Carregando />;
  return <div style={{ position: "relative", height: "calc(100dvh - 110px)" }}><TelaEntrando titulo="Abrindo o Tempo real" texto="Buscando com quem a IA está falando agora…" /></div>;
}
const TelaTempoRealDaConta = lazy(() => import("./telas/TempoRealDaConta").then((m) => ({ default: m.TelaTempoRealDaConta })));
const TelaAdminTempoReal = lazy(() => import("./telas/AdminTempoReal").then((m) => ({ default: m.TelaAdminTempoReal })));
const TelaAdminPlacarEscritorios = lazy(() => import("./telas/AdminPlacarEscritorios").then((m) => ({ default: m.TelaAdminPlacarEscritorios })));
import { ABAS_MONITORAMENTO, ABAS_PRODUTOS, ComAbas } from "./componentes/AbasGrupo";
const TelaAdminStatus = lazy(() => import("./telas/AdminStatus").then((m) => ({ default: m.TelaAdminStatus })));
const TelaAdminConfiguracoes = lazy(() => import("./telas/AdminConfiguracoes").then((m) => ({ default: m.TelaAdminConfiguracoes })));
const TelaAdminFollowup = lazy(() => import("./telas/AdminFollowup").then((m) => ({ default: m.TelaAdminFollowup })));
const TelaAgente = lazy(() => import("./telas/Agente").then((m) => ({ default: m.TelaAgente })));
const TelaAgenteNovo = lazy(() => import("./telas/AgenteNovo").then((m) => ({ default: m.TelaAgenteNovo })));
const TelaConfiguracoes = lazy(() => import("./telas/Configuracoes").then((m) => ({ default: m.TelaConfiguracoes })));
const TelaFerramentas = lazy(() => import("./telas/Ferramentas").then((m) => ({ default: m.TelaFerramentas })));
const TelaCentralAoVivo = lazy(() => import("./telas/CentralAoVivo").then((m) => ({ default: m.TelaCentralAoVivo })));
const TelaRoteiro = lazy(() => import("./telas/Roteiros").then((m) => ({ default: m.TelaRoteiro })));
const TelaRoteiros = lazy(() => import("./telas/Roteiros").then((m) => ({ default: m.TelaRoteiros })));
const TelaRoteirosGravacao = lazy(() => import("./telas/RoteiroGravacaoTela").then((m) => ({ default: m.TelaRoteirosGravacao })));
const TelaRoteiroGravacao = lazy(() => import("./telas/RoteiroGravacaoTela").then((m) => ({ default: m.TelaRoteiroGravacao })));
const TelaVozesProntas = lazy(() => import("./telas/RoteiroGravacaoTela").then((m) => ({ default: m.TelaVozesAntiga })));
const TelaFollowup = lazy(() => import("./telas/Followup").then((m) => ({ default: m.TelaFollowup })));
const TelaMensagensAgendadas = lazy(() => import("./telas/MensagensAgendadas").then((m) => ({ default: m.TelaMensagensAgendadas })));
const TelaBibliotecaMidia = lazy(() => import("./telas/BibliotecaMidia").then((m) => ({ default: m.TelaBibliotecaMidia })));
const TelaMinhaConta = lazy(() => import("./telas/MinhaConta").then((m) => ({ default: m.TelaMinhaConta })));
const TelaCrm = lazy(() => import("./telas/MinhaConta").then((m) => ({ default: m.TelaCrm })));
// Página-ponte do app "Controle da IA" na plataforma de atendimento: pública (usa o login do painel, se houver), sem menu.
const PonteControleIA = lazy(() => import("./componentes/PonteControleIA"));
const CentralAjuda = lazy(() => import("./ajuda/CentralAjuda"));
const TelaCentral = lazy(() => import("./telas/MinhaConta").then((m) => ({ default: m.TelaCentral })));
const TelaChatbots = lazy(() => import("./telas/MinhaConta").then((m) => ({ default: m.TelaChatbots })));
const TelaErros = lazy(() => import("./telas/Erros").then((m) => ({ default: m.TelaErros })));
const TelaRelatorioDashboard = lazy(() => import("./telas/RelatorioDashboard").then((m) => ({ default: m.TelaRelatorioDashboard })));
const TelaRelatorioCampanhas = lazy(() => import("./telas/RelatorioCampanhas").then((m) => ({ default: m.TelaRelatorioCampanhas })));
const TelaExecucoes = lazy(() => import("./telas/Execucoes").then((m) => ({ default: m.TelaExecucoes })));
const TelaHistorico = lazy(() => import("./telas/Historico").then((m) => ({ default: m.TelaHistorico })));
const TelaInicio = lazy(() => import("./telas/Inicio").then((m) => ({ default: m.TelaInicio })));
const TelaIntegracoes = lazy(() => import("./telas/Integracoes").then((m) => ({ default: m.TelaIntegracoes })));
const TelaModelos = lazy(() => import("./telas/Modelos").then((m) => ({ default: m.TelaModelos })));
const TelaModelo = lazy(() => import("./telas/Modelos").then((m) => ({ default: m.TelaModelo })));
const TelaEquipe = lazy(() => import("./telas/Equipe").then((m) => ({ default: m.TelaEquipe })));
const TelaAvisos = lazy(() => import("./telas/Avisos").then((m) => ({ default: m.TelaAvisos })));
const TelaCreditos = lazy(() => import("./telas/Creditos").then((m) => ({ default: m.TelaCreditos })));
const TelaDadosEscritorio = lazy(() => import("./components/dashboard/DadosEscritorio").then((m) => ({ default: m.TelaDadosEscritorio })));
const TelaAdminCobranca = lazy(() => import("./telas/AdminCobranca").then((m) => ({ default: m.TelaAdminCobranca })));
const Biblioteca = lazy(() => import("@/pages/Biblioteca"));
const BibliotecaDetalhes = lazy(() => import("@/pages/BibliotecaDetalhes"));
const MeusProdutos = lazy(() => import("@/pages/MeusProdutos"));
const AdminProdutos = lazy(() => import("@/pages/admin/AdminProdutos"));

/** Endereço antigo da tela Conversas (/conversas/<lead>): abre o chat do lead na Central de Atendimento. */
function ConversaAntiga() {
  const { id } = useParams();
  return <Navigate to={id ? `/atendimento?lead=${id}` : "/atendimento"} replace />;
}
const AdminProdutoEditor = lazy(() => import("@/pages/admin/AdminProdutoEditor"));
// Guia do primeiro login (tela cheia): o Painel inicial manda para cá quem ainda não terminou (telas/Inicio.tsx).
const Guia = lazy(() => import("@/pages/Guia"));
const AtivarGuiado = lazy(() => import("@/pages/AtivarGuiado"));
/** O wizard antigo (/ativar/:slug) virou a ativação guiada: todo link antigo cai nela, que retoma onde parou. */
function IrParaGuiada() {
  const { slug } = useParams();
  return <Navigate to={`/guia/ativar/${slug}`} replace />;
}
const ProdutoEditor = lazy(() => import("@/pages/ProdutoEditor"));

/**
 * Depois que o painel abre, baixa em horário ocioso os arquivos das telas do menu (um por vez): a primeira ida a cada
 * tela deixa de esperar o JS dela. Só as telas que o papel enxerga; falha de rede aqui é ignorada (a tela baixa de novo
 * quando for aberta). Com economia de dados ou rede lenta não baixa nada antes da hora; no celular, só os dois editores
 * pesados ficam de fora.
 */
function usePreCarregarTelas(ligado: boolean, podeGerir: boolean, admin: boolean) {
  useEffect(() => {
    const rede = (navigator as any).connection;
    if (!ligado || rede?.saveData || /2g|3g/.test(rede?.effectiveType ?? "")) return;
    const celular = window.matchMedia("(max-width: 820px)").matches;
    const telas: (() => Promise<unknown>)[] = [
      () => import("./telas/Inicio"), () => import("./telas/MinhaConta"),
      ...(podeGerir ? [
        () => import("@/pages/MeusProdutos"), () => import("@/pages/Biblioteca"),
        () => import("@/pages/BibliotecaDetalhes"), () => import("./telas/Ferramentas"), () => import("./telas/Creditos"),
        ...(celular ? [] : [() => import("@/pages/ProdutoEditor"), () => import("./telas/Agente")]),
        () => import("./telas/Integracoes"), () => import("./telas/Configuracoes"),
        () => import("./telas/Roteiros"), () => import("./telas/Historico"), () => import("./telas/Followup"), () => import("./telas/Avisos"), () => import("./telas/Erros"),
      ] : []),
      ...(admin ? [() => import("./telas/AdminEscritorios"), () => import("@/pages/admin/AdminProdutos")] : []),
    ];
    let cancelado = false;
    const ocioso = (fn: () => void) => ("requestIdleCallback" in window
      ? (window as any).requestIdleCallback(fn, { timeout: 3000 }) : (window as Window).setTimeout(fn, 300));
    const proxima = (i: number) => {
      if (cancelado || i >= telas.length) return;
      ocioso(() => { telas[i]().catch(() => undefined).finally(() => proxima(i + 1)); });
    };
    const inicio = window.setTimeout(() => proxima(0), 1500);   // deixa a primeira tela terminar de carregar antes
    return () => { cancelado = true; window.clearTimeout(inicio); };
  }, [ligado, podeGerir, admin]);
}

const TITULOS: [RegExp, string][] = [
  [/^\/$/, "Painel Inicial"], [/^\/agentes\/novo/, "Meus agentes › Criar"], [/^\/agentes\/./, "Meus agentes › Agente"], [/^\/agentes/, "Meus agentes"],
  [/^\/relatorios\/campanhas/, "Relatórios › Rastreamento de campanhas"], [/^\/relatorios/, "Relatórios › Dashboard"], [/^\/erros/, "Erros"], [/^\/atendimento/, "Central de Atendimento"],
  [/^\/biblioteca\/./, "Biblioteca › Produto"], [/^\/biblioteca/, "Biblioteca"], [/^\/meus-produtos/, "Meus agentes"],
  [/^\/integracoes/, "Integrações"], [/^\/avisos/, "Avisos no WhatsApp"], [/^\/configuracoes/, "Escritório"], [/^\/historico/, "Histórico"], [/^\/consumo/, "Créditos"], [/^\/dados-escritorio/, "Ajustes › Dados do escritório"], [/^\/ferramentas\/followup/, "Ferramentas › Follow-up"], [/^\/ferramentas\/midia/, "Ferramentas › Biblioteca de mídia"], [/^\/ferramentas\/notificacoes/, "Ferramentas › Central de notificações"], [/^\/ferramentas/, "Ferramentas"], [/^\/minha-conta/, "Minha Conta"], [/^\/crm/, "CRM"], [/^\/chatbots/, "Chatbots"], [/^\/admin\/cobranca/, "LawChat › Cobrança da IA"],
  [/^\/admin\/escritorios/, "LawChat › Escritórios"], [/^\/admin\/equipe/, "LawChat › Equipe"], [/^\/admin\/modelos/, "LawChat › Modelos de agente"],
  [/^\/admin\/produtos\/./, "LawChat › Produtos › Editar"], [/^\/admin\/produtos/, "LawChat › Produtos (catálogo)"], [/^\/admin\/erros/, "LawChat › Erros"], [/^\/admin\/execucoes/, "LawChat › Execuções"], [/^\/admin\/status/, "LawChat › Status da plataforma"], [/^\/admin\/followup/, "LawChat › Follow-up"],
];

function Titulo() {
  const { pathname } = useLocation();
  const titulo = TITULOS.find(([re]) => re.test(pathname))?.[1] ?? "";
  return <b>{titulo}</b>;
}

/** Senha provisória (dono, 15/12): quem entrou com a senha provisória da conta cria a própria antes de usar o painel.
 *  É obrigatório (sem "Depois"); a sessão já prova a provisória, então não pede para digitá-la de novo. */
function TrocarSenha() {
  const { eu, recarregar } = useSessao();
  const { ocupado, executar } = useAcao();
  const [nova, setNova] = useState("");
  const [confirma, setConfirma] = useState("");
  const [ver, setVer] = useState(false);
  if (!eu?.trocar_senha || eu.email.endsWith(".helena.local")) return null;
  const regras: [boolean, string][] = [
    [nova.length >= 8, "Pelo menos 8 caracteres"],
    [/[A-Za-z]/.test(nova) && /\d/.test(nova), "Letras e números"],
    [nova.length > 0 && nova === confirma, "As duas senhas iguais"],
  ];
  const pronta = regras.every(([ok]) => ok);
  const salvar = () => executar(async () => { await enviar("/senha", { nova }); await recarregar(); }, "Pronto! Sua senha foi criada.");
  return (
    <Modal titulo="Crie a sua senha" aoFechar={() => { /* obrigatório: só fecha salvando */ }}
      texto={<>Você entrou com a <b>senha provisória</b> da sua conta. Agora crie uma senha só sua: é com ela que você vai entrar daqui para frente.</>}
      rodape={<><span className="sp" /><button className="btn pri" disabled={ocupado || !pronta} onClick={() => void salvar()}>{ocupado ? "Salvando…" : "Criar minha senha"}</button></>}>
      <form className="form trocar-senha" onSubmit={(e) => { e.preventDefault(); if (pronta && !ocupado) void salvar(); }}>
        <div className="field"><span className="lbl">E-mail</span><div className="trocar-senha-email">{eu.email}</div></div>
        <label className="field"><span className="lbl">Nova senha</span>
          <div className="trocar-senha-campo">
            <input type={ver ? "text" : "password"} autoComplete="new-password" autoFocus value={nova} onChange={(e) => setNova(e.target.value)} />
            <button type="button" className="trocar-senha-ver" onClick={() => setVer(!ver)}>{ver ? "Ocultar" : "Mostrar"}</button>
          </div></label>
        <label className="field"><span className="lbl">Repita a nova senha</span>
          <input type={ver ? "text" : "password"} autoComplete="new-password" value={confirma} onChange={(e) => setConfirma(e.target.value)} /></label>
        <ul className="trocar-senha-regras">
          {regras.map(([ok, texto]) => <li key={texto} className={ok ? "ok" : ""}>{ok ? "✓" : "○"} {texto}</li>)}
        </ul>
        <button type="submit" hidden aria-hidden />
      </form>
    </Modal>
  );
}

function Rotas() {
  const { eu, carregando, admin, podeGerir, escritorio } = useSessao();
  const local = useLocation();
  usePreCarregarTelas(Boolean(eu), podeGerir, admin);
  if (carregando) return <CarregandoEntrada />;
  if (!eu) return <Entrar />;
  const precisaEscritorio = (tela: JSX.Element) => escritorio ? tela : <Alerta tipo="info">Abra uma conta em Admin › Contas (botão Acessar).</Alerta>;
  return (
    <CaixaDeErroDaTela chave={local.pathname}>
    <Suspense fallback={<CarregandoEntrada />}>
    <Routes>
      {/* Telas de tela cheia (fora da barra lateral), como no agents-lawchat-main */}
      {podeGerir && <>
        <Route path="/ativar/:slug" element={<IrParaGuiada />} />
        <Route path="/guia" element={precisaEscritorio(<Guia />)} />
        <Route path="/guia/ativar/:slug" element={precisaEscritorio(<AtivarGuiado />)} />
        <Route path="/meus-produtos/:id" element={precisaEscritorio(<ProdutoEditor />)} />
      </>}
      <Route path="*" element={<ComEstrutura />} />
    </Routes>
    </Suspense>
    </CaixaDeErroDaTela>
  );
}

function ComEstrutura() {
  const { admin, podeGerir, escritorio } = useSessao();
  const local = useLocation();
  const precisaEscritorio = (tela: JSX.Element) => escritorio ? tela : <Alerta tipo="info">Abra uma conta em Admin › Contas (botão Acessar).</Alerta>;
  return (
    <Estrutura titulo={<Titulo />}>
      <TrocarSenha />
      <PortaoGuia>
      <CaixaDeErroDaTela chave={local.pathname}>
      <Suspense fallback={<AbrindoTela />}>
      <Routes>
        <Route path="/" element={<TelaInicio />} />
        {/* A tela Conversas foi tirada: as conversas ficam só na Central de Atendimento. Links antigos vão para o chat do lead lá. */}
        <Route path="/conversas/:id?" element={<ConversaAntiga />} />
        <Route path="/atendimento" element={precisaEscritorio(<TelaCentral />)} />
        {/* Tempo real: o botão fica no trilho do Atendimento, que o atendente também tem (a rota da API é de todos os papéis).
            Só para quem gere, o clique do atendente caía no Painel inicial. */}
        <Route path="/atendimento/tempo-real" element={precisaEscritorio(<TelaTempoRealDaConta />)} />
        <Route path="/atendimento/visao-geral" element={<Navigate to="/atendimento/tempo-real" replace />} />
        <Route path="/ao-vivo" element={<Navigate to="/atendimento/tempo-real" replace />} />
        <Route path="/chatbots" element={precisaEscritorio(<TelaChatbots />)} />
        {/* Mensagem Agendada (16/12): dentro de Relatórios (dono); com ou sem IA, qualquer plano. */}
        <Route path="/relatorios/mensagens-agendadas" element={precisaEscritorio(<TelaMensagensAgendadas modo="relatorio" />)} />
        <Route path="/ferramentas/mensagens-agendadas" element={precisaEscritorio(<TelaMensagensAgendadas modo="ferramenta" />)} />
        <Route path="/mensagens-agendadas" element={<Navigate to="/relatorios/mensagens-agendadas" replace />} />
        {podeGerir && <>
          <Route path="/agentes" element={<Navigate to="/meus-produtos" replace />} />
          {/* ↑ "Meus agentes" é a lista única (Meus Produtos + Agentes): o /agentes antigo leva para lá. */}
          <Route path="/agentes/novo" element={precisaEscritorio(<TelaAgenteNovo />)} />
          <Route path="/agentes/:id" element={precisaEscritorio(<TelaAgente />)} />
          <Route path="/agentes/:id/:secao" element={precisaEscritorio(<TelaAgente />)} />
          <Route path="/erros" element={precisaEscritorio(<TelaErros />)} />
          <Route path="/integracoes" element={precisaEscritorio(<TelaIntegracoes />)} />
          <Route path="/avisos" element={precisaEscritorio(<TelaAvisos />)} />
          <Route path="/configuracoes" element={precisaEscritorio(<TelaConfiguracoes />)} />
          <Route path="/historico" element={precisaEscritorio(<TelaHistorico />)} />
          <Route path="/consumo" element={precisaEscritorio(<TelaCreditos />)} />
          <Route path="/dados-escritorio" element={precisaEscritorio(<TelaDadosEscritorio />)} />
          <Route path="/ferramentas" element={precisaEscritorio(<TelaFerramentas />)} />
          <Route path="/roteiros" element={precisaEscritorio(<TelaRoteirosGravacao />)} />
          <Route path="/roteiros/vozes" element={precisaEscritorio(<TelaVozesProntas />)} />
          <Route path="/roteiros/:produto" element={precisaEscritorio(<TelaRoteiroGravacao />)} />
          <Route path="/ferramentas/roteiros" element={precisaEscritorio(<TelaRoteiros />)} />
          <Route path="/relatorios/followup" element={precisaEscritorio(<TelaFollowup />)} />
          <Route path="/ferramentas/followup" element={<Navigate to="/relatorios/followup" replace />} />
          <Route path="/ferramentas/midia" element={precisaEscritorio(<TelaBibliotecaMidia />)} />
          <Route path="/ferramentas/notificacoes" element={precisaEscritorio(<TelaCentralAoVivo />)} />
          <Route path="/notificacoes" element={<Navigate to="/ferramentas/notificacoes" replace />} />
          <Route path="/followup" element={<Navigate to="/relatorios/followup" replace />} />
          <Route path="/follow-up" element={<Navigate to="/relatorios/followup" replace />} />
          <Route path="/midia" element={<Navigate to="/ferramentas/midia" replace />} />
          <Route path="/ferramentas/roteiros/:id" element={precisaEscritorio(<TelaRoteiro />)} />
          {/* Resumo de contrato agora fica dentro do produto (edição › Contrato), dono 11/12. */}
          <Route path="/ferramentas/resumo-contrato" element={<Navigate to="/meus-produtos" replace />} />
          <Route path="/ferramentas/resumo-contrato/:id" element={<Navigate to="/meus-produtos" replace />} />
          <Route path="/minha-conta" element={precisaEscritorio(<TelaMinhaConta />)} />
          <Route path="/minha-conta/:pagina" element={precisaEscritorio(<TelaMinhaConta />)} />
          <Route path="/crm" element={precisaEscritorio(<TelaCrm />)} />
          <Route path="/crm/:pagina" element={precisaEscritorio(<TelaCrm />)} />
          <Route path="/biblioteca" element={precisaEscritorio(<Biblioteca />)} />
          <Route path="/biblioteca/:slug" element={precisaEscritorio(<BibliotecaDetalhes />)} />
          <Route path="/meus-produtos" element={precisaEscritorio(<MeusProdutos />)} />
          <Route path="/relatorios" element={<Navigate to="/relatorios/dashboard" replace />} />
          <Route path="/relatorios/dashboard" element={precisaEscritorio(<TelaRelatorioDashboard />)} />
          <Route path="/relatorios/campanhas" element={precisaEscritorio(<TelaRelatorioCampanhas />)} />
        </>}
        {admin && <>
          <Route path="/admin/escritorios" element={<TelaAdminEscritorios />} />
          <Route path="/admin/equipe" element={<TelaEquipe />} />
          <Route path="/admin/modelos" element={<ComAbas abas={ABAS_PRODUTOS}><TelaModelos /></ComAbas>} />
          <Route path="/admin/modelos/:id" element={<TelaModelo />} />
          <Route path="/admin/erros" element={<ComAbas abas={ABAS_MONITORAMENTO}><TelaErros todos /></ComAbas>} />
          <Route path="/admin/execucoes" element={<ComAbas abas={ABAS_MONITORAMENTO}><TelaExecucoes /></ComAbas>} />
          <Route path="/admin/execucoes/:id" element={<ComAbas abas={ABAS_MONITORAMENTO}><TelaExecucoes /></ComAbas>} />
          <Route path="/admin/logs" element={<ComAbas abas={ABAS_MONITORAMENTO}><TelaAdminLogs /></ComAbas>} />
          <Route path="/admin/status" element={<ComAbas abas={ABAS_MONITORAMENTO}><TelaAdminStatus /></ComAbas>} />
          <Route path="/admin/tempo-real" element={<TelaAdminTempoReal />} />
          <Route path="/admin/placar" element={<TelaAdminPlacar />} />
          <Route path="/admin/configuracoes/:secao?" element={<TelaAdminConfiguracoes />} />
          <Route path="/admin/relatorio-diario" element={<Navigate to="/admin/configuracoes/relatorio" replace />} />
          <Route path="/admin/placar/escritorios" element={<TelaAdminPlacarEscritorios />} />
          <Route path="/admin/cobranca" element={<TelaAdminCobranca />} />
          <Route path="/admin/followup" element={<TelaAdminFollowup />} />
          <Route path="/admin/produtos" element={<ComAbas abas={ABAS_PRODUTOS}><AdminProdutos /></ComAbas>} />
          <Route path="/admin/planos" element={<Navigate to="/admin/cobranca?aba=planos" replace />} />
          <Route path="/admin/produtos/:id" element={<AdminProdutoEditor />} />
        </>}
        <Route path="/entrar" element={<Navigate to="/" replace />} />
        {/* Depois do login da equipe: a LawChat cai na área admin (como no sistema de referência). */}
        <Route path="/login" element={<Navigate to={admin ? "/admin/escritorios" : "/"} replace />} />
        <Route path="/superadmin" element={<Navigate to={admin ? "/admin/escritorios" : "/"} replace />} />
        <Route path="/acesso" element={<Navigate to={admin ? "/admin/escritorios" : "/"} replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </Suspense>
      </CaixaDeErroDaTela>
      </PortaoGuia>
    </Estrutura>
  );
}

// Telas copiadas do agents-lawchat-main usam React Query (sem nova tentativa automática, como lá). Voltar a uma tela
// mostra o dado guardado na hora: até staleTime nem pergunta ao servidor; depois mostra e atualiza por trás. gcTime
// longo: o dado de uma tela fechada continua guardado por 30 min (o padrão de 5 min fazia a volta cair no esqueleto).
const consultas = new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 30_000, gcTime: 30 * 60_000 } } });
// Qualquer POST/PUT/DELETE do painel (inclusive das telas sem React Query) marca tudo como velho, sem buscar agora:
// a próxima abertura de cada tela busca de novo (as mutações continuam invalidando o que é delas, como antes).
window.addEventListener("agentesia:alterou", () => { consultas.invalidateQueries({ refetchType: "none" }); });
// Saiu da conta: nada do usuário anterior fica guardado.
window.addEventListener("agentesia:sair", () => { consultas.clear(); });

const naPonte = window.location.pathname.replace(/\/+$/, "") === "/controle-ia/ponte";
// Central de ajuda pública (sem login), em /ajuda: tela própria, carregada à parte.
const naAjuda = /^\/ajuda(\/|$)/.test(window.location.pathname);
// Gravar o roteiro pelo celular (link do QR code), sem login: tela própria, sem o menu do painel.
const naGravacao = /^\/g\/[^/]+/.test(window.location.pathname);
const GravarCelular = lazy(() => import("./pages/GravarCelular"));
createRoot(document.getElementById("raiz")!).render(naGravacao ? (
  <StrictMode><Suspense fallback={null}><GravarCelular /><Toaster position="top-center" closeButton /></Suspense></StrictMode>
) : naPonte ? (
  <StrictMode><Suspense fallback={null}><PonteControleIA /></Suspense></StrictMode>
) : naAjuda ? (
  <StrictMode><Suspense fallback={null}><CentralAjuda /></Suspense></StrictMode>
) : (
  <StrictMode>
    <QueryClientProvider client={consultas}>
      <TooltipProvider delayDuration={200}>
        <BrowserRouter>
          <ProvedorAvisos>
            <ProvedorSessao>
              {/* Abertura animada por cima do app enquanto a sessão, a primeira tela e os dados iniciais carregam. */}
              <PortaoCarregamento>
                <Rotas />
              </PortaoCarregamento>
            </ProvedorSessao>
          </ProvedorAvisos>
        </BrowserRouter>
        <Toaster position="top-right" closeButton />
      </TooltipProvider>
    </QueryClientProvider>
  </StrictMode>
));
