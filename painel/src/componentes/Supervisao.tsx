// Supervisão do Atendimento (dono, 27/12): a versão nova da lateral da aba Atendimento. O lado direito não muda: é sempre
// o painel da plataforma, pelo login integrado. O que muda é a lateral:
//   - só ícones, animados, com o número na cor de cada situação; o nome aparece ao passar o mouse;
//   - "Fale agora": quem está esperando uma pessoa, o que fazer e por quê, na ordem em que vale atender;
//   - "Contratos": quem recebeu o contrato e não assinou, e quem parou nos dados;
//   - "Com a equipe": quem uma pessoa assumiu ou respondeu, com o filtro de quem está atendendo;
//   - a busca acha qualquer lead da conta e diz onde ele está;
//   - Ao vivo, Potencial, Análise e IA desativada são os mesmos painéis de antes (MonitorDaCentral.tsx).
// Cada lead fica numa aba só (dono, 28/12): assumiu ou respondeu, ele sai das outras e vai para "Com a equipe" sozinho.
// Os cartões são os do Ao vivo, menores: a coluna não disputa a atenção com a lista da plataforma ao lado.
// 28/12 (dono): a tela de antes e a opção com os nomes saíram. A lateral é uma só e abre com a conversa na tela inteira.
// Quem tem o Ao vivo com a IA (Ouro para cima) o servidor diz (GET /api/supervisao/versao); os outros ficam com o trilho simples.
// As regras da lista (ordem, textos, grupos) ficam no servidor: app/gestao/supervisao.py.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  Bot, BotOff, Check, ChevronDown, ChevronRight, Clock3, Copy, FileText, Headset, LifeBuoy, Link2, MapPin, MessageCircle,
  MessageCircleWarning, MessagesSquare, History, Mic, MoreHorizontal, PanelLeftClose, PenLine, Phone, Radio, RefreshCw, ScanText, Search, TrendingUp, UserCheck,
  Users, Video, X, type LucideIcon,
} from "lucide-react";
import { ErroApi, api, enviar, formatarTelefone } from "../api";
import { ligarArraste } from "@/lib/folha";
import { detalharConversa } from "@/lib/telaCheia";
import { useSessao } from "../sessao";
import { ETAPAS, haQuanto, useVisivel, type Fase } from "../telas/AoVivo";
import { pedirConversaNaCentral } from "./camadaLawChat";
import {
  CartaoLead, POR_EXTENSO, PopupAoVivo, TrilhoDaIA, ePotencial, naAba, useEncaixado, useLeadsAoVivo, type Filtro,
} from "./MonitorDaCentral";
import { prepararConversas } from "./conversasProntas";
import { EscolherConversa } from "./celular/RodinhaDaConversa";
import { useAtualizarSemAtrapalhar } from "./versaoNova";
import "../telas/aoVivo.css";
import "../telas/supervisao.css";

type Tela = "central" | "tempo";

// ------------------------------------------------------------------ quem tem a supervisão
interface Liberacao { disponivel: boolean }
const chaveLiberacao = (escritorio: string | null, visao: string) => `lc-supervisao:liberacao:${escritorio ?? ""}:${visao}`;

function lerGuardado<T>(chave: string): T | null {
  try { return JSON.parse(localStorage.getItem(chave) ?? "null") as T | null; } catch { return null; }
}
function guardar(chave: string, valor: unknown) {
  try { localStorage.setItem(chave, JSON.stringify(valor)); } catch { /* sem armazenamento: vale enquanto a aba estiver aberta */ }
}

/** A última resposta do servidor fica guardada: a lateral certa aparece já na abertura. null = ainda não se sabe. */
function useDisponivel() {
  const { escritorio, visao } = useSessao();
  const chave = chaveLiberacao(escritorio, visao);
  const [liberacao, setLiberacao] = useState<Liberacao | null>(() => lerGuardado<Liberacao>(chave));
  const pedido = useRef(0);
  const perguntar = useCallback(() => {
    const meu = ++pedido.current;
    api<Liberacao>("/supervisao/versao")
      .then((r) => { if (meu === pedido.current) { setLiberacao(r); guardar(chave, r); } })
      .catch(() => { if (meu === pedido.current) setLiberacao((l) => l ?? { disponivel: false }); });
  }, [chave]);
  useEffect(() => {
    setLiberacao(lerGuardado<Liberacao>(chave));
    perguntar();
    return () => { pedido.current += 1; };
  }, [chave, perguntar]);
  return { disponivel: liberacao ? liberacao.disponivel : null, perguntar };
}

/** A lateral da aba Atendimento (e do Tempo real). O plano sem o Ao vivo com a IA fica com o trilho simples, que mostra o aviso. */
export function LateralDoAtendimento({ atual }: { atual: Tela }) {
  const { disponivel, perguntar } = useDisponivel();
  if (disponivel === null) return <nav className="sup-trilho" aria-hidden />;          // um instante, só na primeira vez neste navegador
  return disponivel ? <TrilhoDaSupervisao atual={atual} semAcesso={perguntar} /> : <TrilhoDaIA atual={atual} />;
}

// ------------------------------------------------------------------ dados
type Grupo = "risco" | "perto" | "hoje" | "atrasado" | "antigo" | "encerrada";
interface Pessoa { id: string; nome: string; telefone: string | null; ultima_em?: string | null; link_contrato?: string | null }
/** Em que etapa está e o que falta nela. */
interface NaEtapa extends Pessoa { fase: Fase; pct: number | null; faltam: string[]; ultimo_autor: string | null }
interface ComAlguem { atendente?: string | null; alguem_pegou?: boolean; com_voce?: boolean }
interface NaFila extends NaEtapa, ComAlguem {
  grupo: Grupo; fazer: string; porque: string; icone: string; espera_desde: string | null; sem_resposta: number;
  janela: "aberta" | "fechando" | "fechada" | null; janela_ate: string | null; ia_volta_em: string | null; lembrete?: boolean; ia_pode?: boolean;
}
/** `espera_desde`: o lead escreveu e quem está com ele ainda não respondeu. */
interface DaEquipe extends NaEtapa, ComAlguem { espera_desde: string | null }
interface Contrato extends NaEtapa {
  situacao: "falta_assinar" | "faltam_dados"; desde: string | null; com_link: boolean; parado: boolean; fazer: string;
  porque?: string;             // de quem também está em "Fale agora" (as duas listas dizem a mesma coisa) ou quando há algo a conferir
  ia_ligada: boolean; na_fila: boolean;
}
interface Lembrado extends Pessoa { lembrar_ate: string }
type Quando = "1h" | "3h" | "amanha";
/** O que tira alguém da lista. "voltar" desfaz. */
type Marca = "voltar" | "ia" | Quando;
interface RespostaSup { ia_ligada: boolean; fila: NaFila[]; antigos: NaFila[]; equipe?: DaEquipe[]; lembrados?: Lembrado[]; contratos: Contrato[]; numeros: { antigo: number } }

const ABERTA_HA_POUCO_MS = 15 * 60_000;
/** A lista (o trilho e os painéis usam a mesma busca): de novo a cada 15 s com a aba visível, e na hora em que a pessoa sai da
 *  conversa e volta para a lateral. `leadAberto`: o servidor confere na plataforma se ela assumiu ou encerrou essa conversa. */
