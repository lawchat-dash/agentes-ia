"""Migração de um escritório antigo (fluxo por escritório no n8n) para o sistema novo (plano Ouro).

Piloto: Advocacia Gasparotto (cliente 17 do n8n). Plano completo em docs/MIGRACAO_CLIENTES_ANTIGOS_OURO.md.

O que traz (nada é escrito nas tabelas antigas; a origem é lida só com select, sem SET de sessão):
  cadastro   TODOS os leads do Dashboard viram contato + lead com a etapa e o estado certos, sessão da Helena e card
             do CRM. IA desativada fica pausada; desqualificado, contrato assinado e "pediu para sair" ficam encerrados.
  conversa   a memória do n8n (Postgres Chat Memory) entra em agentesia_mensagens, limpa: sem chamadas de ferramenta,
             mídia vira marcador + url, a fala da equipe (*Nome - Atendimento:*) vira autor 'humano', o texto do link
             de contrato vira 'automacao'. Só para quem a IA ainda atende (sem 'iadesativada' e 'contratoassinado').
             As mensagens do lead entram presas a um turno já fechado (situacao 'descartado', motivo 'importado_n8n'):
             sem turno o motor as trataria como mensagens novas e responderia a elas.
  datas      a memória do n8n não tem data: cada mensagem do lead que aparece em historico_mensagens ganha a hora de
             lá; as outras ficam entre as vizinhas (interpolação), sempre em ordem.
  ficha      vazia; o lead leva origem.importacao.ficha_pendente = true (o motor lê a conversa antiga na 1ª volta).
  marca      origem.importado_de = 'n8n' (filtro de sistema do placar) e o resto em origem.importacao.

Subcomandos (todos só mostram o que fariam; --gravar faz):
  importar   cadastro + conversa + etapas + card. Idempotente: rodar de novo só traz o que faltou (o "delta" da virada).
             Lead que já existe no sistema novo e NÃO veio da importação não é tocado.
  midias     baixa as mídias do prompt antigo, sobe no armazenamento do sistema novo e liga cada uma à parte do roteiro
             de gravação do Auxílio v2 (como se o escritório tivesse gravado). --transcrever guarda a transcrição.
  helena     move para a 🤖 Comercial IA os atendimentos ABERTOS de quem a IA atendeu e põe a etiqueta da etapa.
             Guarda o "antes" em origem.helena_antes. (Noite da virada.)
  desfazer   apaga tudo que esta importação criou neste escritório (leads, mensagens, turnos, cards, contatos sem lead).

Conexões (variáveis de ambiente; nada de senha no código):
  N8N_ORIGEM_PG_URL    banco do projeto LAWChat (Dashboard, Followup, historico_mensagens, clientes)
  N8N_MEMORIA_PG_URL   banco onde fica a tabela de memória (projeto contatoadvmidia para o Gasparotto)
  AGENTESIA_BANCO_URL  banco do sistema novo
Sem as URLs de Postgres, --fonte api lê pela API do Supabase (SUPABASE_ACCESS_TOKEN, só leitura) — serve para o
simular; o --gravar exige AGENTESIA_BANCO_URL.

  .venv/Scripts/python -m scripts.migrar_n8n importar --cliente 17 --escritorio <uuid>            (simular)
  .venv/Scripts/python -m scripts.migrar_n8n importar --cliente 17 --escritorio <uuid> --gravar
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import unicodedata
import uuid
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
BRASILIA = timezone(timedelta(hours=-3))      # sem horário de verão desde 2019 (e o Windows não tem tzdata)
MARCA = "n8n"
MOTIVO_TURNO = "importado_n8n"
# 11/12: com 10 conexões a importação ocupou o pool do Supabase e DERRUBOU o sistema em produção. Agora: no máximo
# 2 conexões (teto 3), pausa entre leads e vigia da saúde do sistema (para sozinho se ele ficar lento ou cair).
TRABALHADORES = 2
TETO_TRABALHADORES = 3
PAUSA_ENTRE_LEADS_S = 0.2
VIGIA_A_CADA = 25                    # leads
VIGIA_URL = os.environ.get("AGENTESIA_SAUDE_URL", "https://agentesia.lawchat.com.br/saude")
VIGIA_LIMITE_S = 2.0


class SistemaSobCarga(SystemExit):
    """O sistema em produção ficou lento ou caiu durante a importação: para tudo (retomar depois é seguro)."""


def _saude() -> tuple[bool, str]:
    import time
    import urllib.request
    inicio = time.monotonic()
    try:
        with urllib.request.urlopen(VIGIA_URL, timeout=VIGIA_LIMITE_S * 3) as r:
            gasto = time.monotonic() - inicio
            return (r.status == 200 and gasto <= VIGIA_LIMITE_S), f"HTTP {r.status} em {gasto:.1f} s"
    except Exception as erro:          # noqa: BLE001 — qualquer falha conta como sistema mal
        return False, f"falhou ({erro})"
ORIGEM_ETAPA = "importacao_n8n"

# ------------------------------------------------------------------------------------------------ configuração por cliente
# Tudo o que muda de um cliente antigo para outro fica aqui (o resto do script é igual para todos).
CLIENTES: dict[int, dict[str, Any]] = {
    17: {
        "nome": "Advocacia Gasparotto",
        "id_uuid_n8n": "2b09a318-efa3-499b-9c33-926e8fe2725a",
        "tabela_dashboard": "17 - Alex Gasparoto (Advocacia Gasparotto) Dashboard",
        "tabela_followup": "17 - Alex Gasparoto (Advocacia Gasparotto) Followup",
        "tabela_memoria": "alexgasparotto",
        "numero_ia": "5518991687227",
        "painel_crm": "2fa7d91b-556e-4044-bbb0-5842eb55103f",
        "agente_nome": "Nayara",
        # Mídias do prompt antigo -> parte do roteiro de gravação do Auxílio-Acidente v2 (pelo marcador da parte).
        "midias": [
            ("videoinicialPTV.mp4", "Video Inicial"),
            ("comofuncionaoauxilio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("videoassinarcontrato.mp4", "Vídeo Como Fazer a Assinatura"),
            ("contratoassinado.ogg", "geral:contrato_assinado"),
            ("1-Tenho-medo-de-golpe-ja-fui-enganado.ogg", "Objeção - Medo de golpe"),
            ("2-Distancia.ogg", "Objeção - Distância"),
            ("3-Esta-caro.ogg", "Objeção - Está caro"),
            ("4-Vou-desistir_1.ogg", "Objeção - Vou desistir"),
            ("5 Preciso pensar.ogg", "Objeção - Preciso pensar"),
            ("6-Demora-Nao-quero-perder-tempo.ogg", "Objeção - Demora"),
            ("7-Estou-inseguro.ogg", "Objeção - Estou inseguro"),
            ("8-Ja-tentei-e-negaram.ogg", "Objeção - Já tentei e negaram"),
            ("9-Nao-tenho-tempo-agora.ogg", "Objeção - Não tenho tempo"),
            ("10-Nao-poder-mais-trabalhar-devido-ao-auxilio-acidente.ogg", "Objeção - Não poder trabalhar"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/17%20-%20Alex%20Gasparoto/",
        # Partes do roteiro v2 sem gravação dele: ficam em texto (decisão do dono, 10/12). O produto vai para voz própria.
        "partes_em_texto": ["Objeção - Me enviar um áudio", "Objeção - Você é robô", "Como Fazer a Assinatura"],
    },
    22: {
        "nome": "Claudio Murilo Miranda",
        "id_uuid_n8n": "7f0c97a9-d95e-4314-b62d-4aa913a57695",
        "tabela_dashboard": "22 - Claudio Miranda Dashboard",
        "tabela_followup": "22 - Claudio Miranda Followup",
        "tabela_memoria": "claudiomiranda",
        "numero_ia": "5531971176860",
        "painel_crm": "70ca1c5a-d562-4a97-a583-df1c2837adb6",
        "agente_nome": "Cláudio",
        # 12/12: subidas pelo painel (roteiro de gravação), sempre a gravação MAIS NOVA de cada parte. O honorários.ogg
        # de 11/2025 (mínimo de 3 salários) foi trocado pelo horarioclaudiomiranda.ogg de 03/2026 (mínimo de 4), que é
        # o que o Closer do n8n manda hoje. O zapsing.mp4 (32 MB) foi em 720p (5 MB).
        "midias": [
            ("contatoinicial.ogg", "Video Inicial"),
            ("comofunciona.ogg", "Como Funciona o Auxílio-Acidente"),
            ("horarioclaudiomiranda.ogg", "Honorários"),
            ("assinaturacontrato.ogg", "Assinatura do Contrato"),
            ("zapsing.mp4", "Vídeo Como Fazer a Assinatura"),
            ("contratoassinado.ogg", "geral:contrato_assinado"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/22%20-%20Claudio%20Miranda/",
        "partes_em_texto": [],
    },
    3: {
        "nome": "Meire Aparecida De Castro Lopes",
        "id_uuid_n8n": "36ef098b-86f9-487c-b797-f3ef3b07235f",
        "tabela_dashboard": "03 - Meire Castro Dashboard",
        "tabela_followup": "03  - Meire Castro Followup",          # 12/12: DOIS espaços depois do 03 (nome real no n8n)
        "tabela_memoria": "meirecastro",
        "numero_ia": "5563992302401",                              # 12/12: o 5563992325494 do cadastro saiu da conta; o fluxo manda pelo canal e4ec39e6 = 99230-2401
        "painel_crm": "4ceb8858-39b5-4328-9b44-0908d39dd99c",       # painel do CRIAR CARD CRM que grava o id_cardcrm
        "agente_nome": "Bia",
        # 12/12: uma gravação por parte no bucket (honorarios.ogg de 05/2026 = texto do Closer: 5 salários de benefício,
        # nunca abaixo do mínimo, até 12x no boleto, + 30% do retroativo). Nenhum arquivo passa de 16 MB.
        "midias": [
            ("videoinicialPTV.mp4", "Video Inicial"),
            ("como funciona o auxilio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("comoassinarocontrato.ogg", "Assinatura do Contrato"),
            ("assinarcontrato.mp4", "Vídeo Como Fazer a Assinatura"),
            ("contratoassinado.ogg", "geral:contrato_assinado"),
        ],
        # O bucket se chama "03  - Meire Castro" (dois espaços), como na URL do prompt antigo.
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/03%20%20-%20Meire%20Castro/",
        "partes_em_texto": [],
    },
    4: {
        "nome": "Andre (Viana Advogados Associados)",
        "id_uuid_n8n": "97ea9251-b0cd-482f-abac-66cc9976c979",
        "tabela_dashboard": "04 - André Duarte Dashboard",
        "tabela_followup": "04 - André Duarte Followup",
        "tabela_memoria": "andreduarte",
        "numero_ia": "5551996083755",
        "painel_crm": "92737546-6cd0-4c63-9c1e-8a7f611529a3",       # "CRM Comercial IA - Auxílio Acidente"
        "agente_nome": "Michelle",
        # 14/12: só o Auxílio (dono). A Aposentadoria (tabelas "... Aposentadoria", memória andreduarteaposentadoria)
        # fica no n8n. Honorários = honorariosandreduarte.ogg (o que o Closer manda hoje), não o honorarios.ogg antigo.
        "midias": [
            ("videoinicialPTV.mp4", "Video Inicial"),
            ("comofuncionaoauxilio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorariosandreduarte.ogg", "Honorários"),
            ("assinaturadocontrato.ogg", "Assinatura do Contrato"),
            ("comoassinarocontratoandre.mp4", "Vídeo Como Fazer a Assinatura"),
            ("contratoassinado.ogg", "geral:contrato_assinado"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/04%20-%20Andre%20Duarte/",
        "partes_em_texto": [],
    },
    68: {
        # 15/12: primeiro cliente do FLUXO GERAL do n8n (tabelas compartilhadas; API oficial da Meta). Plano Diamante.
        "nome": "Fabrício Oliveira Advogado & Associados",
        "company_id": "7bab235d-b3f6-4ad9-ade2-91a61873e4c7",
        "id_uuid_n8n": "3c57c5eb-963c-4dff-8a52-db1613c672d2",
        "tabela_memoria": "fabricioalvesdeoliveira0051",
        "numero_ia": "5567992030051",
        "painel_crm": "06b7a97c-5869-4424-a40b-51f5d9854da6",
        "agente_nome": "Maria",
        "midias": [
            ("video_inicialPTV.mp4", "Video Inicial"),
            ("como_funciona_auxilio_acidente.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("como_funciona_assinatura.ogg", "Assinatura do Contrato"),
            ("video_assinatura.mp4", "Vídeo Como Fazer a Assinatura"),      # 16,9 MB: comprimir antes de subir
            ("contrato_assinado.ogg", "geral:contrato_assinado"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/Fabricio/",
        "partes_em_texto": [],
    },
    9001: {
        # 17/12: Sousa & Costa (Supabase próprio, um Dashboard para todos os números; separa pelo final do origin_number).
        # Um agente só para os 5 números (031). Conversa só dos leads ativos com movimento nos últimos 90 dias.
        "nome": "Sousa & Costa 1309",
        "projeto_origem": "mqkgzkzlysvwjjuwvxul",
        "final_numero": "1309",
        "conversa_dias": 0,
        # 17/12 (dono): conversa de todo mundo, menos IA desativada e contrato assinado (esses só etapa e histórico).
        "conversa_sem": ["iadesativada", "contratoassinado", "bloquearmensagem"],
        "tabela_memoria": "sousaecosta1309",
        "numero_ia": "5531953471309",
        "midias": [],
        "partes_em_texto": [],
    },
    9002: {
        # 17/12: Sousa & Costa (Supabase próprio, um Dashboard para todos os números; separa pelo final do origin_number).
        # Um agente só para os 5 números (031). Conversa só dos leads ativos com movimento nos últimos 90 dias.
        "nome": "Sousa & Costa 0506",
        "projeto_origem": "mqkgzkzlysvwjjuwvxul",
        "final_numero": "0506",
        "conversa_dias": 0,
        # 17/12 (dono): conversa de todo mundo, menos IA desativada e contrato assinado (esses só etapa e histórico).
        "conversa_sem": ["iadesativada", "contratoassinado", "bloquearmensagem"],
        "tabela_memoria": "sousaecosta0506",
        "numero_ia": "5531981110506",
        "midias": [],
        "partes_em_texto": [],
    },
    9003: {
        # 17/12: Sousa & Costa (Supabase próprio, um Dashboard para todos os números; separa pelo final do origin_number).
        # Um agente só para os 5 números (031). Conversa só dos leads ativos com movimento nos últimos 90 dias.
        "nome": "Sousa & Costa 2025",
        "projeto_origem": "mqkgzkzlysvwjjuwvxul",
        "final_numero": "2025",
        "conversa_dias": 0,
        # 17/12 (dono): conversa de todo mundo, menos IA desativada e contrato assinado (esses só etapa e histórico).
        "conversa_sem": ["iadesativada", "contratoassinado", "bloquearmensagem"],
        "tabela_memoria": "sousaecosta2025",
        "numero_ia": "5531982332025",
        "midias": [],
        "partes_em_texto": [],
    },
    9004: {
        # 17/12: Sousa & Costa (Supabase próprio, um Dashboard para todos os números; separa pelo final do origin_number).
        # Um agente só para os 5 números (031). Conversa só dos leads ativos com movimento nos últimos 90 dias.
        "nome": "Sousa & Costa 6225",
        "projeto_origem": "mqkgzkzlysvwjjuwvxul",
        "final_numero": "6225",
        "conversa_dias": 0,
        # 17/12 (dono): conversa de todo mundo, menos IA desativada e contrato assinado (esses só etapa e histórico).
        "conversa_sem": ["iadesativada", "contratoassinado", "bloquearmensagem"],
        "tabela_memoria": "sousaecosta6225",
        "numero_ia": "5531982756225",
        "midias": [],
        "partes_em_texto": [],
    },
    9005: {
        # 17/12: Sousa & Costa (Supabase próprio, um Dashboard para todos os números; separa pelo final do origin_number).
        # Um agente só para os 5 números (031). Conversa só dos leads ativos com movimento nos últimos 90 dias.
        "nome": "Sousa & Costa 8892",
        "projeto_origem": "mqkgzkzlysvwjjuwvxul",
        "final_numero": "8892",
        "conversa_dias": 0,
        # 17/12 (dono): conversa de todo mundo, menos IA desativada e contrato assinado (esses só etapa e histórico).
        "conversa_sem": ["iadesativada", "contratoassinado", "bloquearmensagem"],
        "tabela_memoria": "sousaecosta8892",
        "numero_ia": "5531983588892",
        "midias": [],
        "partes_em_texto": [],
    },
    55: {
        # 22/12: FLUXO GERAL do n8n (tabelas compartilhadas); numero por Z-API.
        "nome": "Lucas Campos Caneri",
        "company_id": "a0c45aec-3624-4835-903f-914097d9a594",
        "id_uuid_n8n": "1cf81359-e719-436a-a178-e77c1ab6c178",
        "tabela_memoria": "lucascamposcaneri",
        "numero_ia": "5519989432582",
        "painel_crm": "10ee40a2-d40e-45ed-941a-d98eb843d076",
        "agente_nome": "Júlia",
        "conversa_sem": [],                # dono, 22/12: traz tudo, inclusive a conversa de quem assinou
        "midias": [
            ("videoPTV.mp4", "Video Inicial"),
            ("comofuncionabeneficio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("audioassinatura.ogg", "Como Fazer a Assinatura"),
            ("videoassinaturacontrato.mp4", "Vídeo Como Fazer a Assinatura"),
            ("contratoassinado.ogg", "geral:contrato_assinado"),
            ("medodegolpe.ogg", "Objeção - Medo de golpe"),
            ("distancia.ogg", "Objeção - Distância"),
            ("estacaro.ogg", "Objeção - Está caro"),
            ("voudesistir.ogg", "Objeção - Vou desistir"),
            ("precisopensar.ogg", "Objeção - Preciso pensar"),
            ("demora.ogg", "Objeção - Demora"),
            ("inseguro.ogg", "Objeção - Estou inseguro"),
            ("negaram.ogg", "Objeção - Já tentei e negaram"),
            ("naotenhotempo.ogg", "Objeção - Não tenho tempo"),
            ("naopodemaistrabalhar.ogg", "Objeção - Não poder trabalhar"),
            ("possoenviaraudio.ogg", "Objeção - Me enviar um áudio"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/55%20-%20Lucas%20Campos%20Caneri/",
        "partes_em_texto": ["Objeção - Você é robô"],
    },
    70: {
        # 22/12: FLUXO GERAL do n8n; numero por Z-API ("Trafego Pago (sem API)"). Contrato pelo TramitaSign, nao pela ZapSign.
        "nome": "Frederico Martins Advocacia",
        "company_id": "f268800d-4c73-4b8f-b1eb-1a3209497892",
        "id_uuid_n8n": "364d937a-75f9-40ef-9907-5cf3e3b25911",
        "tabela_memoria": "fredericomartins",
        "numero_ia": "5521936189065",
        "agente_nome": "Graziele",
        "conversa_sem": [],
        "midias": [
            ("videoinicialPTV.mp4", "Video Inicial"),
            ("comofuncionaoauxilio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("assinaturadocontrato.ogg", "Como Fazer a Assinatura"),
            ("VideoAssinatura.mp4", "Vídeo Como Fazer a Assinatura"),
            ("ContratoAssinado.mp4", "geral:contrato_assinado"),
            ("1-Tenho-medo-de-golpe-ja-fui-enganado.ogg", "Objeção - Medo de golpe"),
            ("objecao_distancia.ogg", "Objeção - Distância"),
            ("esta_caro.ogg", "Objeção - Está caro"),
            ("vou_desistir.ogg", "Objeção - Vou desistir"),
            ("preciso_pensar.ogg", "Objeção - Preciso pensar"),
            ("demora.ogg", "Objeção - Demora"),
            ("objecao_inseguranca.ogg", "Objeção - Estou inseguro"),
            ("ja_tentei_e_negaram.ogg", "Objeção - Já tentei e negaram"),
            ("nao_tenho_tempo_agora.ogg", "Objeção - Não tenho tempo"),
            ("nao_poder_trabalhar.ogg", "Objeção - Não poder trabalhar"),
            ("objecao_audio.ogg", "Objeção - Me enviar um áudio"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/Frederico%20Martins/",
        "partes_em_texto": ["Objeção - Você é robô"],
    },
    16: {
        # 23/12: fluxos com o nome "15 - Veronica", tabelas "16 - Veronica" (15 é outro cliente). Número Z-API.
        "nome": "Veronica Meira Almeida Advocacia",
        "id_uuid_n8n": "6868772e-b6ab-4615-b18e-141f5552d7ef",
        "tabela_dashboard": "16 - Veronica Dashboard",
        "tabela_followup": "16 - Veronica Followup",
        "tabela_memoria": "veronicameira",
        "conversa_sem": [],                      # migração total, inclusive a conversa de quem assinou
        "numero_ia": "5571996080051",
        "painel_crm": "3d31740a-c647-45b6-bcea-70b844495e58",
        "agente_nome": "Laura",
        "midias": [
            ("videoinicialPTV.mp4", "Video Inicial"),
            ("comofuncionaoauxilio.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("assinaturadocontrato.ogg", "Como Fazer a Assinatura"),
            ("videoassinarcontrato.mp4", "Vídeo Como Fazer a Assinatura"),
            ("OBJ 1 medo de golpe.ogg", "Objeção - Medo de golpe"),
            ("OBJ 2 Quero presencial.ogg", "Objeção - Distância"),
        ],
        "midias_base_url": "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/16%20-%20Veronica/",
        "partes_em_texto": [],
    },
    49: {
        # 22/12: duas tabelas. A "Oficial" (API oficial, maio/2026 em diante) manda; a antiga só entra com quem falta nela.
        "nome": "Kamilla Ribeiro Lacerda",
        "id_uuid_n8n": "1121755c-84f2-4154-ab88-fe2e7adff556",
        "tabela_dashboard": "49 - KAMILLA RIBEIRO LACERDA Dashboard Oficial",
        "tabela_followup": "49 - KAMILLA RIBEIRO LACERDA Followup Oficial",
        "tabela_dashboard_antiga": "49 - KAMILLA RIBEIRO LACERDA Dashboard",
        "tabela_followup_antiga": "49 - KAMILLA RIBEIRO LACERDA Followup",
        "tabela_memoria": "kamillalacerdaadvocacia",
        "conversa_sem": [],                      # dono: migração total, inclusive a conversa de quem assinou
        "numero_ia": "5533999667869",
        "painel_crm": "d971ce73-e153-43e9-a605-1ae765b6498b",
        "agente_nome": "Regina",
        # Os dois áudios de honorários foram juntados num só, na ordem que ela pediu (2:05 e depois 1:06).
        "midias": [
            ("video_inicialPTV.mp4", "Video Inicial"),
            ("audio_como_funciona_aux_acidente.ogg", "Como Funciona o Auxílio-Acidente"),
            ("honorarios.ogg", "Honorários"),
            ("audio_como_funciona_assinatura.ogg", "Como Fazer a Assinatura"),
            ("video_como_fazer_assinatura.mp4", "Vídeo Como Fazer a Assinatura"),
        ],
        "midias_base_url": "",
        "partes_em_texto": [],
    },
}
PRODUTO_AUXILIO_V2 = "125c949d-c803-42b9-bec9-c604bf9ff147"

# Etapa do n8n (coluna agente) -> etapa do sistema novo (agentesia_agente_etapas.codigo), estado e motivo.
ETAPA_NOVA = {
    "sdr": "sdr", "periododegraca": "periododegraca", "closer": "closer", "contrato": "contratos",
    "etapadeassinatura": "assinatura", "contratoassinado": "contrato_assinado", "desqualificado": "desqualificado",
    "encerramento": "desqualificado",            # 17/12 (Sousa & Costa): a mensagem final depois do desqualificado
}
ESTADO = {
    "contratoassinado": ("encerrado", "contrato_assinado"),
    "desqualificado": ("encerrado", "desqualificado:fim"),        # decisão do dono (10/12): fica calado
    "encerramento": ("encerrado", "desqualificado:fim"),
    "bloquearmensagem": ("encerrado", "pediu_para_parar"),       # mandou "SAIR" / "Não tenho interesse" no n8n
    "iadesativada": ("pausado", "desativada_pela_equipe"),
}
SEM_CONVERSA = {"contratoassinado"}               # decisão do dono (10/12): só cadastro; 11/12: IA desativada traz a conversa
# 11/12: decisão lead a lead vinda de fora (etapa da IA x carimbos de data x coluna do card na Helena x ZapSign).
# telefone -> [codigo, estado, motivo, ia_mais_humano, evidencias, etapa_em_que_a_equipe_entrou, assinado_em].
# Sem o arquivo, vale _etapa_e_estado.
DECISOES: dict[str, list[Any]] = {}
# Leads que só existem no CRM (card criado à mão): linhas no formato do Dashboard (user_number, user_name, id_cardcrm,
# agente, created_at). Entram sem conversa e seguem a decisão do mesmo telefone.
EXTRAS: list[dict[str, Any]] = []
DATAS_DAS_ETAPAS = [("sdr_at", "sdr"), ("closer_at", "closer"), ("contrato_at", "contratos"),
                    ("etapa_assinatura_at", "assinatura"), ("contrato_assinado_at", "contrato_assinado"),
                    ("desqualificado_at", "desqualificado")]

# ------------------------------------------------------------------------------------------------ limpeza da memória
INVISIVEIS = re.compile("[​-‏⁠-⁤﻿]")    # o código TRACK do anúncio vem nesses caracteres
GATILHO_FOLLOWUP = re.compile(r"^\s*fa[çc]a\s+o\s+follow[\s-]*up\b", re.IGNORECASE)    # gatilho do fluxo de follow-up do n8n
FUNCOES = re.compile(r"functions?\.\w+\(\)")
CHAMADA = re.compile(r"^Calling \w+ with input:", re.IGNORECASE)     # 11/12: 1.786 entraram como fala da IA
ASSINATURA_HUMANA = re.compile(r"^\s*\*([^*\n]{2,60}?)\s+-\s+[^*\n]{2,60}:\*\s*")   # "*Nataly - Atendimento:*"
URL = re.compile(r"https?://\S+")
EXT_TIPO = {"ogg": "audio", "oga": "audio", "opus": "audio", "mp3": "audio", "m4a": "audio", "mp4": "video",
            "jpg": "imagem", "jpeg": "imagem", "png": "imagem", "pdf": "documento"}
NOME_TIPO = {"audio": "áudio", "video": "vídeo", "imagem": "imagem", "documento": "documento"}
AUTOMACAO = ("SUA DOCUMENTAÇÃO JÁ ESTÁ PRONTA", "SUA DOCUMENTAÇÃO Já ESTÁ PRONTA")


@dataclass
class Peca:
    """Uma mensagem do sistema novo saída de uma linha da memória (uma linha da IA pode virar texto + mídias)."""
    id_externo: str
    autor: str            # lead | ia | humano | automacao
    tipo: str             # texto | audio | video | imagem | documento
    texto: str | None
    url_midia: str | None = None
    enviada_em: datetime | None = None
    texto_extraido: str | None = None   # o que a IA lê no histórico (mesmo formato de app/midia: "[Você enviou ...]")


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


def _midia(url: str) -> Peca | None:
    url = url.rstrip(").,;'\"`")
    caminho = url.split("?", 1)[0]
    extensao = caminho.rsplit(".", 1)[-1].lower() if "." in caminho.rsplit("/", 1)[-1] else ""
    tipo = EXT_TIPO.get(extensao)
    if not tipo:
        return None
    from urllib.parse import unquote
    nome = unquote(caminho.rsplit("/", 1)[-1]).rsplit(".", 1)[0]
    return Peca("", "ia", tipo, f"[{NOME_TIPO[tipo]} enviado: {nome}]", url,
                texto_extraido=f"[Você enviou {'uma' if tipo == 'imagem' else 'um'} {NOME_TIPO[tipo]} ao lead: {nome}.]")


def pecas_da_linha(id_linha: int, tabela: str, mensagem: dict[str, Any]) -> list[Peca]:
    """Uma linha da memória do n8n -> mensagens do sistema novo (vazio para ferramenta e para texto vazio)."""
    tipo = mensagem.get("type")
    conteudo = mensagem.get("content")
    if tipo not in ("human", "ai") or not isinstance(conteudo, str):
        return []
    texto = INVISIVEIS.sub("", conteudo).replace("\\n", "\n").strip()
    if not texto:
        return []
    base = f"n8n:{tabela}:{id_linha}"
    if tipo == "human":
        if GATILHO_FOLLOWUP.match(texto):
            # "Faça o Follow Up (ETAPA SDR)": o fluxo de follow-up do n8n grava o gatilho como fala do lead. Não é o
            # lead (12/12: 6.553 no Gasparotto, 7.651 no Cláudio); a resposta da IA a ele fica (é o follow-up enviado).
            return []
        return [Peca(base, "lead", "texto", texto)]
    texto = FUNCOES.sub("", texto).strip()
    if CHAMADA.match(texto):                          # registro de ferramenta do n8n ("Calling x with input: {...}")
        return []
    if texto.startswith("{") and '"mensagem"' in texto:      # saída estruturada do n8n: {"nome_usuario": ..., "mensagem": ...}
        try:
            texto = str(json.loads(texto).get("mensagem") or "").strip() or texto
        except ValueError:
            pass
    humano = ASSINATURA_HUMANA.match(texto)
    if humano:                                      # o n8n gravou como 'ai' o que a equipe mandou pelo outro número
        return [Peca(base, "humano", "texto", texto)]
    if texto.upper().startswith(tuple(a.upper() for a in AUTOMACAO)):
        return [Peca(base, "automacao", "texto", texto)]
    pecas: list[Peca] = []
    sobra: list[str] = []
    for linha in texto.split("\n"):
        achadas = URL.findall(linha)
        midias = [m for m in (_midia(u) for u in achadas) if m]
        if midias and not URL.sub("", linha).strip(" `-*>"):      # linha que é só o link da mídia
            if sobra:
                pecas.append(Peca("", "ia", "texto", "\n".join(sobra).strip()))
                sobra = []
            pecas.extend(midias)
        else:
            sobra.append(linha)
    if "\n".join(sobra).strip():
        pecas.append(Peca("", "ia", "texto", "\n".join(sobra).strip()))
    for i, p in enumerate(pecas):
        p.id_externo = base if len(pecas) == 1 else f"{base}:{i}"
    return pecas


def distribuir_datas(pecas: list[Peca], ancoras: list[tuple[str, datetime]], inicio: datetime, fim: datetime) -> None:
    """Dá data a cada peça, em ordem. Âncora = (texto do lead, hora) do historico_mensagens: a 1ª mensagem do lead com o
    mesmo texto (ainda não usada, depois da última casada) fica com aquela hora. O resto é interpolado entre as vizinhas
    datadas, com `inicio` e `fim` como pontas. Garante ordem estrita (+1 ms quando empata)."""
    if not pecas:
        return
    fila = defaultdict(list)
    for texto, quando in sorted(ancoras, key=lambda a: a[1]):
        fila[_chave_texto(texto)].append(quando)
    datas: list[datetime | None] = [None] * len(pecas)
    ultima = None
    for i, p in enumerate(pecas):
        if p.autor != "lead":
            continue
        candidatos = fila.get(_chave_texto(p.texto or ""))
        while candidatos and ultima and candidatos[0] < ultima:
            candidatos.pop(0)
        if candidatos:
            datas[i] = ultima = candidatos.pop(0)
    pontos = [(-1, inicio)] + [(i, d) for i, d in enumerate(datas) if d] + [(len(pecas), max(fim, ultima or fim))]
    for (a, da), (b, db) in zip(pontos, pontos[1:]):
        if db < da:
            db = da
        passo = (db - da) / (b - a) if b - a else timedelta(0)
        for k in range(a + 1, b):
            datas[k] = da + passo * (k - a)
    anterior = None
    for p, d in zip(pecas, datas):
        d = d or inicio
        if anterior and d <= anterior:
            d = anterior + timedelta(milliseconds=1)
        p.enviada_em = anterior = d


def _chave_texto(texto: str) -> str:
    return re.sub(r"\s+", " ", _sem_acento(INVISIVEIS.sub("", texto or ""))).strip()[:300]


def normalizar_telefone(valor: Any) -> str | None:
    """Mesma regra de app/canal/helena.normalizar_telefone (com 55 e o nono dígito do celular)."""
    digitos = re.sub(r"\D", "", str(valor or "")).lstrip("0")
    if not digitos:
        return None
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) == 12 and digitos[4] in "6789":
        digitos = digitos[:4] + "9" + digitos[4:]
    return digitos


def chave_telefone(telefone: str | None) -> str | None:
    if not telefone or not re.fullmatch(r"55\d{10,11}", telefone):
        return None
    return telefone[:4] + telefone[-8:]


def _em_brasilia(valor: Any) -> datetime | None:
    """timestamp sem fuso do n8n ($now de Brasília) ou com fuso -> datetime com fuso."""
    if valor is None:
        return None
    if isinstance(valor, str):
        try:
            valor = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(valor, datetime):
        return None
    return valor.replace(tzinfo=BRASILIA) if valor.tzinfo is None else valor


# ------------------------------------------------------------------------------------------------ acesso aos bancos
class Banco:
    """Leitura por asyncpg (URL) ou pela API do Supabase (token, read_only). Escrita só por asyncpg."""

    def __init__(self, url: str | None = None, projeto: str | None = None) -> None:
        self.url, self.projeto, self.pool = url, projeto, None

    async def abrir(self) -> "Banco":
        if self.url:
            import asyncpg
            self.pool = await asyncpg.create_pool(self.url, min_size=1, max_size=min(TRABALHADORES, TETO_TRABALHADORES), statement_cache_size=0)
        return self

    async def fechar(self) -> None:
        if self.pool:
            await self.pool.close()

    async def ler(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if self.pool:
            async with self.pool.acquire() as con, con.transaction(readonly=True):   # nunca SET de sessão (pooler)
                return [dict(r) for r in await con.fetch(sql, *args)]
        return await asyncio.to_thread(self._ler_api, _literal(sql, args))

    def _ler_api(self, sql: str) -> list[dict[str, Any]]:
        import urllib.request
        token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
        if not token or not self.projeto:
            raise SystemExit("Sem URL de Postgres e sem SUPABASE_ACCESS_TOKEN/projeto para ler pela API.")
        pedido = urllib.request.Request(
            f"https://api.supabase.com/v1/projects/{self.projeto}/database/query",
            data=json.dumps({"query": sql, "read_only": True}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "migrar-n8n"},
            method="POST")
        with urllib.request.urlopen(pedido, timeout=300) as r:
            return json.load(r)


def _literal(sql: str, args: Iterable[Any]) -> str:
    """Troca $1, $2... por literais (só para a leitura pela API; os valores são nossos, nunca do lead)."""
    def lit(v: Any) -> str:
        if v is None:
            return "null"
        if isinstance(v, (int, float)):
            return str(v)
        if isinstance(v, (list, tuple)):
            return "array[" + ",".join(lit(x) for x in v) + "]"
        return "'" + str(v).replace("'", "''") + "'"
    valores = list(args)
    return re.sub(r"\$(\d+)", lambda m: lit(valores[int(m.group(1)) - 1]), sql)


def _ident(nome: str) -> str:
    if not re.fullmatch(r"[\w \-()]+", nome):
        raise SystemExit(f"Nome de tabela estranho: {nome!r}")
    return '"' + nome + '"'


# ------------------------------------------------------------------------------------------------ leitura da origem
@dataclass
class LeadAntigo:
    linha: dict[str, Any]
    telefone: str
    pecas: list[Peca] = field(default_factory=list)
    followup: dict[str, Any] | None = None


async def ler_origem(cfg: dict[str, Any], origem: Banco, memoria: Banco) -> list[LeadAntigo]:
    if cfg.get("final_numero"):
        # 17/12 (Sousa & Costa): Supabase do próprio cliente, um leads_dashboard para todos os números.
        dash = await origem.ler(
            "select * from leads_dashboard where right(regexp_replace(coalesce(origin_number, ''), '\\D', '', 'g'), 4) = $1",
            cfg["final_numero"])
        por_id = {d["id"]: d["user_number"] for d in dash}
        follow = {por_id[r["lead_id"]]: r for r in await origem.ler(
            "select f.* from followups f join leads_dashboard d on d.id = f.lead_id "
            "where right(regexp_replace(coalesce(d.origin_number, ''), '\\D', '', 'g'), 4) = $1 order by f.id", cfg["final_numero"])
            if r.get("lead_id") in por_id}
        historico = []
    elif cfg.get("company_id"):
        # 15/12 (Fabrício): cliente do FLUXO GERAL. Tabelas compartilhadas, separadas pela conta da Helena (company_id)
        # e pelo canal (8 últimos dígitos do origin_number), o mesmo filtro do GET_ALL / A0 do n8n geral.
        canal8 = cfg["numero_ia"][-8:]
        dash = await origem.ler(
            "select * from leads_dashboard where company_id = $1::uuid "
            "and right(regexp_replace(coalesce(origin_number, ''), '\\D', '', 'g'), 8) = $2", cfg["company_id"], canal8)
        ids = {d["id"] for d in dash}
        follow = {}
        for r in await origem.ler("select * from followups where company_id = $1::uuid", cfg["company_id"]):
            if r.get("lead_id") in ids:
                follow[next(d["user_number"] for d in dash if d["id"] == r["lead_id"])] = r
        historico = []                     # o fluxo geral não grava historico_mensagens para essa conta
    else:
        dash = await origem.ler(f"select * from {_ident(cfg['tabela_dashboard'])}")
        follow = {r["user_number"]: r for r in await origem.ler(f"select * from {_ident(cfg['tabela_followup'])}")}
        if cfg.get("tabela_dashboard_antiga"):       # a tabela atual vence: a antiga só traz quem falta nela
            atuais = {normalizar_telefone(d.get("user_number")) for d in dash}
            dash += [d for d in await origem.ler(f"select * from {_ident(cfg['tabela_dashboard_antiga'])}")
                     if normalizar_telefone(d.get("user_number")) not in atuais]
            for r in await origem.ler(f"select * from {_ident(cfg['tabela_followup_antiga'])}"):
                follow.setdefault(r["user_number"], r)
        historico = await origem.ler(
            "select numero_lead, message_text_lead, created_at from historico_mensagens where client_id = $1",
            cfg["id_uuid_n8n"])
    ancoras: dict[str, list[tuple[str, datetime]]] = defaultdict(list)
    for h in historico:
        tel = normalizar_telefone(h["numero_lead"])
        quando = _em_brasilia(h["created_at"])
        if tel and quando and h.get("message_text_lead"):
            ancoras[tel].append((h["message_text_lead"], quando))

    leads: dict[str, LeadAntigo] = {}
    for d in sorted(dash, key=lambda r: r["id"]):                      # o mais novo do mesmo número vence
        tel = normalizar_telefone(d.get("user_number"))
        if tel:
            leads[tel] = LeadAntigo(d, tel, followup=follow.get(d.get("user_number")))
    for d in EXTRAS:                       # 11/12: card que a equipe criou à mão no CRM, sem linha no Dashboard do n8n
        tel = normalizar_telefone(d.get("user_number"))
        if tel and tel not in leads:
            leads[tel] = LeadAntigo(dict(d), tel)

    com_conversa = {t for t, l in leads.items() if (l.linha.get("agente") or "") not in SEM_CONVERSA}
    if cfg.get("conversa_sem") is not None:
        com_conversa = {t for t, l in leads.items() if (l.linha.get("agente") or "") not in cfg["conversa_sem"]}
    if dias := cfg.get("conversa_dias"):
        # Plano do Sousa & Costa (15/12): memória só de quem está ativo e mexeu nos últimos `dias`; o resto entra só
        # como registro (etapa, estado e datas), sem conversa.
        corte = datetime.now(timezone.utc) - timedelta(days=dias)
        com_conversa = {t for t in com_conversa if (leads[t].linha.get("agente") or "") not in
                        ("iadesativada", "desqualificado", "encerramento", "bloquearmensagem")
                        and max([x for x in (_em_brasilia(leads[t].linha.get("created_at")),
                                             _em_brasilia((leads[t].followup or {}).get("last_message"))) if x],
                                default=corte) > corte}
    tabela = cfg["tabela_memoria"]
    linhas = await memoria.ler(f"select id, session_id::text as session_id, message from {_ident(tabela)} order by id")
    por_sessao: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in linhas:
        tel = normalizar_telefone(r["session_id"])
        if tel in com_conversa:
            por_sessao[tel].append(r)
    for tel, rs in por_sessao.items():
        lead = leads[tel]
        for r in rs:
            msg = r["message"] if isinstance(r["message"], dict) else json.loads(r["message"])
            lead.pecas.extend(pecas_da_linha(int(r["id"]), tabela, msg))
        inicio = _em_brasilia(lead.linha.get("created_at")) or datetime.now(timezone.utc) - timedelta(days=365)
        ultimas = [_em_brasilia((lead.followup or {}).get("last_message")), _em_brasilia(lead.linha.get("created_at"))]
        fim = max([d for d in ultimas if d] + [inicio])
        distribuir_datas(lead.pecas, ancoras.get(tel, []), inicio, fim)
    return list(leads.values())


# ------------------------------------------------------------------------------------------------ simular / relatório
def relatorio(leads: list[LeadAntigo]) -> dict[str, Any]:
    etapas = Counter(l.linha.get("agente") or "?" for l in leads)
    autores = Counter(p.autor for l in leads for p in l.pecas)
    tipos = Counter(p.tipo for l in leads for p in l.pecas)
    com_msgs = sum(1 for l in leads if l.pecas)
    return {"leads": len(leads), "por_etapa_n8n": dict(etapas), "leads_com_conversa": com_msgs,
            "mensagens": sum(autores.values()), "por_autor": dict(autores), "por_tipo": dict(tipos),
            "mensagens_com_url_de_midia": sum(1 for l in leads for p in l.pecas if p.url_midia)}


# ------------------------------------------------------------------------------------------------ gravação no destino
async def contexto_destino(destino: Banco, id_escritorio: str, numero_ia: str) -> dict[str, Any]:
    canal = await destino.ler("select id from agentesia_canais where id_escritorio = $1::uuid and numero_normalizado = $2",
                              id_escritorio, numero_ia)
    if not canal:
        raise SystemExit(f"O escritório ainda não tem o número {numero_ia} (rode o passo 'canais' do onboarding).")
    agente = await destino.ler(    # 031: o número pode ser extra de um agente de vários números
        "select a.id from agentesia_v_agente_canais v join agentesia_agentes a on a.id = v.id_agente "
        "where v.id_canal = $1::uuid and a.situacao <> 'arquivado'", str(canal[0]["id"]))
    if not agente:
        raise SystemExit("O número ainda não tem agente (ative o Auxílio-Acidente v2 com o nome Nayara, desligado).")
    etapas = await destino.ler("select id, codigo from agentesia_agente_etapas where id_agente = $1::uuid",
                               str(agente[0]["id"]))
    return {"id_canal": str(canal[0]["id"]), "id_agente": str(agente[0]["id"]),
            "etapas": {e["codigo"]: str(e["id"]) for e in etapas}}


def _etapa_e_estado(linha: dict[str, Any]) -> tuple[str, str, str | None]:
    agente = (linha.get("agente") or "sdr").strip()
    base = linha.get("agente_anterior") if agente in ("iadesativada", "bloquearmensagem") else agente
    codigo = ETAPA_NOVA.get((base or "").strip(), "sdr")
    estado, motivo = ESTADO.get(agente, ("ativo", None))
    return codigo, estado, motivo


async def importar(leads: list[LeadAntigo], destino: Banco, id_escritorio: str, cfg: dict[str, Any],
                   cliente: int, atualizar: bool = False) -> Counter:
    ctx = await contexto_destino(destino, id_escritorio, cfg["numero_ia"])
    agora = datetime.now(timezone.utc)
    conta: Counter = Counter()
    # 11/12: o banco fica longe (us-west-2) e cada lead faz ~12 idas e voltas; um lead por vez levaria ~6 h para o
    # Gasparotto. TRABALHADORES leads em paralelo, cada um na sua transação (cada lead é um telefone diferente).
    fila = list(leads)
    feitos = 0
    parar: list[str] = []
    ok, como = await asyncio.to_thread(_saude)
    if not ok:
        raise SistemaSobCarga(f"O sistema não está saudável antes de começar ({como}). Nada foi gravado.")

    async def trabalhador() -> None:
        nonlocal feitos
        while fila and not parar:
            lead = fila.pop()
            async with destino.pool.acquire() as con, con.transaction():
                await _gravar_lead(con, lead, ctx, id_escritorio, cfg, cliente, agora, conta, atualizar)
            feitos += 1
            if feitos % VIGIA_A_CADA == 0:
                ok, como = await asyncio.to_thread(_saude)
                if not ok:
                    parar.append(como)
            if feitos % 200 == 0 or feitos == len(leads):
                print(f"  {feitos}/{len(leads)} leads", flush=True)
            await asyncio.sleep(PAUSA_ENTRE_LEADS_S)

    await asyncio.gather(*(trabalhador() for _ in range(min(TRABALHADORES, TETO_TRABALHADORES))))
    if parar:
        raise SistemaSobCarga(f"Parei em {feitos}/{len(leads)}: o sistema ficou mal ({parar[0]}). O que entrou fica; "
                              "rode de novo quando ele estiver bem (o já importado é pulado).")
    return conta


async def _turno_de_importacao(con: Any, id_escritorio: str, id_lead: Any, codigo: str, pecas: list[Peca]) -> str:
    """Turno fechado que segura as mensagens importadas do lead (sem ele, o motor responderia a elas como novas)."""
    atual = await con.fetchval("select origem->'importacao'->>'id_turno' from agentesia_leads where id = $1", id_lead)
    if atual:
        return atual
    id_turno = uuid.uuid4()
    fim = max((p.enviada_em for p in pecas if p.enviada_em), default=datetime.now(timezone.utc))
    await con.execute(
        """insert into agentesia_turnos (id, id_escritorio, id_lead, modo, etapa_antes, etapa_depois, contexto, resposta,
                                         situacao, motivo, iniciado_em, concluido_em)
           values ($1, $2::uuid, $3, 'producao', $4, $4, '{}'::jsonb, '{}'::jsonb, 'descartado', $5, $6, $6)""",
        id_turno, id_escritorio, id_lead, codigo, MOTIVO_TURNO, fim)
    await con.execute("update agentesia_leads set origem = origem || jsonb_build_object('importacao', "
                      "coalesce(origem->'importacao', '{}'::jsonb) || jsonb_build_object('id_turno', $2::text, "
                      "'ficha_pendente', true)) where id = $1", id_lead, str(id_turno))
    return str(id_turno)


async def _gravar_lead(con: Any, lead: LeadAntigo, ctx: dict[str, Any], id_escritorio: str, cfg: dict[str, Any],
                       cliente: int, agora: datetime, conta: Counter, atualizar: bool = False) -> None:
    d = lead.linha
    chave = chave_telefone(lead.telefone)
    id_contato = await con.fetchval(
        "select id from agentesia_contatos where id_escritorio = $1::uuid and (telefone_normalizado = $2 "
        "or ($3::text is not null and telefone_chave = $3)) order by (telefone_normalizado = $2) desc limit 1",
        id_escritorio, lead.telefone, chave)
    if id_contato is None:
        id_contato = await con.fetchval(
            "insert into agentesia_contatos (id_escritorio, telefone_normalizado, nome) values ($1::uuid, $2, $3) returning id",
            id_escritorio, lead.telefone, (d.get("user_name") or "").strip() or None)
        conta["contatos_novos"] += 1
    existente = await con.fetchrow(
        "select l.id, l.origem, exists(select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'ia') as ia_falou "
        "from agentesia_leads l where l.id_canal = $1::uuid and l.id_contato = $2 "
        "and l.motivo_estado is distinct from 'produto_trocado'", ctx["id_canal"], id_contato)
    codigo, estado, motivo = _etapa_e_estado(d)
    decisao = DECISOES.get(str(d.get("user_number") or ""))
    if decisao:
        codigo, estado, motivo = decisao[0], decisao[1], decisao[2]
    origem_existente = (json.loads(existente["origem"]) if isinstance(existente["origem"], str) else existente["origem"] or {})         if existente else {}
    if existente and origem_existente.get("importado_de") != MARCA:
        if existente["ia_falou"]:
            conta["pulados_lead_vivo"] += 1               # a IA nova já conversou com ele: não mexe
            return
        # Chegou pelo recebimento ligado antes da importação (IA ainda desligada): é o mesmo lead do n8n. Adota: ganha a
        # marca, a etapa e o estado do n8n, e a conversa antiga entra antes das mensagens novas dele.
        await con.execute(
            """update agentesia_leads set origem = origem || $2::jsonb, id_etapa = coalesce($3::uuid, id_etapa),
                      estado = $4, motivo_estado = $5 where id = $1""",
            existente["id"], json.dumps(_origem(d, cliente, agora), default=str), ctx["etapas"].get(codigo), estado, motivo)
        conta["adotados"] += 1
        id_lead = existente["id"]
    elif existente:
        id_lead = existente["id"]
        conta["leads_ja_importados"] += 1
        if atualizar and (origem_existente.get("importacao") or {}).get("agente_n8n") != d.get("agente"):
            # Delta antes de ligar a IA (ou contrato assinado pelo fluxo do n8n depois): segue a etapa e o estado do n8n.
            await con.execute(
                """update agentesia_leads set id_etapa = coalesce($2::uuid, id_etapa), estado = $3, motivo_estado = $4,
                          origem = origem || jsonb_build_object('importacao', coalesce(origem->'importacao', '{}'::jsonb)
                                   || jsonb_build_object('agente_n8n', $5::text)) where id = $1""",
                id_lead, ctx["etapas"].get(codigo), estado, motivo, d.get("agente"))
            conta["etapa_atualizada"] += 1
    else:
        ultima_lead = max((p.enviada_em for p in lead.pecas if p.autor == "lead" and p.enviada_em), default=None)
        ultima_ia = max((p.enviada_em for p in lead.pecas if p.autor == "ia" and p.enviada_em), default=None)
        id_lead = await con.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado, motivo_estado,
                                            id_sessao_helena, origem, ultima_mensagem_lead_em, ultima_resposta_ia_em, criado_em)
               values ($1::uuid, $2, $3::uuid, $4::uuid, $5::uuid, $6, $7, $8, $9::jsonb, $10, $11, coalesce($12, now()))
               returning id""",
            id_escritorio, id_contato, ctx["id_canal"], ctx["id_agente"], ctx["etapas"].get(codigo), estado, motivo,
            d.get("id_chat") or None, json.dumps(_origem(d, cliente, agora), default=str), ultima_lead, ultima_ia,
            _em_brasilia(d.get("created_at")))
        conta["leads_novos"] += 1
        conta[f"estado:{estado}"] += 1
        for coluna, etapa in DATAS_DAS_ETAPAS:
            quando = _em_brasilia(d.get(coluna))
            if quando:
                await con.execute("insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, "
                                  "criado_em) values ($1::uuid, $2, null, $3, $4, $5)",
                                  id_escritorio, id_lead, etapa, ORIGEM_ETAPA, quando)
        if codigo == "contrato_assinado" and not _em_brasilia(d.get("contrato_assinado_at")):
            # 11/12: assinado pelo card ou pela ZapSign sem o carimbo do n8n. O Placar conta o contrato pela data em
            # agentesia_lead_etapas; sem ela, contaria na data da importação.
            assinado_em = (_em_brasilia((decisao or [None] * 7)[6] if decisao and len(decisao) > 6 else None)
                           or _em_brasilia(d.get("data_contrato_assinado"))
                           or max((p.enviada_em for p in lead.pecas if p.enviada_em), default=None)
                           or _em_brasilia(d.get("created_at")))
            if assinado_em:
                await con.execute("insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, "
                                  "criado_em) values ($1::uuid, $2, null, 'contrato_assinado', $3, $4)",
                                  id_escritorio, id_lead, ORIGEM_ETAPA, assinado_em)
    if d.get("id_cardcrm"):
        r = await con.execute(
            "insert into agentesia_crm_cards (id_escritorio, id_lead, id_card_helena, id_painel_helena, situacao, "
            "sincronizado_em) values ($1::uuid, $2, $3, $4, 'ok', now()) on conflict do nothing",
            id_escritorio, id_lead, d["id_cardcrm"], cfg["painel_crm"])
        conta["cards"] += int(r.split()[-1])
    if not lead.pecas:
        return
    # Toda mensagem do lead importada entra presa a um turno fechado, inclusive no delta e no lead adotado.
    id_turno = await _turno_de_importacao(con, id_escritorio, id_lead, codigo, lead.pecas)
    linhas = [(id_escritorio, id_lead, p.id_externo, p.autor, p.tipo, p.texto, p.texto_extraido, p.url_midia, p.enviada_em,
               "recebida" if p.autor == "lead" else "enviada", id_turno if p.autor == "lead" else None)
              for p in lead.pecas]
    antes = await con.fetchval("select count(*) from agentesia_mensagens where id_lead = $1", id_lead)
    await con.executemany(
        """insert into agentesia_mensagens (id_escritorio, id_lead, id_externo, autor, tipo, texto, texto_extraido, url_midia,
                                            enviada_em, situacao_envio, id_turno)
           values ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::uuid)
           on conflict (id_escritorio, id_externo) where id_externo is not null do nothing""", linhas)
    depois = await con.fetchval("select count(*) from agentesia_mensagens where id_lead = $1", id_lead)
    conta["mensagens_novas"] += depois - antes


