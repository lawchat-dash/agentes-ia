// Roteiro de gravação por produto (servidor: app/gestao/rotas_roteiro_gravacao.py, migração 019).

export type TipoParte = "audio" | "video";
export type Secao = "videos" | "principais" | "objecoes";
export type Qualidade = "boa" | "curta" | "baixa" | "silenciosa";
export type OrigemGravacao = "propria" | "pronta";

export interface GravacaoParte {
  chave: string; id_parte: string | null; id_midia: string; nome: string; url: string; tipo: "audio" | "video";
  mime_type: string | null; tamanho_bytes: number | null; qualidade: Qualidade | null; duracao_s: number | null;
  criado_em: string; atualizado_em: string; reaproveitada: boolean;
  /** "pronta" = veio de uma voz pronta da LawChat (migração 020); sem a 020 o servidor manda "propria" ou nada. */
  origem?: OrigemGravacao; id_voz?: string | null; voz_nome?: string | null;
}

export interface ParteRoteiro {
  id: string; id_produto_biblioteca: string; titulo: string; texto: string; tipo: TipoParte; secao: Secao;
  marcador: string | null; chave_geral: string | null; exemplo_url: string | null; ordem: number; ativo: boolean;
  gravacao: GravacaoParte | null;
  /** O escritório preferiu esta parte em texto (voz pronta com "Honorários vão em texto"): não conta como faltando
   *  e o marcador sai do prompt. Sem a migração 021 o servidor não manda. */
  em_texto?: boolean;
  /** O agente manda o áudio da voz pronta escolhida para o produto (audio_pela_voz): sem gravação (áudio novo da
   *  LawChat entra sozinho) ou numa parte GERAL gravada com outra voz / em outro produto. Não falta. Servidor antigo não
   *  manda. */
  pela_voz?: boolean;
  audio_pela_voz?: { url: string; tipo: string; voz_nome: string | null } | null;
  /** O que o agente manda nesta parte hoje (a mesma regra do motor): "propria" (gravação do escritório), "voz" ou
   *  "pronta" (áudio da voz pronta) ou null (vai em texto). Não se mistura voz: nos áudios prontos a gravação própria
   *  não vai; no "gravar", a da voz pronta não vai. Servidor antigo não manda (vale a gravação). */
  vai_por?: "propria" | "pronta" | "voz" | null;
}

/** A parte não falta: o agente manda uma mídia nela ou ela foi deixada em texto (mesma regra do servidor, _resolvida). */
export const parteResolvida = (p: ParteRoteiro) =>
  p.vai_por !== undefined ? !!p.vai_por || !!p.em_texto : !!p.gravacao || !!p.pela_voz || !!p.em_texto;
/** O agente manda uma mídia nesta parte (sem contar a parte em texto). */
export const parteComMidia = (p: ParteRoteiro) => (p.vai_por !== undefined ? !!p.vai_por : !!p.gravacao || !!p.pela_voz);

export interface ResumoRoteiro {
  total: number; gravadas: number; videos: number; audios: number; faltam_videos: number; faltam_audios: number;
  /** Partes em que o agente manda a voz escolhida (com ou sem gravação; já contam em "gravadas"). */
  pela_voz?: number;
  /** Partes deixadas em texto (nos áudios prontos; já contam em "gravadas"). */
  em_texto?: number;
  /** Vídeos + áudios principais: concluem o roteiro e liberam a ativação. */
  obrigatorias?: number; obrigatorias_gravadas?: number;
  /** Quebra de objeção: opcional, fica em aberto para gravar depois (o agente usa o texto enquanto isso). */
  objecoes?: number; objecoes_gravadas?: number; concluido?: boolean;
}

export interface RoteiroDoProduto extends ResumoRoteiro {
  produto: { id: string; slug: string; nome: string; categoria: string | null; icone: string | null; roteiro_orientacoes: string | null };
  liberado: boolean; motivo: string | null; partes: ParteRoteiro[];
  /** Como o escritório manda os áudios deste produto hoje (null: ainda não escolheu). Servidor antigo não manda. */
  escolhida?: EscolhaDoProduto | null;
}

