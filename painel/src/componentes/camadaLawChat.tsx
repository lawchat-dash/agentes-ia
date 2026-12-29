import { useEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type RefObject } from "react";
import { entrarNaCentral, semLoginIntegrado as erroSemLoginIntegrado } from "@/lib/central";
import { useLocation, useNavigate } from "react-router-dom";
import { RefreshCw, ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { Alerta } from "./ui";
import { MENSAGEM_POPUP_ABERTO } from "./ControleIA";
import { CORTE_DIREITA, TelaEntrando, estiloNoCelular, linkDaHelena } from "../telas/Atendimento";
import { ConversaAbrindo } from "./ConversaAbrindo";
import { buscarConversa } from "./conversasProntas";
import { noAplicativo, useCelular } from "@/lib/celular";
import { abrirTelaCheia, sairDaTelaCheia } from "@/lib/telaCheia";
import { podePreabrirNoCelular, preabrindoNoCelular } from "@/lib/memoriaDoCelular";

/**
 * Telas da LawChat (CRM, ajustes da conta) abertas dentro do painel, que FICAM MONTADAS depois da 1ª abertura.
 *
 * A página (Minha Conta, CRM) só desenha as abas e uma "vaga" vazia; a camada (montada uma vez na Estrutura, fora das
 * rotas) põe o quadro da LawChat em cima da vaga. Trocar de tela só esconde um quadro e mostra outro: voltar para uma
 * tela já aberta é instantâneo e não faz login de novo. Recomeça ao trocar de escritório ou fechar a aba do navegador.
 */

interface Vaga { codigo: string; titulo: string; estilo: CSSProperties; caixa: DOMRect | null }

let vaga: Vaga | null = null;
let pedidoDeRecarga: { codigo: string; vez: number } | null = null;
const ouvintes = new Set<() => void>();
const avisar = () => ouvintes.forEach((f) => f());
const assinar = (f: () => void) => { ouvintes.add(f); return () => { ouvintes.delete(f); }; };
const lerVaga = () => vaga;
const lerRecarga = () => pedidoDeRecarga;

/**
 * Abrir a conversa de um lead direto na Central (sino do topo: "Assumir conversa"). Quem pede guarda aqui o nome do
 * lead (só para o aviso, não vai na URL) e navega para /atendimento?lead=<id_lead>. A camada, ao ver o parâmetro,
 * espera o quadro da Central estar pronto e abre a conversa pelo endereço dela, aproveitando o login que já existe (28/12:
 * um login novo por conversa levava alguns segundos). Enquanto abre, um carregamento pequeno (ConversaAbrindo).
 * Login antigo, conversa sem endereço ou "Abrir de novo": pede um link de entrada novo (POST /atendimento/entrar com id_lead).
 * Sem atendimento aberto (404) ou erro: fica a Central normal e um aviso para abrir a conversa na lista.
 */
let conversaPedida: { idLead: string; nome: string } | null = null;
export function pedirConversaNaCentral(idLead: string, nome: string) { conversaPedida = { idLead, nome }; }
const LEAD_VALIDO = /^[0-9a-fA-F-]{36}$/;

/** Recarrega (com login novo) o quadro de uma tela. */
/** Telas pedidas para abrir por trás (Minha Conta abre todas de uma vez: trocar de aba já fica instantâneo). */
let preabrir: { codigo: string; titulo: string; estilo: CSSProperties }[] = [];
const lerPreabrir = () => preabrir;
export function preabrirLawChat(lista: { codigo: string; titulo: string; estilo: CSSProperties }[]) {
  const novas = lista.filter((x) => !preabrir.some((p) => p.codigo === x.codigo));
  if (novas.length) { preabrir = [...preabrir, ...novas]; avisar(); }
}

export function recarregarLawChat(codigo: string) {
  pedidoDeRecarga = { codigo, vez: (pedidoDeRecarga?.vez ?? 0) + 1 };
  avisar();
}

/** A tela da LawChat que está à vista (null: a tela é do próprio painel). */
export const useTelaLawChat = () => useSyncExternalStore(assinar, lerVaga);

/** A página marca onde o quadro da LawChat aparece (a vaga acompanha tamanho, rolagem e janela). */
export function useVagaLawChat(ref: RefObject<HTMLElement>, codigo: string, titulo: string, estilo: CSSProperties) {
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let quadro = 0;
    const medir = () => {
      cancelAnimationFrame(quadro);
      quadro = requestAnimationFrame(() => { vaga = { codigo, titulo, estilo, caixa: el.getBoundingClientRect() }; avisar(); });
    };
    medir();
    const obs = new ResizeObserver(medir);
    obs.observe(el);
    window.addEventListener("resize", medir);
    window.addEventListener("scroll", medir, true);
    return () => {
      cancelAnimationFrame(quadro);
      obs.disconnect();
      window.removeEventListener("resize", medir);
      window.removeEventListener("scroll", medir, true);
      if (vaga?.codigo === codigo) { vaga = null; avisar(); }
    };
    // estilo é constante por tela
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref, codigo, titulo]);
}