def _origem(d: dict[str, Any], cliente: int, agora: datetime) -> dict[str, Any]:
    """Marca da migração: só `importado_de` no topo (o filtro de sistema do placar) e o resto dentro de `importacao`
    (o filtro de anúncio do placar ignora essas duas chaves; o resto de `origem` é a campanha/UTM do lead)."""
    return {"importado_de": MARCA, "importacao": {
        "em": agora.isoformat(), "cliente_n8n": cliente, "id_dashboard_n8n": d.get("id"), "agente_n8n": d.get("agente"),
        "agente_anterior_n8n": d.get("agente_anterior"), "id_campanha_link": d.get("id_campanha_link") or None,
        "contrato_n8n": {k: _json_ok(d.get(k)) for k in ("resumo_do_contrato", "valor_do_contrato", "user_nome_contrato",
                                                        "data_contrato_assinado", "contrato_realizado") if d.get(k)} or None,
        **_marca_decisao(d),
    }}


def _marca_decisao(d: dict[str, Any]) -> dict[str, Any]:
    """IA + humano (a equipe desligou a IA no n8n) e de onde veio o 'contrato assinado' (carimbo, ia, card, zapsign)."""
    decisao = DECISOES.get(str(d.get("user_number") or ""))
    if not decisao:
        return {"ia_mais_humano": (d.get("agente") or "") == "iadesativada"}
    extra = list(decisao) + [None] * (7 - len(decisao))
    return {"ia_mais_humano": bool(extra[3]), "evidencias": extra[4] or None, "etapa_equipe": extra[5],
            "assinado_em": extra[6]}


