// Cliente da API do painel. Todas as chamadas passam pelo servidor Python (/api).
import * as cachePersistente from "./cachePersistente";

export class ErroApi extends Error {
  /** `corpo`: a resposta inteira, para a tela que mostra o erro campo por campo. */
  constructor(public status: number, mensagem: string, public corpo?: unknown) {
    super(mensagem);
  }
}

const CHAVE_ESCRITORIO = "agentesia_escritorio";

/**
 * Escritório escolhido pela equipe LawChat (admin). Gestor e atendente ignoram.
 * Vale por ABA: o localStorage é dividido entre as abas, e abrir outra conta numa segunda aba fazia a primeira (com a
 * conta antiga na tela) ler e SALVAR na conta nova. O sessionStorage guarda o da aba (volta no F5); o localStorage fica
 * só como o ponto de partida de uma aba nova.
 */
let escolhidoNaAba: string | null | undefined;
export function escritorioEscolhido(): string | null {
  if (escolhidoNaAba !== undefined) return escolhidoNaAba;
  try {
    escolhidoNaAba = sessionStorage.getItem(CHAVE_ESCRITORIO) ?? localStorage.getItem(CHAVE_ESCRITORIO);
    if (escolhidoNaAba) sessionStorage.setItem(CHAVE_ESCRITORIO, escolhidoNaAba);
  } catch {
    escolhidoNaAba = null;
  }
  return escolhidoNaAba;
}

export function escolherEscritorio(id: string | null): void {
  // Trocou de conta: a resposta que ainda está a caminho é da conta anterior e não pode ser guardada como desta (a chave
  // da cópia é montada quando ela chega).
  if (id !== escritorioEscolhido()) geracao += 1;
  escolhidoNaAba = id;
  try {
    for (const guarda of [sessionStorage, localStorage]) {
      if (id) guarda.setItem(CHAVE_ESCRITORIO, id);
      else guarda.removeItem(CHAVE_ESCRITORIO);
    }
  } catch {
    /* navegador sem armazenamento: vale enquanto a aba estiver aberta */
  }
}

/**
 * Endereço de uma tela do painel para abrir em ABA NOVA. Com noopener a aba nova não herda o sessionStorage e abria na
 * última conta usada (localStorage), não na desta aba: a conta vai na URL (a sessão lê ?escritorio= e limpa o endereço).
 */
export function rotaEmNovaAba(rota: string): string {
  const conta = escritorioEscolhido();
  if (!conta) return rota;
  const [caminho, ancora] = rota.split("#");
  return `${caminho}${caminho.includes("?") ? "&" : "?"}escritorio=${encodeURIComponent(conta)}${ancora ? `#${ancora}` : ""}`;
}

const CHAVE_VISAO = "agentesia_visao";
export type Visao = "lawchat" | "gestor" | "atendente";

/** Como a equipe LawChat está olhando o escritório: como LawChat ou como o cliente (gestor/atendente). */
export function visaoEscolhida(): Visao {
  try {
    const v = sessionStorage.getItem(CHAVE_VISAO);
    return v === "gestor" || v === "atendente" ? v : "lawchat";
  } catch {
    return "lawchat";
  }
}

export function escolherVisao(v: Visao): void {
  if (v !== visaoEscolhida()) geracao += 1;                 // idem: a resposta a caminho é da visão anterior
  try {
    if (v === "lawchat") sessionStorage.removeItem(CHAVE_VISAO);
    else sessionStorage.setItem(CHAVE_VISAO, v);
  } catch {
    /* sem armazenamento: volta para a visão LawChat ao recarregar */
  }
}

/**
 * GETs iguais viram um pedido só: o topo (saldo, aviso de saldo, submenu do agente) e a tela pediam a mesma coisa
 * juntos ou um logo depois do outro (a tela abre quando o arquivo dela chega). Junta o pedido em andamento e reaproveita
 * a resposta por REAPROVEITAR_MS; qualquer POST/PUT/DELETE apaga tudo (depois de salvar, o próximo GET vai ao servidor).
 * Cada chamador lê o JSON de novo (ninguém mexe no objeto do outro).
 */
const REAPROVEITAR_MS = 2000;
const recentes = new Map<string, Promise<{ status: number; ok: boolean; texto: string }>>();

function cabecalhosDoEscritorio(caminho: string): Record<string, string> {
  const cabecalhos: Record<string, string> = {};
  const escritorio = escritorioEscolhido();
  if (escritorio) cabecalhos["X-Escritorio"] = escritorio;
  const visao = visaoEscolhida();
  // A visão do cliente vale para as telas do escritório; as rotas da LawChat (/admin) seguem como LawChat.
  if (escritorio && visao !== "lawchat" && !caminho.startsWith("/admin")) cabecalhos["X-Visao"] = visao;
  return cabecalhos;
}

