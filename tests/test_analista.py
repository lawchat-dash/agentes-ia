"""Analista da conversa (app/analista, app/entrada_analista.py): a equipe pergunta sobre um lead pelo botão do CRM.

Sem banco: montagem da conversa, regras de resposta e o app HTTP com leitor e modelo falsos.
Com AGENTESIA_TESTE_PG_URL: a leitura de verdade (conta + contato, canal do atendimento, fatos, ficha, custo gravado).
"""

import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.analista import servico
from app.analista.servico import Contexto
from app.entrada_analista import criar_app
from app.modelo import Chamada, ErroModelo, ModeloFalso

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
T0 = datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc)


def _msg(autor, texto, minuto=0, tipo="texto", extraido=None):
    return {"autor": autor, "tipo": tipo, "texto": texto, "texto_extraido": extraido,
            "enviada_em": T0 + timedelta(minutes=minuto)}


class LeitorFalso:
    def __init__(self, contexto=None, bloqueado=False):
        self.contexto, self._bloqueado = contexto, bloqueado
        self.gravadas: list[tuple[str, str | None, list[Chamada]]] = []
        self.pedidos: list[dict] = []

    async def ler(self, *, id_conta, id_contato, id_atendimento):
        self.pedidos.append({"conta": id_conta, "contato": id_contato, "atendimento": id_atendimento})
        return self.contexto

    async def bloqueado(self, id_escritorio):
        return self._bloqueado

    async def gravar_chamadas(self, *, id_escritorio, id_lead, chamadas):
        self.gravadas.append((id_escritorio, id_lead, chamadas))

    perguntas: list = []

    async def gravar_pergunta(self, *, contexto, id_atendimento, pergunta, resposta, chamadas):
        self.perguntas = [*self.perguntas, {"pergunta": pergunta, "resposta": resposta, "atendimento": id_atendimento,
                                            "criado_em": T0, "duracao_ms": 1200}]

    async def historico(self, *, id_conta, id_contato, limite):
        return self.perguntas[-limite:] if self.contexto else None

    plano_ok = True

    async def plano_liberado(self, *, id_escritorio=None, id_conta=None):
        return self.plano_ok

    async def planos(self, *, id_conta):
        return {"atual": {"nome": "Prata", "selo": "🥈"}, "liberam": [{"nome": "Ouro", "selo": "🥇"}, {"nome": "Diamante", "selo": "💎"}]}

    async def tem_ia(self, *, id_conta, id_contato, id_atendimento=None):
        return None if self.contexto is None else any(s.get("agente") for s in self.contexto.situacao)


CORPO = {"pergunta": "Qual o nome dele?", "id_da_conta": str(uuid.uuid4()), "id_do_contato": "c1",
         "id_do_atendimento": "s1"}


def _contexto(**extra):
    base = dict(id_escritorio="esc", id_lead="lead", situacao=[{"agente": "Júlia", "etapa": "closer", "estado": "ativo"}],
                mensagens=[_msg("lead", "Oi, sou o João", 0), _msg("ia", "Olá João! Como posso ajudar?", 1)])
    base.update(extra)
    return Contexto(**base)


# ----------------------------------------------------------------------------- texto
def test_linha_marca_quem_falou_e_limpa():
    assert servico.linha_da_mensagem(_msg("lead", "oi *tudo bem*? https://x.com/a")) == "[10/12 10:00] LEAD: oi tudo bem? [link]"
    assert servico.linha_da_mensagem(_msg("ia", "*Carla*:\nvou te ligar")) == "[10/12 10:00] ATENDENTE HUMANO (Carla): vou te ligar"
    assert servico.linha_da_mensagem(_msg("humano", "pode mandar")) == "[10/12 10:00] ATENDENTE HUMANO: pode mandar"
    assert servico.linha_da_mensagem(_msg("automacao", "Lembrete")).endswith("AUTOMAÇÃO: Lembrete")
    assert servico.linha_da_mensagem(_msg("sistema", "nota interna")) is None
    assert servico.linha_da_mensagem(_msg("lead", "  ")) is None


def test_midia_entra_com_o_que_foi_dito_ou_visto():
    audio = servico.linha_da_mensagem(_msg("lead", "", tipo="audio", extraido="Caí da moto em 2023"))
    assert audio.endswith("LEAD: [áudio] Caí da moto em 2023")
    imagem = servico.linha_da_mensagem(_msg("lead", "meu laudo", tipo="imagem", extraido="Laudo médico com CID S82"))
    assert imagem.endswith("[imagem] meu laudo | Laudo médico com CID S82")
    assert servico.linha_da_mensagem(_msg("ia", "", tipo="video")).endswith("ATENDENTE: [vídeo]")


