"""11/12 (dono, migração do Gasparotto): lead trazido do fluxo antigo que volta a conversar passa pela entrada do lead
novo na 1ª resposta desta IA em produção: etiqueta e coluna da etapa em que está, etiqueta do agente e a equipe da IA.
Sem nota nem aviso de "entrou na etapa" (ele já estava nela) e uma vez só por lead."""
from types import SimpleNamespace

from app.pipeline import Atendimento

CONFIG = {"catalogo": {"slug": "auxilio-acidente-v2"}, "funcoes": {"crm": True, "avisos": True},
          "automacoes": {"etapa:closer": {"coluna_crm": "COL-CLOSER", "adicionar_etiquetas": ["🛒 Comercial"],
                                          "remover_etiquetas": ["📞 SDR"], "nota": "Lead entrou no Closer"}}}


class _Repo:
    def __init__(self, importado: bool):
        self.importado, self.acoes = importado, []

    async def importado_sem_resposta_da_ia(self, _id_lead, _id_turno):
        return self.importado

    async def config_crm(self, _id):
        return {"id_painel": "PAINEL"}

    async def eventos_com_aviso(self, _id):
        return {"etapa:closer"}

    async def agentes_ativos_do_escritorio(self, _id):
        return []

    async def enfileirar_acoes(self, **kw):
        self.acoes += kw["acoes"]


async def _rodar(importado=True, modo="producao", etapa_antes="closer", situacao="respondido", sessao="S1"):
    at = Atendimento.__new__(Atendimento)
    at.repo = _Repo(importado)
    escritorio = SimpleNamespace(id="E1", config={})
    agente = SimpleNamespace(id="A1", nome="Nayara", config=CONFIG)
    lead = SimpleNamespace(id="L1", id_sessao_helena=sessao)
    entrada = SimpleNamespace(historico=[{"autor": "você", "texto": "fala antiga do n8n"}])
    saida = SimpleNamespace(etapa_antes=etapa_antes, etapa_depois="closer", motivo_estado=None, situacao=situacao,
                            sinais=[], intencoes={}, motivo=None, contexto={})
    await at._automacoes(escritorio, agente, lead, "T1", entrada, saida, modo)
    return at.repo.acoes


async def test_importado_que_volta_ganha_etiqueta_coluna_agente_e_equipe_sem_nota():
    acoes = await _rodar()
    tipos = {a["chave_unica"].split(":", 1)[1]: a for a in acoes}
    assert tipos["entrada_importado:card"]["dados"]["id_etapa_helena"] == "COL-CLOSER"
    assert tipos["entrada_importado:etiquetas"]["dados"]["adicionar"] == ["🛒 Comercial"]
    assert tipos["entrada_importado:transferir"]["dados"] == {"equipe_nome": "🤖 Comercial IA"}
    assert any(a["dados"].get("adicionar") == ["🦺 Nayara · Auxílio-Acidente"] for a in acoes)
    assert not any(a["tipo"] in ("nota", "preparar_aviso") for a in acoes)   # já estava no Closer: sem "entrou"


async def test_so_na_primeira_vez_em_producao_e_so_importado():
    assert await _rodar(importado=False) == []                 # lead nativo ou que a IA já respondeu aqui
    assert await _rodar(modo="teste") == []                     # número de teste não mexe na equipe do lead
    assert await _rodar(situacao="silencio") == []              # a IA não respondeu (pausado, fora do horário...)


async def test_sem_atendimento_aberto_nao_transfere():
    acoes = await _rodar(sessao=None)
    assert not any(a["tipo"] == "transferir" for a in acoes)
    assert any(a["tipo"] == "mover_card" for a in acoes)


async def test_transferir_pelo_nome_acha_a_equipe_na_conta():
    from app.acoes import Executor
    feitos = []

    class _Helena:
        async def equipes(self):
            return [{"id": "D-SDR", "nome": "📞 SDR"}, {"id": "D-IA", "nome": "🤖  comercial ia "}]

        async def transferir(self, sessao, equipe):
            feitos.append((sessao, equipe))

    ex = Executor.__new__(Executor)
    r = await ex._transferir({"lead": {"id_sessao_helena": "S1"}, "helena": _Helena()}, {"equipe_nome": "🤖 Comercial IA"})
    assert feitos == [("S1", "D-IA")] and r == {"equipe": "D-IA"}
