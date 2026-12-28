"""Quem manda na resposta que vai ao lead.

REGRA DO DONO (20/12): "a IA manda no final, o motor é só um auxílio".

  * DURO: só o que está na lista abaixo o motor decide por cima da IA (corta, troca, acrescenta ou segura a passagem).
  * TUDO O MAIS É CONSELHO: a IA recebe a orientação uma vez, refaz, e o que ela devolver sai como está, sem corte, sem
    troca e sem pergunta colada.
  * MECANICA não discute com a IA: executa o que ela decidiu, acerta a forma ou respeita um limite do sistema.

Trava nova nasce CONSELHO. Para ela mandar na IA é preciso pôr o código em DURO, com o motivo, e isso é decisão do dono:
não ponha por conta própria. tests/test_ia_manda_20_12.py falha se o turno.py mexer na resposta (ou no destino) depois da
IA por um código que não está aqui. Devolver uma trava para a IA é só tirar a linha dela da lista.
"""

from __future__ import annotations

from collections.abc import Iterable

DURO: dict[str, str] = {
    # ---- supervisor das trocas (dono, 20/12): depois de 30 trocas julgadas em silêncio, ele decide (app/supervisor.py)
    "supervisor_discorda": "o supervisor releu a conversa e discordou da troca; a IA insistiu: segue a conversa",
    # ---- risco à vida e pedido para parar
    "risco_a_vida": "risco à vida: vai o CVV e a equipe é avisada",
    "perigo_agora": "violência agora: a equipe é avisada",
    "combinou_outro_dia": "o lead pediu outro dia: despedida curta, sem cobrar nada",
    "so_despedida": "o lead pediu um tempo: despedida curta, sem cobrar nada",
    "despedida_ja_dada": "os dois já se despediram e o lead só mandou outro ok ou obrigado: não responde (dono, 22/12)",
    "recusou_dados": "o lead recusou passar os dados: não se pede de novo na mesma hora",
    "transferencia_segurada_lead_desistiu": "o lead desistiu: não passa de etapa",
    # ---- dado errado ou inventado, garantia de resultado, dizer que é advogada
    "endereco_do_escritorio_errado": "endereço do lead dado como se fosse do escritório",
    "dado_do_escritorio_de_modelo": "OAB, CNPJ ou endereço de exemplo",
    "cpf_ja_conferido": "dado do contrato: CPF que o sistema já conferiu",
    "clt_negada": "afirma carteira assinada que o lead negou",
    "diz_que_e_advogado": "a IA não é advogada",
    "garantia_de_mes_tirada": "garantia de resultado (\"sem perder nenhum mês\")",
    "retroativo_tirado": "promete retroativo a quem ainda recebe auxílio-doença",
    "retroativo_sem_auxilio_doenca_tirado": "promete retroativo de um auxílio-doença que o lead não teve",
    "endereco_pedido_incluido": "o lead pediu o endereço do escritório e a IA não mandou: vai o do cadastro (dono, 22/12)",
    "midia_desconhecida": "mídia que não existe no roteiro",
    "midia_trocada_pela_do_roteiro": "link de mídia escrito errado: vai o certo",
    "midia_de_outra_situacao": "mídia de outra situação (perda do bebê, só gestante)",
    "midia_de_crianca_para_adulto": "áudio sobre a criança mandado a um adulto",
    # ---- resposta vazia ou mensagem idêntica já enviada
    "resposta_vazia_completada": "resposta vazia, ou promessa de perguntar sem a pergunta",
    "pergunta_depois_do_recorte": "um corte DURO tirou a pergunta da IA: o motor repõe a do roteiro",
    "anuncio_sem_midia_retirado": "a mídia saiu por trava dura: sai o anúncio dela",
    "resposta_identica_trocada": "resposta inteira igual à pergunta que o lead acabou de responder",
    "balao_repetido_retirado": "mensagem idêntica já enviada",
    "midia_repetida": "mídia idêntica já enviada",
    "conta_de_honorario_errada": "valor em reais dos honorários que o sistema não calculou: vai a conta pronta (dono, 26/12)",
    "pergunta_dos_honorarios_incluida": "áudio ou vídeo dos honorários sem o fecho do roteiro: a pergunta sempre vai (dono, 28/12)",
    # ---- contrato
    "resumo_repetido_retirado": "resumo do contrato idêntico ao já enviado",
    "proximo_passo_incluido": "coleta do contrato parada: pede o dado obrigatório que falta",
    "contratos_sem_honorarios": "contrato sem o lead conhecer os honorários",
    "honorarios_antes_de_contratos": "contrato sem o lead conhecer os honorários",
    "transferencia_adiada_pergunta_aberta": "contrato sem o aceite, ou encerramento com a pergunta em aberto",
    "contrato_sem_entender": "contrato de quem acabou de dizer que não entendeu a cobrança: não é aceite",
    "contrato_barrado_resumo_pendente": "contrato com dado pendente",
    "pedido_repetido": "dado do contrato já conferido",
    # ---- regras de negócio que o dono mandou segurar: motivo de desqualificar
    "closer_com_motivo_de_desqualificar": "há motivo de desqualificar anotado",
    "passagem_crianca": "acidente na infância não vale no Auxílio-Acidente",
    "desfaz_desqualificacao": "volta atrás num caso já desqualificado",
    "volta_ao_sdr_recusada": "volta atrás num caso já desqualificado",
    "causa_nao_confirmada": "doença sem acidente desqualifica (16/12)",
    # só desqualifica com motivo PROVADO: errar aqui perde o lead
    "desqualificacao_sem_motivo": "desqualificar sem motivo",
    "dispensa_com_idade_a_confirmar": "dispensar por idade sem o ano de nascimento (21/12)",
    "explicou_na_abertura": "abertura fixa ao texto pronto do anúncio, sem explicar o benefício (dono, 21/12)",
    "repetiu_a_respondida": "mesma pergunta logo depois de um sim ou não seco (dono, 21/12)",
    "desqualificou_sem_esperar": "desqualificar sem esperar a confirmação que a própria IA pediu",
    "motivo_trocado": "desqualificar por um motivo que muda a cada tentativa",
    "ja_recebe_aa_negado": "desqualificar por um benefício que o lead negou receber",
    "fechamento_futuro": "BPC com 63 ou 64 anos não é desqualificado",
    "gestante_nao_desqualifica": "gestante não é desqualificada sem motivo",
    "gestante_fora_do_periodo_de_graca": "gestante não vai ao Período de Graça",
    # ---- advogado no caso
    "advogado_com_contrato": "contrato com outro advogado",
    "outro_escritorio_sem_confirmar": "outro escritório pode estar no caso",
    "nova_entrada_por_cima": "oferece nova entrada com outro escritório talvez no caso",
    "advogado_negado": "diz que há advogado quando o lead negou",
    "closer_sem_perguntar_advogado": "a pergunta do advogado nunca foi feita",
    "carteira_em_contradicao": "o lead disse que não tinha carteira e depois que tinha: pergunta uma vez antes (dono, 22/12)",
    # ---- documento: a falta dele nunca desqualifica (dono, 21/12), em nenhum escritório
    "desqualificar_sem_documento": "dispensar o lead por não ter documento médico",
    "closer_sem_ano_do_acidente": "o ano do acidente é o mínimo para ir ao Closer (19/12)",
    # ---- renda do BPC
    "renda_sem_valor_do_mes": "renda por semana ou por dia, sem o valor do mês",
    "closer_adiado_falta_pergunta": "a do advogado ou a da renda do BPC, nunca feita",
    "falta_antes_do_closer_bpc": "a renda da casa (ou o laudo, no escritório que o exige) nunca foi perguntada",
    "renda_nao_desqualifica": "renda na faixa que qualifica",
    "renda_falada_ao_lead": "diz que a renda passa do limite (a conta é do sistema)",
    "bpc_sem_situacao_do_pedido": "sem saber se já foi negado não dá para aplicar a regra abaixo",
    "bpc_para_equipe": "negado, cortado ou renda acima do limite vai para a equipe",
    # ---- datas do Período de Graça
    "closer_sem_data_do_periodo": "falta uma data que a conta precisa",
    "closer_sem_periodo_de_graca": "sem registro na data do acidente, a conta vem antes do Closer",
    "periodo_desqualifica_sem_conta": "desqualificar sem a conta das datas",
    "saida_depois_do_acidente": "a saída do emprego informada é depois do acidente",
}