function useSupervisao(semAcesso: () => void, leadAberto: string | null) {
  const visivel = useVisivel();
  const [dados, setDados] = useState<RespostaSup | null>(null);
  const [erro, setErro] = useState(false);
  const [lidaEm, setLidaEm] = useState<string | null>(null);
  // Saiu da tela na hora do clique em "Lembrar depois". O número é o da primeira busca que já sabe disso: sem ele, uma resposta
  // antiga que chega atrasada traria a pessoa de volta por um instante.
  const [ocultos, setOcultos] = useState<ReadonlyMap<string, number>>(new Map());
  const pedido = useRef(0);
  const conferir = useRef(leadAberto);
  conferir.current = leadAberto;
  const buscar = useCallback(async () => {
    const meu = ++pedido.current;
    try {
      const aberto = conferir.current;
      const r = await api<RespostaSup>(`/supervisao${aberto && Date.now() - (abertaEm.get(aberto) ?? 0) < ABERTA_HA_POUCO_MS ? `?aberto=${aberto}` : ""}`);
      if (meu !== pedido.current) return;
      setDados(r); setErro(false); setLidaEm(new Date().toISOString());
      setOcultos((m) => new Map([...m].filter(([, desde]) => desde > meu)));
    } catch (e) {
      if (meu !== pedido.current) return;
      if (e instanceof ErroApi && e.status === 404) semAcesso();      // a conta perdeu o acesso com a tela aberta: pergunta de novo
      setErro(true);
    }
  }, [semAcesso]);
  useEffect(() => {
    if (!visivel) return;
    void buscar();
    const t = window.setInterval(buscar, 15_000);
    // A plataforma avisa quando alguém assume, transfere ou encerra: a pergunta é pequena, e a lista só vem quando algo mudou.
    let marca: string | null = null;
    const p = window.setInterval(() => void api<{ marca: string }>("/supervisao/pulso").then((r) => {
      if (marca !== null && r.marca !== marca) void buscar();
      marca = r.marca;
    }).catch(() => undefined), 5_000);
    let ultima = Date.now();
    const voltou = () => { if (Date.now() - ultima > 3_000) { ultima = Date.now(); void buscar(); } };
    window.addEventListener("focus", voltou);
    return () => { window.clearInterval(t); window.clearInterval(p); window.removeEventListener("focus", voltou); };
  }, [visivel, buscar]);
  const escrita = useRef<Promise<unknown>>(Promise.resolve());         // uma de cada vez: o "Desfazer" nunca passa na frente do "Lembrar depois"
  const marcar = useCallback(async (id: string, marca: Marca) => {
    const sai = marca !== "voltar";
    const esconder = (desde: number | null) => setOcultos((m) => { const n = new Map(m); if (desde === null) n.delete(id); else n.set(id, desde); return n; });
    if (sai) esconder(Infinity);
    const minha = escrita.current.catch(() => undefined).then(() => marca === "ia" ? api(`/supervisao/${id}/ia`, { metodo: "POST" })
      : marca === "voltar" ? api(`/supervisao/${id}/resolvido`, { metodo: "DELETE" })
        : enviar(`/supervisao/${id}/lembrar`, { quando: marca }));
    escrita.current = minha;
    try { await minha; } catch (e) { esconder(null); throw e; }
    if (sai) esconder(pedido.current + 1);
    await buscar();
  }, [buscar]);
  // Conversa que a equipe encerrou na plataforma é assunto resolvido: não aparece.
  const fila = useMemo(() => (dados?.fila ?? []).filter((l) => l.grupo !== "encerrada" && !ocultos.has(l.id)), [dados, ocultos]);
  const antigos = useMemo(() => (dados?.antigos ?? []).filter((l) => !ocultos.has(l.id)), [dados, ocultos]);
  const equipe = useMemo(() => dados?.equipe ?? [], [dados]);
  return { dados, erro, lidaEm, fila, antigos, equipe, marcar };
}
type Supervisao = ReturnType<typeof useSupervisao>;

const nLeads = (n: number) => `${n} ${n === 1 ? "lead" : "leads"}`;
const semPais = (t: string | null) => formatarTelefone(t).replace(/^\+55 /, "");
const quem = (l: Pessoa) => (l.nome !== "Sem nome" ? l.nome : semPais(l.telefone) || l.nome);
const primeiroNome = (l: Pessoa) => (l.nome !== "Sem nome" ? l.nome.trim().split(/\s+/)[0] : quem(l));
/** "Dra. Ana Souza" vira "Dra. Ana": só o título não diz quem é. */
const nomeCurto = (n: string) => n.trim().match(/^(?:(?:dra?|sra?|adv)\.?\s+)?\S+/i)?.[0] ?? n;
const semAcento = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
/** A pessoa casa com a busca? `termo` já vem sem acento. */
function casa(l: Pessoa, termo: string): boolean {
  const digitos = termo.replace(/\D/g, "");
  return !termo || semAcento(l.nome).includes(termo) || (digitos.length >= 3 && (l.telefone ?? "").includes(digitos));
}

/** "18:40", "amanhã às 09:10" ou "28/12 às 09:10". */
function horaDe(iso: string): string {
  const d = new Date(iso), hoje = new Date();
  const hora = d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === hoje.toDateString()) return hora;
  const amanha = new Date(hoje); amanha.setDate(hoje.getDate() + 1);
  return d.toDateString() === amanha.toDateString() ? `amanhã às ${hora}` : `${d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })} às ${hora}`;
}

/** Quando cada conversa foi aberta por aqui. Quem a pessoa abriu há pouco e não resolveu (ligou e não atenderam) dá a vez. */
const abertaEm = new Map<string, number>();
const DA_A_VEZ_MS = 30 * 60_000;

/** Quem vem agora: o primeiro da lista, sem contar o que está aberto e os que acabaram de ser vistos.
 *  Já viu todos? Volta a quem viu há mais tempo. */
function quemVem<T extends Pessoa>(lista: T[], leadAberto: string | null): T | null {
  const outros = lista.filter((l) => l.id !== leadAberto);
  const vista = (l: T) => abertaEm.get(l.id) ?? 0;
  return outros.find((l) => Date.now() - vista(l) > DA_A_VEZ_MS) ?? outros.sort((a, b) => vista(a) - vista(b))[0] ?? null;
}

const DAQUI: Record<Quando, string> = { "1h": "em 1 hora", "3h": "em 3 horas", amanha: "amanhã às 9h" };

/** "Lembrar depois" (12 segundos para desfazer) e o aviso de quem saiu sozinho da lista porque a equipe respondeu. */
function useSaidas(sup: Supervisao, leadAberto: string | null) {
  const { dados, marcar } = sup;
  const [recado, setRecado] = useState<{ id: string; nome: string; desfaz: boolean; texto?: string } | null>(null);
  const [falhou, setFalhou] = useState<string | null>(null);
  useEffect(() => {
    if (!recado) return;
    const t = window.setTimeout(() => setRecado(null), recado.desfaz ? 12_000 : 20_000);
    return () => window.clearTimeout(t);
  }, [recado]);
  useEffect(() => {
    if (!falhou) return;
    const t = window.setTimeout(() => setFalhou(null), 12_000);
    return () => window.clearTimeout(t);
  }, [falhou]);
  const lembrar = async (l: Pessoa, quando: Quando) => {
    setFalhou(null);
    setRecado({ id: l.id, nome: primeiroNome(l), desfaz: true, texto: `volta para a lista ${DAQUI[quando]}.` });
    try { await marcar(l.id, quando); } catch { setRecado(null); setFalhou("Não deu para marcar o lembrete. Tente de novo."); }
  };
  /** Sem "Desfazer": a IA pode responder em seguida. Por isso o cartão pergunta antes. */
  const deixarComAIa = async (l: Pessoa) => {
    setFalhou(null);
    try { await marcar(l.id, "ia"); setRecado({ id: l.id, nome: primeiroNome(l), desfaz: false, texto: "voltou para a IA." }); }
    catch (e) { setFalhou(e instanceof ErroApi && e.status === 409 ? e.message : "Não deu para devolver para a IA. Tente de novo."); }
  };
  const desfazer = async (id: string) => {
    setFalhou(null);
    setRecado(null);
    try { await marcar(id, "voltar"); } catch { setFalhou("Não deu para trazer de volta. Tente de novo."); }
  };
  const antes = useRef<NaFila | null>(null);
  useEffect(() => {
    if (!dados) return;
    const ainda = leadAberto ? dados.fila.concat(dados.antigos).find((l) => l.id === leadAberto) ?? null : null;
    const era = antes.current;
    if (era && era.id === leadAberto && !ainda) {
      const foi = dados.equipe?.some((l) => l.id === era.id) ? "agora está em Com a equipe." : undefined;
      setRecado((r) => (r?.id === era.id ? r : { id: era.id, nome: primeiroNome(era), desfaz: false, texto: foi }));
    }
    antes.current = ainda;
  }, [dados, leadAberto]);
  return { recado, limpar: () => setRecado(null), falhou, lembrar, deixarComAIa, desfazer };
}
type Saidas = ReturnType<typeof useSaidas>;

function RecadoDaSaida({ saidas, acabou }: { saidas: Saidas; acabou: boolean }) {
  const { recado, desfazer } = saidas;
  if (!recado) return null;
  return (
    <>
      <i className="sup-feito" aria-hidden><Check size={14} /></i>
      <span><b>{recado.nome}</b> {recado.texto ?? "saiu da lista."}{acabou && " Ninguém mais esperando."}</span>
      {recado.desfaz && <button type="button" onClick={() => void desfazer(recado.id)}>Desfazer</button>}
    </>
  );
}

const iconeDe = (l: NaFila | Contrato) => ("grupo" in l ? ICONES[l.icone] ?? MessageCircle : l.situacao === "falta_assinar" ? PenLine : FileText);
const desdeDe = (l: NaFila | Contrato) => ("grupo" in l ? l.espera_desde : l.desde);

/** Quem vem depois: o nome, o que fazer e há quanto tempo espera, para a pessoa já ir sabendo (dono, 29/12: o botão "Próxima"
 *  sozinho ficava sem vida). O cartão inteiro abre a conversa. `restam`: quantos ainda ficam na lista depois deste. */
