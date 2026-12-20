"""Aperto do banco ao conferir a migração da cobrança não desliga a cobrança por 5 minutos (auditoria de 20/12)."""

from app import cobranca


async def test_falha_na_conferencia_nao_fica_guardada(monkeypatch):
    monkeypatch.setattr(cobranca, "_TEM_007", {})
    respostas = [True, TimeoutError("banco ocupado"), True]

    class Conexao:
        async def fetchval(self, *_a):
            r = respostas.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
    c = Conexao()
    assert await cobranca.tem_cobranca(c) is True
    cobranca._TEM_007["v"] = (0.0, True)                 # venceu os 5 minutos
    assert await cobranca.tem_cobranca(c) is True        # falhou ao reler: vale o que já se sabia
    assert await cobranca.tem_cobranca(c) is True and respostas == []      # e a próxima conferência lê de novo
