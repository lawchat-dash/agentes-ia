"""Varredura das respostas curtas contra TODAS as perguntas reais dos roteiros publicados (pedido do dono, 29/11).

O erro que não pode voltar: "Oi! Sou a Bia, assessora da Sousa & Costa Advogados. [...] Você está grávida?" + "Sim"
virava também tem_advogado_no_caso=sim (o "Advogados" do nome do escritório lido como assunto) e a IA respondeu
"Entendi que você já tem um advogado".

As perguntas vêm do catálogo em produção (tests/perguntas_dos_roteiros.json, só as frases com "?" dos prompts
dos produtos publicados; {{campos}} trocados pelo nome de um escritório). Para cada pergunta, cada nome de escritório,
cada jeito de a IA se apresentar e cada resposta curta, o motor precisa:
  1. ligar a resposta ao MESMO fato que ligaria à pergunta sozinha (a apresentação e o nome não mudam nada);
  2. aceitar ou barrar cada fato que desqualifica igual ao que faria com a pergunta sozinha;
  3. nunca tirar "tem advogado no caso" de uma pergunta que não fala de advogado.
Para atualizar as perguntas, rode o leitor do catálogo (só leitura) e regrave o JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cerebro import resposta_curta
from app.cerebro.extrator import normalizar

PERGUNTAS: dict[str, list[str]] = json.loads(
    (Path(__file__).parent / "perguntas_dos_roteiros.json").read_text(encoding="utf-8"))
ESCRITORIOS = ("Sousa & Costa Advogados", "Silva Advogados Associados", "Mendes e Rocha Advocacia",
               "SOUSA ADVOGADOS", "Duarte de Oliveira Advogados")
RESPOSTAS = ("Sim", "Não", "não sei", "sim sim", "Não, senhora")
ACEITAS = {regra.chave for regra in resposta_curta.REGRAS}
TRAVADAS = tuple(resposta_curta.ASSUNTO)


def _apresentacoes(nome: str, pergunta: str) -> list[list[dict[str, str]]]:
    """Jeitos de a IA chegar na pergunta com o nome do escritório no meio (um balão ou dois)."""
    return [
        [{"autor": "ia", "texto": f"Oi! Sou a Bia, assessora da {nome}.\nPara iniciarmos seu atendimento, preciso "
                                  f"fazer algumas perguntinhas.\n{pergunta}"}],
        [{"autor": "ia", "texto": f"Aqui na {nome} a gente cuida do seu caso. {pergunta}"}],
        [{"autor": "ia", "texto": f"Olá! Me chamo Bia, da equipe {nome}."}, {"autor": "ia", "texto": pergunta}],
        [{"autor": "ia", "texto": f"{pergunta} ({nome})"}],
    ]


def _resolvidos(historico: list[dict[str, str]], resposta: str) -> list[tuple[str, object]]:
    return [(r.chave, r.valor) for r in resposta_curta.resolver(historico, [resposta], ACEITAS, normalizar)]


def _travas(historico: list[dict[str, str]], resposta: str) -> dict[str, bool]:
    return {chave: resposta_curta.fora_do_assunto(chave, resposta, historico, [resposta], normalizar) for chave in TRAVADAS}


def test_as_perguntas_dos_roteiros_estao_carregadas():
    assert len(PERGUNTAS) >= 5 and sum(len(v) for v in PERGUNTAS.values()) >= 150
    assert any("grávida" in p for p in PERGUNTAS["Salário-Maternidade · v2 (novo)"])


@pytest.mark.parametrize("produto", sorted(PERGUNTAS))
def test_nome_do_escritorio_e_apresentacao_nao_mudam_a_resposta_curta(produto):
    erros: list[str] = []
    for pergunta in PERGUNTAS[produto]:
        sozinha = [{"autor": "ia", "texto": pergunta}]
        sem_nome = normalizar(resposta_curta.sem_nome_de_escritorio(pergunta))
        for resposta in RESPOSTAS:
            esperado, travas = _resolvidos(sozinha, resposta), _travas(sozinha, resposta)
            for nome in ESCRITORIOS:
                for historico in _apresentacoes(nome, pergunta):
                    obtido = _resolvidos(historico, resposta)
                    if obtido != esperado:
                        erros.append(f"{pergunta!r} + {resposta!r} ({nome}): {obtido} em vez de {esperado}")
                    if (diferentes := {c for c, v in _travas(historico, resposta).items() if v != travas[c]}):
                        erros.append(f"{pergunta!r} + {resposta!r} ({nome}): trava diferente em {sorted(diferentes)}")
                    if "advogad" not in sem_nome:
                        if any(chave == "tem_advogado_no_caso" for chave, _ in obtido):
                            erros.append(f"{pergunta!r} + {resposta!r} ({nome}): virou tem_advogado_no_caso")
                        if not resposta_curta.fora_do_assunto("tem_advogado_no_caso", resposta, historico, [resposta],
                                                              normalizar):
                            erros.append(f"{pergunta!r} + {resposta!r} ({nome}): aceitaria tem_advogado_no_caso")
    assert not erros, f"{len(erros)} erro(s):\n" + "\n".join(erros[:40])


def test_pergunta_de_verdade_sobre_advogado_continua_valendo():
    """A varredura não pode ter desligado o assunto: a pergunta do advogado, com o nome do escritório junto, vale."""
    for nome in ESCRITORIOS:
        for pergunta in ("Hoje algum advogado já está cuidando desse pedido?", "Você já tem advogado no seu caso?"):
            for historico in _apresentacoes(nome, pergunta):
                assert _resolvidos(historico, "Sim") == [("tem_advogado_no_caso", "sim")], (nome, pergunta)
                assert not resposta_curta.fora_do_assunto("tem_advogado_no_caso", "Sim", historico, ["Sim"], normalizar)