def test_conversa_longa_fica_com_o_fim(monkeypatch):
    monkeypatch.setattr(servico, "CORTE_DA_CONVERSA", 200)
    mensagens = [_msg("lead", f"mensagem número {i}", i) for i in range(30)]
    texto, cortado = servico.montar_conversa(mensagens)
    assert cortado and "mensagem número 29" in texto and "mensagem número 0 " not in texto
    assert len(texto) <= 200


def test_pedido_traz_situacao_fatos_ficha_e_pergunta(monkeypatch):
    monkeypatch.setattr(servico, "CORTE_DA_CONVERSA", 120)
    contexto = _contexto(resumo="- Quem é: João, 40 anos",
                         fatos=[{"chave": "data_acidente", "valor": {"valor": "03/2023"}, "trecho": "foi em março de 2023"},
                                {"chave": "tinha_carteira", "valor": True, "trecho": None}],
                         mensagens=[_msg("lead", f"fala {i}", i) for i in range(20)])
    pedido = servico.montar_pedido(contexto, "Quando foi o acidente?")
    assert "agente: Júlia; etapa: closer; estado: ativo" in pedido
    assert "FICHA DO COMEÇO DA CONVERSA:\n- Quem é: João, 40 anos" in pedido
    assert '- data_acidente: 03/2023 (trecho do lead: "foi em março de 2023")' in pedido
    assert "- tinha_carteira: sim" in pedido
    assert "conversa longa" in pedido
    assert pedido.endswith("PERGUNTA:\nQuando foi o acidente?")


def test_conversa_curta_nao_leva_a_ficha():
    pedido = servico.montar_pedido(_contexto(resumo="ficha antiga"), "nome?")
    assert "FICHA" not in pedido and "LEAD: Oi, sou o João" in pedido


# ----------------------------------------------------------------------------- regras
async def test_responde_e_cobra_do_escritorio():
    leitor = LeitorFalso(_contexto())
    modelo = ModeloFalso({servico.PAPEL: {"resposta": 'O lead se chama João ("Oi, sou o João").'}})
    resposta = await servico.perguntar(leitor, modelo, CORPO)
    assert resposta.status == 200 and resposta.texto.startswith("O lead se chama João")
    assert modelo.pedidos[0]["papel"] == "analista_conversa" and modelo.pedidos[0]["max_tokens"] == servico.MAX_TOKENS
    assert "PERGUNTA:\nQual o nome dele?" in modelo.pedidos[0]["conteudo"]
    assert leitor.pedidos == [{"conta": CORPO["id_da_conta"], "contato": "c1", "atendimento": "s1"}]
    (esc, lead, chamadas), = leitor.gravadas
    assert (esc, lead) == ("esc", "lead") and chamadas[0].papel == "analista_conversa"


async def test_modo_muda_o_quanto_o_luna_pensa():
    for modo, esforco in (("rapido", "low"), ("equilibrado", "medium"), ("profundo", "high"), ("outro", "low"), (None, "low")):
        class Espia:
            async def gerar(self, **kw):
                from app.modelo import Resultado
                self.kw = kw
                return Resultado({"resposta": "ok"}, [])
        modelo = Espia()
        await servico.perguntar(LeitorFalso(_contexto()), modelo, {**CORPO, "modo": modo})
        assert modelo.kw["esforco"] == esforco and modelo.kw["modelo"] == servico.modelo_do_analista()
        jeito = {"low": "MODO RÁPIDO", "medium": "MODO EQUILIBRADO", "high": "MODO PROFUNDO"}[esforco]
        assert jeito in modelo.kw["conteudo"] and modelo.kw["conteudo"].index(jeito) < modelo.kw["conteudo"].index("PERGUNTA:")


async def test_nota_da_equipe_so_na_pergunta_da_conta():
    leitor = LeitorFalso(_contexto())
    notas = []

    async def avaliar(**kw):
        notas.append(kw)
        return True
    leitor.avaliar = avaliar
    assert await servico.avaliar(leitor, {**CORPO, "id_pergunta": "p1", "nota": 1}) is True
    assert await servico.avaliar(leitor, {**CORPO, "id_pergunta": "p1", "nota": -1}) is True
    assert await servico.avaliar(leitor, {**CORPO, "id_pergunta": "p1", "nota": 0}) is True
    assert [n["nota"] for n in notas] == [1, -1, None]
    assert await servico.avaliar(leitor, {"id_pergunta": "p1", "nota": 1}) is False      # sem conta/contato


async def test_modelo_padrao_e_o_luna(monkeypatch):
    monkeypatch.delenv("AGENTESIA_ANALISTA_MODELO", raising=False)
    assert servico.modelo_do_analista() == "gpt-6-luna"
    monkeypatch.setenv("AGENTESIA_ANALISTA_MODELO", "gpt-4.1-mini")
    assert servico.modelo_do_analista() == "gpt-6-luna"      # 21/12 (dono): nem a variável muda


