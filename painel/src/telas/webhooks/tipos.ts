// O que GET /api/integracoes/webhooks devolve (app/gestao/rotas_webhooks.py) e o que a tela manda de volta.
export type Tipo = "webhook" | "http";
export type Metodo = "POST" | "PUT" | "PATCH";
export type Autenticacao = "nenhuma" | "bearer" | "basic" | "cabecalho";

export interface CampoDado { de: string; nome: string }
export interface Bloco { chave: string; nome: string; descricao: string; padrao: boolean; sensivel: boolean; selo?: string | null; campos: CampoDado[] }
export interface Evento { chave: string; icone: string; nome: string; descricao: string }
export interface Grupo { chave: string; titulo: string; eventos: Evento[] }
export interface Numeros { enviados: number; falharam: number; na_fila: number }
export type ValorFixo = string | number | boolean | null;
export interface CampoSalvo { para: string; de?: string; valor?: ValorFixo }

export interface WebhookSalvo {
  id: string; nome: string; tipo: Tipo; url: string; metodo: Metodo; todos: boolean; eventos: string[]; blocos: string[]; campos: CampoSalvo[] | null;
  autenticacao: Autenticacao; acesso: { cabecalho?: string; usuario?: string; final?: string }; cabecalhos: { nome: string; final: string }[];
  final_assinatura: string; chave_antiga_ate: string | null; situacao: "ligado" | "falhando" | "desligado"; ativo: boolean;
  motivo_desligado: "pessoa" | "falhas" | "endereco_desativado" | null; ligado_em: string | null; falhando_desde: string | null;
  ultimo_envio_em: string | null; ultimo_ok_em: string | null; desligado_em: string | null; criado_em: string | null; ultimo_erro: string | null;
  aviso: string | null; numeros: Numeros;
}
export interface Acesso {
  alcance: string; alcances: Record<string, string>; cliente_ve: boolean; conta_liberada: boolean; contas_liberadas: number; pode_mudar_todos: boolean;
}
export interface TelaWebhooks {
  liberada: true; limite: number; guarda_dias: number; dias_do_resumo: number; max_campos: number; max_cabecalhos: number;
  webhooks: WebhookSalvo[]; grupos: Grupo[]; principais: string[]; sempre: CampoDado[]; blocos: Bloco[]; acesso?: Acesso;
}
export type DadosWebhooks = TelaWebhooks | { liberada: false; falta_migracao?: boolean };

export interface Resultado { ok: boolean; status: number | null; ms: number; resposta: string; erro: string | null; corpo: string; aviso?: string | null; assinado?: boolean }
export interface Tentativa { em: string; status: number | null; ms: number; erro: string | null; manual?: boolean }
export interface Envio {
  id: string; evento: string; evento_nome: string; teste: boolean; cliente: string; situacao: "pendente" | "enviado" | "falhou" | "cancelado";
  tentativas: number; max_tentativas: number; status: number | null; erro: string | null; ms: number | null;
  ocorrido_em: string | null; enviado_em: string | null; proxima_em: string | null;
}
export interface EnvioCompleto extends Envio { id_evento: string; id_webhook: string; corpo: unknown; resposta: string | null; historico: Tentativa[] }

// ------------------------------------------------------------------------- o formulário
export type TipoDoValor = "texto" | "numero" | "logico";
/** Um campo escolhido: um dado da LawChat (`de`) ou um valor fixo (`de` vazio), com o nome que vai no JSON (`para`). */
export interface LinhaCampo { chave: number; para: string; de: string; valor: string; tipoValor: TipoDoValor }
export interface LinhaCabecalho { chave: number; nome: string; valor: string; final?: string; guardado?: boolean }
export interface Forma {
  tipo: Tipo; nome: string; url: string; metodo: Metodo; todos: boolean; eventos: string[]; blocos: string[]; escolherCampos: boolean;
  campos: LinhaCampo[]; autenticacao: Autenticacao; usuario: string; cabecalho: string; chaveAcesso: string; cabecalhos: LinhaCabecalho[];
}

let proxima = 0;
export const novaChave = () => ++proxima;
export const valorFixo = (): LinhaCampo => ({ chave: novaChave(), para: "", de: "", valor: "", tipoValor: "texto" });
export const campoNovo = (de = "cliente.nome", para = ""): LinhaCampo => ({ chave: novaChave(), para, de, valor: "", tipoValor: "texto" });

/** Os campos que quase todo sistema de cadastro pede: a pessoa só troca os nomes. */
const CAMPOS_DE_PARTIDA: [string, string][] = [["id", "id_evento"], ["evento", "evento"], ["cliente.nome", "nome"], ["cliente.telefone", "telefone"],
  ["caso.beneficio", "beneficio"], ["caso.resumo", "resumo"], ["departamento.atual", "departamento"]];

