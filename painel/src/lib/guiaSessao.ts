// Guia do primeiro login (/guia): o Painel inicial manda para o guia uma vez só por carregamento da página.
// Quem saiu do guia ("Sair e continuar depois") volta ao Painel inicial sem ser jogado de novo para lá.
export const guiaSessao = { mostrou: false };

export interface SituacaoGuia {
  etapas: number;
  etapa: number;
  parte: number;
  concluido: boolean;
  concluido_em: string | null;
  situacao: { canais: number; crm: boolean; dados: boolean; agentes_ativos: number };
}