@pytest.mark.parametrize("corpo, texto", [
    ({**CORPO, "pergunta": "  "}, servico.SEM_PERGUNTA),
    ({**CORPO, "id_da_conta": ""}, servico.SEM_IDS),
    ({k: v for k, v in CORPO.items() if k != "id_do_contato"}, servico.SEM_IDS),
])
async def test_pedido_incompleto_nao_chama_o_modelo(corpo, texto):
    leitor, modelo = LeitorFalso(_contexto()), ModeloFalso({})
    resposta = await servico.perguntar(leitor, modelo, corpo)
    assert resposta.texto == texto and not modelo.pedidos and not leitor.gravadas


async def test_contato_de_fora_sem_mensagens_ou_sem_saldo_nao_gasta():
    modelo = ModeloFalso({})
    assert (await servico.perguntar(LeitorFalso(None), modelo, CORPO)).texto == servico.NAO_ACHOU
    assert (await servico.perguntar(LeitorFalso(_contexto(mensagens=[])), modelo, CORPO)).texto == servico.SEM_MENSAGENS
    sem_saldo = LeitorFalso(_contexto(), bloqueado=True)
    assert (await servico.perguntar(sem_saldo, modelo, CORPO)).texto == servico.SEM_SALDO
    assert not modelo.pedidos and not sem_saldo.gravadas


async def test_falha_do_modelo_avisa_e_grava_a_tentativa_paga():
    class Quebrado:
        async def gerar(self, **_):
            erro = ErroModelo("provedor_fora_do_ar")
            erro.chamadas = [Chamada(papel=servico.PAPEL, modelo="gpt-6-luna", tokens_entrada=900, sucesso=False)]
            raise erro

    leitor = LeitorFalso(_contexto())
    resposta = await servico.perguntar(leitor, Quebrado(), CORPO)
    assert resposta.texto == servico.FALHOU and leitor.gravadas[0][2][0].tokens_entrada == 900


async def test_continuidade_leva_as_perguntas_anteriores_e_guarda_a_nova():
    leitor = LeitorFalso(_contexto())
    modelo = ModeloFalso({servico.PAPEL: {"resposta": "Em março de 2023."}})
    anteriores = [{"pergunta": f"p{i}", "resposta": f"r{i}"} for i in range(9)] + [{"pergunta": "sem resposta"}, "lixo"]
    resposta = await servico.perguntar(leitor, modelo, {**CORPO, "pergunta": "E quando foi?", "historico": anteriores})
    conteudo = modelo.pedidos[0]["conteudo"]
    assert "CONSULTA ATÉ AQUI:" in conteudo and "Pergunta: p8\nSua resposta: r8" in conteudo
    assert "p2" not in conteudo and "sem resposta" not in conteudo                     # só as 6 últimas, só pares
    assert conteudo.index("CONSULTA ATÉ AQUI") < conteudo.index("PERGUNTA:\nE quando foi?")
    assert "continuação" in modelo.pedidos[0]["sistema"]
    assert resposta.texto == "Em março de 2023."
    assert leitor.perguntas[-1] == {"pergunta": "E quando foi?", "resposta": "Em março de 2023.", "atendimento": "s1",
                                    "criado_em": T0, "duracao_ms": 1200}
    assert await servico.historico(leitor, CORPO) == [{"id": None, "avaliacao": None, "pergunta": "E quando foi?", "resposta": "Em março de 2023.",
                                                       "em": T0.isoformat(), "segundos": 1.2}]


async def test_aviso_nao_entra_no_historico_e_erro_ao_guardar_nao_tira_a_resposta():
    sem_saldo = LeitorFalso(_contexto(), bloqueado=True)
    await servico.perguntar(sem_saldo, ModeloFalso({}), CORPO)
    assert sem_saldo.perguntas == []

    class Quebra(LeitorFalso):
        async def gravar_pergunta(self, **_):
            raise RuntimeError("sem a tabela")

        async def historico(self, **_):
            raise RuntimeError("sem a tabela")

    leitor = Quebra(_contexto())
    resposta = await servico.perguntar(leitor, ModeloFalso({servico.PAPEL: {"resposta": "ok"}}), CORPO)
    assert resposta.texto == "ok" and await servico.historico(leitor, CORPO) == []
    assert await servico.historico(leitor, {"id_da_conta": "x"}) == []


# ----------------------------------------------------------------------------- HTTP
def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://analista")


