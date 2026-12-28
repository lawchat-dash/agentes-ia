import type { NavigateFunction } from "react-router-dom";

/** Quem navega "de volta" sem usar o histórico (Voltar do topo, barra de baixo) manda isto: a tela reabre no ponto em que estava. */
export const MANTER_ROLAGEM = { manterRolagem: true };

/*
 * As telas vistas pelo celular: o nome curto que vai no topo e a tela de cima (para onde o Voltar leva quando a pessoa
 * chegou direto, por um link ou uma notificação). Tela sem "acima" é a primeira de uma aba da barra de baixo.
 * Tela nova: acrescente aqui, senão o topo mostra "LawChat" e o Voltar cai na tela inicial.
 */
const TELAS: [RegExp, string, string | null][] = [
  // conta
  [/^\/$/, "Início", null],
  [/^\/atendimento\/tempo-real/, "Tempo real", "/atendimento"],
  [/^\/atendimento/, "Atendimento", null],
  [/^\/crm/, "CRM", null],
  [/^\/relatorios\/dashboard/, "Relatórios", null],
  [/^\/relatorios\/followup/, "Follow-up", "/relatorios/dashboard"],
  [/^\/relatorios\/mensagens-agendadas/, "Mensagens agendadas", "/relatorios/dashboard"],
  [/^\/relatorios\/campanhas/, "Campanhas", "/relatorios/dashboard"],
  [/^\/meus-produtos$/, "Meus agentes", "/"],
  [/^\/agentes\/novo/, "Criar agente", "/meus-produtos"],
  [/^\/agentes\/[^/]+\/ativacao/, "Ativação", ".."],
  [/^\/agentes\/[^/]+\/instrucoes/, "Instruções", ".."],
  [/^\/agentes\/[^/]+\/etapas/, "Etapas e regras", ".."],
  [/^\/agentes\/[^/]+\/conhecimento/, "Conhecimento", ".."],
  [/^\/agentes\/[^/]+\/funcoes/, "Funções", ".."],
  [/^\/agentes\/[^/]+\/followup/, "Follow-up", ".."],
  [/^\/agentes\/[^/]+\/laboratorio/, "Laboratório", ".."],
  [/^\/agentes\/[^/]+\/historico/, "Histórico", ".."],
  [/^\/agentes\/./, "Agente", "/meus-produtos"],
  [/^\/biblioteca\/./, "Produto", "/biblioteca"],
  [/^\/biblioteca/, "Biblioteca", "/"],
  [/^\/ferramentas\/roteiros\/./, "Roteiro", "/ferramentas/roteiros"],
  [/^\/ferramentas\/roteiros/, "Roteiros", "/ferramentas"],
  [/^\/ferramentas\/midia/, "Mídias", "/ferramentas"],
  [/^\/ferramentas\/notificacoes/, "Notificações", "/ferramentas"],
  [/^\/ferramentas\/mensagens-agendadas/, "Mensagens agendadas", "/ferramentas"],
  [/^\/ferramentas/, "Ferramentas", "/"],
  [/^\/roteiros\/vozes/, "Vozes prontas", "/roteiros"],
  [/^\/roteiros\/./, "Roteiro", "/roteiros"],
  [/^\/roteiros/, "Gravação", "/ferramentas"],
  [/^\/chatbots/, "Chatbots", "/"],
  [/^\/minha-conta\/usuarios/, "Usuários", "/"],
  [/^\/minha-conta\/equipes/, "Equipes", "/"],
  [/^\/minha-conta\/modelos/, "Modelos de mensagens", "/"],
  [/^\/minha-conta\/integracoes/, "Integrações da conta", "/"],
  [/^\/minha-conta\/ia/, "Integrações da IA", "/"],
  [/^\/minha-conta/, "Conta", "/"],
  [/^\/dados-escritorio/, "Dados do escritório", "/"],
  [/^\/integracoes/, "Integrações", "/"],
  [/^\/avisos/, "Avisos", "/"],
  [/^\/configuracoes/, "Configurações", "/"],
  [/^\/historico/, "Histórico", "/"],
  [/^\/consumo/, "Créditos", "/"],
  [/^\/erros/, "Erros", "/"],
  // superadmin
  [/^\/admin\/escritorios/, "Contas", null],
  [/^\/admin\/placar\/escritorios/, "Placar dos escritórios", "/admin/placar"],
  [/^\/admin\/placar/, "Placar da IA", null],
  [/^\/admin\/tempo-real/, "Tempo real", null],
  [/^\/admin\/execucoes\/./, "Execução", "/admin/execucoes"],
  [/^\/admin\/(status|erros|execucoes|logs)/, "Monitoramento", null],
  [/^\/admin\/produtos\/./, "Produto", "/admin/produtos"],
  [/^\/admin\/modelos\/./, "Modelo", "/admin/modelos"],
  [/^\/admin\/(produtos|modelos)/, "Produtos", "/admin/escritorios"],
  [/^\/admin\/cobranca/, "Financeiro", "/admin/escritorios"],
  [/^\/admin\/equipe/, "Usuários admin", "/admin/escritorios"],
  [/^\/admin\/followup/, "Follow-up", "/admin/escritorios"],
  [/^\/admin\/configuracoes/, "Configurações", "/admin/escritorios"],
];

export function telaDoCelular(caminho: string): { nome: string; acima: string | null } {
  const achada = TELAS.find(([re]) => re.test(caminho));
  if (!achada) return { nome: "LawChat", acima: caminho.startsWith("/admin") ? "/admin/escritorios" : "/" };
  return { nome: achada[1], acima: achada[2] === ".." ? caminho.split("/").slice(0, 3).join("/") : achada[2] };
}

/** Quantos passos abaixo da primeira tela da aba (dá o sentido do deslize: entrar vem da direita, voltar da esquerda). */
export function profundidade(caminho: string): number {
  let n = 0;
  for (let acima = telaDoCelular(caminho).acima; acima && n < 5; acima = telaDoCelular(acima).acima) n += 1;
  return n;
}

/*
 * O Voltar do topo. O history.back() sozinho não serve: o que se clica dentro da Helena também entra no histórico do
 * navegador, e voltar só recuaria lá dentro. Aqui fica a lista das telas do painel por onde a pessoa passou, com o
 * tamanho do histórico na chegada: se ele não cresceu desde então, volta de verdade; se cresceu, troca de endereço.
 */
interface Passo { caminho: string; idx: number; tamanho: number }
let passos: Passo[] = [];

export function registrarTela(caminho: string) {
  const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
  passos = passos.filter((p) => p.idx < idx);                // voltou ou trocou de endereço: o que vinha depois sai
  passos.push({ caminho, idx, tamanho: window.history.length });
  if (passos.length > 60) passos = passos.slice(-40);
}

export function voltarUmaTela(navegar: NavigateFunction, caminho: string) {
  const atual = passos[passos.length - 1];
  const anterior = passos[passos.length - 2];
  if (!anterior) { navegar(telaDoCelular(caminho).acima ?? "/", { replace: true, state: MANTER_ROLAGEM }); return; }
  if (atual && window.history.length === atual.tamanho) { navegar(-1); return; }
  passos.pop();
  navegar(anterior.caminho, { replace: true, state: MANTER_ROLAGEM });
}