/** Chave de um GET: caminho + escritório + visão (o mesmo caminho em outro escritório é outro dado). */
export function chaveDoPedido(caminho: string): string {
  const c = cabecalhosDoEscritorio(caminho);
  return `${caminho}|${c["X-Escritorio"] ?? ""}|${c["X-Visao"] ?? ""}`;
}

/**
 * Última resposta de cada GET das telas (useCarregar): ao voltar a uma tela ela aparece na hora com o dado anterior
 * e atualiza por trás (stale-while-revalidate). Qualquer POST/PUT/PATCH/DELETE apaga tudo (e avisa o React Query),
 * e uma resposta que chegou depois de uma escrita começada antes dela não é guardada (`geracao`).
 */
const ULTIMAS_MAX = 150;
const ultimas = new Map<string, unknown>();
let geracao = 0;

export function geracaoAtual(): number { return geracao; }
export function ultimaResposta<T>(caminho: string): T | undefined { return ultimas.get(chaveDoPedido(caminho)) as T | undefined; }
export function temResposta(caminho: string): boolean { return ultimas.has(chaveDoPedido(caminho)); }
export function guardarResposta(caminho: string, dados: unknown, geracaoDoInicio: number): void {
  if (geracaoDoInicio !== geracao) return;
  const chave = chaveDoPedido(caminho);
  ultimas.delete(chave);                                   // reinsere no fim: o Map vira uma fila "mais recente por último"
  ultimas.set(chave, dados);
  if (ultimas.size > ULTIMAS_MAX) ultimas.delete(ultimas.keys().next().value as string);
  cachePersistente.gravar(chave, caminho, dados);          // e no navegador, para a próxima abertura (ver cachePersistente.ts)
}
export function esquecerRespostas(): void {
  geracao += 1;
  ultimas.clear();
  recentes.clear();
  cachePersistente.apagarTudo();
}

/**
 * A sessão confirmou quem está logado (/eu): liga a cópia guardada no navegador para ESTE usuário e põe na memória as
 * respostas dele que ainda valem (as telas abrem com elas na hora e conferem com o servidor por trás). Outro usuário
 * que estava antes: a memória é zerada antes.
 */
let usuarioDoCache: string | null = null;
export function ativarCacheDoUsuario(idUsuario: string): void {
  if (usuarioDoCache !== idUsuario) {
    geracao += 1;
    ultimas.clear();
    recentes.clear();
  }
  usuarioDoCache = idUsuario;
  for (const [chave, dados] of cachePersistente.ativar(idUsuario)) {
    if (!ultimas.has(chave)) ultimas.set(chave, dados);   // o que já está na memória é mais novo
  }
}

/** Saiu da conta ou a sessão caiu: nada do usuário fica guardado (memória e navegador). */
export function limparCacheDoUsuario(): void {
  usuarioDoCache = null;
  geracao += 1;
  ultimas.clear();
  recentes.clear();
  cachePersistente.desativar();
}
window.addEventListener("agentesia:sair", limparCacheDoUsuario);

/**
 * Pedidos de tela que ainda não têm NADA para mostrar (sem cópia guardada): a tela de abertura espera eles acabarem,
 * para o painel não aparecer com esqueleto. Quem já tem cópia confere por trás e não segura a abertura.
 */
let esperandoSemDado = 0;
const ouvintesEspera = new Set<() => void>();
export function marcarEsperaSemDado(delta: number): void {
  esperandoSemDado = Math.max(0, esperandoSemDado + delta);
  ouvintesEspera.forEach((f) => f());
}
export function esperasSemDado(): number { return esperandoSemDado; }
export function assinarEsperas(f: () => void): () => void {
  ouvintesEspera.add(f);
  return () => { ouvintesEspera.delete(f); };
}

// POSTs que não mudam dado nenhum das telas: não apagam o que está guardado. /atendimento/entrar só gera o link de
// entrada na LawChat e a camada de telas da LawChat chama vários ao abrir o painel (mesma lista em
// app/gestao/cache_curto.py).
const NAO_ALTERAM = ["/atendimento/entrar", "/supervisao/conversas", "/notificacoes-celular/conferir", "/admin/logs/acesso-cliente", "/integracoes/webhooks/previa"];

// Um GET nunca fica pendurado: sem resposta em PRAZO_GET_MS ele é cortado (a tela mostra o erro em vez de ficar no
// esqueleto para sempre). Queda de rede, prazo estourado ou servidor reiniciando (502/503/504, ex.: durante um deploy)
// tentam de novo sozinhos antes de desistir.
const PRAZO_GET_MS = 30_000;
const ESPERAS_RETENTATIVA_MS = [1500, 4000];
const REINICIANDO = new Set([502, 503, 504]);