def _json_ok(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return valor.isoformat()
    return float(valor) if hasattr(valor, "as_integer_ratio") and not isinstance(valor, (int, float)) else valor


async def desfazer(destino: Banco, id_escritorio: str, telefones: list[str]) -> Counter:
    conta: Counter = Counter()
    async with destino.pool.acquire() as con, con.transaction():
        r = await con.execute("delete from agentesia_turnos where id_escritorio = $1::uuid and motivo = $2",
                              id_escritorio, MOTIVO_TURNO)
        conta["turnos"] = int(r.split()[-1])
        r = await con.execute("delete from agentesia_leads where id_escritorio = $1::uuid and origem->>'importado_de' = $2",
                              id_escritorio, MARCA)
        conta["leads (com mensagens, etapas e cards)"] = int(r.split()[-1])
        r = await con.execute(
            """delete from agentesia_contatos c where c.id_escritorio = $1::uuid and c.telefone_normalizado = any($2::text[])
                 and not exists (select 1 from agentesia_leads l where l.id_contato = c.id)""", id_escritorio, telefones)
        conta["contatos sem lead"] = int(r.split()[-1])
    return conta


# ------------------------------------------------------------------------------------------------ mídias do prompt antigo
async def midias(cfg: dict[str, Any], destino: Banco, id_escritorio: str, gravar: bool, transcrever: bool) -> list[str]:
    """Baixa cada mídia do prompt antigo e liga à parte do roteiro de gravação do Auxílio v2 (gravação própria)."""
    import base64
    import httpx
    from urllib.parse import quote
    partes = await destino.ler(
        "select id, marcador, chave_geral, titulo, tipo from agentesia_roteiro_partes where id_produto_biblioteca = $1::uuid "
        "and ativo", PRODUTO_AUXILIO_V2)
    por_marcador = {(p["marcador"] or "").strip(): p for p in partes if p.get("marcador")}
    por_geral = {f"geral:{p['chave_geral']}": p for p in partes if p.get("chave_geral")}
    saida: list[str] = []
    async with httpx.AsyncClient(timeout=120) as http:
        for arquivo, alvo in cfg["midias"]:
            parte = por_geral.get(alvo) if alvo.startswith("geral:") else por_marcador.get(alvo)
            if not parte:
                saida.append(f"SEM PARTE  {arquivo} -> {alvo}")
                continue
            url = cfg["midias_base_url"] + quote(arquivo)
            resp = await http.get(url)
            if resp.status_code != 200:
                saida.append(f"NÃO BAIXOU {arquivo} ({resp.status_code})")
                continue
            tamanho = len(resp.content)
            grande = " ⚠ passa de 16 MB: o WhatsApp não entrega, comprimir antes" if tamanho > 16 * 1024 * 1024 else ""
            if not gravar or grande:
                saida.append(f"{'PULADO' if grande and gravar else 'ok'}  {arquivo} ({tamanho // 1024} KB) -> {parte['titulo']}{grande}")
                continue
            from app import armazenamento
            from app.gestao.produtos import MIMES
            extensao = arquivo.rsplit(".", 1)[-1].lower()
            tipo = EXT_TIPO[extensao]
            loja = armazenamento.do_ambiente()
            caminho = f"{id_escritorio}/{tipo}/{uuid.uuid4().hex}-{re.sub(r'[^a-z0-9]+', '-', _sem_acento(arquivo.rsplit('.', 1)[0]))}.{extensao}"
            url_nova = await loja.enviar(caminho, resp.content, MIMES.get(extensao, "application/octet-stream"))
            transcricao = await _transcrever(resp.content, arquivo) if transcrever and tipo in ("audio", "video") else None
            async with destino.pool.acquire() as con, con.transaction():
                id_midia = await con.fetchval(
                    """insert into agentesia_biblioteca_midia (id_escritorio, nome, tipo, url, caminho_storage, mime_type,
                                                               tamanho_bytes, pasta, tags, transcricao)
                       values ($1::uuid, $2, $3, $4, $5, $6, $7, 'Roteiros gravados/Auxílio-Acidente', $8::jsonb, $9) returning id""",
                    id_escritorio, parte["titulo"][:200], tipo, url_nova, caminho, MIMES.get(extensao), tamanho,
                    json.dumps([f"importado_{MARCA}"]), transcricao)
                chave = f"geral:{parte['chave_geral']}" if parte.get("chave_geral") else f"parte:{parte['id']}"
                await con.execute(
                    """insert into agentesia_roteiro_gravacoes (id_escritorio, chave, id_parte, id_midia, origem)
                       values ($1::uuid, $2, $3, $4, 'propria')
                       on conflict (id_escritorio, chave) do update set id_parte = excluded.id_parte,
                         id_midia = excluded.id_midia, origem = 'propria', atualizado_em = now()""",
                    id_escritorio, chave, parte["id"], id_midia)
            saida.append(f"GRAVADO {arquivo} -> {parte['titulo']}" + (" (transcrito)" if transcricao else ""))
    em_texto = [por_marcador[m] for m in cfg.get("partes_em_texto", []) if m in por_marcador]
    faltando = [m for m in cfg.get("partes_em_texto", []) if m not in por_marcador]
    saida.append(f"voz própria; em texto: {', '.join(p['titulo'] for p in em_texto) or '-'}"
                 + (f" | SEM PARTE: {', '.join(faltando)}" if faltando else ""))
    if gravar:
        async with destino.pool.acquire() as con:
            await con.execute(
                """insert into agentesia_voz_do_produto (id_escritorio, id_produto_biblioteca, modo, partes_em_texto)
                   values ($1::uuid, $2::uuid, 'gravar', $3::uuid[])
                   on conflict (id_escritorio, id_produto_biblioteca) do update
                     set modo = 'gravar', partes_em_texto = excluded.partes_em_texto, atualizado_em = now()""",
                id_escritorio, PRODUTO_AUXILIO_V2, [p["id"] for p in em_texto])
    return saida


async def _transcrever(bruto: bytes, nome: str) -> str | None:
    """Transcrição pela OpenAI (OPENAI_API_KEY). Falhou = segue sem transcrição."""
    import httpx
    chave = os.environ.get("OPENAI_API_KEY") or os.environ.get("AGENTESIA_OPENAI_API_KEY")
    if not chave:
        return None
    try:
        async with httpx.AsyncClient(timeout=180) as http:
            r = await http.post("https://api.openai.com/v1/audio/transcriptions",
                                headers={"Authorization": f"Bearer {chave}"},
                                data={"model": "whisper-1", "language": "pt"}, files={"file": (nome, bruto)})
            return r.json().get("text") if r.status_code == 200 else None
    except httpx.HTTPError:
        return None


# ------------------------------------------------------------------------------------------------ Helena (noite da virada)
async def helena(destino: Banco, id_escritorio: str, gravar: bool, incluir_pausados: bool = False, dias: int = 0) -> Counter:
    """Atendimentos ABERTOS dos leads importados -> 🤖 Comercial IA; etiqueta da etapa no contato.

    - O atendimento aberto é procurado pelo contato (telefone), não pelo id_chat do Dashboard: esse é o da 1ª conversa e
      quase sempre já foi encerrado.
    - Lead pausado (IA desativada: a equipe está atendendo) fica onde está, salvo --incluir-pausados.
    - Contato que ainda tem a etiqueta 🤖 IA DESATIVADA do n8n e cujo lead está ativo: NÃO mexe na etiqueta e conta em
      'etiqueta_ia_desativada_em_lead_ativo' — mexer em qualquer etiqueta dispara o evento que desliga a IA desse lead.
      Decidir antes da virada (tirar a etiqueta antiga ou pausar o lead)."""
    sys.path.insert(0, os.getcwd())
    from app.banco.postgres import token_helena
    from app.canal.helena_conta import HelenaConta
    from app.gestao.sincronizar_conta import EQUIPE_IA
    conta: Counter = Counter()
    async with destino.pool.acquire() as con:
        token = await token_helena(con, id_escritorio)
    if not token:
        raise SystemExit("Escritório sem token da Helena no cofre (passo 'token' do onboarding).")
    h = HelenaConta(token)
    equipe = next((e for e in await h.equipes() if e["nome"] == EQUIPE_IA), None)
    if not equipe:
        raise SystemExit(f"A equipe {EQUIPE_IA} ainda não existe (passo 'equipe' do onboarding).")
    nomes_etapa = {"sdr": "📞 SDR", "periododegraca": "📞 SDR", "closer": "🛒 Comercial", "contratos": "📄 Contrato em Elaboração",
                   "assinatura": "✍️ Etapa de Assinatura", "contrato_assinado": "✅ Contrato Assinado",
                   "desqualificado": "❌ Desqualificado"}
    leads = await destino.ler(
        """select l.id, l.estado, e.codigo, c.telefone_normalizado from agentesia_leads l
             join agentesia_contatos c on c.id = l.id_contato
             left join agentesia_agente_etapas e on e.id = l.id_etapa
            where l.id_escritorio = $1::uuid and l.origem->>'importado_de' = $2
              and not (coalesce(l.origem->'importacao', '{}'::jsonb) ? 'helena_antes')
              and ($3::int = 0 or greatest(l.ultima_mensagem_lead_em, l.ultima_resposta_ia_em)
                                   > now() - make_interval(days => $3::int))""",
        id_escritorio, MARCA, dias)
    for lead in leads:
        if lead["estado"] == "pausado" and not incluir_pausados:
            conta["pausado_fica_com_a_equipe"] += 1
            continue
        try:
            # A Helena acha o contato pelo número SEM o 55 (com o 55 a busca volta vazia, 11/12); confere o final.
            fone = lead["telefone_normalizado"] or ""
            contato = None
            for busca in ([fone[2:], fone] if fone.startswith("55") else [fone]):
                achados = await h._pedir("POST", "core/v1/contact/filter",
                                         json={"phoneNumber": busca, "includeDetails": ["Tags"]})
                itens = achados.get("items", achados) if isinstance(achados, dict) else (achados or [])
                contato = next((c for c in itens if re.sub(r"\D", "", str(c.get("phoneNumber") or ""))[-8:] == fone[-8:]), None)
                if contato:
                    break
            if not contato:
                conta["contato_nao_encontrado"] += 1
                continue
            sessoes = await h._pedir("GET", "chat/v2/session", params={
                "ContactId": contato["id"], "Status": ["STARTED", "PENDING", "IN_PROGRESS"], "PageSize": 5})
            abertas = sessoes.get("items", []) if isinstance(sessoes, dict) else []
        except Exception as erro:                          # um contato com problema não para os outros
            conta["erro_helena"] += 1
            print(f"  erro no lead {lead['id']}: {type(erro).__name__}", flush=True)
            continue
        etiquetas = [str(t) for t in (contato.get("tags") or contato.get("tagNames") or [])]
        tem_ia_desativada = any("ia desativada" in _sem_acento(t) for t in etiquetas)
        if tem_ia_desativada and lead["estado"] == "ativo":
            # A etiqueta vale mais que o Dashboard (10/12: 41 leads ativos no Dashboard com a etiqueta na Helena): a equipe
            # desligou a IA. Pausa aqui, igual ao que o sistema faria no próximo evento de etiqueta desse contato.
            conta["etiqueta_ia_desativada_em_lead_ativo"] += 1
            if gravar:
                async with destino.pool.acquire() as con:
                    await con.execute("update agentesia_leads set estado = 'pausado', motivo_estado = 'desativada_pela_equipe' "
                                      "where id = $1 and estado = 'ativo'", lead["id"])
                lead = {**lead, "estado": "pausado"}
            if not incluir_pausados:
                continue
        conta["com_atendimento_aberto" if abertas else "sem_atendimento_aberto"] += 1
        if not gravar:
            continue
        antes = {"departamentos": [s.get("departmentId") for s in abertas], "sessoes": [s.get("id") for s in abertas],
                 "etiquetas": etiquetas}
        for sessao in abertas:
            if sessao.get("departmentId") != equipe["id"]:
                await h.transferir(sessao["id"], equipe["id"])
                conta["transferidas"] += 1
        nome = "🤖 IA Desativada" if lead["estado"] == "pausado" else nomes_etapa.get(lead["codigo"] or "")
        if nome and not (tem_ia_desativada and lead["estado"] == "ativo"):
            await h.etiquetar(contato["id"], [nome])
            conta["etiquetados"] += 1
        async with destino.pool.acquire() as con:
            await con.execute("update agentesia_leads set origem = origem || jsonb_build_object('importacao', "
                              "coalesce(origem->'importacao', '{}'::jsonb) || jsonb_build_object('helena_antes', $2::jsonb)) "
                              "where id = $1", lead["id"], json.dumps(antes))
        await asyncio.sleep(0.25)                          # ritmo baixo: a API da Helena tem limite
    return conta


# ------------------------------------------------------------------------------------------------ linha de comando
async def principal(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("acao", choices=["importar", "midias", "helena", "desfazer"])
    ap.add_argument("--cliente", type=int, required=True, help="número do cliente no n8n (ex.: 17)")
    ap.add_argument("--escritorio", required=True, help="id do escritório no sistema novo")
    ap.add_argument("--gravar", action="store_true", help="faz de verdade (sem isto só mostra)")
    ap.add_argument("--transcrever", action="store_true", help="midias: guarda a transcrição de áudio/vídeo")
    ap.add_argument("--fonte", choices=["pg", "api"], default="pg", help="como ler a origem (api = SUPABASE_ACCESS_TOKEN)")
    ap.add_argument("--amostra", type=int, default=0, help="importar só N leads (ensaio)")
    ap.add_argument("--atualizar", action="store_true", help="importar: lead já importado segue a etapa/estado do n8n")
    ap.add_argument("--decisoes", help="importar: JSON telefone -> [etapa, estado, motivo, ia_mais_humano, evidências]")
    ap.add_argument("--extras", help="importar: JSON com leads que só existem no CRM (card criado à mão)")
    ap.add_argument("--incluir-pausados", action="store_true", help="helena: move também quem a equipe atende")
    ap.add_argument("--dias", type=int, default=0, help="helena: só leads com conversa nos últimos N dias (0 = todos)")
    a = ap.parse_args(argv)
    if getattr(a, "decisoes", None):
        DECISOES.update(json.load(open(a.decisoes, encoding="utf-8")))
    if getattr(a, "extras", None):
        EXTRAS.extend(json.load(open(a.extras, encoding="utf-8")))
    cfg = CLIENTES.get(a.cliente)
    if not cfg:
        raise SystemExit(f"Cliente {a.cliente} sem configuração em CLIENTES.")
    uuid.UUID(a.escritorio)
    destino_url = os.environ.get("AGENTESIA_BANCO_URL")
    if a.gravar and not destino_url:
        raise SystemExit("--gravar precisa de AGENTESIA_BANCO_URL.")
    destino = await Banco(destino_url, "berkrzciqjrrlhdvtyin").abrir()
    try:
        if a.acao == "midias":
            for linha in await midias(cfg, destino, a.escritorio, a.gravar, a.transcrever):
                print(linha)
            return 0
        if a.acao == "helena":
            print(dict(await helena(destino, a.escritorio, a.gravar, a.incluir_pausados, a.dias)))
            return 0
        api = a.fonte == "api"
        origem = await Banco(None if api else os.environ.get("N8N_ORIGEM_PG_URL"), "qgkllziifgiydrcpdgyl").abrir()
        memoria = await Banco(None if api else os.environ.get("N8N_MEMORIA_PG_URL"), "bwiyxxysirnsqvubnklv").abrir()
        try:
            leads = await ler_origem(cfg, origem, memoria)
        finally:
            await origem.fechar()
            await memoria.fechar()
        if a.amostra:
            leads = sorted(leads, key=lambda l: -len(l.pecas))[: a.amostra]
        print(json.dumps(relatorio(leads), ensure_ascii=False, indent=2))
        if a.acao == "desfazer":
            if a.gravar:
                print(dict(await desfazer(destino, a.escritorio, [l.telefone for l in leads])))
            return 0
        if a.gravar:
            print(dict(await importar(leads, destino, a.escritorio, cfg, a.cliente, a.atualizar)))
        else:
            await contexto_destino(destino, a.escritorio, cfg["numero_ia"]) if destino_url else None
            print("Simulação: nada foi gravado. Use --gravar para importar.")
        return 0
    finally:
        await destino.fechar()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(principal()))
