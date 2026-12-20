"""Mensagem Agendada (app/agendador): regras de horário, conteúdo, notas, motor de envio (nunca duplicar), parar
quando o lead responde, a tela do botão e, com AGENTESIA_TESTE_PG_URL, o banco de verdade (migração 029)."""

import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.agendador import regras
from app.agendador.envio import Motor
from app.agendador.servico import Agendador, ErroAcesso
from app.canal.helena_conta import ErroHelenaApi

URL = os.environ.get("AGENTESIA_TESTE_PG_URL")
SP = regras.fuso()


def local(*a) -> datetime:
    return datetime(*a, tzinfo=SP)


# ================================================================================================ regras
def test_janela_empurra_para_o_proximo_horario_util():
    janela = {"dias": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "20:00"}
    # dentro: fica
    assert regras.ajustar_a_janela(local(2026, 12, 16, 10, 0), janela) == local(2026, 12, 16, 10, 0).astimezone(timezone.utc)
    # madrugada: mesmo dia às 8
    assert regras.ajustar_a_janela(local(2026, 12, 16, 3, 0), janela).astimezone(SP) == local(2026, 12, 16, 8, 0)
    # depois do fim (quarta 21h): quinta às 8
    assert regras.ajustar_a_janela(local(2026, 12, 16, 21, 0), janela).astimezone(SP) == local(2026, 12, 17, 8, 0)
    # sexta 20h em ponto (fim exclusivo): segunda às 8
    assert regras.ajustar_a_janela(local(2026, 12, 18, 20, 0), janela).astimezone(SP) == local(2026, 12, 21, 8, 0)
    # sábado: segunda às 8
    assert regras.ajustar_a_janela(local(2026, 12, 19, 11, 0), janela).astimezone(SP) == local(2026, 12, 21, 8, 0)
    # sem janela: não mexe
    assert regras.ajustar_a_janela(local(2026, 12, 19, 3, 0), {}).astimezone(SP) == local(2026, 12, 19, 3, 0)


@pytest.mark.parametrize("janela,trecho", [
    ({"dias": [1], "inicio": "20:00", "fim": "08:00"}, "começar antes"),
    ({"dias": [1], "inicio": "8h", "fim": "18:00"}, "inicial inválido"),
    ({"dias": [9], "inicio": "08:00", "fim": "18:00"}, "Dia da semana"),
])
def test_janela_impossivel_e_recusada_na_entrada(janela, trecho):
    with pytest.raises(regras.ErroAgenda, match=trecho):
        regras.janela_limpa(janela)


def test_mes_e_de_calendario_e_passos_contam_do_gatilho():
    assert regras.somar(local(2026, 1, 31, 9, 0), 1, "mes") == local(2026, 2, 28, 9, 0)
    assert regras.somar(local(2026, 11, 30, 9, 0), 3, "mes") == local(2027, 2, 28, 9, 0)
    base = local(2026, 12, 16, 14, 0)        # quarta 14h
    janela = {"dias": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "18:00"}
    passos = [{"qtd": 0, "unidade": "hora"}, {"qtd": 2, "unidade": "dia"}, {"qtd": 5, "unidade": "hora"}]
    horas = [regras.horario_do_passo(base, p, janela).astimezone(SP) for p in passos]
    assert horas[0] == local(2026, 12, 16, 14, 0)
    assert horas[1] == local(2026, 12, 18, 14, 0)          # 2 dias depois do GATILHO (não do passo anterior)
    assert horas[2] == local(2026, 12, 17, 8, 0)           # 19h cai fora da janela: dia seguinte às 8