type Resposta = { status: number; ok: boolean; texto: string };

async function buscar(caminho: string, metodo: string, cabecalhos: Record<string, string>, corpo: unknown): Promise<Resposta> {
  const controle = metodo === "GET" ? new AbortController() : null;
  const prazo = controle ? window.setTimeout(() => controle.abort(), PRAZO_GET_MS) : 0;
  try {
    const r = await fetch(`/api${caminho}`, {
      method: metodo,
      headers: cabecalhos,
      credentials: "same-origin",
      body: corpo !== undefined ? JSON.stringify(corpo) : undefined,
      signal: controle?.signal,
    });
    return { status: r.status, ok: r.ok, texto: await r.text() };
  } finally {
    if (prazo) window.clearTimeout(prazo);
  }
}

async function buscarComRetentativa(caminho: string, metodo: string, cabecalhos: Record<string, string>, corpo: unknown): Promise<Resposta> {
  if (metodo !== "GET") return buscar(caminho, metodo, cabecalhos, corpo);   // escrita nunca repete sozinha
  for (let tentativa = 0; ; tentativa++) {
    const ultima = tentativa >= ESPERAS_RETENTATIVA_MS.length;
    try {
      const r = await buscar(caminho, metodo, cabecalhos, corpo);
      if (!REINICIANDO.has(r.status) || ultima) return r;
    } catch (erro) {
      if (ultima) {
        const cortado = (erro as Error)?.name === "AbortError";
        throw new ErroApi(0, cortado ? "O servidor demorou para responder. Tente de novo em instantes."
          : "Sem conexão com o servidor. Confira a internet e tente de novo.");
      }
    }
    await new Promise((ok) => window.setTimeout(ok, ESPERAS_RETENTATIVA_MS[tentativa]));
  }
}

function pedirUmaVez(caminho: string, metodo: string, cabecalhos: Record<string, string>, corpo: unknown) {
  const fazer = () => buscarComRetentativa(caminho, metodo, cabecalhos, corpo);
  if (metodo !== "GET" && NAO_ALTERAM.includes(caminho)) return fazer();
  if (metodo !== "GET") {
    esquecerRespostas();
    // Avisa quem guarda dado (React Query, em main.tsx) quando a escrita termina (antes dela o servidor ainda não mudou).
    const avisar = () => { esquecerRespostas(); window.dispatchEvent(new Event("agentesia:alterou")); };
    const promessa = fazer();
    promessa.then(avisar, avisar);
    return promessa;
  }
  const chave = `${caminho}|${cabecalhos["X-Escritorio"] ?? ""}|${cabecalhos["X-Visao"] ?? ""}`;
  const existente = recentes.get(chave);
  if (existente) return existente;
  const promessa = fazer();
  recentes.set(chave, promessa);
  const esquecer = () => { if (recentes.get(chave) === promessa) recentes.delete(chave); };
  promessa.then((r) => { if (r.ok) window.setTimeout(esquecer, REAPROVEITAR_MS); else esquecer(); }, esquecer);
  return promessa;
}

export async function api<T = any>(caminho: string, opcoes: { metodo?: string; corpo?: unknown } = {}): Promise<T> {
  const cabecalhos: Record<string, string> = { Accept: "application/json", ...cabecalhosDoEscritorio(caminho) };
  if (opcoes.corpo !== undefined) cabecalhos["Content-Type"] = "application/json";
  const metodo = opcoes.metodo ?? (opcoes.corpo !== undefined ? "POST" : "GET");
  const { status, ok, texto } = await pedirUmaVez(caminho, metodo, cabecalhos, opcoes.corpo);
  if (status === 401 && !caminho.startsWith("/entrar")) {
    esquecerRespostas();                                   // sessão caiu: nada de dado guardado para o próximo login
    window.dispatchEvent(new Event("agentesia:sair"));
  }
  const dados = texto ? (() => { try { return JSON.parse(texto); } catch { return texto; } })() : null;
  if (!ok) {
    const detalhe = dados && typeof dados === "object" ? (dados as any).detail : null;
    const mensagem = typeof detalhe === "string" ? detalhe
      : Array.isArray(detalhe) ? "Algum campo está inválido: " + detalhe.map((d: any) => d.loc?.slice(-1)[0]).join(", ")
      : `Erro ${status}`;
    throw new ErroApi(status, mensagem, dados);
  }
  return dados as T;
}

export const enviar = <T = any>(caminho: string, corpo: unknown, metodo = "POST") => api<T>(caminho, { metodo, corpo });

// --------------------------------------------------------------------------- tipos
export type Papel = "dono_lawchat" | "admin_lawchat" | "gestor" | "atendente";
export const PAPEIS_LAWCHAT: Papel[] = ["dono_lawchat", "admin_lawchat"];
export const NOME_PAPEL: Record<Papel, string> = {
  dono_lawchat: "Dono · LawChat", admin_lawchat: "Equipe LawChat", gestor: "Gestor", atendente: "Atendente",
};

