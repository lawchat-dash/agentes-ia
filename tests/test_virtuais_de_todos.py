import pytest

from app import conhecimento_indice as ci


class _Pool:
    def __init__(self, agentes):
        self.agentes = agentes
        self.gravados = []

    async def fetch(self, sql, *a):
        return self.agentes

    async def fetchval(self, sql, *a):
        self.gravados.append((a[2], a[3]))
        return True


@pytest.mark.asyncio
async def test_faq_e_objecoes_de_todos_os_agentes_viram_documento():
    conhecimento = {"faq": [{"pergunta": "Demora?", "resposta": "Uns meses."}],
                    "objecoes": [{"objecao": "É golpe?", "resposta": "Não, somos um escritório."}]}
    pool = _Pool([{"id": "a1", "id_escritorio": "e1", "conhecimento": conhecimento},
                  {"id": "a2", "id_escritorio": "e1", "conhecimento": {}}])
    total = await ci.sincronizar_virtuais_de_todos(pool)
    assert total == 2 and {t for t, _ in pool.gravados} == {"faq", "objecoes"}