def test_conteudo_por_tipo_de_canal():
    assert regras.conteudo_limpo({"tipo": "texto", "texto": " oi "}, "nao_oficial")["texto"] == "oi"
    with pytest.raises(regras.ErroAgenda, match="Escreva"):
        regras.conteudo_limpo({"tipo": "texto", "texto": "  "}, "nao_oficial")
    with pytest.raises(regras.ErroAgenda, match="só existe em número oficial"):
        regras.conteudo_limpo({"tipo": "modelo_oficial", "id_modelo_oficial": "m1"}, "nao_oficial")
    with pytest.raises(regras.ErroAgenda, match="Anexe"):
        regras.conteudo_limpo({"tipo": "imagem", "midia_url": ""}, "nao_oficial")
    audio = regras.conteudo_limpo({"tipo": "audio", "midia_url": "https://x/a.ogg", "texto": "não vai"}, "nao_oficial")
    assert audio["texto"] is None                         # áudio sai sem texto
    modelo = regras.conteudo_limpo({"tipo": "modelo_oficial", "id_modelo_oficial": "m1", "parametros": {"nome": "Ana"}}, "oficial")
    assert modelo["parametros"] == {"nome": "Ana"}
    with pytest.raises(regras.ErroAgenda, match="Mensagem 2"):
        regras.passos_limpos([{"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "a"}, {"qtd": 1, "unidade": "ano"}], "nao_oficial")


def test_notas_e_motivos():
    agora = local(2026, 12, 16, 10, 0).astimezone(timezone.utc)
    item = {"tipo": "audio", "midia_nome": "oi.ogg", "agendada_para": agora + timedelta(days=2)}
    nota = regras.nota_avulsa(item, agora)
    assert nota.startswith("🎙️ ÁUDIO AGENDADO") and "um áudio (oi.ogg)" in nota and "em 2 dias" in nota
    assert "sexta-feira" in nota
    cancel = regras.nota_cancelamento({"tipo": "texto", "texto": "Oi", "agendada_para": agora}, quem="Ana")
    assert "NÃO será enviada" in cancel and "por Ana" in cancel
    incerto = regras.nota_cancelamento({"tipo": "modelo_oficial", "agendada_para": agora}, incerto=True)
    assert "NÃO será" not in incerto and "confira a conversa" in incerto
    assert "respondeu" in regras.nota_fim_da_sequencia("Follow", "respondeu", canceladas=2)
    assert "janela de 24 h" in regras.motivo_legivel({"situacao": "falhou", "motivo": "janela de 24 h fechada"})
    assert "Talvez" in regras.motivo_legivel({"situacao": "conferir", "motivo": "x"})


# ================================================================================================ falsos
class HelenaFalsa:
    def __init__(self, erro_envio=None, janela="ACTIVE", sessao_id="s1"):
        self.enviados, self.notas, self.etiquetas, self.erro_envio, self.janela = [], [], [], erro_envio, janela
        self.sessao_id = sessao_id

    async def enviar_no_atendimento(self, id_sessao, *, texto=None, url_arquivo=None, id_canal=None):
        if self.erro_envio and (url_arquivo is None or self.erro_envio.motivo != "so_texto"):
            erro, self.erro_envio = self.erro_envio, (self.erro_envio if self.erro_envio.motivo == "sempre" else None)
            raise erro
        self.enviados.append(("sessao", id_sessao, texto, url_arquivo))
        return f"msg{len(self.enviados)}"

    async def enviar_modelo_no_atendimento(self, id_sessao, id_modelo, parametros=None):
        self.enviados.append(("modelo", id_sessao, id_modelo, parametros))
        return "msg-modelo"

    async def enviar_por_numero(self, **k):
        self.enviados.append(("numero", k))
        return "msg-numero"

    async def sessao_completa(self, id_sessao):
        if id_sessao != self.sessao_id:
            raise ErroHelenaApi("nao_encontrado", id_sessao, 404)
        return {"id": id_sessao, "janela": self.janela, "id_contato": "c1", "id_canal": "canal1", "telefone": "+55 11 98888-7777",
                "nome_contato": "Maria"}

    async def nota(self, id_sessao, texto):
        self.notas.append((id_sessao, texto))

    async def etiquetar(self, id_contato, nomes, remover=False):
        self.etiquetas.append((id_contato, tuple(nomes), remover))

    async def contato_com_etiqueta(self, **k):
        self.etiquetas.append(("novo", tuple(k["etiquetas"]), False))
        return "c-novo"

    ultima_resposta = None

    async def ultima_do_contato(self, id_sessao):
        return self.ultima_resposta

    async def status_da_mensagem(self, id_mensagem):
        return {"status": "READ"}

    async def atendente(self, id_usuario):
        return {"nome": "Ana Atendente"}

    async def garantir_assinatura(self, url, **k):
        return {"acao": "criada"}


class RepoFalso:
    """Só o que o motor e o servico usam, com a mesma semântica de estado do banco."""

    def __init__(self):
        self.fila, self.execs, self.seqs = {}, {}, {}
        self.falhar_marca = False
        self.respondeu = []

    async def liberado(self):
        return True

    async def token(self, _):
        return "tok"

    async def escritorio(self, id_escritorio):
        return {"id": id_escritorio, "nome": "Escritório", "fuso": "America/Sao_Paulo", "situacao": "ativo", "id_conta_helena": "conta1"}

    async def escritorio_por_conta(self, conta):
        return await self.escritorio("esc1") if conta == "conta1" else None

    async def canais(self, _):
        return [{"id": "canal1", "numero": "5511900000000", "tipo": "nao_oficial", "ativo": True, "nome": "Comercial"}]

    async def canal(self, e, c):
        return next((x for x in await self.canais(e) if x["id"] == c), None)

    async def sequencia(self, _, id_seq):
        return self.seqs.get(id_seq)

    async def gravar(self, itens, execucao=None):
        id_exec = None
        if execucao:
            id_exec = f"e{len(self.execs) + 1}"
            self.execs[id_exec] = {**execucao, "id": id_exec, "situacao": "ativa", "etiqueta_posta": False,
                                       "iniciada_em": regras.agora_utc() - timedelta(seconds=1)}
        ids = []
        for item in itens:
            i = f"i{len(self.fila) + 1}"
            self.fila[i] = {**item, "id": i, "id_execucao": id_exec, "situacao": "pendente", "tentativas": 0, "envio_iniciado_em": None}
            ids.append(i)
        return {"id_execucao": id_exec, "ids": ids}

    async def marcar_etiqueta_posta(self, id_exec, posta=True, id_contato=None):
        self.execs[id_exec]["etiqueta_posta"] = posta
        self.execs[id_exec]["id_contato_helena"] = self.execs[id_exec].get("id_contato_helena") or id_contato

    def _marco(self, e):
        sairam = [i["enviada_em"] for i in self.fila.values() if i.get("id_execucao") == e["id"] and i.get("enviada_em")
                  and i["enviada_em"] >= max(x for x in (e["iniciada_em"], e.get("retomada_em")) if x)]
        return min(sairam) if sairam else None

    async def execucoes_ativas_do_contato(self, _, telefone, id_contato, com_pausadas=False):
        aceitas = ("ativa", "pausada") if com_pausadas else ("ativa",)
        return [{**e, "marco_resposta": self._marco(e)} for e in self.execs.values() if e["situacao"] in aceitas
                and (e["telefone"] == telefone or (id_contato and e.get("id_contato_helena") == id_contato))]

    async def encerrar_execucao(self, _, id_exec, situacao, motivo=None, quem=None):
        e = self.execs.get(id_exec)
        if not e or e["situacao"] != "ativa":
            return None, 0
        e["situacao"] = situacao
        n = 0
        for i in self.fila.values():
            if i["id_execucao"] == id_exec and i["situacao"] in ("pendente", "aguardando"):
                i["situacao"], n = "cancelada", n + 1
        return dict(e), n

    async def pausar_execucao(self, _, id_exec, motivo, quem=None, respondeu_em=None):
        e = self.execs.get(id_exec)
        if not e or e["situacao"] != "ativa":
            return None, 0
        e.update(situacao="pausada", motivo=motivo, respondeu_em=respondeu_em)
        n = 0
        for i in self.fila.values():
            if i["id_execucao"] == id_exec and i["situacao"] in ("pendente", "aguardando"):
                i["situacao"], n = "pausado", n + 1
        return dict(e), n

    async def guardar_reservado(self, id_item, motivo):
        self.fila[id_item].update(situacao="pausado", motivo=motivo)

    async def etiqueta_em_uso(self, *a):
        return False

    async def marcar_respondeu(self, _, telefone, quando):
        self.respondeu.append(telefone)

    async def execucoes_que_terminaram(self):
        saida = []
        for e in self.execs.values():
            meus = [i for i in self.fila.values() if i["id_execucao"] == e["id"]]
            if e["situacao"] == "ativa" and meus and all(i["situacao"] not in ("pendente", "aguardando", "enviando", "pausado") for i in meus):
                saida.append({"id": e["id"], "id_escritorio": "esc1", "nome_sequencia": e["nome_sequencia"],
                              "com_falha": any(i["situacao"] in ("falhou", "conferir") for i in meus),
                              "alguma_saiu": any(i["situacao"] in ("enviada", "entregue", "lida", "conferir", "falhou") for i in meus)})
        return saida

    async def pausar_orfas(self):
        n = 0
        for e in self.execs.values():
            meus = [i["situacao"] for i in self.fila.values() if i["id_execucao"] == e["id"]]
            if e["situacao"] == "ativa" and "pausado" in meus and not {"pendente", "aguardando", "enviando"} & set(meus):
                e["situacao"], n = "pausada", n + 1
        return n

    async def recuperar_presos(self):
        return {}

    async def reservar(self, limite, lock):
        agora = regras.agora_utc()
        lote = [i for i in self.fila.values() if i["situacao"] in ("pendente", "aguardando") and i["agendada_para"] <= agora][:limite]
        for i in lote:
            i["situacao"], i["tentativas"], i["envio_iniciado_em"] = "enviando", i["tentativas"] + 1, None
        saida = []
        for i in lote:
            e = self.execs.get(i["id_execucao"]) if i.get("id_execucao") else None
            saida.append(dict(i, id_escritorio="esc1", parar_ao_responder=e and e["parar_ao_responder"],
                              marco_resposta=e and self._marco(e), situacao_execucao=e and e["situacao"]))
        return saida

    async def marcar_iniciado(self, id_item):
        if self.falhar_marca:
            raise RuntimeError("banco fora")
        self.fila[id_item]["envio_iniciado_em"] = regras.agora_utc()
        return True

    async def cancelar_reservado(self, id_item, motivo):
        self.fila[id_item].update(situacao="cancelada", motivo=motivo)

    async def devolver(self, id_item):
        self.fila[id_item]["situacao"] = "pendente"

    async def marcar_enviado(self, id_item, id_msg):
        self.fila[id_item].update(situacao="enviada", id_mensagem_helena=id_msg, enviada_em=regras.agora_utc())

    async def marcar_conferir(self, id_item, motivo, id_msg=None):
        self.fila[id_item].update(situacao="conferir", motivo=motivo)

    async def marcar_falha(self, id_item, motivo):
        self.fila[id_item].update(situacao="falhou", motivo=motivo)

    async def adiar(self, id_item, motivo, espera):
        self.fila[id_item].update(situacao="aguardando", motivo=motivo, agendada_para=regras.agora_utc() + timedelta(seconds=espera))

    async def itens(self, _, telefone=None, limite=100, **k):
        return [dict(i) for i in self.fila.values() if not telefone or i["telefone"] == telefone], len(self.fila)

    async def execucoes(self, *a, **k):
        return []

    async def sequencias(self, *a, **k):
        return list(self.seqs.values())

    async def modelos(self, _):
        return []

    async def sem_confirmacao(self):
        return []

    async def escritorios_com_sequencia_ativa(self):
        return []

    async def atualizar_entrega(self, *a):
        return 1


def montar(helena=None, repo=None):
    repo = repo or RepoFalso()
    helena = helena or HelenaFalsa()
    ag = Agendador(repo, helena_por_token=lambda t, u: helena)
    return ag, repo, helena


ESCRITORIO = {"id": "esc1", "nome": "Escritório", "fuso": "America/Sao_Paulo", "situacao": "ativo"}
DESTINO = {"id_canal_helena": "canal1", "tipo_canal": "nao_oficial", "numero_canal": "5511900000000", "id_sessao_helena": "s1",
           "id_contato_helena": "c1", "telefone": "5511988887777", "nome_contato": "Maria"}


def _vencer(repo):
    for i in repo.fila.values():
        i["agendada_para"] = regras.agora_utc() - timedelta(minutes=1)


# ================================================================================================ serviço
async def test_agendar_avulsa_grava_e_anota():
    ag, repo, helena = montar()
    r = await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "Oi, Maria"}, regras.agora_utc() + timedelta(hours=2), quem="Ana")
    assert r["ok"] and r["nota"] and len(repo.fila) == 1
    assert helena.notas[0][0] == "s1" and "📅 MENSAGEM AGENDADA" in helena.notas[0][1]
    with pytest.raises(regras.ErroAgenda, match="futuro"):
        await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "x"}, regras.agora_utc() - timedelta(hours=1), quem="Ana")