# Não muda o que a IA decidiu: executa a decisão dela, acerta a forma da mensagem ou respeita um limite do sistema.
MECANICA: dict[str, str] = {
    # executa o que a IA já escreveu ou o lead já aceitou
    "closer_pelo_convite": "a IA escreveu o convite do Closer com tudo respondido",
    "passagem_pelo_anuncio": "a IA disse que não dá para seguir e não marcou a passagem",
    "transferencia_adiada_concluida": "o lead disse sim à passagem combinada",
    "coleta_pelo_aceite": "o lead já aceitou a coleta",
    "contrato_pelo_resumo_aceito": "o lead confirmou o resumo",
    "contrato_refeito_pelo_motor": "o lead mandou o dado que o contrato pediu",
    "_com_frase_de_troca": "mensagem fixa do escritório na troca de etapa",
    "_passagem_com_pergunta": "parte da mensagem de troca para o Closer",
    "_entrada_da_coleta": "parte da mensagem de troca para o contrato",
    # limites do sistema: a IA não enxerga ou não pode
    "_portao_de_fatos": "só com a opção ligada pelo escritório",
    "_troca_precoce": "só com a opção do escritório (mínimo de mensagens)",
    "passagem_adiada_mensagem_antiga": "a mensagem do lead saiu antes da pergunta: não é a resposta dela",
    "troca_barrada_anuncio_de_novo": "o lead só reenviou o texto do anúncio",
    "outro_produto": "anúncio de outro produto: a equipe assume",
    "sem_conteudo_seguidas": "mensagens sem conteúdo: a equipe olha",
    "sinal_outro_beneficio": "a IA sai e a equipe assume",
    "_pausa_sem_pergunta": "a IA sai agora: uma pergunta ficaria sem resposta",
    "outro_caminho_pela_saude": "aviso à equipe sobre outro benefício",
    "audio_para_lead_surdo": "o lead não pode ouvir: vai o texto do áudio",
    "_com_exemplo_dos_honorarios": "a conta pronta vai logo depois do áudio de honorários (dono, 26/12)",
    "_audio_junto_do_texto": "o áudio não abriu antes: vai com o texto dele",
    "limitar_audios": "limite de áudios por resposta",
    "passagem_cancelada_pela_pausa": "a equipe assume agora: a frase da passagem que não vai acontecer não sai",
    "_com_a_passagem_para_a_equipe": "a IA sai agora: o lead fica sabendo que a equipe continua",
    "equipe_prometida": "a IA disse que a equipe vai explicar: a equipe é avisada",
    "_so_o_aviso_de_gerando": "o contrato está sendo gerado",
    "_motivo_do_dado_errado": "o sistema pede o dado do contrato logo em seguida",
    "contrato_correcao_repetida": "a equipe assume o contrato",
    "_sem_pergunta_do_motor_na_despedida": "tira só pergunta que o próprio motor pôs",
    "_sem_o_barrado": "tira da resposta só o que está em DURO",
    # forma da mensagem (pedidos do dono: sem fala de robô, nome certo, ordem da abertura)
    "formatar": "divide em balões", "sem_fala_de_robo": "fala de robô", "_abertura_com_nome": "nome na abertura",
    "_sem_maravilha_solto": "\"Maravilha!\" solto sem passagem",
    "_so_o_primeiro_nome": "nome", "_sem_vocativo_de_quem_recebe": "nome", "_sem_oi_no_meio": "\"oi\" no meio da conversa",
    "_nome_sem_letra_repetida": "nome", "_sem_balao_dobrado": "balão dobrado na mesma resposta",
    "_sem_entendi_que_repete": "\"Entendi\" repetido", "_sem_entendi_na_abertura": "\"Entendi\" na abertura",
    "_abertura_do_resumo_sem_repetir": "abertura do resumo", "_sem_nome_da_epoca": "frase torta do nome",
    "_resumo_de_um_item": "resumo de um item só", "_sem_apresentacao_depois_da_equipe": "apresentação repetida",
    "_apresentacao_primeiro": "ordem da abertura", "_apresentacao_separada": "ordem da abertura",
    "_pedido_do_proprio": "quem recebe é o próprio lead", "_sem_genero_neutro": "filho ou filha",
    "_email_opcional": "e-mail não é obrigatório", "_email_como_o_lead_escreveu": "e-mail como o lead escreveu",
    "_convite_de_avaliacao_com_link": "link da avaliação cadastrado pelo escritório",
}


def duro(codigo: str) -> bool:
    """O motor decide por cima da IA neste caso? (False = conselho: a palavra final é da IA.)"""
    return codigo in DURO


def so_as_duras(codigos: Iterable[str]) -> set[str]:
    return {c for c in codigos if c in DURO}
