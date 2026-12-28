// Relatório de atendimento (superadmin): o que vem de app/gestao/rotas_relatorios_atendimento.py e as contas de data das duas telas.
import { quando } from "../../api";

export type Situacao = "na_fila" | "gerando" | "para_revisar" | "pronto" | "erro";
export type Lado = "equipe" | "supervisao" | "ia";

export interface Resumo {
  leads: number; contratos: number; conversas: number; retornos: number; pontos: Record<Lado, number>;
  leitura: { situacao: "sem_leitura" | "lendo" | "parcial" | "lida"; escolhidas: number; lidas: number; motivo: string };
}
export interface Relatorio {
  id: number; conta: string; conta_nome: string; tipo: string; tipo_nome: string; de: string; ate: string; situacao: Situacao;
  opcoes: { com_leitura?: boolean } | null; andamento: { etapa?: string; feito?: number; total?: number } | null; resumo: Partial<Resumo> | null;
  custo: { usd?: number; chamadas?: number; modelo?: string } | null; paginas: number | null; erro: string | null; criado_em: string;
  concluido_em: string | null; editado: boolean; tem_dados: boolean; parado: boolean; criado_por: string | null;
}
export interface Leitura { ligada: boolean }
export interface Tela {
  contas: { id: string; nome: string; plano: string | null }[]; hoje: string; max_dias: number; leitura: Leitura; cotacao: number | null;
  liberado: boolean; aviso: string | null; relatorios: Relatorio[];
}

interface DoLead { lead: string; nome: string; etapa: string; link: string }
export interface Fala { id: string; autor: string; quando: string; tipo: string; texto: string }
export interface Ponto extends DoLead {
  id: string; quando: string; em: string; o_que_houve: string; detalhe: string | null; o_que_fazer: string | null; peso: "alto" | "medio" | "baixo";
  origem: "medido" | "leitura" | "registrado"; incluir: boolean; mensagens: string[]; falas: Fala[]; corrigido: boolean | null;
}
export interface Grupo { tipo: string; lado: Lado; titulo: string; explica: string; fazer: string; pontos: Ponto[] }
export interface Retorno extends DoLead { prioridade: "alta" | "media"; motivo: string; mensagem: string; ultima: string; incluir: boolean }
export interface Exemplo extends DoLead { id: string; tipo: string; titulo: string; quando: string; em: string; o_que_houve: string; mensagens: string[]; falas: Fala[]; incluir: boolean }
export interface Item { titulo: string; texto: string }
export interface Textos {
  resumo: { funcionou: string; travou: string; proximo: string }; grupos: Record<string, { explica?: string; fazer?: string }>;
  bons: Item[]; plano_equipe: Item[]; plano_lawchat: Item[];
}
export interface Revisao {
  lados: { codigo: Lado; titulo: string }[]; textos: Textos; textos_recusados: string[]; grupos: Grupo[]; retornos: Retorno[]; exemplos: Exemplo[];
  descartados: (DoLead & { titulo: string; por_que: string })[]; conferir: (DoLead & { resumo: string })[];
  leitura: { situacao: Resumo["leitura"]["situacao"]; escolhidas: number; lidas: number; motivo: string; modelo?: string; recusados?: string[] };
  lido_em: string; conversas: number;
}
/** Só o que mudou na revisão (o mesmo formato do PUT /edicoes). */
export interface Edicoes {
  textos?: { resumo?: Partial<Textos["resumo"]>; grupos?: Record<string, { explica?: string; fazer?: string }>; bons?: Item[]; plano_equipe?: Item[]; plano_lawchat?: Item[] };
  pontos?: Record<string, { incluir?: boolean; o_que_houve?: string; detalhe?: string }>;
  retornos?: Record<string, { incluir?: boolean; motivo?: string; mensagem?: string }>;
  bons?: Record<string, { incluir?: boolean; o_que_houve?: string }>;
}
export interface Completo { relatorio: Relatorio; revisao: Revisao | null; edicoes: Edicoes; leitura: Leitura; cotacao: number | null }

export const vivo = (r: Relatorio) => r.situacao === "na_fila" || r.situacao === "gerando";
export const linkDoPdf = (id: number, baixar = false) => `/api/relatorios-atendimento/${id}/pdf${baixar ? "?baixar=1" : ""}`;
/** A frase que faz o Claude Code ler o relatório neste computador (skill relatorio-atendimento). */
export const fraseDoClaude = (id: number) => `Leia o relatório de atendimento ${id}`;

export const inteiro = (n: number | null | undefined) => (n ?? 0).toLocaleString("pt-BR");
export const contar = (n: number, um: string, varios: string) => `${inteiro(n)} ${n === 1 ? um : varios}`;

// ------------------------------------------------------------------ datas (dia de Brasília, sem fuso no meio)
const doTexto = (d: string) => new Date(`${d}T12:00:00`);
const paraTexto = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const somar = (d: string, dias: number) => { const x = doTexto(d); x.setDate(x.getDate() + dias); return paraTexto(x); };
export const diasEntre = (de: string, ate: string) => Math.round((doTexto(ate).getTime() - doTexto(de).getTime()) / 86_400_000) + 1;
export const diaCurto = (d: string) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;
export const periodo = (de: string, ate: string) => (de === ate ? `${diaCurto(de)}/${de.slice(0, 4)}` : `${diaCurto(de)} a ${diaCurto(ate)}/${ate.slice(0, 4)}`);

/** Última semana fechada, de sábado a sexta: a mesma do relatório de tráfego, para os dois irem juntos ao cliente. */
export function ultimaSemana(hoje: string): [string, string] {
  const desdeSexta = (doTexto(hoje).getDay() + 2) % 7 || 7;             // sexta = 7: a de hoje ainda não fechou
  const ate = somar(hoje, -desdeSexta);
  return [somar(ate, -6), ate];
}
/** Dias inteiros: terminam ontem. */
export const ultimosDias = (hoje: string, dias: number): [string, string] => [somar(hoje, -dias), somar(hoje, -1)];

/** O mês fechado antes deste. */
export function mesPassado(hoje: string): [string, string] {
  const ate = somar(`${hoje.slice(0, 8)}01`, -1);
  return [`${ate.slice(0, 8)}01`, ate];
}

export function gasto(custo: Relatorio["custo"], cotacao: number | null): string | null {
  if (!custo?.usd) return null;
  const f = (n: number, moeda: string) => n.toLocaleString("pt-BR", { style: "currency", currency: moeda });
  return cotacao ? `${f(custo.usd * cotacao, "BRL")} (${f(custo.usd, "USD")})` : f(custo.usd, "USD");
}
/** "às 22:28" no mesmo dia, "em 26/12, 22:28" nos outros. */
export const feitoEm = (data: string | null | undefined) => { const q = quando(data); return q.includes("/") ? `em ${q}` : `às ${q}`; };