function linhaDoCampo(c: CampoSalvo): LinhaCampo {
  if (c.de) return campoNovo(c.de, c.para);
  const v = c.valor ?? "";
  return { chave: novaChave(), para: c.para, de: "", valor: String(v), tipoValor: typeof v === "number" ? "numero" : typeof v === "boolean" ? "logico" : "texto" };
}

export function formaDe(w: WebhookSalvo | null, tipo: Tipo, dados: TelaWebhooks): Forma {
  return {
    tipo: w?.tipo ?? tipo, nome: w?.nome ?? "", url: w?.url ?? "", metodo: w?.metodo ?? "POST", todos: w?.todos ?? false,
    eventos: w?.eventos ?? ["contrato_assinado"], blocos: w?.blocos ?? dados.blocos.filter((b) => b.padrao).map((b) => b.chave),
    escolherCampos: Boolean(w?.campos), campos: (w?.campos ?? []).map(linhaDoCampo),
    autenticacao: w?.autenticacao ?? "nenhuma", usuario: w?.acesso.usuario ?? "", cabecalho: w?.acesso.cabecalho ?? "", chaveAcesso: "",
    cabecalhos: (w?.cabecalhos ?? []).map((c) => ({ chave: novaChave(), nome: c.nome, valor: "", final: c.final, guardado: true })),
  };
}
export const camposDePartida = () => CAMPOS_DE_PARTIDA.map(([de, para]) => campoNovo(de, para));

const valorDa = (l: LinhaCampo): ValorFixo => l.tipoValor === "logico" ? l.valor === "true"
  : l.tipoValor === "numero" ? Number(l.valor.trim().replace(",", ".")) : l.valor;

export function camposParaApi(f: Forma, soPreenchidos = false) {
  if (f.tipo !== "http" || !f.escolherCampos) return null;
  return f.campos.filter((l) => !soPreenchidos || l.para.trim()).map((l) => (l.de ? { para: l.para, de: l.de } : { para: l.para, valor: valorDa(l) }));
}

export function paraApi(f: Forma) {
  return { nome: f.nome, tipo: f.tipo, url: f.url, metodo: f.metodo, todos: f.todos, eventos: f.eventos, blocos: f.blocos, campos: camposParaApi(f),
    autenticacao: f.autenticacao, usuario: f.usuario, cabecalho: f.cabecalho, chave_acesso: f.chaveAcesso,
    cabecalhos: f.cabecalhos.map(({ nome, valor }) => ({ nome, valor })) };
}

export interface Problema { texto: string; onde: string }
/** O que dá para conferir antes de mandar (o resto o servidor confere e responde em português) e o id do campo a mostrar.
 *  Para testar não precisa de nome. */
export function problemaDa(f: Forma, testar = false): Problema | null {
  if (!f.url.trim()) return { texto: "Cole o endereço do sistema que vai receber.", onde: "wh-url" };
  if (!testar && !nomeDa(f)) return { texto: "Dê um nome para este webhook.", onde: "wh-nome" };
  if (!f.todos && !f.eventos.length) return { texto: "Escolha pelo menos um evento.", onde: "wh-eventos" };
  if (f.tipo === "http" && f.escolherCampos) {
    if (!f.campos.length) return { texto: "Escolha pelo menos um campo para enviar.", onde: "wh-campos" };
    const semNome = f.campos.find((l) => !l.para.trim());
    if (semNome) return { texto: "Falta o nome de um dos campos no seu sistema.", onde: `wh-para-${semNome.chave}` };
    const naoNumero = f.campos.find((l) => !l.de && l.tipoValor === "numero" && (!l.valor.trim() || !Number.isFinite(valorDa(l) as number)));
    if (naoNumero) return { texto: "Um dos valores fixos não é um número.", onde: `wh-valor-${naoNumero.chave}` };
  }
  return null;
}

/** Sem nome, vale o do servidor: quem só colou o endereço não para no primeiro campo. */
export const nomeDa = (f: Forma) => f.nome.trim() || hostDe(f.url.trim().includes("://") ? f.url.trim() : `https://${f.url.trim()}`).slice(0, 80);
/** A chave guardada só vale para o servidor em que foi cadastrada (o servidor confere de novo). */
export const mesmoServidor = (f: Forma, w: WebhookSalvo | null) => Boolean(w) && hostDe(f.url.trim()) === hostDe(w!.url);
export const hostDe = (url: string) => { try { return new URL(url).host; } catch { return url; } };
export const totalDeEventos = (dados: TelaWebhooks) => dados.grupos.reduce((n, g) => n + g.eventos.length, 0);
export function nomeDoEvento(dados: TelaWebhooks, chave: string): string {
  for (const g of dados.grupos) for (const e of g.eventos) if (e.chave === chave) return e.nome;
  return chave;
}