async def test_http_responde_texto_no_caminho_novo_e_no_do_n8n():
    leitor = LeitorFalso(_contexto())
    app = criar_app(leitor, ModeloFalso({servico.PAPEL: lambda _s, _c: {"resposta": "João."}}))
    async with _cliente(app) as cliente:
        for caminho in ("/perguntar", "/webhook/sqlchatmemorianovo"):
            r = await cliente.post(caminho, json=CORPO, headers={"origin": "null"})
            assert r.status_code == 200 and r.text == "João." and r.headers["x-analista-situacao"] == "200"
            assert r.headers["access-control-allow-origin"] == "*"
        r = await cliente.post("/perguntar", json={"body": CORPO})          # corpo copiado do n8n
        assert r.text == "João."
        r = await cliente.post("/perguntar", json={**CORPO, "id_do_contato": ""})
        assert r.status_code == 200 and r.text == servico.SEM_IDS and r.headers["x-analista-situacao"] == "400"
        assert (await cliente.get("/saude")).json()["app"] == "analista"


async def test_http_historico_da_tela():
    leitor = LeitorFalso(_contexto())
    app = criar_app(leitor, ModeloFalso({servico.PAPEL: {"resposta": "João."}}))
    async with _cliente(app) as cliente:
        assert (await cliente.get("/historico", params=CORPO)).json() == {"itens": [], "situacao": "ok"}
        r = await cliente.post("/perguntar", json=CORPO)
        assert r.headers.get("x-analista-id") is None            # o leitor falso não devolve id
        itens = (await cliente.get("/historico", params=CORPO)).json()["itens"]
        assert [(i["pergunta"], i["resposta"]) for i in itens] == [("Qual o nome dele?", "João.")]
    fora = criar_app(LeitorFalso(None), ModeloFalso({}))
    async with _cliente(fora) as cliente:
        assert (await cliente.get("/historico", params=CORPO)).json() == {"itens": [], "situacao": "sem_ia"}
        assert (await cliente.get("/historico")).json() == {"itens": [], "situacao": "sem_ids"}


async def test_plano_e_conferido_antes_de_ler_a_conversa():
    """Revisão de 16/12: para plano abaixo do Ouro, nem lê a conversa (a leitura é a consulta mais pesada)."""
    leitor = LeitorFalso(_contexto())
    leitor.plano_ok = False
    resposta = await servico.perguntar(leitor, ModeloFalso({}), CORPO)
    assert resposta.status == 403 and leitor.pedidos == []


async def test_profundo_tem_teto_proprio():
    assert servico.MODOS["profundo"] == ("high", 16000) and servico.MODOS["equilibrado"][1] >= 6000


async def test_link_assinado_por_conta(monkeypatch):
    from app.analista import assinatura
    monkeypatch.setenv("AGENTESIA_ANALISTA_SEGREDO", "s3gredo")
    conta = CORPO["id_da_conta"]
    certa = assinatura.assinar(conta)
    assert assinatura.confere(conta, certa) and assinatura.confere(conta.upper(), certa)
    assert not assinatura.confere(conta, assinatura.assinar(str(uuid.uuid4())))      # link de outra conta
    assert not assinatura.confere(conta, "") and not assinatura.confere("", certa)
    app = criar_app(LeitorFalso(_contexto()), ModeloFalso({servico.PAPEL: {"resposta": "ok"}}))
    async with _cliente(app) as cliente:
        assert (await cliente.post("/perguntar", json=CORPO)).status_code == 401
        assert (await cliente.post("/perguntar", json={**CORPO, "assinatura": assinatura.assinar(str(uuid.uuid4()))})).status_code == 401
        assert (await cliente.post("/perguntar", json=CORPO, headers={"x-assinatura": certa})).text == "ok"
        assert (await cliente.get("/historico", params=CORPO)).status_code == 401
        assert (await cliente.get("/historico", params={**CORPO, "assinatura": certa})).json()["situacao"] == "ok"
        assert (await cliente.post("/avaliar", json={**CORPO, "id_pergunta": "x", "nota": 1})).status_code == 401
    monkeypatch.delenv("AGENTESIA_ANALISTA_SEGREDO")
    assert assinatura.confere(conta, None)                                           # sem segredo: como antes


async def test_limite_de_perguntas_por_conta(monkeypatch):
    monkeypatch.setenv("AGENTESIA_ANALISTA_POR_MINUTO", "2")
    modelo = ModeloFalso({servico.PAPEL: lambda _s, _c: {"resposta": "ok"}})
    app = criar_app(LeitorFalso(_contexto()), modelo)
    async with _cliente(app) as cliente:
        assert (await cliente.post("/perguntar", json=CORPO)).text == "ok"
        assert (await cliente.post("/perguntar", json=CORPO)).text == "ok"
        r = await cliente.post("/perguntar", json=CORPO)
        assert r.text == servico.MUITAS_PERGUNTAS and r.headers["x-analista-situacao"] == "429"
        outra = await cliente.post("/perguntar", json={**CORPO, "id_da_conta": str(uuid.uuid4())})
        assert outra.text == "ok"                                                    # o limite é por conta
    assert len(modelo.pedidos) == 3


