"""Plano do motor (noite 2), grupo 2: áudio, transcrição e mensagens que não são do lead.

Áudio não ouvido (texto único e contador com aviso no 2º seguido), laço da transcrição, áudio ou texto encaminhado de
outra pessoa, vocabulário no transcritor do motor, quem não enxerga bem para ler (e o 2º pedido de áudio), CPF ditado
por áudio e o cartão de contato da titular. Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app import midia
from app.canal import helena
from app.canal.helena import ler_webhook
from app.cerebro import catalogo, extrator, sinais, turno
from app.midia import extrair
from app.modelo import Chamada, ModeloFalso
from tests.test_noite_motor_4 import BPC, SM, codigos, conteudos, entrada, extrai, resposta, tipos, turno_com
from tests.test_pipeline import webhook

NAO_OUVIDO = midia.AUDIO_NAO_OUVIDO
COMECO = "[O lead enviou um áudio que não foi possível ouvir"
LACO = "Não é? " * 30
CPF = "162.951.857-38"                      # válido (dígitos conferem), inventado para o teste


async def _tratar(transcricao_helena=None, *, transcrever=None, encaminhada=False, tipo="audio", url=None):
    async def nao_chama(dados, nome):
        raise AssertionError("o transcritor não devia ser chamado")

    return await midia.tratar_midia(
        tipo=tipo, url=url, mime=None, nome=None, legenda=None, transcricao_helena=transcricao_helena,
        http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"OggS" + b"\0" * 50))),
        modelo=ModeloFalso({}), transcrever_audio=transcrever or nao_chama, encaminhada=encaminhada)


# ---------------------------------------------------------------- C02 / Acidente A04: áudio não ouvido
async def test_audio_sem_fala_tem_o_texto_novo_sem_mandar_de_novo():
    r = await _tratar(".")
    assert r.texto.startswith(COMECO) and r.texto == NAO_OUVIDO and r.erro == "transcricao_vazia"
    assert "mandar de novo" not in r.texto and "escrever" not in r.texto.split(".", 1)[1].replace("escreva junto", "")
    assert "sim ou não" in r.texto and "alguém de casa escreva junto" in r.texto
    assert helena._texto_para_a_ia("audio", {"details": {}}) == NAO_OUVIDO
    assert turno._MARCA_DE_MIDIA.search(NAO_OUVIDO)


def _lote_nao_ouvido(fatos=None):
    return turno_com([NAO_OUVIDO], "Não consegui entender o áudio. Ele já tem laudo, sim ou não?", fatos=fatos,
                     novas_de_audio=[NAO_OUVIDO])


async def test_dois_audios_nao_ouvidos_seguidos_avisam_sem_pausar():
    modelo, primeiro = await _lote_nao_ouvido()
    assert primeiro.fatos_depois.get(turno.MARCA_AUDIO_NAO_OUVIDO) == 1
    assert "audio_nao_ouvido" not in primeiro.sinais
    assert turno.LINHA_AUDIO_NAO_OUVIDO_DE_NOVO not in conteudos(modelo)[0]
    modelo, segundo = await _lote_nao_ouvido(dict(primeiro.fatos_depois))
    assert "audio_nao_ouvido" in segundo.sinais and segundo.estado_lead is None
    evento = next(e for e in segundo.eventos if e["tipo"] == "sinal_audio_nao_ouvido")
    assert evento["detalhe"]["pausa"] is False and evento["descricao"] == turno.AVISO_AUDIO_NAO_OUVIDO
    assert turno.LINHA_AUDIO_NAO_OUVIDO_DE_NOVO in conteudos(modelo)[0]
    modelo, terceiro = await _lote_nao_ouvido(dict(segundo.fatos_depois))
    assert terceiro.fatos_depois.get(turno.MARCA_AUDIO_NAO_OUVIDO) == 3
    assert "sinal_audio_nao_ouvido" not in tipos(terceiro)                     # o aviso vai uma vez (no 2º)
    assert turno.LINHA_AUDIO_NAO_OUVIDO_DE_NOVO in conteudos(modelo)[0]


async def test_conteudo_zera_o_contador():
    _, primeiro = await _lote_nao_ouvido()
    _, depois = await turno_com(["ele tem laudo sim"], fatos=dict(primeiro.fatos_depois))
    assert depois.fatos_depois.get(turno.MARCA_AUDIO_NAO_OUVIDO) == 0
    _, de_novo = await _lote_nao_ouvido(dict(depois.fatos_depois))
    assert "audio_nao_ouvido" not in de_novo.sinais


async def test_quem_nao_sabe_ler_continua_com_o_pedido_do_audio_de_novo():
    historico = [{"autor": "lead", "texto": "não sei ler, manda áudio"}, {"autor": "você", "texto": "Claro! Pode me contar?"}]
    modelo, _ = await turno_com([NAO_OUVIDO], historico=historico, fatos={turno.MARCA_AUDIO_NAO_OUVIDO: 1})
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_AUDIO_DE_NOVO in conteudo and turno.LINHA_AUDIO_NAO_OUVIDO_DE_NOVO not in conteudo


async def test_primeira_resposta_leva_o_marcador_do_audio_ao_modelo():
    modelo, _ = await turno_com([NAO_OUVIDO], historico=[], novas_de_audio=[NAO_OUVIDO])
    conteudo = conteudos(modelo)[0]
    novas = conteudo.split("MENSAGENS NOVAS DO LEAD:", 1)[1]
    assert NAO_OUVIDO in novas and "[áudio] " + COMECO not in novas


def test_sinal_do_motor_sem_pausa_e_regra_da_conversa():
    assert "audio_nao_ouvido" in sinais.DO_MOTOR and "audio_nao_ouvido" in sinais.SEM_PAUSA
    assert "audio_nao_ouvido" in sinais.SINAIS
    # Enxuto (29/11): a regra entra como linha (sistema) quando há áudio do lead (situação audio_do_lead).
    assert "nunca diga que o áudio do lead não abriu, não chegou ou veio sem som" in         catalogo.REGRAS_DE_SITUACAO["audio_do_lead"]


# ---------------------------------------------------------------- Autismo A22 / Maternidade A19: laço da transcrição
@pytest.mark.parametrize("fala", [LACO, "Boa, boa, boa, boa", "oi oi oi oi oi oi"])
async def test_laco_e_ruido_repetido_viram_audio_nao_ouvido(fala):
    assert extrair.fala_em_laco(fala)
    r = await _tratar(fala)
    assert r.erro == "transcricao_em_laco" and r.texto == NAO_OUVIDO


async def test_repeticao_de_resposta_fica_com_duas_copias():
    assert extrair.juntar_repeticoes("não, não, não, não, pode ser") == ("não, não, pode ser", False)
    assert not extrair.fala_em_laco("não, não, não, não, pode ser")
    r = await _tratar("não, não, não, não, pode ser")
    assert r.erro is None and r.texto == "não, não, pode ser"


@pytest.mark.parametrize("fala", ["sim sim sim", "é isso, isso mesmo", "não não não não",
                                  "Meu filho tem 7 anos, tem laudo de autismo e estuda na APAE."])
async def test_fala_normal_nao_muda(fala):
    assert not extrair.fala_em_laco(fala)
    assert extrair.juntar_repeticoes(fala)[0] == fala or fala == "não não não não"
    r = await _tratar(fala)
    assert r.erro is None


async def test_laco_no_fim_com_conteudo_ganha_a_nota_so_para_o_modelo():
    fala = "o meu filho tem laudo e faz terapia toda semana na clínica " + "é " * 9
    texto, laco_no_fim = extrair.juntar_repeticoes(fala)
    assert laco_no_fim and not extrair.fala_em_laco(fala)
    r = await _tratar(fala)
    assert r.texto.endswith(extrair.NOTA_FIM_NAO_TRANSCRITO) and r.texto.startswith("o meu filho tem laudo")
    conteudo = extrator.montar_conteudo({}, [], [r.texto])
    assert extrair.NOTA_FIM_NAO_TRANSCRITO not in conteudo


def test_helena_com_laco_vira_sem_transcricao():
    assert helena._transcricao({"transcription": {"text": LACO}}) == ""
    corpo = webhook("", tipo="AUDIO", file={"publicUrl": "https://cdn.helena.run/a"}, transcription={"text": LACO})
    assert ler_webhook(corpo).texto_extraido == NAO_OUVIDO


# ---------------------------------------------------------------- Autismo A01: áudio ou texto encaminhado
FALA_DE_OUTRO = "já possui o advogado, seja bem-vinda ao escritório"


def test_audio_encaminhado_com_a_marca_do_webhook_ganha_o_prefixo():
    corpo = webhook("", tipo="AUDIO", transcription={"text": FALA_DE_OUTRO}, isForwarded=True)
    texto = ler_webhook(corpo).texto_extraido
    assert texto == midia.AUDIO_ENCAMINHADO.format(texto=FALA_DE_OUTRO) and turno._MARCA_DE_MIDIA.search(texto)
    cru = webhook("", tipo="AUDIO", transcription={"text": "o advogado me disse que meu caso é bom"})
    assert ler_webhook(cru).texto_extraido == "o advogado me disse que meu caso é bom"


def test_texto_longo_encaminhado_ganha_o_prefixo_e_a_corrente_segue_ruido():
    longo = "Olá, mamãe! Aqui é da clínica. A consulta de avaliação foi remarcada e o relatório sai na próxima semana."
    assert ler_webhook(webhook(longo, isForwarded=True)).texto_extraido.startswith(
        "[O lead enviou uma mensagem encaminhada de outra pessoa. O que diz: Olá")
    assert ler_webhook(webhook("bom dia", isForwarded=True)).texto_extraido is None
    corrente = ler_webhook(webhook("Ganhe R$ 500 de auxílio: " + "x" * 120 + " chat.whatsapp.com/abc", isForwarded=True))
    assert corrente.ruido == "corrente"


async def test_motor_transcreve_e_marca_o_encaminhado():
    async def transcrever(dados, nome):
        return FALA_DE_OUTRO, Chamada(papel="transcrever_audio", modelo="falso")

    r = await _tratar(None, transcrever=transcrever, encaminhada=True, url="https://cdn.helena.run/a")
    assert r.texto == midia.AUDIO_ENCAMINHADO.format(texto=FALA_DE_OUTRO)


def _pela_pergunta(texto, *fatos):
    ex = extrator.Extracao(fatos=[extrator.FatoExtraido(c, v, t) for c, v, t in fatos])
    extrator.pela_pergunta(ex, [], [texto], {}, BPC.para_o_papel("sdr"))
    return ex


def test_fato_de_trava_da_fala_encaminhada_e_rejeitado():
    texto = midia.AUDIO_ENCAMINHADO.format(texto=FALA_DE_OUTRO)
    ex = _pela_pergunta(texto, ("tem_advogado_no_caso", "sim", "já possui o advogado"))
    assert not ex.fatos and ex.rejeitados[0]["motivo"] == "fala_encaminhada"
    renda = midia.AUDIO_ENCAMINHADO.format(texto="o Bolsa Família conta como renda")
    ex = _pela_pergunta(renda, ("renda_casa", "Bolsa Família", "Bolsa Família conta como renda"))
    assert not [f for f in ex.fatos if f.chave.startswith("renda")]


def test_contraprova_audio_nao_encaminhado_segue_o_extrator_normal():
    ex = _pela_pergunta("eu tenho advogado sim, ele cuida do BPC do meu filho",
                        ("tem_advogado_no_caso", "sim", "eu tenho advogado sim"))
    assert [f.chave for f in ex.fatos] == ["tem_advogado_no_caso"]


async def test_turno_com_audio_encaminhado_nao_desqualifica():
    texto = midia.AUDIO_ENCAMINHADO.format(texto=FALA_DE_OUTRO + ", isso é golpe, quero morrer")
    modelo, saida = await turno_com([texto], extracao=extrai(("tem_advogado_no_caso", "sim", "já possui o advogado")))
    assert "tem_advogado_no_caso" not in saida.fatos_depois
    assert any(r.get("motivo") == "fala_encaminhada" for r in saida.fatos_rejeitados)
    assert not turno._lead_desconfia([texto]) and not turno._risco_a_vida([texto])
    assert turno.LINHA_DESCONFIANCA not in conteudos(modelo)[0]
    # Enxuto (29/11): a regra da fala encaminhada entra no conteúdo só neste caso (situação fala_encaminhada).
    assert catalogo.REGRAS_DE_SITUACAO["fala_encaminhada"] in conteudos(modelo)[0]


def test_regra_da_fala_encaminhada():
    # Enxuto (29/11): situação fala_encaminhada (linha (sistema) só quando a mensagem veio encaminhada).
    assert "Esse áudio é de algum advogado ou escritório que já está cuidando do caso?" in         catalogo.REGRAS_DE_SITUACAO["fala_encaminhada"]


# ---------------------------------------------------------------- Autismo A07 / SM A02 / AA A04: vocabulário
async def test_transcritor_do_motor_passa_o_vocabulario_sem_nome_do_escritorio():
    from app.midia.openai_visao import VisaoOpenAI

    pedidos = []

    class Transcricoes:
        async def create(self, **kw):
            pedidos.append(kw)
            return SimpleNamespace(text="meu filho tem laudo", usage=None)

    visao = VisaoOpenAI.__new__(VisaoOpenAI)
    visao.modelo, visao.modelo_audio = "gpt-4.1-mini", "gpt-4o-mini-transcribe"
    visao._cliente = SimpleNamespace(audio=SimpleNamespace(transcriptions=Transcricoes()))
    await visao.transcrever_audio(b"OggS" + b"\0" * 100, "audio.ogg")
    assert pedidos[-1]["prompt"] == catalogo.VOCABULARIO_TRANSCRICAO["auxilio_acidente"]
    await visao.transcrever_audio(b"OggS" + b"\0" * 100, "audio.ogg", familia="bpc_infantil")
    assert pedidos[-1]["prompt"] == catalogo.VOCABULARIO_TRANSCRICAO["bpc"]
    for texto in catalogo.VOCABULARIO_TRANSCRICAO.values():
        assert "Escritório" not in texto and "Júlia" not in texto
    for proibida in ("aposentad", "BPC", "LOAS"):
        assert proibida not in catalogo.VOCABULARIO_TRANSCRICAO["auxilio_acidente"]


@pytest.mark.parametrize("texto, vazia", [
    ("Conversa sobre BPC LOAS, INSS", True), ("CadÚnico", True), ("meu filho tem laudo de TEA", False),
    ("Grávida", False), ("Bolsa Família", False), ("carteira assinada", False),
])
def test_eco_do_vocabulario_conta_como_sem_fala(texto, vazia):
    assert extrair.fala_vazia(texto) is vazia


async def test_caminho_da_helena_nao_chama_o_transcritor():
    r = await _tratar("meu filho tem laudo", url="https://cdn.helena.run/a")     # nao_chama levantaria
    assert r.texto == "meu filho tem laudo"


# ---------------------------------------------------------------- SM A18 / AA A08: não enxerga bem para ler
@pytest.mark.parametrize("texto, casa", [
    ("tem catarata na minha vista, a letra é miúda demais", True), ("manda um áudio, porque eu pouco sei ler", True),
    ("demoro muito pra ler", True), ("quem lê pra mim é meu filho", True), ("não tenho estudo", True),
    ("minha mãe tem catarata", False), ("não li ainda", False), ("sei pouco disso", False), ("tô no viva voz", False),
])
def test_nao_sabe_ler_pela_vista(texto, casa):
    assert bool(turno._NAO_SABE_LER.search(turno.normalizar_texto(texto))) is casa


def test_descricao_e_regra_de_quem_nao_le():
    assert "minha vista é ruim" in sinais.DESCRICAO_DOS_SINAIS["nao_sabe_ler"]
    assert "Nunca encerre a conversa porque a pessoa não consegue ler." in catalogo.REGRAS_CONVERSA


OBJ_AUDIO = {"objecao": "OBJ 11 — Pede áudio / quer ouvir a voz",
             "resposta": "https://x.com/midia/22222222-2222-2222-2222-222222222222/audio/pede_audio.ogg\n\nPor aqui..."}
AUDITOR_OK = {"valido": True, "motivo": "pediu", "mensagem": "Combinado! A equipe vai falar com você por aqui."}


async def _pede_audio(texto, fatos=None, sinais_=("quer_audio",)):
    modelo = ModeloFalso({"extrator": extrai(sinais_=list(sinais_)), "auditor": AUDITOR_OK,
                          "etapa": resposta("Entendi. Pode me contar mais?")})
    dados = entrada([texto], modelo_auditor="falso", fatos=fatos)
    dados.conhecimento = {**(dados.conhecimento or {}), "objecoes": [OBJ_AUDIO]}
    return await turno.processar(modelo, dados)


async def test_primeiro_pedido_de_audio_sem_pausa_e_o_segundo_pausa():
    primeiro = await _pede_audio("manda um áudio")
    assert primeiro.estado_lead != "pausado" and primeiro.fatos_depois.get(turno.MARCA_PEDIU_AUDIO) is True
    segundo = await _pede_audio("manda por áudio, por favor", dict(primeiro.fatos_depois))
    assert (segundo.estado_lead, segundo.motivo_estado) == ("pausado", "sinal:quer_audio")
    evento = next(e for e in segundo.eventos if e["tipo"] == "sinal_quer_audio")
    assert evento["descricao"] == turno.AVISO_AUDIO_DE_NOVO
    assert segundo.etapa_depois in (None, "", "sdr")                           # pausa, não troca de etapa


async def test_posso_mandar_audio_sem_sinal_e_surdez_com_nao_sabe_ler_pausa():
    sem = await _pede_audio("posso mandar áudio?", sinais_=())
    assert sem.estado_lead != "pausado" and not sem.sinais
    junto = await _pede_audio("não sei ler e sou surda", sinais_=("nao_sabe_ler", "deficiencia_auditiva"))
    assert junto.estado_lead == "pausado"


# ---------------------------------------------------------------- SM A14: CPF ditado por áudio
PEDE_CPF = [{"autor": "lead", "texto": "pode"}, {"autor": "você", "texto": "Me passa o seu CPF?"}]


async def test_cpf_ditado_em_grupos_vira_fato():
    _, saida = await turno_com(["é 162, 951, 857, 38"], etapa="contratos", prod=SM, historico=PEDE_CPF)
    assert saida.fatos_depois.get("cpf") == CPF


async def test_cpf_ditado_que_nao_confere_pede_digitado():
    modelo, saida = await turno_com(["é 162, 951, 857, 37"], etapa="contratos", prod=SM, historico=PEDE_CPF)
    assert not saida.fatos_depois.get("cpf") and turno.LINHA_CPF_NAO_CONFERIU in conteudos(modelo)[0]


async def test_cpf_que_nao_confere_de_quem_nao_sabe_ler_pede_de_tres_em_tres():
    historico = [{"autor": "lead", "texto": "não sei ler"}] + PEDE_CPF
    modelo, _ = await turno_com(["é 162, 951, 857, 37"], etapa="contratos", prod=SM, historico=historico)
    assert "de três em três" in conteudos(modelo)[0]
    assert turno.LINHA_CPF_NAO_CONFERIU_SEM_LEITURA in conteudos(modelo)[0]


async def test_cpf_solto_sem_pergunta_e_dois_cpfs_seguem_como_hoje():
    sem_pergunta = [{"autor": "você", "texto": "Qual a sua cidade?"}]
    modelo, saida = await turno_com(["162 951 857 38"], etapa="contratos", prod=SM, historico=sem_pergunta)
    assert saida.fatos_depois.get("cpf") == CPF                                 # o regex de hoje já pegava
    modelo, saida = await turno_com(["162 951 857 37"], etapa="contratos", prod=SM, historico=sem_pergunta)
    assert turno.LINHA_CPF_NAO_CONFERIU not in conteudos(modelo)[0]
    modelo, saida = await turno_com(["o meu é 162.951.857-38 e o dele 529.982.247-25"], etapa="contratos", prod=SM,
                                    historico=PEDE_CPF)
    assert not saida.fatos_depois.get("cpf") and turno.LINHA_CPF_NAO_CONFERIU not in conteudos(modelo)[0]


# ---------------------------------------------------------------- SM A07: contato da titular
def test_cartao_de_contato_com_vcard():
    vcard = "BEGIN:VCARD\nVERSION:3.0\nFN:Ana\nTEL;type=CELL:11 99999-0000\nEND:VCARD"
    corpo = webhook("", tipo="CONTACT", vcard=vcard)
    assert ler_webhook(corpo).texto_extraido == "[O lead enviou um contato: Ana, 11 99999-0000]"
    assert ler_webhook(webhook("", tipo="CONTACT")).texto_extraido == "[O lead enviou um contato.]"
    lista = webhook("", tipo="CONTACT", contacts=[{"name": "Ana", "phone": "+55 11 99999-0000"}])
    assert ler_webhook(lista).texto_extraido == "[O lead enviou um contato: Ana, +55 11 99999-0000]"


async def test_contato_da_titular_vira_evento_sem_pausa():
    _, saida = await turno_com(["[O lead enviou um contato: Ana, 11 99999-0000]"], prod=SM)
    evento = next(e for e in saida.eventos if e["tipo"] == "contato_da_titular")
    assert "11 99999-0000" in evento["descricao"] and saida.estado_lead is None


@pytest.mark.parametrize("fala, trava", [
    ("Vou chamar ela agora!", True), ("Já estou falando com ela também", True), ("Vou mandar mensagem pra ela", True),
    ("Vou chamar uma pessoa da equipe", False), ("Pede pra ela me mandar um oi aqui", False),
])
async def test_guarda_de_prometer_chamar_outro_numero(fala, trava):
    _, saida = await turno_com(["essa é minha filha"], fala + " Ela já tem o bebê?", prod=SM)
    assert ("prometeu_chamar_outro" in codigos(saida)) is trava
    if trava:
        assert saida.estado_lead is None                                        # leve: nunca pausa


def test_regra_de_quem_nao_passa_o_numero_da_titular():
    # Enxuto (29/11): situação fala_por_outro (linha (sistema) quando o lead fala por outra pessoa).
    assert "peça no máximo uma vez e siga com quem fala" in catalogo.REGRAS_DE_SITUACAO["fala_por_outro"]