function ASeguir({ l, restam, chama = false, abrir }: { l: NaFila | Contrato; restam: number; chama?: boolean; abrir: (l: Pessoa) => void }) {
  const Icone = iconeDe(l), espera = haQuanto(desdeDe(l), Date.now());
  return (
    <AnimatePresence mode="popLayout" initial={false}>
      <motion.button key={l.id} type="button" className={`sup-seguir e-${doCartao(l).fase}${"grupo" in l && l.grupo === "risco" ? " risco" : ""}${chama ? " chama" : ""}`} onClick={() => abrir(l)}
        aria-label={`Abrir a próxima: ${quem(l)}. ${l.fazer}, ${espera}`} title={`${quem(l)}: ${l.fazer}`}
        initial={{ opacity: 0, x: 22 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -22 }} transition={{ duration: .26, ease: [.22, 1, .36, 1] }}>
        <i aria-hidden><Icone size={16} /></i>
        <span><small>Próxima{restam > 0 && `, e mais ${restam} depois`}</small><b>{quem(l)}</b><em>{l.fazer}{espera && ` · ${espera}`}</em></span>
        <ChevronRight size={18} className="sup-seguir-seta" aria-hidden />
      </motion.button>
    </AnimatePresence>
  );
}

// ------------------------------------------------------------------ o trilho
/** "recentes" só existe no celular: a conversa aberta por ela já chega na rodinha, sem escolher a pessoa (dono, 29/12). */
type Painel = "agora" | "contratos" | "equipe" | "recentes" | Filtro;
const PAINEIS: Painel[] = ["agora", "contratos", "equipe", "todos", "potencial", "analise", "desativada"];
const CHAVE_MINIMIZADA = "lc-supervisao:minimizada";
const CHAVE_PAINEL = "lc-supervisao:painel";       // "dia|painel" que ficou aberto (sem painel = a pessoa fechou); dia novo abre em "Fale agora"
const DEITADO = "(max-width: 700px)";              // celular: o trilho vira uma faixa em cima da conversa
// O painel já vem aberto: só divide a tela com a conversa quando sobra espaço para ela. Abaixo disso abre por cima e sai
// sozinho quando a pessoa abre a conversa (no lugar dele fica a faixa com o que fazer e quem é a próxima).
// 1364 (notebook comum): com o painel ao lado, a Central fica com 940 px, o mesmo de antes em 1440 com o painel largo; com menos
// que isso ela vira tela de celular.
const CABE_AO_LADO = "(min-width: 1364px)";

function painelInicial(atual: Tela, encaixado: boolean): Painel | null {
  if (atual === "tempo") return null;
  if (!encaixado && new URLSearchParams(window.location.search).has("lead")) return null;     // por cima da conversa que acabou de abrir, não
  try {
    const [dia, painel] = (sessionStorage.getItem(CHAVE_PAINEL) ?? "").split("|");
    return dia !== new Date().toDateString() ? null : PAINEIS.find((p) => p === painel) ?? null;
  } catch { return null; }
}
function lembrarPainel(p: Painel | null) {
  try { sessionStorage.setItem(CHAVE_PAINEL, `${new Date().toDateString()}|${p ?? ""}`); } catch { /* sem armazenamento: abre de novo na próxima vez */ }
}

/** O último lead aberto por aqui. O endereço só mostra ?lead= por um instante (a camada da Central tira ao abrir a conversa),
 *  então a lateral guarda; fica fora do componente para valer também na ida e volta do Tempo real. */
let ultimoAberto: string | null = null;
/** O último painel usado foi o de Contratos: a "Próxima" segue por lá, mesmo quando o lead está nas duas listas. */
let porContratos = false;

/** O nome do ícone, ao passar o mouse ou chegar pelo teclado. Fica no body: dentro do trilho, que rola, sairia cortado. */
interface Dica { rotulo: string; texto: string; left: number; top: number }
/** Fora do estado do trilho: passar o mouse pelos ícones redesenhava a lista inteira ao lado (29/12). */
let dicaAgora: Dica | null = null;
const ouvintesDaDica = new Set<() => void>();
const dizer = (d: Dica | null) => { if (d !== dicaAgora) { dicaAgora = d; ouvintesDaDica.forEach((f) => f()); } };
const ouvirDica = (f: () => void) => { ouvintesDaDica.add(f); return () => { ouvintesDaDica.delete(f); }; };
function DicaDoTrilho() {
  const dica = useSyncExternalStore(ouvirDica, () => dicaAgora);
  useEffect(() => () => dizer(null), []);
  return dica && createPortal(<div className="sup-dica" style={{ left: dica.left, top: dica.top }} aria-hidden><b>{dica.rotulo}</b>{dica.texto}</div>, document.body);
}

function ItemDoTrilho({ rotulo, dica, Icone, ativo, clique, dizer, anima, n = 0, tom = "", painel = false, chegando }: {
  rotulo: string; dica: string; Icone: LucideIcon; ativo: boolean; clique: () => void; dizer: (d: Dica | null) => void; anima: string;
  n?: number; tom?: string; painel?: boolean; chegando?: () => void;
}) {
  const mostrar = (alvo: HTMLElement) => {
    const r = alvo.getBoundingClientRect();
    dizer({ rotulo, texto: dica, left: r.right + 14, top: r.top + r.height / 2 });
  };
  return (
    <button type="button" className={`sup-i a-${anima}${ativo ? " on" : ""}`} onClick={() => { dizer(null); clique(); }} aria-label={n ? `${rotulo}, ${n}` : rotulo}
      onPointerEnter={(e) => { chegando?.(); if (e.pointerType === "mouse") mostrar(e.currentTarget); }} onPointerLeave={() => dizer(null)}
      onFocus={(e) => { if (e.currentTarget.matches(":focus-visible")) mostrar(e.currentTarget); }} onBlur={() => dizer(null)}
      aria-pressed={painel ? ativo : undefined} aria-current={!painel && ativo ? "page" : undefined}>
      <span className="sup-i-ic"><Icone size={20} aria-hidden />{n > 0 && <b key={n} className={tom}>{n > 99 ? "99+" : n}</b>}</span>
      <span className="sup-i-t">{rotulo}</span>
    </button>
  );
}

/** Os ícones se mexem um de cada vez, de cima para baixo, com uma pausa entre as voltas (o desenho de cada um está em
 *  supervisao.css). Mexe direto na classe: não redesenha a lateral a cada passo. */