async def test_plano_abaixo_do_ouro_nao_usa_o_analista():
    """Dono, 16/12: só Ouro em diante. Prata (e Bronze, Prata Plus, sem plano) recebe o aviso, sem chamar a IA."""
    leitor = LeitorFalso(_contexto())
    leitor.plano_ok = False
    modelo = ModeloFalso({})
    resposta = await servico.perguntar(leitor, modelo, CORPO)
    assert resposta.texto == servico.SEM_PLANO and resposta.status == 403 and "Ouro" in resposta.texto
    assert not modelo.pedidos and not leitor.gravadas and leitor.perguntas == []
    assert await servico.situacao_do_lead(leitor, CORPO) == "sem_plano"
    app = criar_app(leitor, modelo)
    async with _cliente(app) as cliente:
        d = (await cliente.get("/historico", params=CORPO)).json()
        assert d["situacao"] == "sem_plano" and d["itens"] == []
        assert d["planos"]["atual"] == {"nome": "Prata", "selo": "🥈"}
        assert [p["nome"] for p in d["planos"]["liberam"]] == ["Ouro", "Diamante"]
        assert "plano Ouro" in (await cliente.get("/", params=CORPO)).text


async def test_cartao_do_plano_tem_padrao_se_o_catalogo_falhar():
    class Quebra(LeitorFalso):
        async def planos(self, **_):
            raise RuntimeError("banco fora")
    assert await servico.planos_do_cartao(Quebra(_contexto()), CORPO) == servico.PLANOS_PADRAO


async def test_erro_ao_conferir_plano_nao_corta_quem_paga():
    class Quebra(LeitorFalso):
        async def plano_liberado(self, **_):
            raise RuntimeError("banco fora")

    leitor = Quebra(_contexto())
    assert (await servico.perguntar(leitor, ModeloFalso({servico.PAPEL: {"resposta": "ok"}}), CORPO)).texto == "ok"


async def test_lead_sem_ia_avisa_e_nao_gasta():
    leitor = LeitorFalso(_contexto(situacao=[{"agente": None, "estado": "ativo"}]))
    modelo = ModeloFalso({})
    resposta = await servico.perguntar(leitor, modelo, CORPO)
    assert resposta.texto == servico.SEM_IA and resposta.status == 409
    assert not modelo.pedidos and not leitor.gravadas and leitor.perguntas == []
    assert await servico.situacao_do_lead(leitor, CORPO) == "sem_ia"
    app = criar_app(leitor, modelo)
    async with _cliente(app) as cliente:
        r = await cliente.post("/perguntar", json=CORPO)
        assert r.text == servico.SEM_IA and r.headers["x-analista-situacao"] == "409"


async def test_http_com_chave(monkeypatch):
    monkeypatch.setenv("AGENTESIA_ANALISTA_CHAVE", "segredo")
    app = criar_app(LeitorFalso(_contexto()), ModeloFalso({servico.PAPEL: {"resposta": "ok"}}))
    async with _cliente(app) as cliente:
        assert (await cliente.post("/perguntar", json=CORPO)).status_code == 401
        assert (await cliente.post("/perguntar?chave=errada", json=CORPO)).status_code == 401
        assert (await cliente.post("/perguntar", json=CORPO, headers={"x-chave": "segredo"})).text == "ok"
        assert (await cliente.get("/historico", params=CORPO)).status_code == 401
        assert (await cliente.get("/historico", params={**CORPO, "chave": "segredo"})).status_code == 200


def test_consumo_mostra_o_analista_separado():
    from app.cobranca.rotas import NOMES_PAPEL
    assert NOMES_PAPEL["analista_conversa"] == "Law IA · Analista de conversa"