export type StatusAtivacao = "rascunho" | "ativo" | null;

export interface ProdutoComRoteiro extends ResumoRoteiro {
  id: string; slug: string; nome: string; categoria: string | null; icone: string | null; capa_gradiente?: string | null; ativado: boolean;
  /** Situação da ativação deste produto no escritório: rascunho (continuar), ativo, ou null (ainda não começou). */
  status_ativacao?: StatusAtivacao;
  /** Como o escritório manda os áudios deste produto hoje (null: ainda não escolheu). */
  escolha_audios?: { modo: "pronta" | "gravar"; id_voz: string | null; voz_nome: string | null } | null;
}

/** Próximo passo da ativação de um produto (Vozes prontas, Roteiro, Primeiros passos): para onde ir e o que dizer.
 *  Sem status_ativacao (servidor antigo): "ativado" pode ser rascunho ou ativo, então leva para Meus agentes. */
export function ativacaoDoProduto(p: Pick<ProdutoComRoteiro, "slug" | "ativado" | "status_ativacao">):
  { situacao: "ativo" | "rascunho" | "novo"; caminho: string; texto: string } {
  const status = p.status_ativacao !== undefined ? p.status_ativacao : (p.ativado ? "ativo" : null);
  if (status === "ativo") return { situacao: "ativo", caminho: "/meus-produtos", texto: "Já ativo: o agente já manda os áudios desta escolha." };
  if (status === "rascunho") return { situacao: "rascunho", caminho: `/guia/ativar/${p.slug}`, texto: "Ativação começada: continue de onde parou." };
  return { situacao: "novo", caminho: `/guia/ativar/${p.slug}`, texto: "Ainda não ativado." };
}

export const NOME_SECAO: Record<Secao, string> = { videos: "Vídeos", principais: "Áudios principais", objecoes: "Quebra de objeção" };

/** Mesma comparação do servidor (normalizar): sem acento, minúsculo, só letras e números. */
export const normalizarMarcador = (nome: string) =>
  nome.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

// Vozes prontas (servidor: app/gestao/rotas_vozes_prontas.py, migração 020): áudios do roteiro já gravados pela LawChat
// (voz de IA ou da equipe) que o escritório usa no lugar de gravar.

/** Campos {{ }} do prompt que o áudio fala, com o valor (nome sem chaves -> valor). Migração 021
 *  (agentesia_roteiro_partes.campos_prontos); sem ela o servidor manda {} ou nada. */
export type CamposProntos = Record<string, string>;

export interface AudioVozPronta {
  id_parte: string; titulo: string; secao: Secao; tipo: "audio" | "video"; url: string;
  /** O que o áudio desta parte fala nos campos {{ }} do prompt (ex.: honorários: {"HONORARIOS PERCENTUAL ESCRITORIO": "30"}). */
  campos?: CamposProntos;
}

export interface VozPronta {
  id: string; nome: string; tom: string | null; genero: "feminina" | "masculina" | null; origem: "ia" | "equipe";
  descricao: string | null; partes_cobertas: number; total_partes: number; em_uso: boolean;
  amostra: { url: string; tipo: "audio" | "video"; titulo: string } | null;
  audios: AudioVozPronta[];
  /** Partes cujo áudio fala algo que o escritório precisa conferir (honorários com valor padrão), com os campos {{ }}
   *  que esse áudio já fala. */
  avisos?: { id_parte: string; titulo: string; aviso: string; campos?: CamposProntos }[];
  /** União dos campos que os áudios desta voz falam, sem as partes que o escritório deixou em texto (escolhida). */
  campos?: CamposProntos;
}

/** Campos {{ }} que a voz preenche sozinha no prompt (para o texto não ficar diferente do áudio): os das partes que ela
 *  cobre, menos as que vão em texto (partesEmTexto) e as que o escritório gravou com a própria voz (o áudio é outro).
 *  Servidor sem campos por áudio: usa voz.campos. */
