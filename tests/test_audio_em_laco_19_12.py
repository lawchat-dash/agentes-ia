"""19/12 (lead real): frase longa repetida em laço na transcrição do áudio chegava inteira à IA e à tela."""

from app.midia.extrair import NOTA_FIM_NAO_TRANSCRITO, fala_do_audio

FALA = "Trabalhei nove anos numa empresa, caí, quebrei o cóccix e fiquei com duas hérnias de disco na coluna. "
LACO = "Então, eu não sei o que eu faço. "


def test_frase_longa_em_laco_fica_duas_vezes_e_o_resto_da_fala_continua():
    texto, erro = fala_do_audio(FALA + LACO * 30 + "Sim, sim. Como eu disse, só vocês que são advogados que sabem.")
    assert erro is None and texto.count("não sei") == 2
    assert texto.startswith(FALA.strip()) and texto.endswith("só vocês que são advogados que sabem.")


def test_laco_maior_que_a_fala_nao_joga_a_fala_fora():
    texto, erro = fala_do_audio(FALA + LACO * 60)
    assert erro is None and FALA.strip() in texto and texto.endswith(NOTA_FIM_NAO_TRANSCRITO)


def test_so_laco_continua_como_audio_nao_ouvido():
    assert fala_do_audio(LACO * 20) == ("", "transcricao_em_laco")


def test_fala_normal_com_frase_dita_duas_ou_tres_vezes_nao_muda():
    texto = FALA + LACO * 3 + "Foi isso."
    assert fala_do_audio(texto) == (texto, None)
