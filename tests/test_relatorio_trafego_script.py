"""scripts/relatorio_trafego.py: o que o Claude recebe para analisar e o que ele consegue gravar (dono, 27/12)."""

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "scripts"))

import relatorio_trafego as rt  # noqa: E402
from app.relatorio_pdf.trafego import regras  # noqa: E402
from tests.test_relatorio_trafego import montar, semana  # noqa: E402

ID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "PASTA", tmp_path)
    d = montar(semana())
    p = tmp_path / ID
    rt.escrever(p / "dados.json", d)
    rt.escrever(p / "analise.json", regras.analisar(d))
    rt.escrever(p / "relatorio.json", {"id": ID, "escritorio": "Teste", "de": d["de"], "ate": d["ate"], "versao": 1})
    rt.escrever(p / "imagens.json", {})
    return p


def test_conversa_sai_sem_dado_de_pessoa():
    t = rt.sem_pessoa("Sou Maria Silva, CPF 111.222.333-44, moro na Rua das Flores 12, centro. Tel (31) 98888-7777, m@x.com, acidente em 12/03/2024", ["Maria", "Silva"])
    for dado in ("Maria", "Silva", "111", "Flores", "98888", "m@x.com"):
        assert dado not in t
    assert "acidente em 12/03/2024" in t


def test_numeros_em_texto_tem_todos_os_criativos_e_marca_os_que_tem_cartao(pasta):
    d = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    t = rt.em_texto({"dados": d})
    for c in d["criativos"]:
        assert f"`{c['chave']}`" in t
    assert t.count("### * ") == len(rt.TIPOS["trafego"].tela(d)["criativos"])


def test_confere_e_nao_aceita_numero_confirmado_pelo_claude(pasta, capsys):
    assert rt.conferir(ID), capsys.readouterr().out
    a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
    a["resumo"]["funcionou"] = "Foram 987 contratos na semana."
    rt.escrever(pasta / "analise.json", a)
    assert not rt.conferir(ID)
    problema = next(x for x in capsys.readouterr().out.splitlines() if "resumo.funcionou" in x).split("CORRIGIR")[1].strip()
    rt.escrever(pasta / "analise.json", a | {"confirmado": [problema]})
    assert not rt.conferir(ID)


def test_leitura_de_criativo_precisa_existir_nos_dados(pasta):
    d = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    chave = d["criativos"][0]["chave"]
    rt.escrever(pasta / "leituras.json", {chave: {"resumo": "Homem numa moto.", "outra_coisa": 1}})
    assert rt._leituras(pasta, d) == {chave: {"resumo": "Homem numa moto."}}
    rt.escrever(pasta / "leituras.json", {"naoexiste": {"resumo": "x"}})
    with pytest.raises(SystemExit):
        rt._leituras(pasta, d)


def test_a_skill_esta_no_repositorio_e_a_aba_chama_por_ela():
    skill = RAIZ / ".claude" / "skills" / "relatorio-trafego"
    texto = (skill / "SKILL.md").read_text(encoding="utf-8")
    for base in re.findall(r"`(?:conhecimento/)?(\w[\w-]*\.md)`", texto):
        assert base == "numeros.md" or (skill / "conhecimento" / base).exists(), base
    aba = (RAIZ / "painel" / "src" / "telas" / "AdminRelatoriosPdf.tsx").read_text(encoding="utf-8")
    assert ".claude/skills/relatorio-trafego/SKILL.md" in aba
    assert 'codigo: "trafego"' in (RAIZ / "painel" / "src" / "telas" / "AdminConfiguracoes.tsx").read_text(encoding="utf-8")


def test_esperar_so_volta_quando_o_servidor_terminou(monkeypatch, capsys):
    """Dono, 28/12: o comando é copiado na hora do pedido, com os números ainda sendo calculados."""
    um = {"id": "a", "tipo": "trafego", "escritorio": "Conta", "de": "2026-12-19", "ate": "2026-12-25", "erro": None}
    vezes = iter([[um | {"situacao": "na_fila"}], [um | {"situacao": "gerando"}], [um | {"situacao": "aguardando_analise"}]])

    class Con:
        async def close(self): pass

    async def conectar(): return Con()
    async def listar(_con): return next(vezes)
    monkeypatch.setattr(rt, "conectar", conectar)
    monkeypatch.setattr(rt.banco, "listar", listar)
    asyncio.run(rt.esperar(None, passo=0))
    assert "Conta" in capsys.readouterr().out and next(vezes, None) is None


def test_colunas_da_conversa_existem_na_tabela_de_verdade():
    """28/12: a 1ª análise real parou porque a consulta pedia uma coluna que a tabela não tem."""
    raiz = Path(__file__).resolve().parent.parent
    consulta = re.search(r"from \(select ([\w, ]+) from agentesia_mensagens", (raiz / "scripts/relatorio_trafego.py").read_text(encoding="utf-8")).group(1)
    tabela = (raiz / "db/migracoes/001_agentesia_nucleo.sql").read_text(encoding="utf-8").split("create table public.agentesia_mensagens (")[1].split("\n);")[0]
    assert set(consulta.split(", ")) <= set(re.findall(r"^  (\w+)", tabela, re.M))