export function camposDaVoz(voz: VozPronta, partesEmTexto: string[], roteiro?: RoteiroDoProduto | null): CamposProntos {
  const emTexto = new Set(partesEmTexto);
  const propria = new Set((roteiro?.partes ?? [])
    .filter((p) => p.gravacao && (p.gravacao.origem ?? "propria") === "propria").map((p) => p.id));
  if (!voz.audios.some((a) => a.campos)) return emTexto.size || propria.size ? {} : { ...(voz.campos ?? {}) };
  const saida: CamposProntos = {};
  for (const a of voz.audios) {
    if (emTexto.has(a.id_parte) || propria.has(a.id_parte)) continue;
    Object.assign(saida, a.campos ?? {});
  }
  return saida;
}

/** Campos {{ }} que os áudios que o agente vai MANDAR de fato falam, parte por parte (a mesma regra do motor): parte em
 *  texto não fala nada; nos áudios prontos, os da voz escolhida; no "gravar", nada (a voz é do escritório, os valores
 *  são os dele). Assim o texto do prompt nunca fica diferente do áudio que o lead ouve. */
export function camposDoAudioQueVai(vozes: VozPronta[], escolhida: EscolhaDoProduto | null | undefined,
                                    roteiro: RoteiroDoProduto | null | undefined): CamposProntos {
  const emTexto = new Set(escolhida?.partes_em_texto ?? []);
  const porVoz = new Map(vozes.map((v) => [v.id, v]));
  const saida: CamposProntos = {};
  for (const p of roteiro?.partes ?? []) {
    if (!p.ativo || p.em_texto || emTexto.has(p.id)) continue;
    // Não se mistura voz: nos áudios prontos vai sempre a voz escolhida; no "gravar" vai só a voz do escritório (os
    // valores são os dele). Sem escolha (servidor antigo): a voz da gravação pronta da parte.
    let idVoz: string | null = null;
    if (escolhida?.modo === "pronta") idVoz = escolhida.id_voz;
    else if (escolhida?.modo === "gravar") continue;
    else if (p.gravacao && p.gravacao.origem === "pronta") idVoz = p.gravacao.id_voz ?? null;
    const audio = idVoz ? porVoz.get(idVoz)?.audios.find((a) => a.id_parte === p.id) : undefined;
    if (audio?.campos) Object.assign(saida, audio.campos);
  }
  return saida;
}

/** "4 parcelas do benefício + 30% dos atrasados" a partir do aviso da parte ("Fala: ..."). */
export const falaDoAviso = (aviso: string) => aviso.replace(/^\s*Fala:\s*/i, "").trim().replace(/[.;]\s*$/, "");


/** Como o escritório quer os áudios deste produto (migração 021). O motor troca cada [[audio:Nome]] do prompt, na hora de
 *  responder, pela mídia de hoje: gravação do escritório > áudio atual da voz escolhida > nada (vai em texto). */
export interface EscolhaDoProduto { modo: "pronta" | "gravar"; id_voz: string | null; partes_em_texto: string[] }

/** GET /api/roteiro-gravacao/{id_produto}/vozes */
export interface VozesDoProduto {
  texto_aceite: string; vozes: VozPronta[];
  /** null = ainda não escolheu (ou o banco ainda não tem a 021): o em_uso das vozes vem das gravações. */
  escolhida?: EscolhaDoProduto | null;
  liberado?: boolean; motivo?: string | null;
}

export interface ParteSemAudio { id_parte: string; titulo: string; secao: Secao }

/** POST /api/roteiro-gravacao/{id_produto}/vozes/{id_voz}/usar */
export interface ResultadoUsarVoz {
  usadas: number; mantidas: number; puladas?: number; total: number;
  /** Partes ativas do produto que a voz não cobre (vão em texto até o escritório gravar). */
  sem_audio?: ParteSemAudio[];
  /** Partes que ficaram em texto por escolha (pular_partes). */
  em_texto?: string[];
}

/** PUT /api/roteiro-gravacao/{id_produto}/escolha */
export interface ResultadoEscolha { escolhida: EscolhaDoProduto | null }
