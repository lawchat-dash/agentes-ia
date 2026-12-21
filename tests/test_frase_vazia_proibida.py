"""Ordens do dono de 20/12: a frase vazia saiu do motor de vez, e falta de documento não desqualifica."""
from pathlib import Path

from app.cerebro import catalogo, turno
from app.cerebro.turno import normalizar_texto

PROIBIDAS = ("mais alguma coisa sobre o seu caso que", "mais alguma coisa que voce queira")


def test_nenhum_texto_do_motor_manda_a_frase_vazia():
    for arquivo in (*Path("app/cerebro").glob("*.py"), *Path("app/followup").glob("*.py")):
        for n, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), 1):
            if linha.lstrip().startswith("#") or "re.compile" in linha:
                continue
            valor = linha.split("=", 1)[-1].strip()
            if valor.startswith(('"', "'")) and "#" not in linha.split(valor)[0]:
                assert not any(p in normalizar_texto(valor.split("#")[0]) for p in PROIBIDAS), f"{arquivo}:{n}"
    for texto in (turno.TEXTO_SEM_O_BARRADO, turno.TEXTO_DE_SEGUIR):
        assert not any(p in normalizar_texto(texto) for p in PROIBIDAS)


def test_sem_documento_nao_desqualifica_nem_em_acidente_antigo():
    for ano in ("1990", "2000", "2024"):                              # Cláudio 977d3b94
        for config in ({}, {"desqualifica_sem_documento_medico": True}):       # a opção antiga não faz mais nada
            config = {**config, "catalogo": {"slug": "auxilio_acidente"}}
            assert catalogo.motivo_de_desqualificar(config, {"acidente_ano": ano, "documento_medico": "nao"}) is None


def _acha(fala):
    texto = normalizar_texto(fala)
    return {c for c, p in turno._SITUACOES if p.search(texto)}


def test_beneficio_que_ja_recebe_e_empresa_no_nome():
    for fala in ("não tem perigo eu perder esse benefício que eu estou ganhando?", "E eu tô ganhando por mês, uns 700 reais",
                 "já recebo um benefício do INSS"):
        assert "ja_recebe_algo" in _acha(fala), fala
    for fala in ("quanto eu vou receber por mês?", "recebi auxílio-doença por 3 meses", "quero receber o benefício",
                 "não recebo nada", "recebo salário normal"):
        assert "ja_recebe_algo" not in _acha(fala), fala
    assert "empresa_no_nome" in _acha("ele tinha uma empresa que o meu cunhado botou o nome dele, aí tinha essa empresa no nome dele")
    assert "empresa_no_nome" not in _acha("a empresa não me pagou os 15 dias")
