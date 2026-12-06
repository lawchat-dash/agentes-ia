"""Etiqueta do agente (ideia do dono, 06/12): na 1ª resposta da IA ao lead, o contato ganha "🦺 Júlia ·
Auxílio-Acidente" e perde a etiqueta de outro agente do escritório (troca de produto no mesmo número)."""
from types import SimpleNamespace

from app import automacoes
from app.pipeline import Atendimento


def test_nome_da_etiqueta_pelo_produto():
    assert automacoes.etiqueta_do_agente("Júlia", {"catalogo": {"slug": "auxilio-acidente-v2"}}) == "🦺 Júlia · Auxílio-Acidente"
    assert automacoes.etiqueta_do_agente("Laura", {"catalogo": {"slug": "bpc-loas-autismo-v2"}}) == "🧩 Laura · BPC Autismo"
    assert automacoes.etiqueta_do_agente("Sofia", {"catalogo": {"slug": "salario-maternidade-v2"}}).startswith("🤰 Sofia")
    assert "🤖" not in automacoes.etiqueta_do_agente("Ana", {})


class _Repo:
    def __init__(self, agentes):
        self.agentes, self.acoes = agentes, []

    async def agentes_ativos_do_escritorio(self, _id):
        return self.agentes

    async def config_crm(self, _id):
        return {}

    async def enfileirar_acoes(self, **kw):
        self.acoes += kw["acoes"]


async def _rodar(config_escritorio=None, sessao="s1", crm=True):
    at = Atendimento.__new__(Atendimento)
    at.repo = _Repo([{"id": "A1", "nome": "Júlia", "config": {"catalogo": {"slug": "auxilio-acidente-v2"}}},
                     {"id": "A2", "nome": "Laura", "config": {"catalogo": {"slug": "bpc-loas-autismo-v2"}}}])
    escritorio = SimpleNamespace(id="E1", config=config_escritorio or {})
    agente = SimpleNamespace(id="A1", nome="Júlia", config={"catalogo": {"slug": "auxilio-acidente-v2"},
                                                            "funcoes": {"crm": crm}})
    await at._etiqueta_do_agente(escritorio, agente, SimpleNamespace(id="L1", id_sessao_helena=sessao))
    return at.repo.acoes


async def test_poe_a_do_agente_e_tira_a_do_outro():
    acoes = await _rodar()
    assert len(acoes) == 1 and acoes[0]["tipo"] == "etiquetar"
    assert acoes[0]["dados"] == {"adicionar": ["🦺 Júlia · Auxílio-Acidente"], "remover": ["🧩 Laura · BPC Autismo"]}


async def test_desligado_no_escritorio_ou_sem_atendimento_nao_etiqueta():
    assert await _rodar({"etiqueta_por_agente": False}) == []
    assert await _rodar(sessao=None) == []
    assert await _rodar(crm=False) == []            # sem o CRM no agente, como as etiquetas das etapas