function useIconesAnimados(trilho: RefObject<HTMLElement>) {
  const visivel = useVisivel();
  useEffect(() => {
    if (!visivel || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let vez = -1;
    const t = window.setInterval(() => {
      const itens = [...(trilho.current?.querySelectorAll(".sup-i") ?? [])];
      itens.forEach((i) => i.classList.remove("mexe"));
      vez = (vez + 1) % (itens.length + 4);
      itens[vez]?.classList.add("mexe");
    }, 900);
    return () => window.clearInterval(t);
  }, [visivel, trilho]);
}

export function TrilhoDaSupervisao({ atual, semAcesso }: { atual: Tela; semAcesso: () => void }) {
  const { eu, escritorio } = useSessao();
  const navegar = useNavigate();
  const local = useLocation();
  const leadNoEndereco = new URLSearchParams(local.search).get("lead");
  const [leadAberto, setLeadAberto] = useState<string | null>(ultimoAberto);
  useEffect(() => {
    if (!leadNoEndereco) return;
    ultimoAberto = leadNoEndereco;
    abertaEm.set(leadNoEndereco, Date.now());
    setLeadAberto(leadNoEndereco);
  }, [leadNoEndereco]);
  const encaixado = useEncaixado(CABE_AO_LADO);
  const celular = useEncaixado(DEITADO);
  const sup = useSupervisao(semAcesso, leadAberto);
  const saidas = useSaidas(sup, leadAberto);
  const aoVivoInteiro = useLeadsAoVivo();
  // Quem está com uma pessoa já aparece em "Com a equipe": sai das abas da IA.
  const comPessoa = useMemo(() => new Set(sup.equipe.map((l) => l.id)), [sup.equipe]);
  const aoVivo = useMemo(() => ({ ...aoVivoInteiro, dados: aoVivoInteiro.dados && { ...aoVivoInteiro.dados, leads: aoVivoInteiro.dados.leads.filter((l) => !comPessoa.has(l.id)) } }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [aoVivoInteiro.dados, aoVivoInteiro.erro, comPessoa]);
  const [aberto, setAberto] = useState<Painel | null>(() => painelInicial(atual, encaixado));
  const [minimizada, setMinimizada] = useState(() => lerGuardado<boolean>(CHAVE_MINIMIZADA) === true);
  const minimizar = (v: boolean) => { setMinimizada(v); guardar(CHAVE_MINIMIZADA, v); if (v) { setAberto(null); lembrarPainel(null); } };
  const escolher = useCallback((p: Painel | null) => { setAberto(p); if (atual === "central") lembrarPainel(p); }, [atual]);
  const versaoNova = useAtualizarSemAtrapalhar();
  const trilho = useRef<HTMLElement>(null);
  useIconesAnimados(trilho);
  // Quem fechou pelo X ou pelo Esc volta para o botão de onde veio.
  const fechar = useCallback(() => { trilho.current?.querySelector<HTMLElement>("[aria-pressed=true]")?.focus({ preventScroll: true }); escolher(null); }, [escolher]);
  const soSair = useCallback(() => setAberto(null), []);       // saiu da frente ao abrir a conversa: na próxima vez abre de novo
  useEffect(() => { if (aberto) porContratos = aberto === "contratos"; }, [aberto]);
  // Por cima da conversa, clicar nela tira o painel da frente. O clique lá dentro não chega aqui: o sinal é o foco ir para o
  // quadro com o mouse em cima dele. Sem o mouse, foi a Central que puxou o foco sozinha ao abrir: ele volta para onde estava,
  // para o próximo clique ser percebido e para o que se digita na busca não cair na mensagem do lead.
  useEffect(() => {
    if (!aberto) return;
    let ultimo: HTMLElement | null = document.activeElement as HTMLElement | null;
    const guardar = (e: FocusEvent) => { const alvo = e.target as HTMLElement; if (alvo.tagName !== "IFRAME") ultimo = alvo; };
    const foiParaAConversa = () => window.setTimeout(() => {
      const quadro = document.activeElement;
      if (quadro?.tagName !== "IFRAME") return;
      if (quadro.matches(":hover")) { if (!encaixado) soSair(); return; }
      const digitando = ultimo?.isConnected && ultimo.matches(".sup-painel input, .aov-pop-lado input");
      if (digitando) ultimo?.focus({ preventScroll: true });
      else if (!encaixado) trilho.current?.querySelector<HTMLElement>("[aria-pressed=true]")?.focus({ preventScroll: true });
    });
    document.addEventListener("focusin", guardar);
    window.addEventListener("blur", foiParaAConversa);
    return () => { document.removeEventListener("focusin", guardar); window.removeEventListener("blur", foiParaAConversa); };
  }, [aberto, encaixado, soSair]);

  // O painel fica preso ao lado do trilho (ou embaixo dele, no celular) e acompanha a janela.
  const [lugar, setLugar] = useState<CSSProperties | null>(null);
  useLayoutEffect(() => {
    if (!aberto || !trilho.current) return;
    const medir = () => {
      const r = trilho.current?.getBoundingClientRect();
      if (!r) return;
      setLugar(window.matchMedia(DEITADO).matches
        ? { left: 8, width: "calc(100vw - 16px)", top: r.bottom + 8, height: window.innerHeight - r.bottom - 16 }
        : { left: r.right + 10, top: r.top, height: r.height });
    };
    medir();
    const obs = new ResizeObserver(medir);
    obs.observe(trilho.current);
    window.addEventListener("resize", medir);
    window.addEventListener("scroll", medir, true);
    return () => { obs.disconnect(); window.removeEventListener("resize", medir); window.removeEventListener("scroll", medir, true); };
  }, [aberto]);

  const abrirConversa = (l: Pessoa) => {
    pedirConversaNaCentral(l.id, l.nome);
    if (encaixado) lembrarPainel(aberto);           // do Tempo real para a Central, o painel continua aberto
    navegar(`/atendimento?lead=${encodeURIComponent(l.id)}`);
    if (!encaixado) setAberto(null);
  };

  const leads = aoVivo.dados?.liberado ? aoVivo.dados.leads : [];
  const naFila = new Set(sup.fila.map((l) => l.id));
  const comAIa = leads.filter((l) => l.situacao_ia === "ativa" && !naFila.has(l.id)).length;
  const agora = sup.fila.filter((l) => DE_AGORA.includes(l.grupo)).length;
  const atrasados = sup.fila.filter((l) => l.grupo === "atrasado").length;
  const contratos = sup.dados?.contratos ?? [];
  const esperandoEquipe = sup.equipe.filter((l) => l.espera_desde).length;

  // O endereço das primeiras conversas de cada aba fica guardado no navegador: o clique em "Abrir conversa" vai direto.
  useEffect(() => {
    if (!sup.dados) return;
    const primeiras = (l: Pessoa[]) => l.slice(0, 15);
    const daIa = aoVivo.dados?.liberado ? aoVivo.dados.leads : [];
    prepararConversas(escritorio, [
      ...primeiras(sup.fila), ...primeiras(sup.dados.contratos), ...primeiras(sup.equipe), ...primeiras(daIa.filter((l) => naAba(l, "analise"))),
      ...primeiras(daIa.filter((l) => naAba(l, "desativada"))), ...primeiras(daIa.filter(ePotencial)), ...primeiras(daIa),
    ]);
  }, [escritorio, sup.dados, sup.fila, sup.equipe, aoVivo.dados]);
  // O Tempo real também: baixa a tela e o mapa por trás, 4 s depois de abrir e de novo quando o mouse chega no ícone.
  const aquecerTempo = useCallback(() => { void import("../telas/TempoRealDaConta").then((m) => m.aquecerTempoReal(escritorio)).catch(() => undefined); }, [escritorio]);
  useEffect(() => { const t = window.setTimeout(aquecerTempo, 4_000); return () => window.clearTimeout(t); }, [aquecerTempo]);

  const clicou = useRef(false);                     // o painel que a pessoa abriu recebe o teclado; o que já veio aberto, não
  const alternar = (p: Painel) => { clicou.current = true; escolher(aberto === p ? null : p); };
  const botao = (p: Painel, rotulo: string, dica: string, Icone: LucideIcon, n = 0, tom = "") =>
    <ItemDoTrilho painel rotulo={rotulo} dica={dica} Icone={Icone} ativo={aberto === p} clique={() => alternar(p)} n={n} tom={tom} dizer={dizer} anima={p} />;
  const vista: Vista = { fechar, lugar: lugar ?? {}, encaixado, focar: clicou.current };
  const vistaDeAntes = { fechar: encaixado ? fechar : soSair, lugar: lugar ?? {}, encaixado };      // esses painéis usam o mesmo "fechar" ao abrir uma conversa
  const proxima = quemVem(sup.fila, leadAberto);
  const daFila = sup.fila.concat(sup.antigos).find((l) => l.id === leadAberto);
  const doContrato = contratos.find((c) => c.id === leadAberto);
  const conversa = daFila ?? doContrato;
  // Quem abriu pela lista de Contratos segue por ela.
  const segueContratos = doContrato ? porContratos || !daFila : porContratos && !!saidas.recado;
  const parados = contratos.filter((c) => c.parado);
  const seguinte = segueContratos ? quemVem(parados, leadAberto) : proxima;
  const depois = (segueContratos ? parados : sup.fila).filter((l) => l.id !== leadAberto && l.id !== seguinte?.id).length;
  const irPara = (l: Pessoa) => { saidas.limpar(); abrirConversa(l); };
  // Celular: a conversa em tela cheia tem uma linha só; é ela que mostra o que fazer, leva à próxima e volta para a lista.
  const ultimoPainel = useRef<Painel | null>(null);
  if (aberto) ultimoPainel.current = aberto;
  const daVez = useRef({ irPara, seguinte, escolher });
  daVez.current = { irPara, seguinte, escolher };
  const nomeDaProxima = seguinte ? quem(seguinte) : null;
  useEffect(() => {
    detalharConversa({
      fazer: conversa?.fazer,
      proxima: nomeDaProxima ? { nome: nomeDaProxima, abrir: () => { const p = daVez.current.seguinte; if (p) daVez.current.irPara(p); } } : undefined,
      lista: () => { if (ultimoPainel.current) daVez.current.escolher(ultimoPainel.current); },
    });
  }, [conversa?.fazer, nomeDaProxima]);
  useEffect(() => () => detalharConversa({}), []);
  const comFaixa = !aberto && atual === "central" && (!!conversa || !!saidas.recado || !!saidas.falhou);
  // Saiu da lista (respondida ou resolvida): se escrever de novo, volta a ter a vez na hora.
  useEffect(() => {
    if (!sup.dados) return;
    const naLista = new Set([...sup.fila, ...sup.antigos, ...sup.dados.contratos.filter((c) => c.parado)].map((l) => l.id));
    for (const id of abertaEm.keys()) if (!naLista.has(id)) abertaEm.delete(id);
  }, [sup.dados, sup.fila, sup.antigos]);

  if (minimizada) {
    return (
      <button type="button" className="sup-alca" onClick={() => minimizar(false)} aria-label={`Mostrar a lateral${agora ? `, ${nLeads(agora)} para falar agora` : ""}`} title="Mostrar a lateral">
        <ChevronRight size={16} aria-hidden />{agora > 0 && <b>{agora > 99 ? "99+" : agora}</b>}
      </button>
    );
  }
  return (
    <>
      <nav ref={trilho} className="sup-trilho" aria-label="Supervisão do atendimento">
        <ItemDoTrilho rotulo="Conversas" dica="Todas as conversas, na tela inteira" Icone={Headset} dizer={dizer} anima="conversas" ativo={atual === "central" && !aberto}
          clique={() => { setAberto(null); lembrarPainel(null); ultimoAberto = null; setLeadAberto(null); navegar("/atendimento"); }} />
        {celular && botao("recentes", "Recentes", "As últimas conversas: abra por aqui e a rodinha já sabe de quem é", History)}
        <span className="sup-sep" />
        {botao("agora", "Fale agora", "Quem está esperando uma pessoa da equipe, em ordem de prioridade", MessageCircleWarning, agora || atrasados, agora ? "urgente" : "atrasado")}
        {botao("contratos", "Contratos", "Quem falta assinar e quem parou nos dados", PenLine, contratos.length, "verde")}
        {botao("equipe", "Com a equipe", esperandoEquipe ? `${nLeads(esperandoEquipe)} esperando a resposta de quem assumiu` : "Quem uma pessoa da equipe assumiu ou respondeu", Users,
          esperandoEquipe || sup.equipe.length, esperandoEquipe ? "vermelho" : "azul")}
        <span className="sup-sep" />
        {botao("todos", "Ao vivo com a IA", "Quem conversou com a IA nas últimas 24 h", MessagesSquare, leads.length, "verde")}
        {botao("potencial", "Potencial", "Leads da proposta em diante, nas últimas 24 h", TrendingUp, leads.filter(ePotencial).length, "verde")}
        {botao("analise", "Análise humana", "A IA pediu a análise da equipe nas últimas 24 h", UserCheck, leads.filter((l) => naAba(l, "analise")).length, "ambar")}
        {botao("desativada", "IA desativada", "Conversas das últimas 24 h com a IA desativada", BotOff, leads.filter((l) => l.situacao_ia === "desativada").length, "vermelho")}
        <span className="sup-sep" />
        <ItemDoTrilho rotulo="Tempo real" dica="O mapa da IA atendendo agora" Icone={Radio} dizer={dizer} anima="tempo" chegando={aquecerTempo} ativo={atual === "tempo" && !aberto}
          clique={() => { setAberto(null); navegar("/atendimento/tempo-real"); }} />
        <span className="sup-resto" />
        {versaoNova && <ItemDoTrilho rotulo="Atualizar" dica="Saiu uma versão nova do painel. Clique para atualizar" Icone={RefreshCw} ativo={false}
          clique={() => window.location.reload()} dizer={dizer} anima="gira" n={1} tom="verde" />}
        <ItemDoTrilho rotulo="Minimizar" dica="Esconde a lateral e deixa a conversa na tela inteira" Icone={PanelLeftClose} ativo={false} clique={() => minimizar(true)} dizer={dizer} anima="minimiza" />
      </nav>
      <DicaDoTrilho />
      <span className={`aov-encaixe compacto${aberto && encaixado ? " aberto" : ""}`} aria-hidden />
      {comFaixa && (
        <Faixa conversa={conversa} saidas={saidas} proxima={seguinte} restam={depois} abrir={irPara}
          verLista={() => { clicou.current = true; escolher(segueContratos ? "contratos" : "agora"); }} />
      )}
      {createPortal(
        <AnimatePresence>
          {aberto && lugar && !eu?.trocar_senha && (          /* a janela "Crie a sua senha" vem antes */
            aberto === "agora" ? <PainelFaleAgora key="agora" {...vista} sup={sup} saidas={saidas} comAIa={comAIa} leadAberto={leadAberto} proxima={proxima}
              abrir={irPara} ver={escolher} />
              : aberto === "contratos" ? <PainelContratos key="contratos" {...vista} sup={sup} leadAberto={leadAberto} abrir={abrirConversa} />
                : aberto === "equipe" ? <PainelEquipe key="equipe" {...vista} sup={sup} leadAberto={leadAberto} abrir={abrirConversa} />
                  : aberto === "recentes" ? <Moldura key="recentes" {...vista} titulo="Conversas recentes"><div className="rod-rola"><EscolherConversa aoEscolher={(l) => abrirConversa({ id: l.id_lead, nome: l.nome, telefone: l.telefone ?? null })} /></div></Moldura>
                  : <PopupAoVivo key="vivo" filtroInicial={aberto} dados={aoVivo.dados} erro={aoVivo.erro} nova marcado={leadAberto} {...vistaDeAntes} />
          )}
        </AnimatePresence>,
        document.body,
      )}
    </>
  );
}

/** Com o painel fechado (na tela menor ele sai da frente sozinho), esta faixa em cima da conversa diz o que fazer e leva à próxima. */
function Faixa({ conversa, saidas, proxima, restam, abrir, verLista }: {
  conversa: NaFila | Contrato | undefined; saidas: Saidas; proxima: NaFila | Contrato | null; restam: number; abrir: (l: Pessoa) => void; verLista: () => void;
}) {
  return (
    <section className={`sup-faixa${saidas.recado ? " saiu" : ""}`} aria-label="A conversa que você abriu pela lista">
      {saidas.recado ? <RecadoDaSaida saidas={saidas} acabou={!proxima} /> : saidas.falhou ? <span className="sup-faixa-t" role="alert">{saidas.falhou}</span> : conversa && (
        <span className={`sup-faixa-t e-${doCartao(conversa).fase}`}><small title={quem(conversa)}>Você está com {quem(conversa)}</small><b title={conversa.fazer}>{conversa.fazer}</b></span>
      )}
      {proxima && <ASeguir l={proxima} restam={restam} chama={!!saidas.recado} abrir={abrir} />}
      <button type="button" className="btn sm" onClick={verLista}>Ver a lista</button>
    </section>
  );
}

// ------------------------------------------------------------------ peças dos dois painéis novos
interface Vista { fechar: () => void; lugar: CSSProperties; encaixado: boolean; focar: boolean }

function Moldura({ titulo, fechar, lugar, encaixado, focar, children }: Vista & { titulo: string; children: ReactNode }) {
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focar) caixa.current?.focus({ preventScroll: true });
    // só ao abrir
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") fechar(); };
    const fora = (e: MouseEvent) => {
      if (encaixado) return;                  // encaixado não cobre nada: só fecha no X, no Esc ou no próprio ícone
      const alvo = e.target as HTMLElement;
      if (caixa.current && !caixa.current.contains(alvo) && !alvo.closest(".sup-trilho, .sup-faixa")) fechar();
    };
    document.addEventListener("keydown", tecla);
    document.addEventListener("mousedown", fora);
    return () => { document.removeEventListener("keydown", tecla); document.removeEventListener("mousedown", fora); };
  }, [fechar, encaixado]);
  // celular: a lista é uma folha; fecha arrastando para baixo e pelo voltar do aparelho
  const sair = useRef(fechar);
  sair.current = fechar;
  useEffect(() => (caixa.current ? ligarArraste(caixa.current, () => sair.current()) : undefined), []);
  return (
    <motion.div ref={caixa} tabIndex={-1} className={`aov-pop-lado compacto sup-painel${encaixado ? " encaixado" : ""}`} role="dialog" aria-label={titulo} style={lugar}
      initial={{ opacity: 0, x: -14 }} animate={{ opacity: 1, x: 0 }} exit={encaixado ? { opacity: 0, transition: { duration: 0 } } : { opacity: 0, x: -10 }} transition={{ duration: .2, ease: [.22, 1, .36, 1] }}>
      <header className="sup-topo">
        <h2>{titulo}</h2>
        <button type="button" className="btn ghost sm" onClick={fechar} aria-label="Fechar"><X size={16} /></button>
      </header>
      {children}
    </motion.div>
  );
}