# ----------------------------------------------------------------------------- Postgres de verdade
async def _semear(pool):
    conta = str(uuid.uuid4())
    esc = str(await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Esc', $1) returning id", conta))
    outro = str(await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Outro', $1) returning id",
                                    str(uuid.uuid4())))
    canais = [await pool.fetchval("insert into agentesia_canais (id_escritorio, numero_normalizado) values ($1, $2) returning id",
                                  esc, "5531" + str(uuid.uuid4().int)[:9]) for _ in range(2)]
    agente = await pool.fetchval("insert into agentesia_agentes (id_escritorio, id_canal, nome, produto) values ($1, $2, 'Júlia', 'bpc') returning id",
                                 esc, canais[0])
    etapa = await pool.fetchval("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, 'closer', 1) returning id", agente)
    id_contato_helena = str(uuid.uuid4())
    contato = await pool.fetchval("insert into agentesia_contatos (id_escritorio, id_contato_helena, nome) values ($1, $2, 'João') returning id",
                                  esc, id_contato_helena)
    # o mesmo id de contato da Helena noutro escritório não pode vazar
    await pool.execute("insert into agentesia_contatos (id_escritorio, id_contato_helena) values ($1, $2)", outro, id_contato_helena)
    lead = str(await pool.fetchval(
        """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, id_sessao_helena)
           values ($1, $2, $3, $4, $5, 'sessao-1') returning id""", esc, contato, canais[0], agente, etapa))
    lead2 = str(await pool.fetchval("insert into agentesia_leads (id_escritorio, id_contato, id_canal) values ($1, $2, $3) returning id",
                                    esc, contato, canais[1]))
    linhas = [(esc, lead, "lead", "texto", "Oi, sou o João", None, T0),
              (esc, lead, "lead", "audio", None, "Caí da escada", T0 + timedelta(minutes=1)),
              (esc, lead, "sistema", "texto", "nota interna", None, T0 + timedelta(minutes=2)),
              (esc, lead, "ia", "texto", "Entendi, João.", None, T0 + timedelta(minutes=3)),
              (esc, lead2, "lead", "texto", "mensagem do outro número", None, T0 + timedelta(minutes=4))]
    await pool.executemany(
        """insert into agentesia_mensagens (id_escritorio, id_lead, autor, tipo, texto, texto_extraido, enviada_em)
           values ($1, $2, $3, $4, $5, $6, $7)""", linhas)
    await pool.execute("""insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, trecho, fonte)
                          values ($1, $2, 'nome', '"João"'::jsonb, 'sou o João', 'extrator')""", esc, lead)
    return conta, id_contato_helena, esc, lead


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_contato_migrado_sem_id_da_helena_e_achado_pelo_telefone(monkeypatch):
    """16/12: lead com IA (migrado do n8n) aparecia "sem IA ativa" no Resumo: o contato não tinha o id da Helena."""
    import app.analista.banco as banco
    from app.analista.banco import LeitorPostgres, abrir_pool, fechar_pool

    perguntas = []

    async def telefone(token, id_contato):
        perguntas.append(id_contato)
        return "5562994575934" if id_contato == "helena-migrado" else None

    async def token(_pool, _id):
        return "token-teste"

    monkeypatch.setattr(banco, "_telefone_na_helena", telefone)
    monkeypatch.setattr(banco, "token_helena", token)
    pool = await abrir_pool(URL)
    try:
        conta, _contato, esc, lead = await _semear(pool)
        migrado = await pool.fetchval("insert into agentesia_contatos (id_escritorio, telefone_normalizado) values ($1, '556294575934') returning id",
                                      esc)                                     # gravado sem o nono dígito
        await pool.execute("""insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa)
                              select id_escritorio, $2, id_canal, id_agente, id_etapa from agentesia_leads where id = $1::uuid""",
                           lead, migrado)
        leitor = LeitorPostgres(pool)
        assert await leitor.tem_ia(id_conta=conta, id_contato="helena-migrado") is True
        assert await pool.fetchval("select id_contato_helena from agentesia_contatos where id = $1", migrado) == "helena-migrado"
        assert await leitor.tem_ia(id_conta=conta, id_contato="helena-migrado") is True
        assert perguntas == ["helena-migrado"]                                 # depois de ligado, não pergunta de novo
        # contato que a Helena não conhece: segue sem achar e não pergunta de novo por 5 min
        assert await leitor.tem_ia(id_conta=conta, id_contato="helena-desconhecido") is None
        assert await leitor.tem_ia(id_conta=conta, id_contato="helena-desconhecido") is None
        assert perguntas == ["helena-migrado", "helena-desconhecido"]
    finally:
        await fechar_pool(pool)


