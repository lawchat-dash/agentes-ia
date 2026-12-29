import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import AnimatedList from "@/components/reactbits/AnimatedList";
import { NomeDoEscritorio } from "./nomeEscritorio";
import { PAGINAS_CONFIG, PAGINAS_CONTA, PAGINAS_CRM } from "../telas/MinhaConta";
import { CamadaLawChat, preabrirLawChat } from "./camadaLawChat";
import { estiloDaCentral, estiloDoQuadro, estiloDoQuadroConfig } from "../telas/Atendimento";
import { createPortal } from "react-dom";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { MotionConfig } from "framer-motion";
import { Radio, BarChart3, Cpu, Workflow, Activity, Headset, Bot, Building2, ChevronDown, ChevronRight, Home, LayoutGrid, Library, LogOut, Target, ShieldCheck, Wrench, PlugZap, ScrollText, Search, Settings, TriangleAlert, Undo2, Users, Wallet, Waypoints, Trophy, Send, CalendarClock } from "lucide-react";
import { NOME_PAPEL } from "../api";
import iconeLawChat from "@/assets/lawchat-icone.svg";
import escritaLawChat from "@/assets/lawchat-escrita.svg";
import fotoLawChat from "@/assets/lawchat-perfil.jpg";
import { ImpersonationBanner } from "@/components/admin/ImpersonationBanner";
import { useSessao } from "../sessao";
import { Modal, useCarregar } from "./ui";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { AvisoSaldo, useVerCreditos } from "./AvisoSaldo";
import { SaldoTopo } from "./SaldoTopo";
import { CentralNotificacoes } from "./CentralNotificacoes";
import { ABAS_MONITORAMENTO, ABAS_PRODUTOS, type Aba } from "./AbasGrupo";
import { useCelular } from "@/lib/celular";
import { ajustarConteudo } from "@/lib/ajustesCelular";
import { AcoesDaHelena } from "./celular/AcoesDaHelena";
import { BarraCelular, type AbaCelular } from "./celular/BarraCelular";
import { FaixaCelular, type SecaoCelular } from "./celular/FaixaCelular";
import { MaisCelular, type GrupoMais } from "./celular/MaisCelular";
import { PuxarParaAtualizar } from "./celular/PuxarParaAtualizar";
import { TopoCelular } from "./celular/TopoCelular";
import { RodinhaDaConversa } from "./celular/RodinhaDaConversa";
import { useTrocaDeTela } from "./celular/trocaDeTela";
// Visual: brilho dos botões (um ouvinte só) e o acabamento geral (fundo, cartões, cabeçalhos, estados vazios).
import "@/lib/brilhoBotoes";
import "../estilo-polimento.css";
import "../estilo-celular-telas.css";
import { GuiaRealce } from "./GuiaRealce";

/*
 * Casca do painel. No computador: menu no topo (estilo-navegacao.css, classes "lc-*"). No celular: topo compacto, barra
 * de baixo e o "Mais" com o menu inteiro (pasta celular/, estilo-celular.css, classes "cel-*"), a partir dos mesmos
 * itens: um item novo no menu aparece nos dois.
 */

export { NomeDoEscritorio } from "./nomeEscritorio";

interface Item { para: string; rotulo: string; icone: ReactNode; contador?: number; grupo?: string; selo?: string;
  /** Outras telas que acendem este item (13/12: itens do superadmin que juntam várias telas em abas). */
  tambem?: string[] }
function iniciaisDe(nome: string): string {
  const partes = nome.trim().split(/\s+/);
  return ((partes[0]?.[0] ?? "") + (partes.length > 1 ? partes[partes.length - 1][0] : "")).toUpperCase() || "?";
}