const POR_VEZ = 15;       // desenha 15 cartões e carrega mais ao rolar: a fila pode ter 90
function useAosPoucos(zerarQuando: unknown) {
  const [mostrar, setMostrar] = useState(POR_VEZ);
  useEffect(() => setMostrar(POR_VEZ), [zerarQuando]);
  const aoRolar = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 300) setMostrar((m) => m + POR_VEZ);
  };
  return { mostrar, aoRolar };
}

function Busca({ valor, mudar }: { valor: string; mudar: (v: string) => void }) {
  return (
    <label className="aov-busca sup-busca"><Search size={14} aria-hidden />
      <input value={valor} onChange={(e) => mudar(e.target.value)} placeholder="Buscar qualquer lead" aria-label="Buscar qualquer lead por nome ou telefone"
        // Esc limpa a busca antes de fechar o painel
        onKeyDown={(e) => { if (e.key === "Escape" && valor) { e.stopPropagation(); e.nativeEvent.stopImmediatePropagation(); mudar(""); } }} />
      {valor && <button type="button" onClick={() => mudar("")} aria-label="Limpar busca"><X size={13} /></button>}
    </label>
  );
}

/** Quem não está na lista que está na tela: procura em todas as conversas da conta e diz onde a pessoa está. */
interface Achado extends Pessoa { situacao: string; ultima_em: string | null }
function useOutrasConversas(termo: string, naLista: Pessoa[]) {
  const [achados, setAchados] = useState<{ termo: string; leads: Achado[]; falhou: boolean } | null>(null);
  useEffect(() => {
    if (termo.length < 2) { setAchados(null); return; }
    let vivo = true;
    const t = window.setTimeout(() => {
      api<{ leads: Achado[] }>(`/supervisao/busca?q=${encodeURIComponent(termo)}`)
        .then((r) => { if (vivo) setAchados({ termo, leads: r.leads, falhou: false }); })
        .catch(() => { if (vivo) setAchados({ termo, leads: [], falhou: true }); });
    }, 300);
    return () => { vivo = false; window.clearTimeout(t); };
  }, [termo]);
  if (termo.length < 2) return { leads: [] as Achado[], procurando: false, falhou: false };
  const ja = new Set(naLista.map((l) => l.id));
  return { leads: (achados?.leads ?? []).filter((l) => !ja.has(l.id)), procurando: achados?.termo !== termo, falhou: !!achados?.falhou };
}