async def test_oficial_sem_atendimento_so_com_modelo():
    ag, _, _ = montar()
    destino = {**DESTINO, "tipo_canal": "oficial", "id_sessao_helena": None}
    with pytest.raises(regras.ErroAgenda, match="modelo aprovado"):
        await ag.agendar(ESCRITORIO, destino, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(hours=1), quem=None)
    # e mesmo com atendimento aberto, no oficial só modelo aprovado (avulso ou sequência)
    with pytest.raises(regras.ErroAgenda, match="só dá para agendar modelo"):
        await ag.agendar(ESCRITORIO, {**DESTINO, "tipo_canal": "oficial"}, {"tipo": "texto", "texto": "oi"},
                         regras.agora_utc() + timedelta(hours=1), quem=None)
    with pytest.raises(regras.ErroAgenda, match="Mensagem 1"):
        regras.passos_limpos([{"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "oi"}], "oficial")


async def test_sequencia_poe_etiqueta_e_para_quando_o_lead_responde():
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Follow", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": "📅 Follow ativo",
                             "parar_ao_responder": True, "janela": {}, "passos": [
                                 {"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "1"},
                                 {"qtd": 3, "unidade": "dia", "tipo": "texto", "texto": "2"}]}
    r = await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem="Ana")
    assert len(r["itens"]) == 2 and r["etiqueta"] is True
    assert helena.etiquetas == [("c1", ("📅 Follow ativo",), False)]
    assert "SEQUÊNCIA AGENDADA" in helena.notas[-1][1]
    with pytest.raises(regras.ErroAgenda, match="já está na sequência"):
        await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem="Ana")
    # o lead responde: a sequência PAUSA (17/12): o resto fica guardado, a etiqueta fica e a nota diz como continuar
    corpo = {"eventType": "MESSAGE_RECEIVED", "content": {"id": "m9", "companyId": "conta1", "sessionId": "s1", "direction": "FROM_HUB",
             "type": "TEXT", "text": "Oi, recebi", "details": {"from": "5511988887777", "to": "5511900000000"}}}
    # 18/12 (dono): antes de sair a 1ª mensagem, a resposta não pausa ("ok, obrigado" logo depois de agendar)
    assert await ag.receber_webhook("esc1", corpo) == {"feito": "resposta", "paradas": 0}
    assert {i["situacao"] for i in repo.fila.values()} == {"pendente"}
    _vencer(repo)
    repo.fila["i2"]["agendada_para"] = regras.agora_utc() + timedelta(days=3)
    assert (await Motor(ag, intervalo_s=1).rodada())["enviadas"] == 1           # a 1ª saiu
    corpo["content"].update(id="m10", timestamp=(regras.agora_utc() + timedelta(minutes=5)).isoformat())
    feito = await ag.receber_webhook("esc1", corpo)
    assert feito == {"feito": "resposta", "paradas": 1}
    assert [i["situacao"] for i in repo.fila.values()] == ["enviada", "pausado"]
    assert helena.etiquetas[-1] == ("c1", ("📅 Follow ativo",), False)                 # a etiqueta não saiu
    assert "SEQUÊNCIA PAUSADA" in helena.notas[-1][1] and "Reativar sequência “Follow”" in helena.notas[-1][1]
    assert repo.respondeu[-1] == "5511988887777" and next(iter(repo.execs.values()))["respondeu_em"]


async def test_mensagem_da_equipe_ou_resposta_automatica_nao_para_a_sequencia():
    ag, repo, _ = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "F", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": None,
                             "parar_ao_responder": True, "janela": {}, "passos": [{"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "1"}]}
    await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem=None)
    da_equipe = {"eventType": "MESSAGE_SENT", "content": {"id": "m1", "direction": "TO_HUB", "origin": "DEFAULT", "type": "TEXT", "text": "oi",
                 "details": {"from": "5511900000000", "to": "5511988887777"}}}
    assert (await ag.receber_webhook("esc1", da_equipe))["feito"] == "ignorado"
    outra_conta = {"eventType": "MESSAGE_RECEIVED", "content": {"id": "m2", "companyId": "outra", "direction": "FROM_HUB", "type": "TEXT",
                   "text": "oi", "details": {"from": "5511988887777", "to": "5511900000000"}}}
    assert (await ag.receber_webhook("esc1", outra_conta))["motivo"] == "outra_conta"
    assert all(i["situacao"] == "pendente" for i in repo.fila.values())


# ================================================================================================ motor
async def test_motor_envia_e_fecha_a_sequencia_concluida():
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "F", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": "x",
                             "parar_ao_responder": False, "janela": {}, "passos": [
                                 {"qtd": 0, "unidade": "hora", "tipo": "imagem", "midia_url": "https://a/b.jpg", "texto": "legenda"}]}
    await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem=None)
    _vencer(repo)
    r = await Motor(ag, intervalo_s=1).rodada()
    assert r["enviadas"] == 1 and r["fechadas"] == 1
    assert [e[3] for e in helena.enviados] == ["https://a/b.jpg", None]          # arquivo e depois a legenda
    assert next(iter(repo.execs.values()))["situacao"] == "concluida"
    assert "SEQUÊNCIA CONCLUÍDA" in helena.notas[-1][1]