interface Quadro { codigo: string; titulo: string; estilo: CSSProperties; url: string | null; erro: string | null; pronto: boolean; vez: number;
  /** A conversa que está abrindo por trás (29/12): a tela de agora continua na frente e as duas trocam quando ela termina. */
  proximo?: { url: string | null; vez: number } | null }

/** Cada carga de tela tem o seu número: é ele que diz ao React qual quadro é novo e qual continua. */
let ultimaVez = 0;
/** Abaixo disso a plataforma vira tela de celular, sem a lista ao lado da conversa. */
const LARGURA_COM_LISTA = 960;
/**
 * Conversa direta: depois de "carregada", a plataforma ainda mostra a tela escura "Sincronizando" (medido em 29/12: carregou em 1,3 a
 * 2 s, chat na tela perto de 5,5 s). Ela não avisa quando acaba; a folga acompanha o tempo que ela levou para carregar neste computador.
 */
const folgaDaConversa = (carregouEm: number) => Math.min(7500, Math.max(4300, carregouEm * 2));
/** O último clique ou tecla no painel: as telas que entram por trás esperam a pessoa parar. */
let ultimoGesto = 0;
const SEM_MEXER_MS = 8000;
if (typeof window !== "undefined") for (const g of ["pointerdown", "keydown", "wheel"]) window.addEventListener(g, () => { ultimoGesto = Date.now(); }, { capture: true, passive: true });

/** Caminho de cada tela dentro da LawChat (o mesmo do servidor, app/gestao/rotas.py PAGINAS_DE_AJUSTES). */
const CAMINHOS: Record<string, string> = {
  atendimento: "/chat2/sessions", usuarios: "/settings/core/agents", equipes: "/settings/core/departments",
  modelos: "/settings/chat/templates", conta: "/settings/core/company", horario: "/settings/core/company/office-hours",
  canais: "/settings/core/company/channels", consumo: "/settings/core/company/balance", integracoes: "/integration",
  contatos: "/contacts", paineis: "/panels", chatbots: "/chatbots/list",
};

/**
 * LOGIN ÚNICO: todas as telas são do mesmo endereço da LawChat e dividem o mesmo login no navegador. Cada login
 * integrado novo derrubava o das telas já abertas (ficavam em branco). Agora só a 1ª tela faz o login; as outras
 * abrem direto no endereço dela, aproveitando a sessão. "Recarregar" de uma tela faz um login novo, se precisar.
 */
let origemLawChat: string | null = null;
let ultimaCaixa: { width: number; height: number } | null = null;
let loginPronto = false;
let loginEm = 0;
/** A Central já terminou de entrar uma vez: dali em diante, clicar em outra conversa não espera a anterior acabar de abrir. */
let centralEntrou = false;
const LOGIN_VALE_MS = 4 * 3_600_000;
/** A última conversa aberta pelo endereço. Pediram a mesma de novo: pode não ter aberto direito, então vai com login novo. */
let ultimaDireta: string | null = null;
// 12/12: a conta não tem login integrado na plataforma (a 1ª tela respondeu isso): as outras não são abertas por trás.
let semLoginIntegrado = false;