@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_leitura_no_banco_de_verdade():
    from app.analista.banco import LeitorPostgres, abrir_pool, fechar_pool

    pool = await abrir_pool(URL)
    try:
        conta, contato, esc, lead = await _semear(pool)
        leitor = LeitorPostgres(pool)
        ctx = await leitor.ler(id_conta=conta, id_contato=contato, id_atendimento="sessao-1")
        assert ctx.id_escritorio == esc and ctx.id_lead == lead
        assert [m["autor"] for m in ctx.mensagens] == ["lead", "lead", "ia"]       # sem 'sistema', só o canal do atendimento
        assert ctx.mensagens[1]["texto_extraido"] == "Caí da escada"
        assert ctx.situacao == [{"agente": "Júlia", "produto": "bpc", "etapa": "closer", "estado": "ativo", "motivo": None}]
        assert ctx.fatos[0]["chave"] == "nome" and ctx.fatos[0]["valor"] == "João"
        # sem atendimento conhecido: junta os dois números do contato
        todos = await leitor.ler(id_conta=conta, id_contato=contato, id_atendimento="outra")
        assert len(todos.mensagens) == 4
        assert await leitor.ler(id_conta=str(uuid.uuid4()), id_contato=contato, id_atendimento=None) is None
        assert await leitor.ler(id_conta="nao-e-uuid", id_contato=contato, id_atendimento=None) is None
        assert await leitor.tem_ia(id_conta=conta, id_contato=contato) is True              # um dos leads tem agente
        # com o atendimento aberto achado, só o canal dele conta (mesma regra de ler): o lead2 (canal 2) não tem agente
        await pool.execute("""update agentesia_leads set id_sessao_helena = 'sessao-2'
                              where id_contato = (select id_contato from agentesia_leads where id = $1::uuid) and id <> $1::uuid""", lead)
        assert await leitor.tem_ia(id_conta=conta, id_contato=contato, id_atendimento="sessao-2") is False
        assert await leitor.tem_ia(id_conta=conta, id_contato=contato, id_atendimento="sessao-1") is True
        assert await leitor.tem_ia(id_conta=conta, id_contato=contato, id_atendimento="nao-existe") is True
        # plano: sem plano não libera; Prata não; Ouro e Diamante sim
        assert await leitor.plano_liberado(id_conta=conta) is False
        for codigo, liberado in (("pro", False), ("pro_plus", False), ("master", True), ("enterprise", True)):
            await pool.execute("""insert into agentesia_carteiras (id_escritorio, id_plano)
                                  values ($1::uuid, (select id from agentesia_planos where codigo = $2))
                                  on conflict (id_escritorio) do update set id_plano = excluded.id_plano""", esc, codigo)
            assert await leitor.plano_liberado(id_conta=conta) is liberado, codigo
            assert await leitor.plano_liberado(id_escritorio=esc) is liberado, codigo
        # Ouro renomeado no catálogo: a régua cai na ordem padrão (40) e o Diamante continua liberado
        await pool.execute("update agentesia_planos set codigo = 'ouro_novo' where codigo = 'master'")
        try:
            assert await leitor.plano_liberado(id_conta=conta) is True
        finally:
            await pool.execute("update agentesia_planos set codigo = 'master' where codigo = 'ouro_novo'")
        planos = await leitor.planos(id_conta=conta)
        assert planos["atual"]["nome"] == "Diamante" and [p["nome"] for p in planos["liberam"]] == ["Ouro", "Diamante"]
        assert await leitor.tem_ia(id_conta=str(uuid.uuid4()), id_contato=contato) is None

        class ComCusto:                        # chamada com preço (custo zero o banco marca como isenta)
            async def gerar(self, **_):
                from app.modelo import Resultado
                return Resultado({"resposta": "João."}, [Chamada(papel=servico.PAPEL, modelo="gpt-6-luna", tokens_entrada=9000,
                                                                tokens_saida=200, custo_usd=0.0010, duracao_ms=900)])

        modelo = ComCusto()
        resposta = await servico.perguntar(leitor, modelo, {"pergunta": "nome?", "id_da_conta": conta,
                                                             "id_do_contato": contato, "id_do_atendimento": "sessao-1"})
        assert resposta.texto == "João."
        linha = await pool.fetchrow("""select papel, id_lead::text as id_lead, id_agente::text as id_agente, cobranca,
                                              custo_brl::float8 as custo_brl from agentesia_chamadas_ia where id_escritorio = $1""", esc)
        # entra no consumo e no saldo do escritório (pendente = vai ser debitada), no agente do lead
        assert linha["papel"] == "analista_conversa" and linha["id_lead"] == lead and linha["cobranca"] == "pendente"
        assert linha["custo_brl"] > 0 and linha["id_agente"] is not None
        # e aparece na conta do cliente (superadmin) como "Law IA · Analista de conversa"
        from app.cobranca.rotas import NOMES_PAPEL, gasto_do_analista
        gasto = await gasto_do_analista(pool, esc)
        assert gasto["perguntas"] == 1 and gasto["total_brl"] == pytest.approx(linha["custo_brl"]) and gasto["tokens"] == 9200
        assert NOMES_PAPEL["analista_conversa"] == "Law IA · Analista de conversa"
        # histórico (025): guardado por contato, lido de volta só pela mesma conta
        itens = await leitor.historico(id_conta=conta, id_contato=contato, limite=50)
        assert [(i["pergunta"], i["resposta"]) for i in itens] == [("nome?", "João.")]
        assert await leitor.historico(id_conta=str(uuid.uuid4()), id_contato=contato, limite=50) is None
        id_p = itens[0]["id"]
        assert await leitor.avaliar(id_conta=conta, id_contato=contato, id_pergunta=id_p, nota=1) is True
        assert (await leitor.historico(id_conta=conta, id_contato=contato, limite=5))[0]["avaliacao"] == 1
        assert await leitor.avaliar(id_conta=str(uuid.uuid4()), id_contato=contato, id_pergunta=id_p, nota=-1) is False
        assert await leitor.avaliar(id_conta=conta, id_contato=contato, id_pergunta=id_p, nota=None) is True
        guardada = await pool.fetchrow("select id_lead::text as id_lead, id_atendimento, tokens from agentesia_analista_perguntas where id_escritorio = $1", esc)
        assert guardada["id_lead"] == lead and guardada["id_atendimento"] == "sessao-1" and guardada["tokens"] > 0
    finally:
        await fechar_pool(pool)