async def test_timeout_no_envio_vai_para_conferir_e_nunca_reenvia():
    ag, repo, helena = montar(HelenaFalsa(erro_envio=ErroHelenaApi("talvez_enviado", "ReadTimeout")))
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    _vencer(repo)
    motor = Motor(ag, intervalo_s=1)
    assert (await motor.rodada())["conferir"] == 1
    assert (await motor.rodada()).get("enviadas", 0) == 0 and helena.enviados == []


async def test_instabilidade_adia_e_4xx_falha():
    ag, repo, helena = montar(HelenaFalsa(erro_envio=ErroHelenaApi("limite_de_uso", "429", 429)))
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    _vencer(repo)
    assert (await Motor(ag, intervalo_s=1).rodada())["adiadas"] == 1
    assert next(iter(repo.fila.values()))["situacao"] == "aguardando"
    ag2, repo2, _ = montar(HelenaFalsa(erro_envio=ErroHelenaApi("erro_helena", "HTTP 400: número inválido", 400)))
    await ag2.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    _vencer(repo2)
    await Motor(ag2, intervalo_s=1).rodada()
    item = next(iter(repo2.fila.values()))
    assert item["situacao"] == "falhou" and "400" in item["motivo"]


async def test_sem_gravar_a_intencao_nada_sai():
    ag, repo, helena = montar()
    repo.falhar_marca = True
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    _vencer(repo)
    await Motor(ag, intervalo_s=1).rodada()
    assert helena.enviados == [] and next(iter(repo.fila.values()))["situacao"] == "pendente"


