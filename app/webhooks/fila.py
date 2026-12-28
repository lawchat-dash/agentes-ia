"""A fila dos webhooks: tira da agentesia_webhook_envios, monta o pacote, envia e registra o que aconteceu.

Roda no app "ia" (app/main.py), separada da fila de ações do atendimento: sistema de fora lento ou fora do ar só segura
os envios dele mesmo.
  - um webhook por vez dentro dele mesmo, até AO_MESMO_TEMPO webhooks juntos;
  - falhou: tenta de novo em 1 min, 5 min, 30 min, 2 h, 6 h, 12 h, 24 h e 24 h (3 dias). O sistema nem respondeu: os
    outros da mesma fila esperam um minuto, sem gastar tentativa. Voltou a receber: o que ficou esperando sai em seguida;
  - acabaram as tentativas e nada foi recebido desde a primeira: o webhook é desligado e a conta é avisada (sino do painel
    e grupo de alerta). Respondeu 410 (endereço desativado): desligado na hora;
  - o corpo é montado na primeira tentativa e repetido igual nas outras, com o mesmo código, para o outro lado não
    cadastrar duas vezes. Só é remontado se o webhook foi editado no meio (ex.: um campo com o nome errado).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.webhooks import dados as pacotes
from app.webhooks import envio as rede
from app.webhooks import eventos, registro

log = logging.getLogger("agentesia.webhooks")

TICK_S = 3.0
AO_MESMO_TEMPO = 8
POR_VEZ = 5
POR_CONTA = 2                    # webhooks da mesma conta ao mesmo tempo: uma conta lenta não ocupa todas as vagas
MAX_POR_RODADA = 20
ESPERAS_S = (60, 300, 1800, 7200, 21600, 43200, 86400, 86400)      # depois da 1ª tentativa: 9 ao todo, em ~3 dias
SISTEMA_FORA_S = 60
ESPERA_MAXIMA_DA_FILA_S = 3600   # o Retry-After de um envio não segura os outros por mais que isto
CONEXOES = 2
GUARDAR_DIAS = 30
MAX_HISTORICO = 30
ESPERAR_RESUMO = timedelta(minutes=10)
ESPERAR_PDF = timedelta(minutes=2)
AO_DESLIGAR_S = 3.0              # o servidor reiniciando não espera mais que isto: o envio cortado volta para a fila
JANELA_DO_ASSINADO_H = 6.0
FOLGA_DO_CARD = timedelta(minutes=10)

MOTIVO_DESLIGADO = "O webhook estava desligado."


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _dict(linha: Any) -> dict[str, Any]:
    """Linha do banco com os campos json já lidos."""
    item = dict(linha)
    for campo in ("campos", "acesso", "cabecalhos", "dados", "historico"):
        if isinstance(item.get(campo), str):
            item[campo] = json.loads(item[campo])
    return item


def proxima_espera(tentativas: int, resultado: rede.Resultado) -> float | None:
    """Segundos até a próxima tentativa; None = acabaram. `tentativas` já conta a que falhou agora."""
    if tentativas > len(ESPERAS_S):
        return None
    espera = ESPERAS_S[tentativas - 1] * random.uniform(0.9, 1.1)      # sem todo mundo voltar no mesmo segundo
    return max(espera, float(resultado.esperar_s or 0))


async def pool_do_carteiro(url: str, da_ia: Any) -> Any:
    """Conexões só dele, para uma fila grande nunca disputar o banco com o atendimento. Com um banco de poucas conexões
    (demonstração, testes) usa as mesmas."""
    if da_ia.get_max_size() <= CONEXOES * 2:
        return da_ia
    import asyncpg

    from app.banco.postgres import _reset_do_pool
    return await asyncpg.create_pool(url, min_size=0, max_size=CONEXOES, statement_cache_size=0, timeout=10, command_timeout=30,
                                     max_inactive_connection_lifetime=300, reset=_reset_do_pool())


async def ler_segredos(pool: Any, id_segredo: Any) -> dict[str, Any]:
    if not id_segredo:
        return {}
    bruto = await pool.fetchval("select decrypted_secret from vault.decrypted_secrets where id = $1::uuid", str(id_segredo))
    return json.loads(bruto) if bruto else {}


async def ler_webhook(pool: Any, id_webhook: Any) -> dict[str, Any] | None:
    linha = await pool.fetchrow("select * from agentesia_webhooks where id = $1::uuid", str(id_webhook))
    return _dict(linha) if linha else None


# ---------------------------------------------------------------------------- uma entrega
async def corpo_do(pool: Any, webhook: dict[str, Any], envio: dict[str, Any]) -> str | None:
    """O corpo a enviar: o mesmo da primeira tentativa, a não ser que o webhook tenha sido editado depois. None = o lead
    já não existe."""
    if envio["corpo"] and (envio["teste"] or (envio["montado_em"] and envio["montado_em"] >= webhook["atualizado_em"])):
        return envio["corpo"]
    pacote = await pacotes.montar(pool, envio, pacotes.blocos_que_vao(webhook))
    return pacotes.escrever(pacotes.moldar(pacote, webhook)) if pacote else None


async def entregar(pool: Any, webhook: dict[str, Any], segredos: dict[str, Any], envio: dict[str, Any], *,
                   manual: bool = False, situacao_antes: str = "pendente") -> rede.Resultado | None:
    """Uma tentativa, do corpo ao registro. O envio já está reservado (situacao 'enviando'). None = cancelado.
    manual: o botão Reenviar; não gasta as tentativas automáticas nem muda para pior o que já tinha dado certo."""
    corpo = await corpo_do(pool, webhook, envio)
    if corpo is None:
        await _fechar(pool, envio["id"], "cancelado", erro="O atendimento foi apagado.")
        return None
    if corpo != envio["corpo"]:
        await pool.execute("update agentesia_webhook_envios set corpo = $2, montado_em = now() where id = $1", envio["id"], corpo)
    bruto = corpo.encode()
    resultado = await rede.enviar(webhook["url"], metodo=webhook["metodo"], corpo=bruto,
                                  cabecalhos=rede.montar_cabecalhos(webhook, segredos, envio["id_evento"], bruto))
    tentativas = envio["tentativas"] + (0 if manual else 1)
    espera = None
    if resultado.ok:
        situacao = "enviado"
    elif manual:
        situacao = situacao_antes if situacao_antes in ("pendente", "enviado") else "falhou"
    else:
        espera = None if resultado.codigo == "desativado" else proxima_espera(tentativas, resultado)
        situacao = "falhou" if espera is None else "pendente"
    await _gravar(pool, webhook, envio, resultado, situacao, tentativas, espera, manual)
    log.info("webhook %s %s: %s (%s, %s ms, tentativa %s)", webhook["id"], envio["evento"], resultado.codigo,
             resultado.status or "-", resultado.ms, tentativas)
    if situacao == "falhou" and not manual:
        await _desligar_se_morreu(pool, webhook, envio, resultado)
    return resultado


async def _gravar(pool: Any, webhook: dict[str, Any], envio: dict[str, Any], r: rede.Resultado, situacao: str,
                  tentativas: int, espera: float | None, manual: bool) -> None:
    """A tentativa no histórico do envio e a saúde do webhook (o teste da tela não mexe na saúde)."""
    linha = {"em": pacotes.momento(_agora()), "status": r.status, "ms": r.ms, "erro": r.erro, **({"manual": True} if manual else {})}
    historico = [*(envio.get("historico") or []), linha][-MAX_HISTORICO:]
    async with pool.acquire() as c, c.transaction():
        await c.execute(
            """update agentesia_webhook_envios
                  set situacao = $2, tentativas = $3, travada_ate = null, duracao_ms = $7,
                      status_http = case when $11 then status_http else $4 end, resposta = case when $11 then resposta else $5 end,
                      erro = case when $11 then erro else $6 end, historico = $8::jsonb, primeira_em = coalesce(primeira_em, now()),
                      proxima_em = case when $9::float8 is null then proxima_em else now() + make_interval(secs => $9::float8) end,
                      enviado_em = case when $10 then now() else enviado_em end
                where id = $1 and (situacao = 'enviando' or $10)""",       # quem perdeu a vez não apaga o resultado do outro
            envio["id"], situacao, tentativas, r.status, r.resposta or None, r.erro, r.ms,
            json.dumps(historico, ensure_ascii=False), espera, r.ok, situacao == "enviado" and not r.ok)
        if envio["teste"]:
            return
        await c.execute(
            """update agentesia_webhooks
                  set ultimo_envio_em = now(), ultimo_ok_em = case when $2 then now() else ultimo_ok_em end,
                      falhando_desde = case when $2 then null else coalesce(falhando_desde, now()) end,
                      falhas_seguidas = case when $2 then 0 else falhas_seguidas + 1 end,
                      ultimo_erro = case when $2 then null else $3 end
                where id = $1""", webhook["id"], r.ok, r.erro)
        if r.ok and webhook["falhando_desde"]:
            # O sistema voltou: o que estava esperando só porque ele não respondia sai agora (a última tentativa de cada
            # um fica na hora marcada).
            await c.execute(
                """update agentesia_webhook_envios set proxima_em = now()
                    where id_webhook = $1 and situacao = 'pendente' and proxima_em > now()
                      and tentativas between 1 and $2 and (status_http is null or status_http in (502, 503, 504))""",
                webhook["id"], len(ESPERAS_S) - 1)


async def _falha_nossa(pool: Any, envio: dict[str, Any]) -> None:
    """Deu erro do NOSSO lado ao montar ou gravar: conta como tentativa (não fica em volta para sempre) e não suja a
    saúde do webhook, que não tem culpa."""
    tentativas = envio["tentativas"] + 1
    espera = proxima_espera(tentativas, rede.Resultado("erro"))
    await pool.execute(
        """update agentesia_webhook_envios
              set situacao = case when $3::float8 is null then 'falhou' else 'pendente' end, tentativas = $2, travada_ate = null,
                  erro = 'Não deu para montar este envio do nosso lado.', primeira_em = coalesce(primeira_em, now()),
                  proxima_em = now() + make_interval(secs => coalesce($3::float8, 0))
            where id = $1""", envio["id"], tentativas, espera)


async def _fechar(pool: Any, id_envio: Any, situacao: str, erro: str | None = None) -> None:
    await pool.execute("update agentesia_webhook_envios set situacao = $2, travada_ate = null, erro = $3 where id = $1",
                       id_envio, situacao, erro)


async def _desligar_se_morreu(pool: Any, webhook: dict[str, Any], envio: dict[str, Any], r: rede.Resultado) -> None:
    """Este envio esgotou as tentativas. Se nada foi recebido desde a primeira dele, o endereço está morto: desliga. No
    mesmo comando, o que estava na fila fica como falha: ao ligar de novo, a pessoa reenvia tudo com um botão."""
    motivo = "endereco_desativado" if r.codigo == "desativado" else "falhas"
    desligou = await pool.fetchrow(
        """with desligado as (
             update agentesia_webhooks w set ativo = false, desligado_em = now(), motivo_desligado = $2
              where w.id = $1 and w.ativo and ($2 = 'endereco_desativado' or w.ultimo_ok_em is null or w.ultimo_ok_em <
                    (select e.primeira_em from agentesia_webhook_envios e where e.id = $3))
             returning w.id, w.nome, w.id_escritorio, w.ultimo_erro
           ), fila as (
             update agentesia_webhook_envios e set situacao = 'falhou', travada_ate = null,
                    erro = coalesce(e.erro, 'O webhook foi desligado porque o sistema parou de receber.')
               from desligado d where e.id_webhook = d.id and e.situacao in ('pendente', 'enviando'))
           select * from desligado""", webhook["id"], motivo, envio["id"])
    if desligou:
        webhook["ativo"] = False                  # quem está entregando a lista dele para aqui
        await _avisar_que_desligou(pool, dict(desligou))


async def _avisar_que_desligou(pool: Any, webhook: dict[str, Any]) -> None:
    """Registro nos eventos da conta e uma mensagem no grupo de alerta, quando há um e a conta já usa a função. O sino do
    painel lê a própria tabela dos webhooks."""
    from app import grupo_alerta
    from app.webhooks import acesso

    conta = str(webhook["id_escritorio"])
    texto = (f"O webhook “{webhook['nome']}” foi desligado: o sistema de vocês parou de receber os envios. "
             f"Último erro: {webhook['ultimo_erro'] or 'sem resposta'}")
    try:
        await pool.execute(
            """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, 'webhook_desligado', 'aviso', 'cliente', $2, $3::jsonb)""",
            conta, texto, json.dumps({"id_webhook": str(webhook["id"])}))
        if await acesso.liberada(pool, conta) and (grupo := await grupo_alerta.grupo_ativo(pool, conta)):
            recado = ("🔌 *WEBHOOK DESLIGADO*\n\n" + texto + "\n\nCorrija do lado de vocês e ligue de novo em Integrações › "
                      "Webhooks. O que não chegou pode ser reenviado por lá.")
            await pool.execute(
                """insert into agentesia_acoes (id_escritorio, tipo, chave_unica, dados)
                   values ($1::uuid, 'notificar', $2, $3::jsonb) on conflict (chave_unica) do nothing""",
                conta, f"webhook_desligado:{webhook['id']}:{int(time.time())}",
                json.dumps({"via": "grupo", "grupo": grupo, "para": grupo, "rotulo": "Grupo de alerta", "texto": recado,
                            "evento": "webhook_desligado"}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - o aviso é um extra; o webhook já está desligado
        log.exception("falha ao avisar que o webhook %s foi desligado", webhook["id"])


# ---------------------------------------------------------------------------- esperar o resumo
async def _falta_esperar(pool: Any, webhook: dict[str, Any], envio: dict[str, Any]) -> bool:
    """O resumo do caso (ou o PDF assinado) está sendo feito agora: vale segurar o envio uns segundos. Nunca mais que
    ESPERAR_RESUMO, e só na primeira tentativa."""
    if envio["corpo"] or envio["teste"] or envio["tentativas"]:
        return False
    idade = _agora() - envio["criado_em"]
    if idade > ESPERAR_RESUMO:
        return False
    quais = pacotes.blocos_que_vao(webhook)
    resumos = ["resumir_qualificacao", "resumir_contrato", "aviso_contrato_fechado"] if "caso" in quais else []
    # O PDF só interessa a quem conta que o contrato foi assinado.
    pdf = envio["evento"] == eventos.ASSINADO and "dados_contrato" in quais and idade < ESPERAR_PDF
    if not resumos and not pdf:
        return False
    if await pool.fetchval(
            """select exists (select 1 from agentesia_acoes where id_lead = $1::uuid and situacao in ('pendente', 'executando')
                  and ((tipo = any($2::text[]) and proxima_em < $3) or ($4 and tipo = 'guardar_pdf_assinado' and proxima_em < $5)))""",
            str(envio["id_lead"]), resumos, envio["criado_em"] + ESPERAR_RESUMO, pdf, envio["criado_em"] + ESPERAR_PDF):
        return True
    if envio["evento"] != eventos.ASSINADO or "caso" not in quais:
        return False
    # Fechado fora do assinador do sistema: o resumo só é pedido na próxima varredura do aviso (até 3 min), se a conta
    # tem o aviso de contrato assinado ligado (app/aviso_contrato_fechado.py).
    return bool(await pool.fetchval(
        """select not exists (select 1 from agentesia_contratos k where k.id_lead = $1::uuid and k.situacao = 'assinado')
              and not exists (select 1 from agentesia_acoes a where a.id_lead = $1::uuid
                                and (a.tipo = 'aviso_contrato_fechado' or a.dados->>'evento' = 'contrato_assinado'))
              and exists (select 1 from agentesia_notificacoes n where n.id_escritorio = $2::uuid and n.habilitada
                            and n.tipo_evento in ('contrato_assinado', 'etapa:contrato_assinado'))""",
        str(envio["id_lead"]), str(envio["id_escritorio"])))


# ---------------------------------------------------------------------------- contrato assinado: rede de segurança
async def conciliar_assinados(pool: Any, janela_h: float = JANELA_DO_ASSINADO_H) -> int:
    """Contrato assinado pela MESMA regra do Placar (app/gestao/rotas_relatorios._lead_sql): pega o que foi fechado fora
    do assinador do sistema (card, conferido, assinatura vista na conversa) e o que a hora do evento tiver perdido
    (servidor reiniciando). O que já entrou não entra de novo: a chave é uma por atendimento.
    Como soube vai no pacote (contrato.confirmado_por). O que vem só do card ou da conversa espera FOLGA_DO_CARD, para o
    arrasto por engano poder ser desfeito; o assinado no sistema espera 2 min, que é o caminho normal quem conta."""
    from app.aviso_contrato_fechado import _CANDIDATOS
    from app.gestao.rotas_relatorios import _lead_sql

    contas = await pool.fetch(
        """select distinct w.id_escritorio::text as esc from agentesia_webhooks w
             join agentesia_escritorios e on e.id = w.id_escritorio and e.situacao = 'ativo'
            where (w.ativo or w.motivo_desligado in ('falhas', 'endereco_desativado')) and (w.todos or $1 = any(w.eventos))""",
        eventos.ASSINADO)
    if not contas:
        return 0
    # A conferência da equipe conta de quando ela conferiu: a assinatura pode ser de dias atrás.
    sql = ("select f.* from (" + _lead_sql("l.id_escritorio = $1::uuid and l.id = any($3::uuid[])") + """
             select id::text as id_lead, assinado_em,
                    case when k_assinado is null and conferido then greatest(assinado_em, conferido_em) else assinado_em end as quando,
                    case when k_assinado is not null then 'assinador' when conferido then 'equipe' else 'card' end as prova
               from n where assinado) f
            where f.quando > now() - make_interval(secs => $2)
              and f.quando <= now() - case f.prova when 'assinador' then interval '2 minutes' when 'card' then $4::interval
                                                   else interval '0' end""")
    total = 0
    for conta in await pool.fetch(_CANDIDATOS, [c["esc"] for c in contas], janela_h * 3600):
        try:
            linhas = await pool.fetch(sql, conta["esc"], janela_h * 3600, conta["ids"], FOLGA_DO_CARD)
        except Exception:  # noqa: BLE001 - uma conta com problema não segura as outras
            log.exception("conferência dos contratos assinados falhou na conta %s", conta["esc"])
            continue
        for linha in linhas:
            total += await registro.registrar(pool, id_escritorio=conta["esc"], id_lead=linha["id_lead"], origem="placar",
                                              eventos=[eventos.ASSINADO], ocorrido_em=linha["quando"],
                                              confirmado_por=linha["prova"], assinado_em=pacotes.momento(linha["assinado_em"]))
    return total


# ---------------------------------------------------------------------------- o carteiro
class Carteiro:
    def __init__(self, pool: Any, tick_s: float = TICK_S) -> None:
        self._pool = pool
        self._tick = tick_s
        self._parar = asyncio.Event()
        self._em_andamento: dict[str, asyncio.Task[None]] = {}
        self._conta_de: dict[str, str] = {}
        self._feito_em: dict[str, float] = {}

    def parar(self) -> None:
        self._parar.set()

    async def rodar(self) -> None:
        """Nunca termina sozinho (o /saude do app olha se a tarefa está viva)."""
        falhas = 0
        while not self._parar.is_set():
            espera = self._tick
            try:
                if not await registro.tabela_existe(self._pool):
                    espera = 60.0                            # migração 040 ainda não aplicada
                else:
                    await self._distribuir()
                    await self._manutencao()
                falhas = 0
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                falhas += 1
                espera = min(60.0, self._tick * 2 ** min(falhas, 5))
                log.exception("falha na fila dos webhooks; nova volta em %.0f s", espera)
            try:
                await asyncio.wait_for(self._parar.wait(), espera)
            except (TimeoutError, asyncio.TimeoutError):
                pass
        if self._em_andamento:
            _, cortados = await asyncio.wait(self._em_andamento.values(), timeout=AO_DESLIGAR_S)
            for tarefa in cortados:
                tarefa.cancel()

    async def rodar_uma_vez(self) -> int:
        """Tudo o que está na hora, até o fim (testes). Devolve quantos webhooks tinham algo a enviar."""
        quantos = 0
        while novos := await self._distribuir():
            quantos += novos
            while self._em_andamento:
                await asyncio.gather(*self._em_andamento.values())
        return quantos

    async def _distribuir(self) -> int:
        vagas = AO_MESMO_TEMPO - len(self._em_andamento)
        if vagas <= 0:
            return 0
        ocupadas = [self._conta_de[i] for i in self._em_andamento]
        linhas = await self._pool.fetch(
            """select id, conta from (
                 select w.id::text as id, w.id_escritorio::text as conta, w.ultimo_envio_em,
                        row_number() over (partition by w.id_escritorio order by w.ultimo_envio_em nulls first, w.id) as n
                   from agentesia_webhooks w
                   join agentesia_escritorios es on es.id = w.id_escritorio and es.situacao <> 'encerrado'
                  where w.ativo and not (w.id::text = any($1::text[]))
                    and exists (select 1 from agentesia_webhook_envios e where e.id_webhook = w.id and e.situacao = 'pendente'
                                   and e.proxima_em <= now())) x
                where n <= $3 - cardinality(array_positions($4::text[], conta))
                order by ultimo_envio_em nulls first limit $2""", list(self._em_andamento), vagas, POR_CONTA, ocupadas)
        for linha in linhas:
            self._conta_de[linha["id"]] = linha["conta"]
            tarefa = asyncio.create_task(self._webhook(linha["id"]))
            self._em_andamento[linha["id"]] = tarefa
            tarefa.add_done_callback(lambda _t, i=linha["id"]: (self._em_andamento.pop(i, None), self._conta_de.pop(i, None)))
        return len(linhas)

    async def _webhook(self, id_webhook: str) -> None:
        """Os envios que estão na hora de um webhook, um atrás do outro."""
        try:
            for _ in range(MAX_POR_RODADA // POR_VEZ):
                webhook = await ler_webhook(self._pool, id_webhook)
                if not webhook or not webhook["ativo"]:
                    return
                envios = await self._reservar(id_webhook)
                if not envios:
                    return
                segredos = await ler_segredos(self._pool, webhook["id_segredo"])
                for n, envio in enumerate(envios):
                    if self._parar.is_set():
                        await self._devolver(envios[n:], 0)
                        return
                    try:
                        if await _falta_esperar(self._pool, webhook, envio):
                            await self._devolver([envio], 10)
                            continue
                        resultado = await entregar(self._pool, webhook, segredos, envio)
                    except Exception:  # noqa: BLE001 - um envio com problema não segura os outros
                        log.exception("falha ao montar o envio %s do webhook %s", envio["id"], id_webhook)
                        await _falha_nossa(self._pool, envio)
                        continue
                    if not webhook["ativo"]:                     # acabou de ser desligado: o resto já ficou como falha
                        return
                    if resultado and (resultado.sem_resposta or resultado.pede_calma):
                        espera = min(max(SISTEMA_FORA_S, resultado.esperar_s or 0), ESPERA_MAXIMA_DA_FILA_S)
                        await self._devolver(envios[n + 1:], espera)
                        await self._adiar_os_outros(id_webhook, espera)
                        return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - o que ficou reservado volta sozinho quando a trava vence
            log.exception("falha ao enviar os webhooks de %s", id_webhook)

    async def _reservar(self, id_webhook: str) -> list[dict[str, Any]]:
        linhas = await self._pool.fetch(
            """update agentesia_webhook_envios e set situacao = 'enviando', travada_ate = now() + interval '5 minutes'
                where e.id in (select x.id from agentesia_webhook_envios x
                                where x.id_webhook = $1::uuid and x.situacao = 'pendente' and x.proxima_em <= now()
                                order by x.proxima_em, x.criado_em limit $2 for update skip locked)
            returning e.*""", id_webhook, POR_VEZ)
        return sorted((_dict(l) for l in linhas), key=lambda e: (e["proxima_em"], e["criado_em"]))

    async def _devolver(self, envios: list[dict[str, Any]], segundos: float) -> None:
        if envios:
            await self._pool.execute(
                """update agentesia_webhook_envios set situacao = 'pendente', travada_ate = null,
                          proxima_em = now() + make_interval(secs => $2)
                    where id = any($1::uuid[]) and situacao = 'enviando'""", [e["id"] for e in envios], float(segundos))

    async def _adiar_os_outros(self, id_webhook: str, segundos: float) -> None:
        """O sistema nem respondeu, ou pediu calma: o resto da fila dele espera, sem gastar tentativa."""
        await self._pool.execute(
            """update agentesia_webhook_envios set proxima_em = now() + make_interval(secs => $2)
                where id_webhook = $1::uuid and situacao = 'pendente' and proxima_em <= now()""", id_webhook, float(segundos))

    # ------------------------------------------------------------------ de tempos em tempos
    def _hora_de(self, nome: str, segundos: float) -> bool:
        if time.monotonic() - self._feito_em.get(nome, float("-inf")) < segundos:
            return False
        self._feito_em[nome] = time.monotonic()
        return True

    async def _manutencao(self) -> None:
        if self._hora_de("presos", 60):
            await self.arrumar()
        if self._hora_de("assinados", 300):
            if n := await conciliar_assinados(self._pool):
                log.info("contrato assinado sem envio: %s posto(s) na fila dos webhooks", n)
        if self._hora_de("limpeza", 3600):
            await self.limpar()

    async def arrumar(self) -> None:
        """Envio que ficou no meio (o servidor caiu) volta para a fila; o de webhook desligado sai dela."""
        await self._pool.execute(
            """update agentesia_webhook_envios set situacao = 'pendente', travada_ate = null
                where situacao = 'enviando' and travada_ate < now()""")
        await self._pool.execute(
            """update agentesia_webhook_envios e set situacao = 'cancelado', erro = $1 from agentesia_webhooks w
                where w.id = e.id_webhook and not w.ativo and e.situacao = 'pendente'""", MOTIVO_DESLIGADO)

    async def limpar(self, dias: int = GUARDAR_DIAS) -> int:
        """O histórico (com os dados que foram) é apagado depois de 30 dias, em partes pequenas."""
        total = 0
        for _ in range(20):
            feito = await self._pool.execute(
                """delete from agentesia_webhook_envios where id in (
                     select id from agentesia_webhook_envios where criado_em < now() - make_interval(days => $1) limit 500)""", dias)
            apagados = int(feito.rsplit(" ", 1)[-1])
            total += apagados
            if apagados < 500:
                break
        return total