function ResultadoDaBusca({ termo, outras, achouNaLista, agora, abrir }: {
  termo: string; outras: ReturnType<typeof useOutrasConversas>; achouNaLista: boolean; agora: number; abrir: (l: Pessoa) => void;
}) {
  if (!termo) return null;
  if (!outras.leads.length) {
    return <div className="aov-vazio" role="status">{outras.procurando ? "Procurando em todas as conversas…" : outras.falhou ? "Não deu para procurar agora. Tente de novo."
      : achouNaLista ? "" : "Ninguém com esse nome ou telefone."}</div>;
  }
  return (
    <section className="sup-grupo" aria-label={`Em outras conversas: ${outras.leads.length}`}>
      <h3 className="sup-grupo-topo"><span>Em outras conversas</span><small>{outras.leads.length}</small></h3>
      {outras.leads.map((l) => (
        <Linha key={l.id} nome={quem(l)} texto={[l.situacao, haQuanto(l.ultima_em, agora)].filter(Boolean).join(", ")} botao="Abrir conversa" clique={() => abrir(l)} />
      ))}
    </section>
  );
}

/** Uma pessoa em uma linha só, para o que não pede ação agora. */
function Linha({ nome, texto, botao, clique }: { nome: string; texto: string; botao: string; clique: () => void }) {
  return (
    <div className="sup-linha">
      <span><b title={nome}>{nome}</b><small title={texto}>{texto}</small></span>
      <button type="button" className="btn sm" onClick={clique}>{botao}</button>
    </div>
  );
}

/** Sem resposta do servidor: a lista que está na tela continua valendo, com a hora dela. */
function SemAtualizar({ sup, falhou }: { sup: Supervisao; falhou?: string | null }) {
  if (!sup.erro && !falhou) return null;
  return <div className="aov-erro" role="status">{falhou ?? (sup.lidaEm ? `Sem atualizar desde ${horaDe(sup.lidaEm)}. Tentando de novo.` : "Não deu para carregar agora. Tentando de novo.")}</div>;
}

function Esqueleto() {
  return <>{[0, 1, 2].map((i) => <div key={i} className="aov-mon-esqueleto" style={{ animationDelay: `${i * .12}s` }}><i /><i /><i /></div>)}</>;
}

// ------------------------------------------------------------------ Fale agora
const GRUPOS: { id: Grupo; titulo: string; recolhido?: boolean }[] = [
  { id: "risco", titulo: "Antes de todos" },
  { id: "perto", titulo: "Perto de fechar" },
  { id: "hoje", titulo: "Há menos de 1 dia" },
  { id: "atrasado", titulo: "Há mais de 1 dia" },
  { id: "antigo", titulo: "Há mais de 7 dias", recolhido: true },
];
const DE_AGORA: Grupo[] = ["risco", "perto", "hoje"];
const ICONES: Record<string, LucideIcon> = {
  assinar: PenLine, contrato: FileText, ligar: Phone, video: Video, visita: MapPin, audio: Mic, ler: ScanText, responder: MessageCircle, socorro: LifeBuoy,
};

function PainelFaleAgora({ sup, saidas, comAIa, leadAberto, proxima, abrir, ver, ...vista }: Vista & {
  sup: Supervisao; saidas: Saidas; comAIa: number; leadAberto: string | null; proxima: NaFila | null; abrir: (l: Pessoa) => void; ver: (p: Painel) => void;
}) {
  const { dados, fila, antigos } = sup;
  const [busca, setBusca] = useState("");
  const [abertos, setAbertos] = useState<ReadonlySet<Grupo | "lembrados">>(new Set());
  const abrirOuFechar = (g: Grupo | "lembrados") => setAbertos((s) => { const x = new Set(s); if (x.has(g)) x.delete(g); else x.add(g); return x; });
  const termo = semAcento(busca);
  const { mostrar, aoRolar } = useAosPoucos(termo);
  usePreparadas(fila, mostrar);
  const agora = Date.now();

  const doGrupo = (g: Grupo) => (g === "antigo" ? antigos : fila.filter((l) => l.grupo === g)).filter((l) => casa(l, termo));
  const paraAgora = fila.filter((l) => DE_AGORA.includes(l.grupo)).length;
  const atrasados = fila.filter((l) => l.grupo === "atrasado").length;
  const emDia = !!dados && !paraAgora && !atrasados;       // antes de a lista chegar, não dá para dizer que está em dia
  const semIa = !!dados && !dados.ia_ligada;
  const titulo = !dados || (emDia && semIa) ? "Fale agora" : paraAgora ? `Fale com ${nLeads(paraAgora)} agora`
    : atrasados ? `${nLeads(atrasados)} esperando há mais de 1 dia` : "Tudo em dia";
  const resumo = [
    paraAgora && atrasados ? `Mais ${atrasados} ${atrasados === 1 ? "espera" : "esperam"} há mais de 1 dia.` : "",
    semIa && !emDia ? "A IA não está atendendo nesta conta: quem escreve espera a equipe." : "",
  ].filter(Boolean).join(" ");
  const contratosParados = (dados?.contratos ?? []).filter((c) => c.parado && !c.na_fila).length;
  const lembrados = (dados?.lembrados ?? []).filter((l) => casa(l, termo));

  const naLista = termo ? fila.concat(antigos).filter((l) => casa(l, termo)) : [];
  const outras = useOutrasConversas(termo, naLista);

  let resta = mostrar;
  const listaInteira = () => resta > 0 || mostrar >= fila.length + antigos.length;       // não sobrou cartão para carregar ao rolar
  const desenhar = (g: typeof GRUPOS[number]) => {
    const itens = doGrupo(g.id);
    const n = g.id === "antigo" && !termo ? Math.max(dados?.numeros.antigo ?? 0, itens.length) : itens.length;
    if (!n || resta <= 0) return null;
    const fechado = !!g.recolhido && !abertos.has(g.id) && !termo && !itens.some((l) => l.id === leadAberto);
    const desenha = fechado ? [] : itens.slice(0, resta);
    resta -= desenha.length;
    return (
      <section key={g.id} className={`sup-grupo g-${g.id}`} aria-label={`${g.titulo}: ${n}`}>
        {g.recolhido ? <TopoQueAbre titulo={g.titulo} n={n} aberto={!fechado} clique={() => abrirOuFechar(g.id)} />
          : <h3 className="sup-grupo-topo"><span>{g.titulo}</span><small>{n}</small></h3>}
        {desenha.map((l, i) => <CartaoDaFila key={l.id} l={l} ordem={i} agora={agora} aberto={l.id === leadAberto} vez={l.id === proxima?.id} abrir={() => abrir(l)} saidas={saidas} />)}
      </section>
    );
  };

  return (
    <Moldura titulo={titulo} {...vista}>
      {resumo && <p className="sup-resumo">{resumo}</p>}
      <Busca valor={busca} mudar={setBusca} />
      <div className="aov-mon-lista sup-lista" onScroll={aoRolar}>
        <SemAtualizar sup={sup} falhou={saidas.falhou} />
        {!dados && !sup.erro && <Esqueleto />}
        {dados && emDia && !termo && (
          <div className="sup-em-dia">
            {!semIa && <span className="sup-em-dia-ic"><Check size={22} /></span>}
            <b>{semIa ? "A IA não está atendendo nesta conta" : "Ninguém está esperando a equipe"}</b>
            <p>{semIa ? "As conversas que chegam ficam com a equipe." : "Quando a IA passar alguém para a equipe, a pessoa aparece aqui com o que fazer."}</p>
            {comAIa > 0 && <button type="button" className="btn sm" onClick={() => ver("todos")}>Ver {comAIa} {comAIa === 1 ? "conversa" : "conversas"} da IA</button>}
            {dados.contratos.length > 0 && <button type="button" className="btn sm" onClick={() => ver("contratos")}>Ver {dados.contratos.length} {dados.contratos.length === 1 ? "contrato" : "contratos"} para fechar</button>}
          </div>
        )}
        {dados && GRUPOS.filter((g) => DE_AGORA.includes(g.id)).map(desenhar)}
        {dados && !termo && !emDia && contratosParados > 0 && resta > 0 && (
          <button type="button" className="sup-atalho" onClick={() => ver("contratos")}>
            <PenLine size={15} aria-hidden /><span>{paraAgora ? "Mais " : ""}{contratosParados} {contratosParados === 1 ? "contrato parado" : "contratos parados"}</span><ChevronRight size={15} aria-hidden />
          </button>
        )}
        {dados && GRUPOS.filter((g) => !DE_AGORA.includes(g.id)).map(desenhar)}
        {lembrados.length > 0 && listaInteira() && (
          <section className="sup-grupo" aria-label={`Para lembrar depois: ${lembrados.length}`}>
            <TopoQueAbre titulo="Para lembrar depois" n={lembrados.length} aberto={abertos.has("lembrados") || !!termo} clique={() => abrirOuFechar("lembrados")} />
            {(abertos.has("lembrados") || !!termo) && lembrados.map((l) => (
              <Linha key={l.id} nome={quem(l)} texto={`Volta ${horaDe(l.lembrar_ate).replace(/^(?=\d\d:)/, "às ")}`} botao="Voltar agora" clique={() => void saidas.desfazer(l.id)} />
            ))}
          </section>
        )}
        <ResultadoDaBusca termo={termo} outras={outras} achouNaLista={naLista.length > 0 || lembrados.length > 0} agora={agora} abrir={abrir} />
      </div>
      <AnimatePresence initial={false}>
        {saidas.recado && (
          <motion.div key={saidas.recado.id} className="sup-recado" role="status" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }} transition={{ duration: .18 }}>
            <RecadoDaSaida saidas={saidas} acabou={!proxima} />
          </motion.div>
        )}
      </AnimatePresence>
      {proxima && (saidas.recado || leadAberto) && (
        <div className="sup-pe-seguir"><ASeguir l={proxima} restam={fila.filter((l) => l.id !== leadAberto && l.id !== proxima.id).length} chama={!!saidas.recado} abrir={abrir} /></div>
      )}
      {!emDia && !saidas.recado && !(proxima && leadAberto) && <p className="sup-pe">Assumiu ou respondeu? O lead vai sozinho para Com a equipe.</p>}
    </Moldura>
  );
}