async def test_atrasada_demais_e_janela_fechada_do_oficial_nao_saem():
    ag, repo, helena = montar(HelenaFalsa(janela="EXPIRED"))
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "velha"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "livre"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    repo.fila["i2"]["tipo_canal"] = "oficial"           # linha antiga (de antes da regra de só modelo no oficial)
    _vencer(repo)
    repo.fila["i1"]["agendada_para"] = regras.agora_utc() - timedelta(hours=30)
    await Motor(ag, intervalo_s=1).rodada()
    assert "atrasou" in repo.fila["i1"]["motivo"] and "janela de 24 h fechada" in repo.fila["i2"]["motivo"]
    assert helena.enviados == []


# ================================================================================================ tela do botão
async def test_tela_valida_conta_e_atendimento():
    from app.entrada_agendador import criar_app
    ag, repo, helena = montar()
    app = criar_app(agendador=ag, motor=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/")).status_code == 200
        r = await c.get("/api/contexto", params={"id_da_conta": "conta1", "id_da_sessao": "s1", "id_do_usuario": "u1"})
        assert r.status_code == 200, r.text
        dados = r.json()
        assert dados["destino"]["telefone"] == "5511988887777" and dados["usuario"] == "Ana Atendente"
        assert (await c.get("/api/contexto", params={"id_da_conta": "outra", "id_da_sessao": "s1"})).status_code == 403
        assert (await c.get("/api/contexto", params={"id_da_conta": "conta1", "id_da_sessao": "de-outra-conta"})).status_code == 404
        quando = (regras.agora_utc() + timedelta(hours=1)).isoformat()
        r = await c.post("/api/agendar", json={"id_da_conta": "conta1", "id_da_sessao": "s1", "quando": quando,
                                               "conteudo": {"tipo": "texto", "texto": "Oi"}})
        assert r.status_code == 200 and r.json()["ok"]
        r = await c.post("/api/agendar", json={"id_da_conta": "conta1", "id_da_sessao": "s1", "quando": quando, "conteudo": {"tipo": "texto"}})
        assert r.status_code == 400 and "Escreva" in r.json()["erro"]
        # webhook sem o segredo certo é recusado
        assert (await c.post("/webhook/" + str(uuid.uuid4()), params={"segredo": "x"}, json={})).status_code == 403


# ================================================================================================ banco de verdade
@pytest.mark.skipif(not URL, reason="sem AGENTESIA_TESTE_PG_URL")
async def test_fila_no_banco_de_verdade():
    from app.agendador.banco import RepoAgendador, abrir_pool, fechar_pool

    pool = await abrir_pool(URL)
    try:
        conta = str(uuid.uuid4())
        esc = await pool.fetchval("insert into agentesia_escritorios (nome, id_conta_helena) values ('Teste agendador', $1::uuid) returning id::text", conta)
        repo = RepoAgendador(pool)
        if not await repo.liberado():               # banco de teste sem a 029: aplica (só acrescenta)
            from pathlib import Path
            await pool.execute((Path(__file__).parents[1] / "db" / "migracoes" / "029_agentesia_agendador.sql").read_text(encoding="utf-8"))
            repo = RepoAgendador(pool)
        assert await repo.liberado()
        assert (await repo.escritorio_por_conta(conta))["id"] == esc
        agora = regras.agora_utc()
        base = {"id_escritorio": esc, "id_canal_helena": "c1", "tipo_canal": "nao_oficial", "numero_canal": "5511900000000",
                "id_sessao_helena": "s1", "telefone": "5511988887777", "tipo": "texto", "texto": "oi"}
        g = await repo.gravar([{**base, "agendada_para": agora - timedelta(minutes=1), "passo": 1, "total_passos": 2},
                               {**base, "agendada_para": agora + timedelta(days=1), "passo": 2, "total_passos": 2}],
                              {"id_escritorio": esc, "nome_sequencia": "F", "id_canal_helena": "c1", "telefone": "5511988887777",
                               "etiqueta": "x", "parar_ao_responder": True})
        i1, i2 = g["ids"]
        # reserva atômica: só o vencido, e uma vez só
        lote = await repo.reservar(10, 15)
        assert [x["id"] for x in lote] == [i1] and await repo.reservar(10, 15) == []
        # cancelar o que está saindo não vale; o pendente vale
        assert await repo.cancelar_item(esc, i1, "Ana") is None
        assert (await repo.cancelar_item(esc, i2, "Ana"))["id"] == i2
        # processo caiu depois da marca: conferir (nunca volta para a fila)
        assert await repo.marcar_iniciado(i1)
        await pool.execute("update agentesia_agendador_itens set reservado_ate = now() - interval '1 minute' where id = $1::uuid", i1)
        assert (await repo.recuperar_presos())["conferir"] == 1
        assert await repo.resolver_conferir(esc, i1, True, "Ana")
        assert await repo.atualizar_entrega(esc, "nada", "READ") == 0
        # execução: nada aberto → termina; ao responder depois, conta na métrica
        assert [e["id"] for e in await repo.execucoes_que_terminaram()] == [g["id_execucao"]]
        execucao, canceladas = await repo.encerrar_execucao(esc, g["id_execucao"], "concluida")
        assert execucao and canceladas == 0
        assert await repo.marcar_respondeu(esc, "5511988887777", regras.agora_utc() + timedelta(seconds=1)) == 1
        itens, total = await repo.itens(esc, busca="oi")
        assert total == 2 and itens[0]["nome_sequencia"] == "F"
        m = await repo.metricas(esc, agora - timedelta(days=1))
        assert m["mensagens"]["enviadas"] == 1 and m["mensagens"]["responderam"] == 1 and m["mensagens"]["canceladas"] == 1
        # sequência e modelo
        id_seq = await repo.salvar_sequencia(esc, {"nome": "S", "tipo_canal": "oficial", "id_canal_helena": "canal-of",
                                                    "passos": [{"qtd": 1, "midia_url": "https://x/a.ogg"}], "janela": {}})
        assert (await repo.sequencias(esc))[0]["id_canal_helena"] == "canal-of"
        # biblioteca: o que sobe pelo agendador entra na Biblioteca de Mídia e conta no espaço
        id_midia = await repo.guardar_na_biblioteca(esc, nome="lembrete", tipo="audio", url="https://x/a.ogg", caminho="e/audio/a.ogg",
                                                    mime="audio/ogg", tamanho=1234, pasta="Mensagens agendadas")
        bib = await repo.midias(esc, "audio")
        assert bib["itens"][0]["id"] == id_midia and bib["usado_bytes"] == 1234
        assert "sequência" in (await repo.quem_usa_a_url(esc, "https://x/a.ogg") or "")
        assert await repo.quem_usa_a_url(esc, "https://x/nada.ogg") is None
        id_mod = await repo.salvar_modelo(esc, {"nome": "M", "texto": "oi"})
        assert (await repo.modelos(esc))[0]["id"] == id_mod
    finally:
        await pool.execute("delete from agentesia_escritorios where nome = 'Teste agendador'")
        await fechar_pool(pool)


# ================================================================================================ follow-up da IA
async def test_followup_da_ia_nao_entra_quando_ha_mensagem_agendada():
    import asyncpg
    from app.followup.servico import tem_mensagem_agendada

    class Conexao:
        def __init__(self, resposta=None, erro=None):
            self.resposta, self.erro, self.args = resposta, erro, None

        async def fetchval(self, sql, *args):
            self.args = args
            if self.erro:
                raise self.erro
            return self.resposta

    c = Conexao(True)
    assert await tem_mensagem_agendada(c, "esc1", "5511988887777") is True and c.args == ("esc1", "5511988887777")
    assert await tem_mensagem_agendada(Conexao(False), "esc1", "5511988887777") is False
    assert await tem_mensagem_agendada(Conexao(True), "esc1", None) is False           # sem telefone, nem consulta
    assert await tem_mensagem_agendada(Conexao(erro=asyncpg.UndefinedTableError("x")), "esc1", "55") is False   # sem a 029


async def test_oficial_dentro_da_janela_aceita_mensagem_comum_ate_ela_fechar():
    ag, repo, helena = montar()
    agora = regras.agora_utc()
    destino = {**DESTINO, "tipo_canal": "oficial", "janela": "ACTIVE", "janela_ate": agora + timedelta(hours=2)}
    r = await ag.agendar(ESCRITORIO, destino, {"tipo": "texto", "texto": "Às 13h"}, agora + timedelta(hours=1), quem=None)
    assert r["ok"]
    with pytest.raises(regras.ErroAgenda, match="janela de 24 h fecha"):
        await ag.agendar(ESCRITORIO, destino, {"tipo": "texto", "texto": "tarde demais"}, agora + timedelta(hours=3), quem=None)
    with pytest.raises(regras.ErroAgenda, match="fechada"):
        await ag.agendar(ESCRITORIO, {**destino, "janela": "EXPIRED"}, {"tipo": "imagem", "midia_url": "https://a/b.jpg"},
                         agora + timedelta(minutes=30), quem=None)
    modelo = await ag.agendar(ESCRITORIO, {**destino, "janela": "EXPIRED"}, {"tipo": "modelo_oficial", "id_modelo_oficial": "m1"},
                              agora + timedelta(days=3), quem=None)
    assert modelo["ok"]                                          # modelo aprovado sai a qualquer hora


async def test_sequencia_presa_ao_numero():
    ag, repo, _ = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Oficial", "tipo_canal": "oficial", "id_canal_helena": "outro-numero", "ativa": True,
                       "etiqueta": None, "parar_ao_responder": True, "janela": {},
                       "passos": [{"qtd": 0, "unidade": "hora", "tipo": "modelo_oficial", "id_modelo_oficial": "m1"}]}
    with pytest.raises(regras.ErroAgenda, match="outro número"):
        await ag.agendar_sequencia(ESCRITORIO, {**DESTINO, "tipo_canal": "oficial"}, "sq", quem=None)


