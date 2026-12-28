"""12/12 (Elson e Coelho, produção): a IA mandou anúncio + áudio + pergunta; o filtro de mídia tirou o áudio e o de
repetição tirou a pergunta, e o lead recebeu só "Claro, vou mandar um áudio que explica…", sem nada depois."""
from types import SimpleNamespace

from app.cerebro import turno

AUDIO = {"tipo": "midia", "url": "https://x/audio/03-como-funciona-o-bpc-para-a-crianca.ogg", "chave": "a.ogg"}


def _entrada(novas=("Pode sim",), cruzadas=False):
    return SimpleNamespace(novas=list(novas), novas_antes_da_pergunta=cruzadas, historico=[], fatos_sistema={}, midias_roteiro={}, fatos={},
                           obrigatorios_contrato=None, conversa_inteira=[], conversa_cortada=False)


def _rodar(original, final, *, etapa="closer", destino="", novas=("Pode sim",), cruzadas=False):
    saida = turno.Saida()
    fim = turno._sem_anuncio_orfao(_entrada(novas, cruzadas), saida, original, final, destino, etapa, "", False, None, False)
    return fim, [e["tipo"] for e in saida.eventos]


def _t(texto):
    return {"tipo": "texto", "texto": texto}


def test_audio_tirado_leva_o_anuncio_e_a_pergunta_dele_e_vem_o_proximo_passo():
    original = [_t("Claro, vou mandar um áudio que explica direitinho como funciona o BPC para o seu filho."), AUDIO,
                _t("Conseguiu entender como o benefício funciona?")]
    fim, eventos = _rodar(original, [original[0]])
    assert [m["texto"] for m in fim] == ["Posso te explicar como funciona o benefício?"]   # 20/12: o passo do Closer
    assert "anuncio_sem_midia_retirado" in eventos and "pergunta_depois_do_recorte" in eventos


def test_honorarios_anunciados_sem_o_audio():
    original = [_t("Ótimo, Silvana. Agora vou te explicar de forma simples como funcionam os honorários do nosso escritório."),
                {**AUDIO, "url": "https://x/audio/08-honorarios.ogg"}, _t("Ficou claro pra você como funciona a nossa forma de cobrança?")]
    fim, _ = _rodar(original, [original[0]])
    assert not any("vou te explicar" in m["texto"] for m in fim) and fim[-1]["texto"].endswith("?")


def test_claro_vamos_la_sozinho_ganha_o_proximo_passo():
    original = [_t("Claro, vamos lá."), AUDIO, _t("Conseguiu entender como o benefício funciona?")]
    fim, _ = _rodar(original, [original[0]])
    assert fim[-1]["texto"] == "Posso te explicar como funciona o benefício?" and len(fim) == 1


def test_sem_recorte_nada_muda():
    resposta = [_t("Entendi, Emanuel."), _t("Qual a idade do Luiz?")]
    assert _rodar(resposta, list(resposta))[0] == resposta
    com_audio = [_t("Escuta só:"), AUDIO]
    assert _rodar(com_audio, list(com_audio))[0] == com_audio            # a mídia foi: o anúncio fica


def test_excecoes_ficam_como_estao():
    original = [_t("Sinto muito pela sua perda. Fica à vontade: quando quiser seguir, é só me chamar aqui."), AUDIO]
    fim, _ = _rodar(original, [original[0]])
    assert fim == [original[0]]                                           # convite já puxa o lead
    original = [_t("Claro, cuide disso com calma."), _t("Posso seguir?")]
    assert _rodar(original, [original[0]], novas=("depois eu vejo isso",))[0] == [original[0]]   # vai fazer depois
    assert _rodar(original, [original[0]], cruzadas=True)[0] == [original[0]]                    # mensagens cruzadas
    assert _rodar(original, [original[0]], destino="closer")[0] == [original[0]]                 # passagem de papel
    assert _rodar(original, [original[0]], etapa="assinatura")[0] == [original[0]]


def test_anuncio_com_pergunta_junto_fica():
    original = [_t("Então vamos lá: qual a idade dele?"), AUDIO]
    fim, _ = _rodar(original, [original[0]])
    assert fim == [original[0]]
