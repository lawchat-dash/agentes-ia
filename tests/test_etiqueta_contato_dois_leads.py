"""Mesmo contato com dois leads (teste do dono, 12/12, Paloma): na Helena a etiqueta é do contato; um lead não tira a
etiqueta que o outro lead ativo pôs."""
import asyncio

from app.acoes import Executor


class Pool:
    def __init__(self, linhas):
        self.linhas = linhas

    async def fetch(self, sql, *args):
        return self.linhas

    async def fetchval(self, sql, *args):
        return None


class Helena:
    def __init__(self):
        self.chamadas = []

    async def etiquetar(self, contato, etiquetas, remover=False):
        self.chamadas.append(("tirar" if remover else "pôr", list(etiquetas)))


def _executor(linhas):
    ex = object.__new__(Executor)
    ex._pool = Pool(linhas)

    async def contato(_):
        return "c1"
    ex._id_contato = contato
    return ex


OUTRO = [
    {"id_lead": "b", "dados": {"adicionar": ["📞 SDR"], "remover": []}},
    {"id_lead": "b", "dados": {"adicionar": ["🤰 Camila · Salário-Maternidade"], "remover": ["🦺 Camila · Auxílio-Acidente"]}},
    {"id_lead": "b", "dados": {"adicionar": ["🛒 Comercial"], "remover": ["📞 SDR"]}},
    {"id_lead": "b", "dados": {"adicionar": ["📄 Contrato em Elaboração"], "remover": ["🛒 Comercial"]}},
]


def test_nao_tira_a_etiqueta_do_agente_nem_da_etapa_do_outro_lead():
    ex, helena = _executor(OUTRO), Helena()
    r = asyncio.run(ex._etiquetar({"lead": {"id": "a"}, "helena": helena}, {
        "adicionar": ["🛒 Comercial"],
        "remover": ["📞 SDR", "📄 Contrato em Elaboração", "🤰 Camila · Salário-Maternidade"]}))
    assert helena.chamadas == [("tirar", ["📞 SDR"]), ("pôr", ["🛒 Comercial"])]
    assert r["mantidas"] == ["📄 Contrato em Elaboração", "🤰 Camila · Salário-Maternidade"]


def test_sem_outro_lead_tira_como_antes():
    ex, helena = _executor([]), Helena()
    asyncio.run(ex._etiquetar({"lead": {"id": "a"}, "helena": helena}, {"adicionar": ["🛒 Comercial"], "remover": ["📞 SDR"]}))
    assert helena.chamadas == [("tirar", ["📞 SDR"]), ("pôr", ["🛒 Comercial"])]


def test_marido_falou_que_voces_sao_do_presidio_e_desconfianca():
    from app.cerebro.turno import _DESCONFIANCA
    from app.cerebro.turno import normalizar_texto
    assert _DESCONFIANCA.search(normalizar_texto("Quero saber não meu marido falou qui vocês são do presidio"))
    assert not _DESCONFIANCA.search(normalizar_texto("meu marido está preso no presídio de Montes Claros"))