/** No celular, depois de mais tempo que isto com a tela apagada (ou em outro aplicativo) a LawChat reabre com um login
 *  novo ao voltar: a conexão das mensagens cai e a sessão da plataforma pode ter vencido. */
const PARADA_DEMAIS_MS = 30 * 60_000;

/** Telas que ficam prontas no celular. Contatos e Painéis andam juntos: quem está no CRM troca de um para o outro na hora. */
const telasDoCelular = (aberta?: string) => new Set(["atendimento", "paineis", ...(aberta === "paineis" ? ["contatos"] : []), ...(aberta ? [aberta] : [])]);

/** O link pedido é de uma conta que não está mais aberta: ignora. */
class OutraConta extends Error {}

export function CamadaLawChat({ escritorio, escondida }: { escritorio: string | null; escondida: boolean }) {
  const atual = useSyncExternalStore(assinar, lerVaga);
  const recarga = useSyncExternalStore(assinar, lerRecarga);
  const fila = useSyncExternalStore(assinar, lerPreabrir);
  const celular = useCelular();
  const [quadros, setQuadros] = useState<Record<string, Quadro>>({});
  // Popup do Controle da IA aberto na Central: a plataforma escurece a lista e a tampa branca ficaria clara por cima.
  const [popupIA, setPopupIA] = useState(false);
  useEffect(() => {
    let fim = 0;
    const ouvir = (e: MessageEvent) => {
      if (e.origin !== window.location.origin || e.data?.tipo !== MENSAGEM_POPUP_ABERTO) return;
      setPopupIA(true);
      window.clearTimeout(fim);
      fim = window.setTimeout(() => setPopupIA(false), 4000);     // sem batimento = popup fechado
    };
    window.addEventListener("message", ouvir);
    return () => { window.removeEventListener("message", ouvir); window.clearTimeout(fim); };
  }, []);
  // Zoom ou tamanho da janela mudando: a LawChat se redesenha e, por um instante, mostraria o que fica cortado.
  // Enquanto ajusta, a tela fica coberta; aparece de novo 0,45 s depois do último ajuste.
  const [ajustando, setAjustando] = useState(false);
  useEffect(() => {
    let t = 0;
    let largura = window.innerWidth;
    const aoMudar = () => {
      // No celular a altura muda a cada vez que o teclado abre: só girar o aparelho cobre a tela.
      if (celular && window.innerWidth === largura) return;
      largura = window.innerWidth;
      setAjustando(true); window.clearTimeout(t); t = window.setTimeout(() => setAjustando(false), 450);
    };
    window.addEventListener("resize", aoMudar);
    return () => { window.removeEventListener("resize", aoMudar); window.clearTimeout(t); };
  }, [celular]);
  const vezDaRecarga = useRef(0);
  // Conta aberta agora: o link de entrada pedido para a conta anterior que chega depois da troca não entra no quadro desta
  // (a equipe LawChat veria, e responderia, a Central do outro escritório com o nome deste no topo).
  const contaAtual = useRef(escritorio);
  contaAtual.current = escritorio;

  // "Assumir conversa" do sino: /atendimento?lead=... abre o chat do lead dentro do quadro da Central.
  const local = useLocation();
  const navegar = useNavigate();
  const naCentral = local.pathname === "/atendimento";
  const leadPedido = naCentral ? new URLSearchParams(local.search).get("lead") : null;
  const central = quadros.atendimento;
  const pedidoFeito = useRef<string | null>(null);
  const [abrindo, setAbrindo] = useState<{ id: string; nome: string } | null>(null);      // a conversa que está abrindo por trás
  useEffect(() => {
    if (!naCentral || !leadPedido || pedidoFeito.current === local.key) return;
    const nomePedido = conversaPedida?.idLead === leadPedido ? conversaPedida.nome : null;
    if (celular && LEAD_VALIDO.test(leadPedido)) abrirTelaCheia(nomePedido ?? "Lead", leadPedido);
    if (LEAD_VALIDO.test(leadPedido)) setAbrindo((a) => (a?.id === leadPedido ? a : { id: leadPedido, nome: nomePedido ?? "Lead" }));
    if (!central || (!central.erro && !central.pronto && !centralEntrou)) return;   // espera a Central terminar de entrar
    if (central.proximo?.url && ultimaDireta === leadPedido) { navegar("/atendimento", { replace: true }); return; }      // clicou de novo na que já está abrindo
    const meu = pedidoFeito.current = local.key;
    const nome = nomePedido ?? "o lead";
    conversaPedida = null;
    navegar("/atendimento", { replace: true });
    if (!LEAD_VALIDO.test(leadPedido)) { semConversa(nome); return; }
    const conta = escritorio;
    const deNovo = ultimaDireta === leadPedido;
    const comLoginNovo = deNovo || !!central.erro || !loginPronto || !origemLawChat || Date.now() - loginEm > LOGIN_VALE_MS;
    // A lista continua na tela e a conversa abre por trás. Com login novo não dá: ele derruba a tela que está aberta.
    const porTras = !comLoginNovo && !celular && central.pronto && !!central.url && (vaga?.caixa?.width ?? 0) + CORTE_DIREITA >= LARGURA_COM_LISTA;
    const vez = ++ultimaVez;
    setQuadros((q) => (q.atendimento ? { ...q, atendimento: { ...q.atendimento, ...(porTras ? { proximo: { url: null, vez } } : { pronto: false, proximo: null }) } } : q));      // o carregamento aparece já
    const voltar = () => setQuadros((q) => (q.atendimento ? { ...q, atendimento: { ...q.atendimento, pronto: true, proximo: null } } : q));
    let direta = false;
    ultimaDireta = null;
    buscarConversa(conta, leadPedido)
      .then((c) => {
        if (!c?.sessao || comLoginNovo) return linkDaHelena(leadPedido);
        direta = true;
        ultimaDireta = leadPedido;
        return `${origemLawChat}${CAMINHOS.atendimento}/${encodeURIComponent(c.sessao)}`;
      })
      .then((url) => setQuadros((q) => {
        if (conta !== contaAtual.current || !q.atendimento || pedidoFeito.current !== meu) return q;      // clicou em outra no meio: vale a última
        const a = q.atendimento;
        if (porTras && direta) return { ...q, atendimento: { ...a, proximo: { url, vez } } };
        return { ...q, atendimento: { ...a, url, erro: null, pronto: false, proximo: null, vez } };
      }))
      .catch(() => { if (conta === contaAtual.current && pedidoFeito.current === meu) { voltar(); semConversa(nome); } });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [naCentral, leadPedido, local.key, central?.pronto, central?.erro]);
  // A plataforma não avisou que terminou de abrir: o carregamento sai sozinho, nunca fica preso na frente do chat.
  const abrindoVez = central?.proximo ? (central.proximo.url ? central.proximo.vez : null) : central && !central.pronto && central.url ? central.vez : null;
  useEffect(() => {
    if (abrindoVez === null) return;
    const t = window.setTimeout(() => terminou("atendimento", abrindoVez), 18_000);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [abrindoVez]);
  /** Esta carga terminou: a tela aparece; se era a conversa de trás, ela passa para a frente. */
  const terminou = (codigo: string, vez: number) => {
    if (codigo === "atendimento") centralEntrou = true;
    setQuadros((s) => {
      const a = s[codigo];
      if (a?.proximo?.vez === vez) return { ...s, [codigo]: { ...a, url: a.proximo.url, vez, erro: null, pronto: true, proximo: null } };
      return a?.vez === vez ? { ...s, [codigo]: { ...a, pronto: true } } : s;
    });
  };
  /** Marca o pedido como atendido, tira o ?lead= do endereço e devolve o lead com o nome (só para o aviso). */
  const pegarPedido = (idLead: string) => {
    pedidoFeito.current = local.key;
    const nome = conversaPedida?.idLead === idLead ? conversaPedida.nome : "o lead";
    conversaPedida = null;
    navegar("/atendimento", { replace: true });
    return { idLead, nome };
  };

  // Trocou de escritório: começa do zero (as telas eram da outra conta).
  useEffect(() => { setQuadros({}); preabrir = []; origemLawChat = null; loginPronto = false; centralEntrou = false; semLoginIntegrado = false; ultimaDireta = null; setAbrindo(null); }, [escritorio]);

  const semConversa = (nome: string) => { setAbrindo(null); sairDaTelaCheia(); toast.info(`Abra a conversa de ${nome} na lista.`); };
  const abrir = (codigo: string, titulo: string, estilo: CSSProperties, comLogin = false, deNovo = false, lead?: { id: string; nome: string }) => {
    if (codigo === "atendimento") { centralEntrou = false; if (!leadPedido) setAbrindo(null); }
    const vez = ++ultimaVez;
    setQuadros((q) => ({ ...q, [codigo]: { codigo, titulo, estilo, url: null, erro: null, pronto: false, vez } }));
    if (!comLogin && loginPronto && origemLawChat && CAMINHOS[codigo]) {
      const url = origemLawChat + CAMINHOS[codigo];
      setQuadros((q) => (q[codigo] ? { ...q, [codigo]: { ...q[codigo], url } } : q));
      return;
    }
    // Erro 5xx (servidor reiniciando no deploy, instabilidade): tenta de novo sozinho 2 vezes antes de mostrar o erro.
    const pedirLink = async (): Promise<string> => {
      if (lead) {
        try { return await linkDaHelena(lead.id); } catch { if (escritorio === contaAtual.current) semConversa(lead.nome); }      // sem atendimento aberto: fica a lista
      }
      for (let tentativa = 0; ; tentativa++) {
        try {
          return await linkDaHelena(undefined, codigo === "atendimento" ? undefined : codigo, deNovo);
        } catch (e) {
          if (tentativa >= 2 || !/\b5\d\d\b/.test((e as Error).message || "")) throw e;
          await new Promise((r) => window.setTimeout(r, 2000 * (tentativa + 1)));
        }
      }
    };
    const conta = escritorio;
    pedirLink()
      .then((url) => { if (conta !== contaAtual.current) throw new OutraConta(); return url; })
      .then((url) => { semLoginIntegrado = false; loginEm = Date.now(); try { origemLawChat = new URL(url).origin; } catch { /* fica sem */ } return url; })
      .then((url) => setQuadros((q) => (q[codigo] ? { ...q, [codigo]: { ...q[codigo], url } } : q)))
      .catch((e) => {
        if (e instanceof OutraConta || conta !== contaAtual.current) return;
        // 12/12: conta sem login integrado na plataforma: não adianta abrir as outras telas por trás (cada uma virava erro)
        if (/login integrado/i.test((e as Error).message || "")) semLoginIntegrado = true;
        setQuadros((q) => (q[codigo] ? { ...q, [codigo]: { ...q[codigo], erro: (e as Error).message, pronto: true } } : q));
      });
  };

  // 1ª vez numa tela: pede o link de entrada (uma vez só; depois o quadro fica montado).
  useEffect(() => {
    if (!atual || !escritorio || quadros[atual.codigo]) return;
    // No celular, quem chega por uma notificação abre direto na conversa: a lista antes dela custaria mais uma espera.
    const pedido = celular && atual.codigo === "atendimento" && leadPedido && LEAD_VALIDO.test(leadPedido) ? pegarPedido(leadPedido) : null;
    abrir(atual.codigo, atual.titulo, atual.estilo, false, false, pedido ? { id: pedido.idLead, nome: pedido.nome } : undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [atual?.codigo, escritorio]);

  // Abre por trás as telas pedidas, uma de cada vez (não disputa com a tela que está na frente).
  // No celular só as principais (a Central e o CRM): cada tela dela é um sistema inteiro na memória, e o aparelho fecha o
  // painel quando passa do limite. As outras abrem no toque.
  useEffect(() => {
    if (!escritorio || semLoginIntegrado || (celular && !podePreabrirNoCelular())) return;
    const cabem = celular ? telasDoCelular(atual?.codigo) : null;
    const faltam = fila.filter((p) => !quadros[p.codigo] && (!cabem || cabem.has(p.codigo)));
    if (!faltam.length) return;
    const algumaEntrando = Object.values(quadros).some((q) => !q.pronto);
    if (algumaEntrando) return;      // uma de cada vez: todas dividem o mesmo motor com o chat, e entrando juntas a conversa levava 14 s (29/12)
    if (quadros.atendimento?.proximo) return;     // a conversa que a pessoa pediu vem antes
    // Uma por vez e com folga (1,2 s): o painel continua leve enquanto as telas entram por trás.
    // Cada tela dessas é um sistema inteiro e pesa ao entrar: com a pessoa clicando ou rolando, espera ela parar (29/12, dono:
    // a lateral travava logo depois de abrir o painel).
    let t = 0;
    const entrar = () => {
      if (!celular && Date.now() - ultimoGesto < SEM_MEXER_MS) { t = window.setTimeout(entrar, 1000); return; }
      if (celular) preabrindoNoCelular();
      abrir(faltam[0].codigo, faltam[0].titulo, faltam[0].estilo);
    };
    t = window.setTimeout(entrar, 1200);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fila, quadros, escritorio, celular, atual?.codigo]);

  // Pelo mesmo motivo, no celular ficam montadas só a Central, o CRM e a tela aberta agora.
  useEffect(() => {
    if (!celular || !atual) return;
    setQuadros((q) => {
      const cabem = telasDoCelular(atual.codigo);
      const ficam = Object.entries(q).filter(([codigo]) => cabem.has(codigo));
      return ficam.length === Object.keys(q).length ? q : Object.fromEntries(ficam);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [celular, atual?.codigo]);

  const abrirAgora = useRef(abrir);
  abrirAgora.current = abrir;
  useEffect(() => {
    if (!celular) return;
    let saiuEm = 0;
    const mudou = () => {
      if (document.hidden) { saiuEm = Date.now(); return; }
      const parada = saiuEm > 0 && Date.now() - saiuEm > PARADA_DEMAIS_MS;
      saiuEm = 0;
      if (!parada) return;
      loginPronto = false;
      setQuadros({});
      if (vaga) abrirAgora.current(vaga.codigo, vaga.titulo, vaga.estilo, true);
    };
    document.addEventListener("visibilitychange", mudou);
    return () => document.removeEventListener("visibilitychange", mudou);
  }, [celular]);

  useEffect(() => {
    if (!recarga || recarga.vez === vezDaRecarga.current) return;
    vezDaRecarga.current = recarga.vez;
    const q = quadros[recarga.codigo];
    if (q) abrir(q.codigo, q.titulo, q.estilo, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recarga]);

  if (!escritorio) return null;
  const caixa = atual?.caixa;
  // Tamanho de guarda: as telas escondidas ficam no MESMO tamanho em que aparecem (a última vaga vista ou a área
  // útil da janela). Antes ficavam em 1200×800 e, ao aparecer, a LawChat se redesenhava e mostrava por um instante o
  // que fica cortado (cabeçalho, avisos).
  if (caixa && caixa.width > 0) ultimaCaixa = { width: caixa.width, height: caixa.height };
  const guarda = ultimaCaixa ?? (celular ? { width: window.innerWidth, height: window.innerHeight - 110 }
    : { width: Math.max(800, window.innerWidth - 32), height: Math.max(500, window.innerHeight - 100) });
  return (
    <>
      {Object.values(quadros).map((q) => {
        const visivel = !escondida && atual?.codigo === q.codigo && caixa && caixa.width > 0;
        const posicao: CSSProperties = visivel
          ? { position: "fixed", left: caixa.left, top: caixa.top, width: caixa.width, height: caixa.height, zIndex: 25 }
          : { position: "fixed", left: -20000, top: 0, width: guarda.width, height: guarda.height, pointerEvents: "none",
              // Sem visibility no celular: no Safari o quadro que volta de "hidden" fica sem rolar.
              ...(celular ? null : { visibility: "hidden" as const }) };
        const estilo = celular ? estiloNoCelular(q.codigo, visivel ? caixa : guarda) : q.estilo;
        return (
          <div key={q.codigo} className="lc-quadro-lawchat" style={posicao} aria-hidden={!visivel}>
            {/* Duas telas só enquanto a conversa nova abre por trás. A que fica nunca muda de lugar: mover um quadro recarrega. */}
            {!q.erro && [{ url: q.url, vez: q.vez, atras: false }, { url: q.proximo?.url ?? null, vez: q.proximo?.vez ?? 0, atras: true }].map((tela) => tela.url && (
              <div key={tela.vez} className={`lc-quadro-tela${tela.atras ? " atras" : ""}`} aria-hidden={tela.atras || undefined}>
              <iframe title={q.titulo} src={tela.url} className="border-0" style={estilo} tabIndex={tela.atras ? -1 : undefined}
                ref={(e) => { if (e && !e.dataset.desde) e.dataset.desde = String(Date.now()); }}
                onLoad={(e) => {
                  loginPronto = true;
                  const quadro = e.currentTarget;
                  // Conferência dupla do corte: reaplica o recorte ao carregar e de novo 2 s depois (a LawChat às vezes
                  // monta a tela em duas etapas); o tamanho também se reajusta sozinho com zoom e janela (vaga).
                  const reaplicar = () => { if (quadro.isConnected && !celular) Object.assign(quadro.style, q.estilo); };
                  reaplicar();
                  window.setTimeout(reaplicar, 2000);
                  window.setTimeout(() => terminou(q.codigo, tela.vez), q.codigo === "atendimento" && abrindo ? folgaDaConversa(Date.now() - Number(quadro.dataset.desde)) : 1200);
                }}
                allow="clipboard-read; clipboard-write; microphone; camera" referrerPolicy="no-referrer" />
              </div>
            ))}
            {/* Central: a faixa verde "Ative as notificações na web" fica no topo da lista de conversas (400px); dentro do
                painel o navegador não deixa ativar notificação, então ela nunca sairia. Fica coberta. */}
            {q.codigo === "atendimento" && q.pronto && !q.erro && !popupIA && !celular && (
              <div aria-hidden className="lc-central-cobre" style={{ width: 400, height: 38 }} />
            )}
            {q.pronto && q.proximo && abrindo && <ConversaAbrindo nome={abrindo.nome} soChat />}
            {!q.pronto && (q.codigo === "atendimento" && abrindo ? <ConversaAbrindo nome={abrindo.nome} /> : <TelaEntrando titulo={`Abrindo ${q.titulo}`} />)}
            {q.pronto && ajustando && visivel && <div aria-hidden className="lc-quadro-ajustando" />}
            {q.erro && (
              <div className="absolute inset-0 grid place-items-center p-6 bg-[var(--lc-fundo-lawchat)]">
                <div style={{ maxWidth: 520 }}>
                  <Alerta tipo="bad" titulo={`Não deu para abrir ${q.titulo}`}>{q.erro}</Alerta>
                  <div className="lc-quadro-erro-acoes" style={{ display: "flex", gap: 8, marginTop: 12 }}>
                    <button type="button" className="btn" onClick={() => abrir(q.codigo, q.titulo, q.estilo, false, true)}><RefreshCw size={15} /> Tentar de novo</button>
                    {erroSemLoginIntegrado(q.erro)
                      ? <button type="button" className="btn pri" onClick={entrarNaCentral}><ExternalLink size={15} /> Entrar na Central de Atendimento</button>
                      : <button type="button" className="btn pri" onClick={() => void abrirEmJanela(q.codigo)}><ExternalLink size={15} /> {celular ? "Abrir fora do painel" : "Abrir em janela separada"}</button>}
                  </div>
                </div>
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}

/** Abre a tela da LawChat numa janela separada (a janela abre no clique para o navegador não bloquear). */
export async function abrirEmJanela(codigo: string) {
  const pagina = codigo === "atendimento" ? undefined : codigo;
  if (noAplicativo()) {
    // No aplicativo da tela inicial não há abas: um endereço de fora abre por cima, com o botão de fechar do aparelho.
    window.location.href = await linkDaHelena(undefined, pagina);
    return;
  }
  const janela = window.open("about:blank", `lawchat-${codigo}`, "width=1280,height=860");
  try {
    const u = await linkDaHelena(undefined, pagina);
    if (janela) { janela.opener = null; janela.location.href = u; }
  } catch (e) {
    janela?.close();
    throw e;
  }
}
