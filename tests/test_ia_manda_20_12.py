"""Regra do dono (20/12): "a IA manda no final, o motor é só um auxílio". O que o motor pode decidir por cima da IA está em
app/cerebro/comando.py (DURO). Aqui: (1) o turno.py não mexe na resposta nem no destino depois da IA por um código fora da
lista; (2) conselho vai uma vez e a resposta seguinte sai como está; (3) o que é duro continua segurando."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app import conhecimento
from app.cerebro import comando, turno
from app.modelo import ModeloFalso
from tests.test_qualifica_14_12 import entrada, extrai, resposta, textos, tipos
from tests.test_qualifica_14_12 import produto

FONTE = Path(turno.__file__).read_text(encoding="utf-8")
LISTADOS = set(comando.DURO) | set(comando.MECANICA)
FATOS = {"acidente_ano": 2023, "auxilio_doenca": "nao", "sequela": "sim", "vinculo_na_data": "clt",
         "documento_medico": "sim", "tem_advogado_no_caso": "nao"}


# ------------------------------------------------------------------ 1. trava nova não nasce dura sem estar na lista
def _funcoes(arvore: ast.Module) -> dict[str, ast.AST]:
    return {n.name: n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _eventos(no: ast.AST) -> set[str]:
    return {str(x.value) for c in ast.walk(no) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_evento" and c.args
            for x in ast.walk(c.args[0]) if isinstance(x, ast.Constant)}


def _chamadas(no: ast.AST) -> set[str]:
    nomes = {getattr(c.func, "id", "") or getattr(c.func, "attr", "") for c in ast.walk(no) if isinstance(c, ast.Call)}
    return {n for n in nomes if n}


def _consultas_ao_comando(teste: ast.AST) -> bool:
    """A condição só vale para o que está na lista: `comando.duro("x")`, `"x" in persistentes` ou um código listado."""
    if any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "duro" for c in ast.walk(teste)):
        return True
    if any(isinstance(c, ast.Constant) and c.value in LISTADOS for c in ast.walk(teste)):
        return True                              # a condição cita um código da lista: do_lead.get("outro_produto")
    return any(isinstance(c, ast.Name) and c.id == "persistentes" for c in ast.walk(teste))


def _alvos(no: ast.AST) -> set[str]:
    alvos = no.targets if isinstance(no, ast.Assign) else []
    planos = [e for a in alvos for e in (a.elts if isinstance(a, ast.Tuple) else [a])]
    return {"destino" if getattr(a, "id", "") == "destino" else "mensagens" for a in planos
            if getattr(a, "id", "") in ("mensagens", "destino") or (
                isinstance(a, ast.Attribute) and a.attr == "mensagens" and getattr(a.value, "id", "") == "saida")}


def interferencias_fora_da_lista(fonte: str) -> list[str]:
    """Trechos de _turno_catalogo que, depois da escolha da resposta da IA, mudam `mensagens` ou `destino` sem um código de
    comando.DURO ou comando.MECANICA (no evento gravado, na função chamada ou na condição)."""
    arvore = ast.parse(fonte)
    funcoes = _funcoes(arvore)
    corpo = funcoes["_turno_catalogo"].body
    inicio = next(i for i, n in enumerate(corpo) if isinstance(n, ast.Assign) and "escolhida.mensagens" in ast.unparse(n))
    fora: list[str] = []

    def listado(no: ast.AST) -> bool:
        if _eventos(no) & LISTADOS:
            return True
        return any(n in LISTADOS or (n in funcoes and _eventos(funcoes[n]) & LISTADOS) for n in _chamadas(no))

    def visitar(nos: list[ast.AST], liberado: bool) -> None:
        for no in nos:
            if isinstance(no, ast.Assign) and _alvos(no):
                if not liberado and not listado(no):
                    fora.append(f"{no.lineno}: {ast.unparse(no)[:140]}")
            elif isinstance(no, ast.If):
                # O evento do próprio bloco (sem contar os de dentro de outros ifs) diz que interferência é essa.
                proprios = [n for n in no.body if not isinstance(n, (ast.If, ast.For))]
                daqui = liberado or _consultas_ao_comando(no.test) or any(_eventos(n) & LISTADOS for n in proprios)
                visitar(no.body, daqui)
                visitar(no.orelse, liberado or (daqui and not (no.orelse and isinstance(no.orelse[0], ast.If))))
            elif isinstance(no, (ast.For, ast.With)):
                visitar(no.body, liberado)

    visitar(corpo[inicio + 1:], False)
    return fora


def test_so_muda_a_resposta_da_ia_o_que_esta_na_lista():
    fora = interferencias_fora_da_lista(FONTE)
    assert not fora, ("O motor passou a mandar na IA por um código que não está em app/cerebro/comando.py. Trava nova nasce "
                      "CONSELHO; só vira dura por decisão do dono, com o motivo na lista DURO:\n" + "\n".join(fora))


@pytest.mark.parametrize("nova", [
    '    if destino == "closer" and _nova_trava(entrada):\n        destino = ""\n'
    '        saida.eventos.append(_evento("trava_inventada", "aviso", "lawchat", "x"))\n',
    '    if destino == "closer" and "trava_inventada" in insistiu:\n        mensagens = mensagens + [PERGUNTA]\n',
    "    mensagens = _corta_mais_uma_frase(mensagens)\n"])
def test_trava_nova_dura_sem_estar_na_lista_e_pega(nova):
    marca = "    insistiu = {g.codigo for g in escolhida.guardas}\n"
    assert FONTE.count(marca) == 1
    assert len(interferencias_fora_da_lista(FONTE.replace(marca, marca + nova))) == 1


def test_guarda_com_pausa_esta_na_lista():
    """`dura=True` passa a conversa para a equipe se a IA insistir: também precisa estar em DURO."""
    for trecho in re.findall(r'_Guarda\(\s*"(\w+)"(?:(?!_Guarda\().){0,900}?dura=True', FONTE, re.S):
        assert comando.duro(trecho), trecho


def test_as_listas_nao_se_misturam_e_tem_motivo():
    assert not set(comando.DURO) & set(comando.MECANICA)
    assert all(m.strip() for m in (*comando.DURO.values(), *comando.MECANICA.values()))
    assert "duas_perguntas" not in comando.DURO and "pergunta_pela_terceira_vez" not in comando.DURO
    assert comando.so_as_duras(["duas_perguntas", "advogado_com_contrato"]) == {"advogado_com_contrato"}


# ------------------------------------------------------------------ 2. conselho: uma vez, e sai como a IA decidiu
async def _turno(respostas, novas, *, fatos=None, historico=None, **kw):
    modelo = ModeloFalso({"extrator": extrai(), "etapa": respostas})
    saida = await turno.processar(modelo, entrada(novas, fatos=fatos or {}, historico=historico or [
        {"autor": "lead", "texto": "Sofri um acidente"}, {"autor": "você", "texto": "Como foi o seu acidente?"}], **kw))
    return saida, modelo


async def test_duas_perguntas_avisa_uma_vez_e_sai_como_a_ia_escreveu():
    r = resposta("Sinto muito pela queda.", "Você ficou com alguma sequela? Você tem laudo?")
    saida, modelo = await _turno([r, r], ["Caí da moto"])
    assert "duas_perguntas" in {g["codigo"] for g in saida.reprovacoes[0]} and len(saida.reprovacoes) == 2
    assert " ".join(textos(saida)) == "Sinto muito pela queda. Você ficou com alguma sequela? Você tem laudo?"


async def test_por_quanto_tempo_recebeu_nao_e_pergunta_repetida():
    """172785a7, dac3e249 e 207131f8: o roteiro manda perguntar por quanto tempo; a trava barrava e trocava a pergunta."""
    saida, _ = await _turno([resposta("Por quanto tempo você recebeu o auxílio-doença?")], ["Sim"], fatos={
        "auxilio_doenca": "sim"}, historico=[{"autor": "você", "texto": "Você recebeu auxílio-doença na época do acidente?"}])
    assert textos(saida) == ["Por quanto tempo você recebeu o auxílio-doença?"]
    assert not any(g["codigo"] == "pergunta_de_dado_informado" for r in saida.reprovacoes for g in r)
    assert turno._pergunta_de_dado_informado(["Você recebeu auxílio-doença na época?"], {"auxilio_doenca": "sim"})


# ------------------------------------------------------------------ 3. o duro continua
@pytest.mark.parametrize("fatos, evento", [
    ({k: v for k, v in FATOS.items() if k != "tem_advogado_no_caso"}, "closer_adiado_falta_pergunta"),
    ({**FATOS, "aposentado": "sim"}, "closer_barrado_motivo_de_desqualificar"),
    ({k: v for k, v in {**FATOS, "acidente_ano": 1998}.items() if k != "documento_medico"}, "closer_barrado_sem_documento"),
    ({k: v for k, v in FATOS.items() if k != "acidente_ano"}, "closer_adiado_sem_ano"),
    ({**FATOS, "vinculo_na_data": "desempregado"}, "closer_sem_periodo_de_graca_evitado")])
async def test_regra_do_dono_segura_mesmo_com_a_ia_insistindo(fatos, evento):
    passa = resposta("Maravilha! Nós podemos te ajudar no seu caso.", transferir="closer")
    saida, _ = await _turno([passa, passa], ["certo então"], fatos=fatos)
    assert saida.etapa_depois == "sdr" and evento in tipos(saida)
    assert "podemos te ajudar" not in " ".join(textos(saida)) and "?" in " ".join(textos(saida))


async def test_contrato_espera_a_resposta_do_aceite():
    r = resposta("Podemos iniciar a coleta dos seus dados?", transferir="contratos")
    e = entrada(["entendi"], etapa="closer", fatos=FATOS, historico=[
        {"autor": "você", "texto": "Os honorários são 30% dos atrasados e 4 parcelas. Ficou claro?"}])
    saida = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": [r, r]}), e)
    assert saida.etapa_depois == "closer"


async def test_resposta_vazia_ganha_o_proximo_passo_e_resposta_com_conteudo_nao():
    saida, _ = await _turno([resposta("Certo.")] * 2, ["Foi em 2023"], fatos={"acidente_ano": 2023})
    assert "?" in textos(saida)[-1]
    saida, _ = await _turno([resposta("Sinto muito pelo que você passou.")] * 2, ["Foi em 2023"], fatos={"acidente_ano": 2023})
    assert textos(saida) == ["Sinto muito pelo que você passou."]


async def test_resposta_inteira_identica_a_pergunta_ja_respondida_e_laco():
    pergunta = "Você recebeu auxílio-doença na época do acidente?"
    saida, _ = await _turno([resposta(pergunta)] * 2, ["Não, nunca"], fatos={**FATOS, "sequela": ""}, historico=[
        {"autor": "lead", "texto": "caí da moto"}, {"autor": "você", "texto": pergunta}])
    assert pergunta not in textos(saida) and "resposta_identica_trocada" in tipos(saida)


async def test_conselho_junto_nao_solta_a_pergunta_do_advogado():
    """Revisão de 20/12: com servidor_sem_regime (conselho) na mesma resposta, a trava do advogado nem era conferida."""
    passa = resposta("Maravilha! Nós podemos te ajudar no seu caso.", transferir="closer")
    fatos = {k: v for k, v in FATOS.items() if k != "tem_advogado_no_caso"}
    saida, _ = await _turno([passa, passa], ["certo então"], fatos={**fatos, turno.MARCA_SERVIDOR_SEM_REGIME: True})
    assert "servidor_sem_regime" in {g["codigo"] for g in saida.reprovacoes[0]}
    assert saida.etapa_depois == "sdr" and "advogad" in " ".join(textos(saida))


async def test_quem_nao_entendeu_a_cobranca_nao_vai_para_o_contrato():
    """09/12 (lead real): "Ficou claro...?" -> "Não" e a IA seguiu para o contrato. Não é aceite: segura."""
    r = resposta("Certo! Vamos seguir para a coleta dos seus dados.", transferir="contratos")
    e = entrada(["Não entendi"], etapa="closer", fatos=FATOS, historico=[
        {"autor": "você", "texto": "Os honorários são 30% dos atrasados e 4 parcelas. Ficou claro como funciona a nossa cobrança?"}])
    saida = await turno.processar(ModeloFalso({"extrator": extrai(), "etapa": [r, r]}), e)
    assert saida.etapa_depois == "closer" and textos(saida)


def test_codigo_nao_aparece_duas_vezes_na_lista():
    codigos = re.findall(r'^    "(\w+)":', Path(comando.__file__).read_text(encoding="utf-8"), re.M)
    assert len(codigos) == len(set(codigos))


# ------------------------------------------------------------------ 4. base de conhecimento e "como dou entrada?"
def test_sem_resposta_na_base_nao_promete_retorno():
    assert "vai confirmar com a equipe" not in conhecimento.REGRA_FONTES.replace(
        "nem dizer que vai confirmar com a equipe", "")
    bloco = conhecimento.montar_bloco_fixo([conhecimento.Trecho("doc", "texto")])
    assert "confirmar com a equipe" not in bloco and "sem prometer retorno" in bloco


def test_pergunta_completa_do_lead_vai_sozinha_para_a_busca():
    ultima = "Você já tem advogado cuidando desse pedido?"
    assert conhecimento.montar_consulta(["tem problema por ser de outra cidade?"], ultima) == "tem problema por ser de outra cidade?"
    assert conhecimento.montar_consulta(["e quanto custa?"], ultima).startswith(ultima)     # incompleta: leva o assunto
    assert conhecimento.montar_consulta(["não tenho"], ultima).startswith(ultima)


@pytest.mark.parametrize("fala, vale", [
    ("Entendi e agora como dou entrada", True), ("Entendi como faço para da entrada", True),
    ("que providência que eu tenho que tomar para me dar uma entrada nesse auxílio aí", True),
    ("Blz, mas pode dar entrada", True), ("O que eu preciso fazer pra conseguir", True),
    ("eu não queria dar entrada nesse benefício", False), ("a doutora só vai poder dar entrada depois dos exames", False),
    ("dei entrada em 2019", False), ("caí na entrada do prédio", False)])
def test_como_dar_entrada_e_respondido_de_frente(fala, vale):
    linhas = " ".join(turno._linhas_de_situacao(entrada([fala]), produto(), "closer"))
    assert ("quem dá entrada no INSS é o escritório" in linhas) is vale