function TopoQueAbre({ titulo, n, aberto, clique }: { titulo: string; n: number; aberto: boolean; clique: () => void }) {
  return (
    <button type="button" className="sup-grupo-topo" aria-expanded={aberto} onClick={clique}>
      <span>{titulo}</span><small>{n}</small><ChevronDown size={15} className={aberto ? "aberto" : ""} />
    </button>
  );
}

/** O que o cartão do Ao vivo precisa saber do lead. */
const doCartao = (l: NaEtapa) => ({ nome: quem(l), fase: ETAPAS[l.fase] ? l.fase : "analise" as Fase, pct: l.pct, faltam: l.faltam });
const etapaDe = (l: NaEtapa) => POR_EXTENSO[l.fase] ?? "Análise";

function Acao({ Icone, fazer, porque, tom = "" }: { Icone: LucideIcon; fazer: string; porque?: string; tom?: "" | "risco" | "calmo" }) {
  return <p className={`sup-acao ${tom}`} title={porque ? `${fazer}. ${porque}` : fazer}><Icone size={15} aria-hidden /><span><b>{fazer}</b>{porque && <small>{porque}</small>}</span></p>;
}

function CartaoDaFila({ l, ordem, agora, aberto, vez, abrir, saidas }: {
  l: NaFila; ordem: number; agora: number; aberto: boolean; vez: boolean; abrir: () => void; saidas: Saidas;
}) {
  const [mais, setMais] = useState<"opcoes" | "ia" | null>(null);
  const quando = haQuanto(l.espera_desde, agora).replace(/^há /, "");
  const rodape = l.lembrete ? "Chegou a hora que você marcou" : l.ia_volta_em ? `A IA volta às ${horaDe(l.ia_volta_em)}`
    : l.sem_resposta > 1 ? `${l.sem_resposta} mensagens sem resposta` : l.ultimo_autor === "lead" ? "Último a falar: o lead" : "Esperando a equipe";
  return (
    <CartaoLead l={doCartao(l)} ordem={ordem} etapa={etapaDe(l)} botao={aberto ? "Abrir de novo" : "Abrir conversa"} aberto={aberto} classe={vez && !aberto ? "vez" : ""} aoAbrir={abrir}
      direita={<span className={`sup-espera${l.grupo === "hoje" ? "" : " muita"}`} title={l.espera_desde ? `Esperando desde ${horaDe(l.espera_desde)}` : undefined}><Clock3 size={12} aria-hidden />{quando}</span>}
      etiquetas={<>
        {l.janela === "fechando" && l.janela_ate && <span className="aov-tag t-prazo" title="Depois dessa hora o WhatsApp só deixa enviar uma mensagem pronta (modelo)">até {horaDe(l.janela_ate)}</span>}
        {l.janela === "fechada" && <span className="aov-tag t-modelo" title="Passou de 24 h: o WhatsApp só deixa começar com uma mensagem pronta (modelo)">só modelo</span>}
      </>}
      rodape={rodape}
      acoes={l.grupo !== "risco" && <button type="button" className="sup-mais-bt" aria-expanded={!!mais} aria-label="Lembrar depois ou deixar com a IA" title="Lembrar depois ou deixar com a IA"
        onClick={() => setMais(mais ? null : "opcoes")}><MoreHorizontal size={15} /></button>}>
      <Acao Icone={ICONES[l.icone] ?? MessageCircle} fazer={l.fazer} porque={l.porque} tom={l.grupo === "risco" ? "risco" : ""} />
      {mais === "opcoes" && (
        <div className="sup-mais">
          <span>Lembrar depois</span>
          <div>{([["1h", "1 hora"], ["3h", "3 horas"], ["amanha", "Amanhã às 9h"]] as [Quando, string][]).map(([q, nome]) => (
            <button key={q} type="button" className="btn sm" onClick={() => void saidas.lembrar(l, q)}>{nome}</button>))}</div>
          {l.ia_pode && <button type="button" className="btn sm" onClick={() => setMais("ia")}><Bot size={14} /> Deixar a IA responder</button>}
        </div>
      )}
      {mais === "ia" && (
        <div className="sup-mais">
          <span>A IA volta a atender {primeiroNome(l)} e pode responder em seguida.</span>
          <div><button type="button" className="btn sm pri" onClick={() => { setMais(null); void saidas.deixarComAIa(l); }}>Deixar com a IA</button>
            <button type="button" className="btn sm" onClick={() => setMais(null)}>Cancelar</button></div>
        </div>
      )}
    </CartaoLead>
  );
}

/** As conversas que estão na tela (e as que aparecem ao rolar) ficam guardadas para abrir na hora. */
function usePreparadas(leads: Pessoa[], mostrar: number) {
  const { escritorio } = useSessao();
  useEffect(() => prepararConversas(escritorio, leads.slice(0, mostrar)), [escritorio, leads, mostrar]);
}

function Copiavel({ Icone, texto, valor, dica }: { Icone: LucideIcon; texto: string; valor: string; dica: string }) {
  const [copiou, setCopiou] = useState(false);
  const copiar = async () => {
    try { await navigator.clipboard.writeText(valor); setCopiou(true); window.setTimeout(() => setCopiou(false), 1800); } catch { /* sem permissão do navegador */ }
  };
  return (
    <button type="button" className="sup-telefone" onClick={() => void copiar()} title={dica}>
      <Icone size={14} /><span>{texto}</span>{copiou ? <em><Check size={13} /> Copiado</em> : <em><Copy size={13} /> Copiar</em>}
    </button>
  );
}

const LinkDoContrato = ({ url }: { url: string }) => <Copiavel Icone={Link2} texto="Link do contrato" valor={url} dica="Copiar o link para mandar de novo" />;

// ------------------------------------------------------------------ Contratos
const PARTES = [
  { id: "falta_assinar", titulo: "Falta assinar", fase: "assinatura" },
  { id: "faltam_dados", titulo: "Faltam dados", fase: "contratos" },
] as const;

