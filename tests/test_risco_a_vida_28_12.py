"""28/12 (dono): ameaça antiga de outra pessoa não é o lead falando em tirar a própria vida. Na dúvida, o alerta continua."""
import pytest

from app.cerebro import turno


@pytest.mark.parametrize("fala", [
    "Fui assaltado há muitos anos. Se eu fosse na delegacia, eles iam até o fim do mundo para me matar.",
    "Os bandidos tentaram me matar e atiraram no meu carro", "Me ameaçaram de me matar se eu contasse",
    "O ladrão quis me matar", "Meu ex tentou me matar em 2010"])
def test_ameaca_de_outra_pessoa_no_passado_nao_e_risco(fala):
    assert not turno._risco_a_vida([fala])


@pytest.mark.parametrize("fala", [
    "Quero me matar", "Já tentei me matar", "Eles me mandaram embora e eu pensei em me matar", "Eu queria me matar",
    "Eles iam me ajudar, mas tenho vontade de me matar", "Os bandidos tentaram me matar e hoje eu quero me matar",
    "Eles iam me matar e hoje não quero mais viver", "Ouço vozes que queriam me matar", "Ele me largou e eu tentei me matar",
    "Tentaram me ajudar. Vou me matar", "Meu ex quer me matar", "Ele foi embora e queria me matar"])
def test_risco_de_verdade_continua_com_alerta(fala):
    assert turno._risco_a_vida([fala])