export interface Eu {
  id: string; nome: string; email: string; papel: Papel;
  id_escritorio: string | null; nome_escritorio: string | null; trocar_senha: boolean; visao?: string | null;
  /** Equipe LawChat: o escritório da própria conta LawChat (a "conta" dela). */
  escritorio_lawchat?: string | null;
}

export interface Etapa {
  id: string; codigo: string; nome: string; ordem: number; tipo: "conversa" | "terminal"; principal: boolean;
  instrucao: string | null; instrucao_padrao: string; instrucao_travada: boolean; personalizada: boolean;
}

export interface Regra {
  coluna_crm?: string; adicionar_etiquetas?: string[]; remover_etiquetas?: string[]; transferir?: boolean; id_equipe?: string; nota?: string;
  nota_sempre?: boolean;          // nota da troca de agente (padrão): sai mesmo sem "Avisar a equipe"
}

export interface Agente {
  documentos?: number;
  id: string; nome: string; produto: string; tipo_produto: "pronto" | "proprio";
  situacao: "ativo" | "pausado"; modo: "teste" | "producao"; modelo: string; honorarios: string;
  minutos_pausa_humano: number; numeros_teste: string[]; numero_canal: string; tipo_canal: string; id_canal: string;
  funcoes: Record<string, boolean>; id_equipe_transferencia: string | null; automacoes: Record<string, Regra>;
  gatilhos: Record<string, string>; definicao: Definicao | null; etapas: Etapa[]; criado_em: string;
  ultima_preparacao?: Preparacao | null; preparacao?: Preparacao;
  espera_s?: number | null; pausa_sem_volta?: boolean; followup_resumo?: { ativo: boolean; passos: number; resumo?: string[] };
  conhecimento?: { faq: ItemBase[]; objecoes: ItemBase[]; dados_escritorio: string; teto_documentos?: number };
}

/** Item da FAQ ({pergunta, resposta}) ou objeção ({objecao, resposta}); `papeis` vazio = todos os papéis. */
export interface ItemBase { pergunta?: string; objecao?: string; resposta: string; papeis?: string[] }

export interface PassoAtivacao { codigo: string; titulo: string; situacao: "ok" | "feito" | "aviso" | "erro" | "pulado" | "pendente"; detalhe: string; }
export interface Preparacao { pronto: boolean; passos: PassoAtivacao[]; conferido_em: string; por?: string; }

export interface CampoDef {
  chave: string; nome: string; tipo: "texto" | "sim_nao" | "escolha" | "numero" | "data";
  opcoes: string[]; minimo?: number | null; maximo?: number | null; descricao: string; etapa: string | null;
}
export interface EtapaDef { codigo: string; nome: string; tipo: "conversa" | "terminal"; instrucao: string; pede_dados_pessoais?: boolean; fala_valores?: boolean; }
export interface CondicaoDef { tipo: "campo" | "etapa_completa" | "intencao"; campo?: string | null; operador?: string | null; valor?: string | number | null; intencao?: string | null; }
export interface RegraDef { de: string | null; quando: CondicaoDef; ir_para: string; motivo: string; }
export interface Definicao {
  objetivo: string; contexto: string; campos: CampoDef[]; intencoes: { chave: string; descricao: string }[];
  etapas: EtapaDef[]; regras: RegraDef[]; nunca: string[]; expressoes_proibidas: string[];
}

export interface Canal {
  id: string; id_canal_helena: string; numero_normalizado: string; tipo: string; ativo: boolean;
  id_agente: string | null; nome_agente: string | null;
}

export interface Catalogo {
  modelos: { id: string; nome: string; provedor: string; padrao?: boolean }[];
  produtos: { id: string; nome: string; tipo: string; descricao: string }[];
  funcoes: { id: string; nome: string; descricao: string; requer: string | null; pronta: boolean }[];
}

export function formatarTelefone(numero: string | null | undefined): string {
  const d = (numero ?? "").replace(/\D/g, "");
  if (d.length === 13) return `+${d.slice(0, 2)} (${d.slice(2, 4)}) ${d.slice(4, 9)}-${d.slice(9)}`;
  if (d.length === 12) return `+${d.slice(0, 2)} (${d.slice(2, 4)}) ${d.slice(4, 8)}-${d.slice(8)}`;
  return numero ?? "";
}

export function quando(data: string | null | undefined): string {
  if (!data) return "—";
  const d = new Date(data);
  const hoje = new Date();
  const mesmoDia = d.toDateString() === hoje.toDateString();
  return mesmoDia ? d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}