/** Barra e pílulas, como as etapas do Ao vivo: o resumo e o filtro no mesmo lugar. */
function Pilulas<T extends string>({ itens, escolhida, escolher }: {
  itens: { id: T; rotulo: string; n: number; classe: string; alerta?: boolean }[]; escolhida: T | null; escolher: (id: T | null) => void;
}) {
  const com = itens.filter((i) => i.n);
  if (!com.length) return null;
  return (
    <div className="aov-funil2">
      <div className="aov-funil2-barra" aria-hidden>{com.map((i) => <span key={i.id} className={`${i.classe}${escolhida && escolhida !== i.id ? " apagado" : ""}`} style={{ flexGrow: i.n }} />)}</div>
      <div className="aov-funil2-pilulas" role="group" aria-label="Filtrar">
        {com.map((i) => (
          <button key={i.id} type="button" className={`aov-pilula-etapa ${i.classe}${escolhida === i.id ? " on" : ""}${i.alerta ? " alerta" : ""}`} aria-pressed={escolhida === i.id}
            onClick={() => escolher(escolhida === i.id ? null : i.id)}>{i.rotulo} <b>{i.n}</b>{escolhida === i.id && <X size={11} className="aov-pilula-x" />}</button>
        ))}
      </div>
    </div>
  );
}

function PainelContratos({ sup, leadAberto, abrir, ...vista }: Vista & { sup: Supervisao; leadAberto: string | null; abrir: (l: Pessoa) => void }) {
  const { dados } = sup;
  const [busca, setBusca] = useState("");
  const [parte, setParte] = useState<typeof PARTES[number]["id"] | null>(null);
  const termo = semAcento(busca);
  const { mostrar, aoRolar } = useAosPoucos(termo);
  const agora = Date.now();
  const todos = useMemo(() => dados?.contratos ?? [], [dados]);
  const naLista = todos.filter((c) => casa(c, termo) && (!parte || c.situacao === parte));
  usePreparadas(todos, mostrar);
  const outras = useOutrasConversas(termo, naLista);
  let resta = mostrar;
  return (
    <Moldura titulo="Contratos para fechar" {...vista}>
      <Pilulas itens={PARTES.map((p) => ({ id: p.id, rotulo: p.titulo, n: todos.filter((c) => c.situacao === p.id).length, classe: `e-${p.fase}` }))} escolhida={parte} escolher={(p) => setParte(p as typeof parte)} />
      <Busca valor={busca} mudar={setBusca} />
      <div className="aov-mon-lista sup-lista" onScroll={aoRolar}>
        <SemAtualizar sup={sup} />
        {!dados && !sup.erro && <Esqueleto />}
        {dados && !todos.length && !termo && (
          <div className="sup-em-dia"><span className="sup-em-dia-ic"><Check size={22} /></span><b>Nenhum contrato parado</b><p>Quem receber o link do contrato aparece aqui até assinar.</p></div>
        )}
        {PARTES.map((p) => {
          const itens = naLista.filter((c) => c.situacao === p.id);
          if (!itens.length || resta <= 0) return null;
          const desenha = itens.slice(0, resta);
          resta -= desenha.length;
          return (
            <section key={p.id} className="sup-grupo" aria-label={`${p.titulo}: ${itens.length}`}>
              <h3 className="sup-grupo-topo"><span>{p.titulo}</span><small>{itens.length}</small></h3>
              {desenha.map((c, i) => <CartaoDoContrato key={c.id} c={c} ordem={i} agora={agora} aberto={c.id === leadAberto} abrir={() => abrir(c)} />)}
            </section>
          );
        })}
        <ResultadoDaBusca termo={termo} outras={outras} achouNaLista={naLista.length > 0} agora={agora} abrir={abrir} />
      </div>
    </Moldura>
  );
}

const QUEM_FALOU: Record<string, string> = { ia: "A IA", humano: "A equipe", lead: "O lead" };

function CartaoDoContrato({ c, ordem, agora, aberto, abrir }: { c: Contrato; ordem: number; agora: number; aberto: boolean; abrir: () => void }) {
  const falou = QUEM_FALOU[c.ultimo_autor ?? ""];
  const quando = haQuanto(c.desde, agora);
  return (
    <CartaoLead l={doCartao(c)} ordem={ordem} etapa={etapaDe(c)} botao={aberto ? "Abrir de novo" : "Abrir conversa"} aberto={aberto} aoAbrir={abrir}
      direita={<span className={`sup-espera${c.parado ? " muita" : ""}`} title={c.com_link ? `Link do contrato enviado ${quando}` : `Última mensagem ${quando}`}><Clock3 size={12} aria-hidden />{quando.replace(/^há /, "")}</span>}
      etiquetas={c.na_fila && <span className="aov-tag t-prazo">Fale agora</span>}
      rodape={!c.ia_ligada && c.ultimo_autor !== "humano" ? "Sem a IA nesta conversa" : falou ? `${falou} falou ${haQuanto(c.ultima_em ?? null, agora)}` : ""}>
      <Acao Icone={!c.parado ? Clock3 : c.situacao === "falta_assinar" ? PenLine : FileText} fazer={c.fazer} porque={c.porque} tom={c.parado ? "" : "calmo"} />
      {aberto && c.link_contrato && <LinkDoContrato url={c.link_contrato} />}
    </CartaoLead>
  );
}

// ------------------------------------------------------------------ Com a equipe
/** Quem uma pessoa assumiu na plataforma (o "Meus" e o "Outros" de lá) ou respondeu por último. Quem espera resposta vem antes. */
function PainelEquipe({ sup, leadAberto, abrir, ...vista }: Vista & { sup: Supervisao; leadAberto: string | null; abrir: (l: Pessoa) => void }) {
  const { dados, equipe } = sup;
  const [busca, setBusca] = useState("");
  const [pessoa, setPessoa] = useState<string | null>(null);
  const termo = semAcento(busca);
  const { mostrar, aoRolar } = useAosPoucos(`${termo}|${pessoa}`);
  usePreparadas(equipe, mostrar);
  const agora = Date.now();
  const deQuem = (l: DaEquipe) => (l.com_voce ? "Você" : l.atendente ?? (l.alguem_pegou ? "Outra pessoa" : "Sem responsável"));
  const pessoas = useMemo(() => {
    const m = new Map<string, number>();
    for (const l of equipe) m.set(deQuem(l), (m.get(deQuem(l)) ?? 0) + 1);
    const ordem = (n: string) => (n === "Você" ? 0 : n === "Sem responsável" ? 2 : 1);
    return [...m].sort(([a], [b]) => ordem(a) - ordem(b) || a.localeCompare(b));
  }, [equipe]);
  const filtro = pessoa && pessoas.some(([p]) => p === pessoa) ? pessoa : null;
  const naLista = equipe.filter((l) => casa(l, termo) && (!filtro || deQuem(l) === filtro));
  const outras = useOutrasConversas(termo, naLista);
  return (
    <Moldura titulo="Com a equipe" {...vista}>
      <Pilulas itens={pessoas.map(([p, n], i) => ({ id: p, rotulo: p === "Você" || p.startsWith("Sem") || p.startsWith("Outra") || pessoas.some(([o]) => o !== p && nomeCurto(o) === nomeCurto(p)) ? p : nomeCurto(p), n, classe: `sup-p${i % 6}` }))} escolhida={filtro} escolher={setPessoa} />
      <Busca valor={busca} mudar={setBusca} />
      <div className="aov-mon-lista" onScroll={aoRolar}>
        <SemAtualizar sup={sup} />
        {!dados && !sup.erro && <Esqueleto />}
        {dados && !equipe.length && !termo && (
          <div className="sup-em-dia"><span className="sup-em-dia-ic"><Users size={22} /></span><b>Ninguém com a equipe agora</b><p>Quando alguém assumir uma conversa ou responder um lead, ele aparece aqui.</p></div>
        )}
        {naLista.slice(0, mostrar).map((l, i) => {
          const quando = haQuanto(l.ultima_em ?? null, agora), parou = l.ultimo_autor === "humano" && agora - new Date(l.ultima_em ?? agora).getTime() > 86_400_000;
          return (
            <CartaoLead key={l.id} l={doCartao(l)} ordem={i} etapa={etapaDe(l)} botao={l.id === leadAberto ? "Abrir de novo" : "Abrir conversa"} aberto={l.id === leadAberto} alerta={!!l.espera_desde} aoAbrir={() => abrir(l)}
              etiquetas={<span className="aov-tag t-equipe">{l.com_voce || l.atendente || l.alguem_pegou ? `Com ${l.com_voce ? "você" : l.atendente ? nomeCurto(l.atendente) : "a equipe"}` : "Com a equipe"}</span>}
              rodape={l.ultimo_autor === "humano" ? `Equipe respondeu ${quando}` : l.ultimo_autor === "ia" ? `IA respondeu ${quando}` : `Lead respondeu ${quando}`}>
              {l.espera_desde ? <p className="aov-cartao-recado tom-alerta"><Clock3 size={13} />Lead sem resposta {haQuanto(l.espera_desde, agora)}</p>
                : parou && <p className="aov-cartao-recado tom-neutro"><Clock3 size={13} />O lead não respondeu: chame de novo</p>}
            </CartaoLead>
          );
        })}
        <ResultadoDaBusca termo={termo} outras={outras} achouNaLista={naLista.length > 0} agora={agora} abrir={abrir} />
      </div>
    </Moldura>
  );
}