async def test_cadencia_completa_e_corte_quando_o_lead_responde_mesmo_sem_webhook():
    """Sequência de 3 passos: o 1º sai; o contato responde e o webhook se perde; no 2º passo o motor confere a conversa,
    não envia, corta o 3º, tira a etiqueta e anota."""
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Follow", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": "📅 Follow",
                       "parar_ao_responder": True, "janela": {}, "passos": [
                           {"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "1"},
                           {"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "2"},
                           {"qtd": 3, "unidade": "dia", "tipo": "texto", "texto": "3"}]}
    r = await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem="Ana")
    horas = [datetime.fromisoformat(i["agendada_para"]) for i in r["itens"]]
    assert horas[1] - horas[0] == timedelta(days=1) and horas[2] - horas[0] == timedelta(days=3)   # contam do início
    motor = Motor(ag, intervalo_s=1)
    repo.fila["i1"]["agendada_para"] = regras.agora_utc() - timedelta(minutes=1)
    assert (await motor.rodada())["enviadas"] == 1
    helena.ultima_resposta = regras.agora_utc() + timedelta(minutes=1)   # respondeu depois da 1ª; o webhook não chegou
    repo.fila["i2"]["agendada_para"] = regras.agora_utc() - timedelta(minutes=1)
    resultado = await motor.rodada()
    assert resultado["paradas"] == 1 and len(helena.enviados) == 1
    assert [repo.fila[i]["situacao"] for i in ("i1", "i2", "i3")] == ["enviada", "pausado", "pausado"]   # nada se perde
    assert next(iter(repo.execs.values()))["situacao"] == "pausada"
    assert helena.etiquetas[-1] == ("c1", ("📅 Follow",), False) and "SEQUÊNCIA PAUSADA" in helena.notas[-1][1]