export function Estrutura({ titulo, children }: { titulo: ReactNode; children: ReactNode }) {
  const { eu, admin, lawchat, podeGerir, escritorio, escritorioLawchat, trocarEscritorio, trocarVisao, visao, sair } = useSessao();
  const local = useLocation();
  // Central de Atendimento (LawChat embutida): ocupa a tela inteira.
  // Telas da LawChat (Central, CRM, Ajustes): abrem embaixo do menu do topo, ocupando a altura toda.
  const telaLawChat = /^\/(atendimento|crm|minha-conta|chatbots)(\/|$)/.test(local.pathname);
  // Ao abrir o sistema, as telas da LawChat entram por trás, uma de cada vez (Central primeiro), e ficam montadas:
  // ao clicar, já estão prontas. Atualizar a página (F5) faz de novo.
  const { podeGerir: gestorDaConta } = useSessao();
  const celular = useCelular();
  useEffect(() => {
    // No celular a camada abre por trás só as principais (telasDoCelular): dez de uma vez não cabem na memória do aparelho.
    if (!escritorio) return;
    const t = window.setTimeout(() => {
      preabrirLawChat([{ codigo: "atendimento", titulo: "Central de Atendimento", estilo: estiloDaCentral }]);
      if (!gestorDaConta) return;
      // Todas as telas da LawChat entram por trás (uma de cada vez, a Central primeiro), já durante a tela de
      // carregamento: ao clicar, já estão prontas. O dono prefere isso a abrir no clique.
      preabrirLawChat([
        { codigo: "chatbots", titulo: "Chatbots", estilo: estiloDoQuadro },
        ...PAGINAS_CRM.map((p) => ({ codigo: p.codigo, titulo: p.rotulo, estilo: estiloDoQuadro })),
        ...PAGINAS_CONTA.filter((p) => p.codigo !== "ia" && p.codigo !== "conta").map((p) => ({ codigo: p.codigo, titulo: p.rotulo, estilo: estiloDoQuadro })),
        ...PAGINAS_CONFIG.map((p) => ({ codigo: p.codigo, titulo: p.rotulo, estilo: estiloDoQuadroConfig })),
      ]);
    }, celular ? 900 : 300);
    return () => window.clearTimeout(t);
  }, [escritorio, gestorDaConta, celular]);
  const [mais, setMais] = useState(false);
  const [busca, setBusca] = useState(false);
  const [ajuda, setAjuda] = useState(false);
  const escritorios = useCarregar<{ id: string; nome: string }[]>(lawchat ? "/admin/escritorios" : null, [escritorio, local.pathname === "/admin/escritorios"]);
  // Só o contador de erros do menu (uma consulta). Antes pedia o /inicio inteiro, que a tela Início também pede.
  const resumo = useCarregar<{ erros_abertos: number }>(escritorio && podeGerir ? "/inicio/contadores" : null, [escritorio, visao]);
  const nomeEscritorio = (escritorios.dados ?? []).find((e) => e.id === escritorio)?.nome ?? eu?.nome_escritorio ?? "este escritório";
  // Equipe LawChat "como cliente": vê exatamente o que o cliente vê (sem seletor nem grupo LawChat).
  const impersonando = lawchat && Boolean(escritorio) && visao !== "lawchat";
  // Equipe LawChat na conta de um cliente, mesmo na visão Admin (pedido do dono, 10/12): a pílula mostra de quem é a conta.
  const naContaDoCliente = lawchat && Boolean(escritorio) && escritorio !== escritorioLawchat;
  useEffect(() => { setMais(false); }, [local.pathname, celular]);
  // Troca de tela: o conteúdo entra com um fade curto subindo (só visual; não remonta nada).
  const refPagina = useRef<HTMLElement>(null);
  const refRolagem = useRef<HTMLDivElement>(null);
  const primeiraTela = useRef(true);
  const chaveTela = local.pathname.split("/").filter((p) => p && !/^[0-9a-f-]{20,}$/i.test(p)).slice(0, 2).join("/");
  useEffect(() => {
    if (primeiraTela.current) { primeiraTela.current = false; return; }
    const el = refPagina.current;
    if (!el || celular || telaLawChat || typeof el.animate !== "function") return;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    el.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 300, easing: "cubic-bezier(.22, 1, .36, 1)" });
  }, [chaveTela]); // eslint-disable-line react-hooks/exhaustive-deps
  useTrocaDeTela(refPagina, celular);
  useEffect(() => (celular ? ajustarConteudo() : undefined), [celular]);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setBusca(true); }
    };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, []);

  const navegarConta = useNavigate();
  // Sai do superadmin para a conta da própria LawChat (ou fica no escritório aberto, se não houver).
  const voltarParaConta = () => {
    if (escritorioLawchat) trocarEscritorio(escritorioLawchat);
    trocarVisao("lawchat");
    navegarConta("/");
  };
  /** Sai da conta do cliente (a pílula amarela do topo; no celular, a faixa amarela). */
  const sairDaContaDoCliente = () => {
    if (escritorioLawchat) trocarEscritorio(escritorioLawchat);
    trocarVisao("lawchat");
    navegarConta("/admin/escritorios", { replace: true });
  };
  const erros = resumo.dados?.erros_abertos ?? 0;
  // Modo superadmin: a equipe LawChat clicou em "Admin" (telas /admin/...). O menu troca para as funções de admin.
  const modoAdmin = lawchat && !impersonando && local.pathname.startsWith("/admin");
  const grupos: { titulo: string; itens: Item[] }[] = [];
  if (modoAdmin) {
    grupos.push({ titulo: "Superadmin", itens: [
      { para: "/admin/escritorios", rotulo: "Contas", icone: <Building2 className="i" /> },
      { para: "/admin/placar", rotulo: "Placar da IA", icone: <Trophy className="i" /> },
      // 19/12 (dono): os leads com quem a IA está falando agora, por agente, com a fase de cada resposta.
      { para: "/admin/tempo-real", rotulo: "Tempo real", icone: <Radio className="i" /> },
      // 13/12 (dono): um item por assunto, com abas dentro (Modelos em Produtos; Recargas e Planos no Financeiro;
      // Status, Erros, Execuções e Logs no Monitoramento).
      { para: "/admin/produtos", rotulo: "Produtos", icone: <LayoutGrid className="i" />, tambem: ["/admin/modelos"] },
      { para: "/admin/cobranca", rotulo: "Financeiro", icone: <Wallet className="i" />, tambem: ["/admin/planos"] },
      { para: "/admin/status", rotulo: "Monitoramento", icone: <Activity className="i" />, tambem: ["/admin/erros", "/admin/execucoes", "/admin/logs"] },
      { para: "/admin/equipe", rotulo: "Usuários admin", icone: <Users className="i" /> },
      // 13/12 (dono): ajustes da plataforma, como as Configurações da conta (primeiro item: o Relatório diário).
      { para: "/admin/configuracoes/relatorio", rotulo: "Configurações", icone: <Settings className="i" />, tambem: ["/admin/configuracoes", "/admin/relatorio-diario"] },
    ] });
  } else {
    const itens: Item[] = [];
    if (escritorio) {
      itens.push({ para: "/", rotulo: "Painel Inicial", icone: <Home className="i" /> });
      // 17/12 (dono): o Ao vivo com a IA fica dentro do Atendimento (trilho escuro à esquerda da Central e Visão geral).
      itens.push({ para: "/atendimento", rotulo: "Atendimento", icone: <Headset className="i" />, tambem: ["/atendimento/tempo-real"] });
      itens.push({ para: "/crm/paineis", rotulo: "CRM", icone: <Workflow className="i" /> });
      if (podeGerir) itens.push({ para: "/relatorios/dashboard", rotulo: "Relatórios", icone: <BarChart3 className="i" /> });
      // Apps (selo NOVO): Meus agentes, Biblioteca e Ferramentas numa lista só (os agentes de IA ficam aqui dentro).
      if (podeGerir) itens.push(
        { para: "/meus-produtos", rotulo: "Apps", icone: <LayoutGrid className="i" />, selo: "NOVO" },
        { para: "/minha-conta/usuarios", rotulo: "Ajustes", icone: <Settings className="i" /> },
      );
    }
    grupos.push({ titulo: "Menu", itens });
  }
  const todosItens = grupos.flatMap((g) => g.itens.map((i) => ({ ...i, grupo: g.titulo })));
  const filhosVisiveis = useFilhosVisiveis();
  // Busca (Ctrl K): também as telas de dentro de CRM, Apps e Ajustes (o grupo aparece ao lado de cada uma).
  const itensDaBusca: Item[] = todosItens.flatMap((i) => {
    const grupo = GRUPOS_DO_MENU[i.para];
    if (!grupo) return [{ ...i, grupo: "Menu" }];
    return filhosVisiveis(grupo).map((f) => ({ para: f.para, rotulo: f.rotulo, icone: f.icone, grupo: i.rotulo }));
  });
  const subtitulo = lawchat && !impersonando ? "Equipe LawChat" : impersonando ? nomeEscritorio : eu?.nome_escritorio ?? "";

  // Celular: a barra de baixo tem as telas de todo dia; o resto do menu (os mesmos itens) fica no "Mais".
  const daConta = lawchat && !impersonando && !modoAdmin;
  const faixa = celular ? FAIXAS_CELULAR.find((f) => f.dentro.test(local.pathname)) : undefined;
  const abasDoCelular: AbaCelular[] = modoAdmin || !escritorio ? ABAS_ADMIN_CELULAR : ABAS_CONTA_CELULAR.filter((a) => podeGerir || a.chave !== "relatorios");
  const gruposDoMais: GrupoMais[] = modoAdmin ? [
    { linhas: todosItens.filter((i) => !ABAS_DO_ITEM[i.para]) },
    ...todosItens.filter((i) => ABAS_DO_ITEM[i.para]).map((i) => ({ titulo: i.rotulo, linhas: ABAS_DO_ITEM[i.para] })),
    { linhas: [{ para: "/", rotulo: "Voltar para a conta LawChat", icone: <Undo2 />, aoTocar: voltarParaConta }] },
  ] : [
    ...(daConta ? [{ linhas: [{ para: "/admin/escritorios", rotulo: "Superadmin", icone: <ShieldCheck /> }] }] : []),
    { linhas: todosItens.filter((i) => !GRUPOS_DO_MENU[i.para]) },
    ...todosItens.filter((i) => GRUPOS_DO_MENU[i.para]).map((i) => ({ titulo: i.rotulo, linhas: filhosVisiveis(GRUPOS_DO_MENU[i.para]) })),
    ...(podeGerir && escritorio ? [{ linhas: [{ para: "/configuracoes", rotulo: "Configurações do escritório", icone: <Settings /> }] }] : []),
  ].filter((g) => g.linhas.length > 0);

  // Busca, avisos, Admin, ajuda e a foto: na barra do topo e também na faixa da Central de Atendimento.
  const acoesTopo = (
    <>
        <button type="button" className="lc-busca" onClick={() => setBusca(true)} aria-label="Buscar em tudo (Ctrl K)">
          <Search /><span>Buscar em tudo</span><kbd>Ctrl K</kbd>
        </button>
        <div className="lc-pilula">
          {/* Sino: central de notificações da IA (lead qualificado, IA pausada, contrato). Os erros técnicos entram só
              para a equipe LawChat na visão dela; na visão de cliente (e para o cliente), só as notificações de negócio. */}
          {/* O sino não soma os erros da IA (dono, 11/12): eles ficam só em Erros da IA. */}
          {escritorio && <CentralNotificacoes escritorio={escritorio} />}
          {lawchat && !impersonando && !modoAdmin && (
            <Link to="/admin/escritorios" className="lc-btn-admin" title="Entrar no modo superadmin"><ShieldCheck />Admin</Link>
          )}
          {eu && (
            // 15/12 (dono): a foto do topo abre o menu da conta, com "Sair da conta" (no menu do topo não há a barra
            // lateral, onde o Sair ficava).
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button type="button" className="lc-topo-av lc-topo-av-btn" title={`${eu.nome} · ${NOME_PAPEL[eu.papel]}`} aria-label="Menu da conta">
                  {lawchat ? <img src={fotoLawChat} alt="" className="lc-av-foto" /> : iniciaisDe(eu.nome)}
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" sideOffset={8} className="lc-menu-conta">
                <DropdownMenuLabel className="lc-menu-conta-quem">
                  <b>{eu.nome}</b>
                  <span>{NOME_PAPEL[eu.papel]}{subtitulo ? ` · ${subtitulo}` : ""}</span>
                  {!eu.email.endsWith(".helena.local") && <small>{eu.email}</small>}
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                {podeGerir && escritorio && (
                  <DropdownMenuItem onSelect={() => navegarConta("/configuracoes")}><Settings size={15} />Configurações</DropdownMenuItem>
                )}
                <DropdownMenuItem onSelect={() => void sair()} className="lc-menu-conta-sair"><LogOut size={15} />Sair da conta</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
    </>
  );

  return (<>
    <CamadaLawChat escritorio={escritorio || null} escondida={false} />
        {busca && createPortal(<BuscaRapida itens={itensDaBusca} aoFechar={() => setBusca(false)} />, document.body)}
        {ajuda && (
          <Modal titulo="Ajuda rápida" aoFechar={() => setAjuda(false)} rodape={<><span className="sp" /><button className="btn pri" onClick={() => setAjuda(false)}>Entendi</button></>}>
            <div className="form">
              <p className="sec" style={{ margin: 0 }}><b>Ctrl K</b> abre a busca de telas. O <b>botão redondo</b> no canto abre os atalhos.</p>
              <p className="sec" style={{ margin: 0 }}>Para colocar um agente no ar: <b>Painel Inicial</b> → <b>Primeiros passos</b> mostra a linha completa. Para o agente: <b>Apps</b> → <b>Biblioteca</b> → escolha o produto → <b>Ativar produto</b>. Follow-up, Automação e Histórico ficam no cartão de cada agente.</p>
              <p className="sec" style={{ margin: 0 }}>As conversas ficam na <b>Central de Atendimento</b>. Aqui ficam a IA, a configuração e o acompanhamento.</p>
            </div>
          </Modal>
        )}
    {(
    <MotionConfig reducedMotion="user">
      <div className={`lc-casca${modoAdmin ? " lc-superadmin" : ""}`}>
        {/* Degradê verde usado pelos ícones ativos (stroke: url(#lc-grad-icone)). */}
        <svg className="lc-defs" width="0" height="0" aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id="lc-grad-icone" gradientUnits="userSpaceOnUse" x1="2" y1="2" x2="22" y2="22">
              <stop offset="0" stopColor="#3BE062" />
              <stop offset="0.5" stopColor="#00BC33" />
              <stop offset="1" stopColor="#00852A" />
            </linearGradient>
          </defs>
        </svg>

        <div className="lc-conteudo">
          {celular ? (
            <TopoCelular conta={!modoAdmin && (impersonando || naContaDoCliente) ? nomeEscritorio : null} superadmin={modoAdmin} aoSairDaConta={sairDaContaDoCliente}
              inicio={daConta && !naContaDoCliente && <Link to="/admin/escritorios" className="cel-topo-bt" aria-label="Superadmin"><ShieldCheck aria-hidden /></Link>}
              acoes={<>
                <AcoesDaHelena />
                {escritorio && <CentralNotificacoes escritorio={escritorio} />}
              </>} />
          ) : (
          <header className={`lc-topo${impersonando || naContaDoCliente ? " com-conta" : ""}`}>
            <Link to="/" className="lc-topo-marca" title="Painel Inicial"><img src={iconeLawChat} alt="" className="lc-topo-simbolo" /><img src={escritaLawChat} alt="LawChat" className="lc-topo-escrita" /></Link>
            <MenuDoTopo itens={todosItens} />
            <nav className="lc-crumb" aria-label="Você está em">
              <span className="lc-crumb-esc">{escritorio ? nomeEscritorio : "LawChat"}</span>
              <ChevronRight className="lc-crumb-sep" aria-hidden />
              <span className="lc-crumb-atual">{titulo}</span>
            </nav>
            <div className="lc-sp" />
            {/* Equipe LawChat dentro da conta de um cliente (impersonate): pílula amarela forte, sempre à vista. */}
            {(impersonando || naContaDoCliente) && (
              <button type="button" className="lc-impersonando" title={`Você está na conta de ${nomeEscritorio}. Clique para voltar à LawChat.`}
                onClick={sairDaContaDoCliente}>
                <span className="lc-imp-ponto" aria-hidden />
                <span className="lc-imp-txt"><b>{nomeEscritorio}</b></span>
                <span className="lc-imp-sair">Sair</span>
              </button>
            )}
            {escritorio && podeGerir && !modoAdmin && <SaldoTopo key={`${escritorio}-${visao}`} escritorio={escritorio} />}
            {acoesTopo}
          </header>
          )}
          {/* A barra de abas do agente no topo saiu (pedido do dono): navega-se pelos cartões da página do agente e
              pelo "← voltar" de cada tela. */}
          {faixa && <FaixaCelular secoes={faixa.secoes} rotulo={faixa.rotulo} />}
          {!celular && <ImpersonationBanner nomeEscritorio={nomeEscritorio} />}
          {modoAdmin && !celular && (
            <div className="lc-faixa-superadmin" role="status">
              <ShieldCheck aria-hidden />
              <span><b>Modo superadmin</b> · as ações aqui valem para todos os escritórios</span>
              <button type="button" className="lc-faixa-voltar" onClick={voltarParaConta}>Voltar para a conta</button>
            </div>
          )}
          {escritorio && <AvisoSaldo key={`${escritorio}-${visao}`} escritorio={escritorio} podeGerir={podeGerir} />}
          {celular && !telaLawChat && <PuxarParaAtualizar rolagem={refRolagem} tela={local.pathname} />}
          <div className="scroll" ref={refRolagem}><main ref={refPagina} className={`page${telaLawChat ? " page-lawchat" : ""}`} key={`${escritorio}-${visao}`}>{children}</main></div>
          <GuiaRealce />
          {/* Atalhos num Dock (React Bits) no rodapé da área de conteúdo; aparece com o mouse perto da borda de baixo. */}
        </div>
        {celular && escritorio && !modoAdmin && <RodinhaDaConversa escritorio={escritorio} />}
        {celular && <BarraCelular abas={abasDoCelular} conta={`${escritorio}-${visao}`} maisAberto={mais} aoAbrirMais={() => setMais(true)} />}
      </div>
      {celular && (
        <MaisCelular aberto={mais} aoFechar={() => setMais(false)} grupos={gruposDoMais} aoSair={() => void sair()}
          pessoa={eu && { nome: eu.nome, papel: `${NOME_PAPEL[eu.papel]}${subtitulo ? ` · ${subtitulo}` : ""}`, email: eu.email.endsWith(".helena.local") ? null : eu.email,
            foto: <span className="lc-topo-av" aria-hidden>{lawchat ? <img src={fotoLawChat} alt="" className="lc-av-foto" /> : iniciaisDe(eu.nome)}</span> }} />
      )}
    </MotionConfig>
    )}
  </>);
}

/** Menu no topo (como o da LawChat, com as nossas cores): itens lado a lado; CRM e Ajustes abrem uma lista embaixo. */
function MenuDoTopo({ itens }: { itens: Item[] }) {
  const filhosVisiveis = useFilhosVisiveis();
  const local = useLocation();
  const [aberto, setAberto] = useState<string | null>(null);
  useEffect(() => { setAberto(null); }, [local.pathname, local.search]);
  useEffect(() => {
    if (!aberto) return;
    const fechar = (e: MouseEvent) => { if (!(e.target as HTMLElement).closest?.(".lc-mt-grupo")) setAberto(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setAberto(null); };
    document.addEventListener("mousedown", fechar);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", fechar); document.removeEventListener("keydown", esc); };
  }, [aberto]);
  const caminho = local.pathname;
  const busca = local.search;
  const ativo = (para: string, tambem?: string[]) => {
    if (tambem?.some((t) => caminho === t || caminho.startsWith(t + "/"))) return true;
    const [base, consulta] = para.split("?");
    // Itens com ?aba= (Recargas, Financeiro, Planos) dividem a mesma tela: aceso só o da aba aberta.
    if (consulta) {
      const aba = new URLSearchParams(consulta).get("aba");
      return caminho === base && (new URLSearchParams(busca).get("aba") ?? "carteiras") === aba;
    }
    if (base === "/") return caminho === "/";
    if (base === "/meus-produtos") return caminho.startsWith("/meus-produtos") || caminho.startsWith("/agentes");
    return caminho === base || caminho.startsWith(base + "/");
  };
  return (
    <nav className="lc-menu-topo" aria-label="Menu">
      {itens.map((i) => {
        const grupo = GRUPOS_DO_MENU[i.para];
        if (!grupo) {
          return (
            <Link key={i.para} to={i.para} className={`lc-mt-item${ativo(i.para, i.tambem) ? " on" : ""}`} aria-current={ativo(i.para, i.tambem) ? "page" : undefined}>
              {i.icone}<span>{i.rotulo}</span>
              {i.contador ? <em className="num">{i.contador > 99 ? "99+" : i.contador}</em> : null}
            </Link>
          );
        }
        const dentro = dentroDo(grupo, caminho);
        return (
          <div key={i.para} className="lc-mt-grupo">
            <button type="button" className={`lc-mt-item${dentro ? " on" : ""}${aberto === i.para ? " aberto" : ""}`}
              onClick={() => setAberto(aberto === i.para ? null : i.para)} aria-expanded={aberto === i.para} aria-haspopup="menu">
              {i.icone}<span>{i.rotulo}</span>{i.selo && <b className="lc-mt-selo">{i.selo}</b>}<ChevronDown size={14} className="lc-mt-seta" aria-hidden />
            </button>
            {aberto === i.para && (
              <div className="lc-mt-lista" role="menu">
                {filhosVisiveis(grupo).map((f) => (
                  <NavLink key={f.para} to={f.para} role="menuitem" className={({ isActive }) => (isActive ? "on" : "")}>
                    {f.icone}<span>{f.rotulo}</span>
                  </NavLink>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}

/** CRM e Minha Conta abrem uma lista no próprio menu: clica e vai direto para a tela. */
interface GrupoDoMenu { prefixo: string | string[]; filhos: { para: string; rotulo: string; icone: ReactNode }[] }
const dentroDo = (g: GrupoDoMenu, caminho: string) => (Array.isArray(g.prefixo) ? g.prefixo : [g.prefixo]).some((p) => caminho.startsWith(p));
const GRUPOS_DO_MENU: Record<string, GrupoDoMenu> = {
  "/meus-produtos": {
    prefixo: ["/meus-produtos", "/agentes", "/biblioteca", "/ferramentas", "/ativar", "/produtos", "/chatbots", "/roteiros"],
    filhos: [
      { para: "/meus-produtos", rotulo: "Agentes Inteligentes", icone: <Bot size={16} /> },
      { para: "/biblioteca", rotulo: "Biblioteca", icone: <Library size={16} /> },
      { para: "/ferramentas", rotulo: "Ferramentas", icone: <Wrench size={16} /> },
      { para: "/chatbots", rotulo: "Chatbots", icone: <Cpu size={16} /> },
    ],
  },
  "/relatorios/dashboard": {
    prefixo: "/relatorios",
    filhos: [
      { para: "/relatorios/dashboard", rotulo: "Dashboard", icone: <BarChart3 size={15} /> },
      { para: "/relatorios/followup", rotulo: "Follow-up", icone: <Send size={15} /> },
      { para: "/relatorios/mensagens-agendadas", rotulo: "Mensagens agendadas", icone: <CalendarClock size={15} /> },
      { para: "/relatorios/campanhas", rotulo: "UTM Campanhas", icone: <Target size={15} /> },
    ],
  },
  "/crm/paineis": { prefixo: "/crm", filhos: PAGINAS_CRM.map((p) => ({ para: `/crm/${p.codigo}`, rotulo: p.rotulo, icone: <p.icone size={15} /> })) },
  "/minha-conta/usuarios": {
    prefixo: ["/minha-conta", "/consumo", "/dados-escritorio", "/integracoes"],
    filhos: [
      ...PAGINAS_CONTA.map((p) => ({ para: `/minha-conta/${p.codigo}`, rotulo: p.rotulo, icone: <p.icone size={15} /> })),
      { para: "/dados-escritorio", rotulo: "Dados do escritório", icone: <Building2 size={15} /> },
      // Integrações (WhatsApp, CRM, ZapSign) também no menu: antes só pelo Dock e pelo botão redondo.
      { para: "/integracoes", rotulo: "Integrações", icone: <PlugZap size={15} /> },
      { para: "/consumo", rotulo: "Créditos da IA", icone: <Wallet size={15} /> },
    ],
  },
};

/** Os itens do grupo que esta pessoa pode ver: sem "Créditos da IA" para o cliente de saldo infinito (21/12). */
function useFilhosVisiveis() {
  const verCreditos = useVerCreditos();
  return (grupo: GrupoDoMenu) => grupo.filhos.filter((f) => f.para !== "/consumo" || verCreditos);
}

// ------------------------------------------------------------------ celular: o que vai na barra de baixo
const ABAS_CONTA_CELULAR: AbaCelular[] = [
  { chave: "inicio", rotulo: "Início", icone: <Home className="i" />, raiz: "/", dentro: /^\/$/ },
  { chave: "atendimento", rotulo: "Atendimento", icone: <Headset className="i" />, raiz: "/atendimento", dentro: /^\/atendimento(\/|$)/ },
  { chave: "crm", rotulo: "CRM", icone: <Workflow className="i" />, raiz: "/crm/paineis", dentro: /^\/crm(\/|$)/ },
  { chave: "relatorios", rotulo: "Relatórios", icone: <BarChart3 className="i" />, raiz: "/relatorios/dashboard", dentro: /^\/relatorios(\/|$)/ },
];
const ABAS_ADMIN_CELULAR: AbaCelular[] = [
  { chave: "contas", rotulo: "Contas", icone: <Building2 className="i" />, raiz: "/admin/escritorios", dentro: /^\/admin\/escritorios(\/|$)/ },
  { chave: "placar", rotulo: "Placar", icone: <Trophy className="i" />, raiz: "/admin/placar", dentro: /^\/admin\/placar(\/|$)/ },
  { chave: "tempo-real", rotulo: "Tempo real", icone: <Radio className="i" />, raiz: "/admin/tempo-real", dentro: /^\/admin\/tempo-real(\/|$)/ },
  { chave: "monitoramento", rotulo: "Monitorar", icone: <Activity className="i" />, raiz: "/admin/status", dentro: /^\/admin\/(status|erros|execucoes|logs)(\/|$)/ },
];
/** Telas irmãs: em vez de voltar ao menu para trocar, a faixa embaixo do topo. */
const FAIXAS_CELULAR: { dentro: RegExp; rotulo: string; secoes: SecaoCelular[] }[] = [
  { dentro: /^\/crm(\/|$)/, rotulo: "CRM", secoes: [...PAGINAS_CRM].reverse().map((p) => ({ para: `/crm/${p.codigo}`, rotulo: p.rotulo })) },
  { dentro: /^\/relatorios\//, rotulo: "Relatórios", secoes: GRUPOS_DO_MENU["/relatorios/dashboard"].filhos.map((f) => ({ para: f.para, rotulo: f.rotulo })) },
  { dentro: /^\/minha-conta\/(conta|horario|canais|consumo)$/, rotulo: "Conta", secoes: PAGINAS_CONFIG.map((p) => ({ para: `/minha-conta/${p.codigo}`, rotulo: p.rotulo })) },
  { dentro: /^\/admin\/(status|erros|execucoes|logs)$/, rotulo: "Monitoramento", secoes: ABAS_MONITORAMENTO },
  { dentro: /^\/admin\/(produtos|modelos)$/, rotulo: "Produtos", secoes: ABAS_PRODUTOS },
];
/** Itens do superadmin com abas dentro: no "Mais" cada aba tem a própria linha. */
const ICONE_DA_ABA: Record<string, ReactNode> = {
  "/admin/status": <Activity />, "/admin/erros": <TriangleAlert />, "/admin/execucoes": <Waypoints />, "/admin/logs": <ScrollText />,
  "/admin/produtos": <LayoutGrid />, "/admin/modelos": <Bot />,
};
const linhasDasAbas = (abas: Aba[]) => abas.map((a) => ({ ...a, icone: ICONE_DA_ABA[a.para] }));
const ABAS_DO_ITEM: Record<string, GrupoMais["linhas"]> = {
  "/admin/status": linhasDasAbas(ABAS_MONITORAMENTO), "/admin/produtos": linhasDasAbas(ABAS_PRODUTOS),
};

/** Busca de telas (Ctrl K): digita e vai. */
function BuscaRapida({ itens, aoFechar }: { itens: Item[]; aoFechar: () => void }) {
  const navegar = useNavigate();
  const [texto, setTexto] = useState("");
  const [indice, setIndice] = useState(0);
  const achados = useMemo(() => {
    const t = texto.trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
    return itens.filter((i) => !t || `${i.rotulo} ${i.grupo}`.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").includes(t));
  }, [itens, texto]);
  const ir = (i: Item | undefined) => { if (i) { navegar(i.para); aoFechar(); } };
  const entradas = useMemo(() => achados.map((i) => ({ id: i.para, icon: i.icone, title: i.rotulo, meta: i.grupo })), [achados]);
  return (
    <div className="ov busca-ov" onMouseDown={(e) => e.target === e.currentTarget && aoFechar()}>
      <div className="busca-caixa" role="dialog" aria-label="Buscar em tudo">
        <div className="busca-campo"><Search size={17} />
          <input autoFocus value={texto} placeholder="Buscar telas: agentes, integrações, avisos…" aria-label="Buscar"
            onChange={(e) => { setTexto(e.target.value); setIndice(0); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") aoFechar();
              if (e.key === "ArrowDown") { e.preventDefault(); setIndice((x) => Math.min(x + 1, achados.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setIndice((x) => Math.max(x - 1, 0)); }
              if (e.key === "Enter") ir(achados[indice]);
            }} />
          <kbd>Esc</kbd>
        </div>
        <div className="busca-lista busca-lista-animada">
          {/* Lista animada (AnimatedList do React Bits): entrada em cascata e seleção que desliza; as setas do campo movem a seleção. */}
          {achados.length === 0 ? <p className="muted" style={{ padding: 14, margin: 0 }}>Nada encontrado.</p> : (
            <AnimatedList items={entradas} selectedIndex={indice} onSelectedChange={(n) => { if (n >= 0) setIndice(n); }}
              onItemSelect={(_, n) => ir(achados[n])} enableArrowNavigation={false} theme="light" accentColor="#00bc33"
              frame={false} animation="slide" stagger={0.03} radius={10} gap={4} width="100%" maxHeight={420} fadeSize={28} />
          )}
        </div>
      </div>
    </div>
  );
}
