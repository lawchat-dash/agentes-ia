// Guia do primeiro login (/guia): o Painel inicial manda para o guia uma vez só por carregamento da página.
// Quem saiu do guia ("Sair e continuar depois") volta ao Painel inicial sem ser jogado de novo para lá.
// liberado: o guia já terminou (ou há agente no ar) e o portão não precisa olhar de novo neste carregamento.
export const guiaSessao = { mostrou: false, liberado: false };

export interface SituacaoGuia {
  etapas: number;
  etapa: number;
  parte: number;
  concluido: boolean;
  /** O painel fica travado até o guia terminar (conta nova, mesmo com agente no ar). */
  obrigatorio?: boolean;
  concluido_em: string | null;
  situacao: { canais: number; crm: boolean; dados: boolean; agentes_ativos: number; agentes_total?: number };
}