async def test_sem_parar_ao_responder_a_cadencia_segue():
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Avisos", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": None,
                       "parar_ao_responder": False, "janela": {}, "passos": [
                           {"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "1"}]}
    await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem=None)
    helena.ultima_resposta = regras.agora_utc()
    _vencer(repo)
    assert (await Motor(ag, intervalo_s=1).rodada())["enviadas"] == 1


def test_modelo_salvo_sem_a_variavel_do_nome_vai_com_o_nome_do_contato():
    """20/12: a tela mostrava "{nome}" no campo e mandava as variáveis vazias: a Meta recusava a mensagem."""
    passo = {"tipo": "modelo_oficial", "id_modelo_oficial": "m1", "nome_modelo_oficial": "lembrete",
             "texto": "Oi {{nome}}, tudo bem?", "parametros": {}}
    pronto = regras.preencher_modelo(passo, "maria aparecida")
    assert pronto["parametros"] == {"nome": "Maria"} and pronto["texto"] == "Oi Maria, tudo bem?"


def test_variaveis_do_template_por_contato():
    passo = {"tipo": "modelo_oficial", "id_modelo_oficial": "m1", "nome_modelo_oficial": "retomada",
             "parametros": {"nome": "{nome}", "protocolo": "123"}, "texto": "Oi {{nome}}, protocolo {{protocolo}}"}
    a = regras.preencher_modelo(passo, "maria aparecida")
    assert a["parametros"] == {"nome": "Maria", "protocolo": "123"} and a["texto"] == "Oi Maria, protocolo 123"
    assert regras.preencher_modelo(passo, "João")["parametros"]["nome"] == "João"          # cada contato o seu
    assert regras.preencher_modelo({**passo, "parametros": {"nome": ""}}, None)["parametros"]["nome"] == "cliente"
    assert regras.preencher_modelo(passo, "N° ☝🏼")["parametros"]["nome"] == "cliente"      # nome do WhatsApp só com símbolo
    assert regras.primeiro_nome("☝🏼 5511999") == "" and regras.primeiro_nome("joão silva") == "João"
    with pytest.raises(regras.ErroAgenda, match="protocolo"):
        regras.preencher_modelo({**passo, "parametros": {"protocolo": ""}}, "Ana")


async def test_sequencia_oficial_de_follow_up_ponta_a_ponta():
    """Sequência só de templates no número oficial: cada passo sai como template no atendimento, com o nome do contato."""
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Follow oficial", "tipo_canal": "oficial", "id_canal_helena": "canal1", "ativa": True,
                       "etiqueta": None, "parar_ao_responder": True, "janela": {}, "passos": [
                           {"qtd": 0, "unidade": "hora", "tipo": "modelo_oficial", "id_modelo_oficial": "m1", "nome_modelo_oficial": "retomada",
                            "parametros": {"nome": "{nome}"}, "texto": "Oi {{nome}}!"},
                           {"qtd": 2, "unidade": "dia", "tipo": "modelo_oficial", "id_modelo_oficial": "m2", "nome_modelo_oficial": "lembrete",
                            "parametros": {"nome": "{nome}"}}]}
    destino = {**DESTINO, "tipo_canal": "oficial", "janela": "EXPIRED"}
    r = await ag.agendar_sequencia(ESCRITORIO, destino, "sq", quem="Ana")
    assert r["itens"][0]["texto"] == "Oi Maria!"
    _vencer(repo)
    assert (await Motor(ag, intervalo_s=1).rodada())["enviadas"] == 2
    assert [e[:4] for e in helena.enviados] == [("modelo", "s1", "m1", {"nome": "Maria"}), ("modelo", "s1", "m2", {"nome": "Maria"})]
    with pytest.raises(regras.ErroAgenda, match="Mensagem 1"):          # no oficial, sequência só com template
        regras.passos_limpos([{"qtd": 0, "unidade": "hora", "tipo": "texto", "texto": "oi"}], "oficial")