async def test_tela_do_chat_no_endereco_novo_e_no_do_painel_antigo():
    app = criar_app(LeitorFalso(_contexto()), ModeloFalso({}))
    async with _cliente(app) as cliente:
        for caminho in ("/", "/resumos-panel?id_da_conta=x&id_do_contato=y"):
            r = await cliente.get(caminho)
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
            assert "O que você quer saber" in r.text and "'perguntar'" in r.text and "'historico'" in r.text
            assert "Law IA" in r.text and "radial-gradient" not in r.text
            assert "'avaliar'" in r.text and "Rápido" in r.text and 'type="file"' not in r.text   # nota, modo e sem anexo
            assert "Este lead não tem a IA ativa" in r.text                                   # aviso de lead sem IA                 # nome novo, sem o brilho verde
            assert "#F1F3F2" in r.text and "Instrument Serif" in r.text          # fundo claro e fontes do painel
            assert "webhook.lawchats" not in r.text                             # não chama mais o n8n


async def test_demo_responde_sem_banco():
    from app.analista.demo import app as demo
    async with _cliente(demo) as cliente:
        r = await cliente.post("/perguntar", json={**CORPO, "pergunta": "Quais objeções?"})
        assert "Achei caro" in r.text


def test_memoria_do_analista_nunca_entra_no_agente():
    """Dono, 14/12: o histórico do analista fica separado do agente e nunca junta. Só app/analista lê ou grava a tabela,
    e o analista nunca grava mensagem, fato ou ficha do lead (o que o agente lê)."""
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent / "app"
    usam = sorted(str(p.relative_to(raiz)).replace("\\", "/") for p in raiz.rglob("*.py")
                  if "agentesia_analista_perguntas" in p.read_text(encoding="utf-8"))
    assert usam == ["analista/banco.py"]
    for arquivo in (raiz / "analista").glob("*.py"):
        texto = arquivo.read_text(encoding="utf-8").lower()
        for tabela in ("agentesia_mensagens", "agentesia_lead_fatos", "agentesia_lead_resumo", "agentesia_leads"):
            assert f"insert into {tabela}" not in texto and f"update {tabela}" not in texto, (arquivo.name, tabela)


# ----------------------------------------------------------------------------- lead antigo: conversa da Helena (16/12)
async def test_lead_antigo_sem_mensagem_no_banco_le_a_conversa_da_helena():
    from app import conversa_helena

    class LeitorComToken(LeitorFalso):
        async def token_helena(self, id_escritorio):
            return "tk"

    class HelenaComHistorico:
        def __init__(self):
            self.leituras = 0

        async def sessoes_do_contato(self, *, token, id_contato):
            self.leituras += 1
            return [{"id": "s1", "channelId": "c1", "createdAt": "2026-12-10T10:00:00Z"}]

        async def mensagens_da_sessao(self, *, token, id_sessao):
            return [{"id": "a", "type": "TEXT", "direction": "FROM_HUB", "origin": "DEFAULT", "text": "Caí da escada em 2023",
                     "createdAt": "2026-12-10T13:00:00Z"},
                    {"id": "b", "type": "TEXT", "direction": "TO_HUB", "origin": "API", "text": "Sinto muito! Tinha carteira?",
                     "createdAt": "2026-12-10T13:01:00Z"}]

    conversa_helena._LIDAS.clear()
    leitor, helena = LeitorComToken(_contexto(mensagens=[])), HelenaComHistorico()
    modelo = ModeloFalso({servico.PAPEL: lambda _s, _c: {"resposta": "Caiu da escada em 2023."}})
    r = await servico.perguntar(leitor, modelo, CORPO, helena=helena)
    assert (r.status, r.texto) == (200, "Caiu da escada em 2023.")
    assert "LEAD: Caí da escada em 2023" in modelo.pedidos[0]["conteudo"] and "ATENDENTE: Sinto muito" in modelo.pedidos[0]["conteudo"]
    # sem Helena (ou com mensagens no banco) segue como antes
    conversa_helena._LIDAS.clear()
    assert (await servico.perguntar(LeitorComToken(_contexto(mensagens=[])), modelo, CORPO)).texto == servico.SEM_MENSAGENS
    await servico.perguntar(LeitorComToken(_contexto()), modelo, CORPO, helena=helena)
    assert helena.leituras == 1
