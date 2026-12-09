"""Lições das conversas reais do Auxílio (09/12)."""
from __future__ import annotations

from app.cerebro import turno


def _e(novas, ultima):
    return turno.Entrada(escritorio="e", agente="Laura", etapa="sdr", novas=list(novas),
                         historico=[{"autor": "você", "texto": ultima}, ])


def test_profissao_curta_e_resposta():
    for fala in ("Bancário", "Rodoviário / Cobrador de ônibus", "Só remédios"):
        pergunta = "Você tem algum gasto fixo com o tratamento?" if "remédio" in fala else \
            "E qual era a sua profissão na época do acidente?"
        palavras = turno.normalizar_texto(fala).split()
        assert turno._responde_pergunta_aberta(_e([fala], pergunta), palavras), fala
    assert not turno._responde_pergunta_aberta(_e(["asdfg"], "Qual era a sua profissão?"), ["asdfg"])
    assert not turno._responde_pergunta_aberta(_e(["Prami"], "Você recebe benefício?"), ["prami"])


def test_pergunta_de_lugar_nao_e_golpe():
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica o escritório de vc?"))
    assert turno._so_pergunta_de_lugar(turno.normalizar_texto("Vcs são de onde"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("Onde fica? Tenho medo de golpe"))
    assert not turno._so_pergunta_de_lugar(turno.normalizar_texto("isso é verdade mesmo?"))


def test_reserva_nunca_pergunta_aposentadoria():
    from types import SimpleNamespace
    produto = SimpleNamespace(config={"familia": "auxilio_acidente"}, beneficio="auxilio_acidente")
    fatos = {"acidente_ano": 2018, "auxilio_doenca": "nao", "sequela": "sim", "vinculo_na_data": "clt"}
    pergunta = turno._proxima_pergunta_do_sdr(produto, "sdr", fatos) or ""
    assert "aposent" not in pergunta.lower()


def test_so_depois_que_acabar():
    ruins = ["Exatamente, Francisco. Você só pode pedir o auxílio-acidente depois que seu auxílio por incapacidade acabar, em maio.",
             "Você só pode iniciar o pedido do auxílio-acidente após o término do seu auxílio por incapacidade, que termina em maio.",
             "Francisco, enquanto você estiver recebendo auxílio-doença, não é possível pedir o auxílio-acidente."]
    for t in ruins:
        assert turno._so_depois_que_acabar([t]), t
    bom = ("O auxílio-acidente começa quando o auxílio-doença acabar, mas só pode dar entrada depois que ele terminar: "
           "assinando agora, a equipe já deixa tudo pronto e dá entrada na hora certa.")
    assert not turno._so_depois_que_acabar([bom])
    assert not turno._so_depois_que_acabar(["Você estava registrado com carteira assinada?"])


def test_advogado_inventado_no_encerramento():
    from types import SimpleNamespace
    textos = ["Entendi! Vi aqui que o seu caso já está sendo acompanhado por outro advogado.",
              "Por uma questão de ética profissional, não posso analisar o processo enquanto houver uma representação ativa."]
    hist = [{"autor": "lead", "texto": "Estava desempregado e agora estou de novo."},
            {"autor": "você", "texto": "Pelo que você me contou... me avisa se algo mudou."}]
    entrada = turno.Entrada(escritorio="e", agente="Graziele", etapa="desqualificado", novas=["Tudo certo"], historico=hist)
    saida = SimpleNamespace(fatos_depois={})                                   # nunca perguntado sobre advogado
    assert turno._advogado_negado(saida, "", "desqualificado", textos, entrada)
    com_advogado = turno.Entrada(escritorio="e", agente="Graziele", etapa="desqualificado",
                                 novas=["tenho um advogado que cuida disso"], historico=[])
    assert not turno._advogado_negado(saida, "", "desqualificado", textos, com_advogado)
    assert not turno._advogado_negado(SimpleNamespace(fatos_depois={"tem_advogado_no_caso": "sim"}), "",
                                      "desqualificado", textos, entrada)