async def test_sequencia_com_data_da_primeira_mensagem():
    """Dono, 17/12: "volta o contato comigo no dia 20 de janeiro": a 1ª sai na data e hora escolhidas e as outras
    mantêm os mesmos intervalos da sequência, contados a partir dela (2, 7, 15 dias → 1ª, +5, +13)."""

    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Cadência", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": None,
                       "parar_ao_responder": True, "janela": {"dias": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "16:00"},
                       "passos": [{"qtd": 2, "unidade": "dia", "tipo": "texto", "texto": "1"},
                                  {"qtd": 7, "unidade": "dia", "tipo": "texto", "texto": "2"},
                                  {"qtd": 15, "unidade": "dia", "tipo": "texto", "texto": "3"},
                                  {"qtd": 6, "unidade": "mes", "tipo": "texto", "texto": "4"}]}
    sp = regras.fuso("America/Sao_Paulo")
    ano = regras.agora_utc().year + 1
    primeira = datetime(ano, 1, 20, 9, 30, tzinfo=sp)              # o dia que o lead pediu
    r = await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", primeira=primeira, quem="Ana")
    datas = [datetime.fromisoformat(str(i["agendada_para"])).astimezone(sp) for i in r["itens"]]
    assert datas[0] == primeira
    assert all(d.weekday() < 5 and 8 <= d.hour < 16 for d in datas[1:])
    d2, d3 = ((d.date() - primeira.date()).days for d in datas[1:3])
    assert 5 <= d2 <= 7 and 13 <= d3 <= 15                              # +5 e +13 (fim de semana empurra)
    assert datas == sorted(datas) and datas[3].month == 7               # 6 meses depois do começo (18/01 → 18/07)
    assert "pausa se o contato responder" in helena.notas[-1][1]
    with pytest.raises(regras.ErroAgenda, match="já passou"):
        repo.execs.clear()
        await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", primeira=regras.agora_utc() - timedelta(days=1), quem="Ana")


async def test_primeira_em_31_com_passos_em_meses_nao_escorrega():
    """Revisão 18/12: 1ª em 31/03 com passos de 1 e 2 meses: a 2ª cai em 30/04 (não em 28/04)."""
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Meses", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": None,
                       "parar_ao_responder": True, "janela": {},
                       "passos": [{"qtd": 1, "unidade": "mes", "tipo": "texto", "texto": "1"},
                                  {"qtd": 2, "unidade": "mes", "tipo": "texto", "texto": "2"}]}
    sp = regras.fuso("America/Sao_Paulo")
    primeira = datetime(regras.agora_utc().year + 1, 3, 31, 10, 0, tzinfo=sp)
    r = await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", primeira=primeira, quem="Ana")
    segunda = datetime.fromisoformat(str(r["itens"][1]["agendada_para"])).astimezone(sp)
    assert (segunda.month, segunda.day) == (4, 30)


async def test_pausada_nao_deixa_por_de_novo_na_mesma_sequencia():
    ag, repo, helena = montar()
    repo.seqs["sq"] = {"id": "sq", "nome": "Follow", "tipo_canal": "nao_oficial", "ativa": True, "etiqueta": None,
                       "parar_ao_responder": True, "janela": {}, "passos": [{"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "1"}]}
    r = await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem="Ana")
    await ag.pausar_execucao("esc1", r["id_execucao"], quem="Ana")
    with pytest.raises(regras.ErroAgenda, match="pausada"):
        await ag.agendar_sequencia(ESCRITORIO, DESTINO, "sq", quem="Ana")


async def test_token_trocado_tenta_de_novo_com_o_novo():
    """20/12: o token antigo fica guardado por 5 min; recusado, o motor relê o do cadastro em vez de falhar de vez."""
    class Helena(HelenaFalsa):
        valido = "novo"

        async def enviar_no_atendimento(self, *a, **k):
            if self.usado != self.valido:
                raise ErroHelenaApi("token_recusado", "a Helena recusou o token", 401)
            return await super().enviar_no_atendimento(*a, **k)

    repo, helena, cadastro = RepoFalso(), Helena(), ["antigo"]

    async def token(_):
        return cadastro[0]

    def por_token(t, _url):
        helena.usado = t
        return helena

    repo.token = token
    ag = Agendador(repo, helena_por_token=por_token)
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    cadastro[0] = "novo"
    _vencer(repo)
    motor = Motor(ag, intervalo_s=1)
    assert (await motor.rodada())["adiadas"] == 1 and helena.enviados == []
    _vencer(repo)
    assert (await motor.rodada())["enviadas"] == 1 and len(helena.enviados) == 1
    # token errado de verdade: falha depois das tentativas
    helena.valido = "outro"
    await ag.agendar(ESCRITORIO, DESTINO, {"tipo": "texto", "texto": "oi 2"}, regras.agora_utc() + timedelta(minutes=5), quem=None)
    for _ in range(4):
        _vencer(repo)
        await motor.rodada()
    assert list(repo.fila.values())[-1]["situacao"] == "falhou" and len(helena.enviados) == 1
