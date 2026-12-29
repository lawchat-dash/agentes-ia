"""Executor da fila de ações (agentesia_acoes): CRM, etiquetas, nota e transferência na Helena.

Roda em segundo plano no servidor. Cada ação é reservada com "for update skip locked"
(dois executores nunca pegam a mesma), executada, e marcada como feita ou reagendada
(1, 5, 30 e 120 minutos). Na última falha vira evento para a equipe ver em Erros.
"""

from __future__ import annotations

import asyncio
import json
import re
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app import analise_manual, cobranca
from app.canal.helena_conta import ErroHelenaApi, HelenaConta
from app.canal.tramitasign import LinkPendente, TramitaSign
from app.canal.zapsign import URL_PRODUCAO, URL_SANDBOX, ErroZapSign, ZapSign
from app.contrato import assinador

log = logging.getLogger("agentesia.acoes")
ESPERAS_MIN = [1, 5, 30, 120]
ESPERA_LINK_S = 10                      # TramitaSign prepara o link em segundo plano (~30 s): a fila volta e consulta
VEZES_LINK = 30                         # 5 min; depois disso segue a espera comum de quem está fora do ar
# Z-API fora do ar para a conta inteira (número bloqueado ou desconectado): tentar 5 vezes em 2h30 e desistir perdia o aviso.
ZAPI_FORA = re.compile(r"z-api.*(?:you are blocked|not connected|disconnected|must be connected)", re.I | re.S)
ZAPI_FORA_HORAS = 48                    # o aviso espera a volta do número até isto; depois desiste
ZAPI_FORA_MIN = (20, 40)                # sorteado: na volta os avisos presos saem espalhados, sem rajada


def zapi_fora(tipo: str, erro: str, criado_em: Any, agora: Any = None) -> bool:
    """O aviso à equipe falhou porque o número da LawChat na Z-API está bloqueado ou desconectado, e ainda vale esperar."""
    from datetime import datetime, timedelta, timezone

    if tipo not in AVISOS_DA_EQUIPE or not ZAPI_FORA.search(erro or ""):
        return False
    return (agora or datetime.now(timezone.utc)) - criado_em < timedelta(hours=ZAPI_FORA_HORAS)


def _gatilhos_do_agente(produto: str | None, config: Any) -> dict[str, str]:
    """Rótulos dos gatilhos do produto do agente (os mesmos da tela de avisos), para o cabeçalho do aviso."""
    from app import automacoes
    from app.cerebro import produto as produtos

    try:
        if not isinstance(config, dict):
            config = json.loads(config or "{}") if isinstance(config, str) else {}
        return automacoes.gatilhos_do_produto(produtos.carregar(produto, config))
    except Exception:                                    # produto sem definição válida: fica com os nomes padrão
        return {}


def _nome_da_etapa(produto: str | None, config: Any, codigo: str | None) -> str | None:
    """Nome da etapa do lead no aviso ("SDR", "Primeiro atendimento"), não o código cru ("sdr")."""
    from app.cerebro import produto as produtos

    if not codigo:
        return None
    try:
        if not isinstance(config, dict):
            config = json.loads(config or "{}") if isinstance(config, str) else {}
        return next((e.nome for e in produtos.carregar(produto, config).etapas if e.codigo == codigo and e.nome), codigo)
    except Exception:                                    # produto sem definição válida: fica o código
        return codigo


class Executor:
    def __init__(self, pool: asyncpg.Pool, url_helena: str, helena_por_token=HelenaConta, zapsign_por_token=ZapSign,
                 modelo: Any = None, http: Any = None, tramitasign_por_token: Any = None) -> None:
        self._modelo = modelo                         # IA para o resumo do contrato (None = sem resumo)
        self._pool = pool
        self._url = url_helena
        # Um cliente HTTP só para todas as ações (o servidor fecha no desligamento): antes cada ação abria um e nunca
        # fechava (sockets abertos até o GC).
        if http is not None and helena_por_token is HelenaConta:
            helena_por_token = lambda token, url: HelenaConta(token, url, http=http)    # noqa: E731
        if http is not None and zapsign_por_token is ZapSign:
            zapsign_por_token = lambda token, url: ZapSign(token, url, http=http)       # noqa: E731
        self._helena_por_token = helena_por_token
        self._zapsign_por_token = zapsign_por_token
        self._tramitasign_por_token = tramitasign_por_token or (lambda token, usuario: TramitaSign(token, http=http, id_usuario=usuario))
        self._parar = asyncio.Event()
        # Ações POR_TRAS em andamento, fora do laço (id da ação -> tarefa). None: fila uma a uma, como nos testes.
        self._por_tras: dict[Any, asyncio.Task] | None = None
        self._leituras: set[asyncio.Task] = set()                  # chamadas à IA da ficha em andamento (ver _fazer_ficha)

    # ------------------------------------------------------------------ laço
    async def rodar(self, intervalo_s: float = 5.0) -> None:
        import time

        ultima_consulta = ultima_travadas = float("-inf")
        self._por_tras = {}
        while not self._parar.is_set():
            if time.monotonic() - ultima_consulta >= CONSULTA_ZAPSIGN_S:
                ultima_consulta = time.monotonic()
                try:
                    await self.agendar_consultas()
                except Exception:
                    log.exception("falha ao agendar a consulta periódica da ZapSign")
            travadas = time.monotonic() - ultima_travadas >= TRAVADAS_S
            if travadas:
                ultima_travadas = time.monotonic()
            try:
                feitas = await self.rodar_uma_vez(travadas=travadas)
            except Exception:
                log.exception("falha no executor de ações")
                feitas = 0
            if not feitas:
                try:
                    await asyncio.wait_for(self._parar.wait(), intervalo_s)
                except asyncio.TimeoutError:
                    pass
        # Desligando (deploy): a ficha pela metade para aqui e volta para a fila; o servidor novo faz do começo.
        cortadas = list(self._por_tras.items())
        for _, tarefa in cortadas:
            tarefa.cancel()
        if cortadas:
            await asyncio.gather(*(tarefa for _, tarefa in cortadas), return_exceptions=True)
            await self._devolver([{"id": id_acao} for id_acao, _ in cortadas])

    async def _executar_por_tras(self, acao: dict[str, Any]) -> None:
        try:
            await self._executar(acao)
        except Exception:
            log.exception("falha ao registrar o resultado da ação %s", acao["id"])
        finally:
            if not self._parar.is_set():                 # no desligamento o laço ainda precisa saber quais devolver
                (self._por_tras or {}).pop(acao["id"], None)

    def parar(self) -> None:
        self._parar.set()

    async def agendar_consultas(self) -> int:
        """Rede de segurança do aviso da ZapSign: relê os contratos 'gerado' sem resposta (30 em 30 min nas primeiras
        48 h, depois 1 vez por dia até 30 dias). A releitura é a mesma do aviso: à prova de repetição."""
        from app.contrato import servico
        return await servico.agendar_consultas(self._pool)

    async def rodar_uma_vez(self, limite: int = 10, travadas: bool = True) -> int:
        """travadas=False: só as pendentes (o laço, de 5 em 5 s). A busca das 'executando' com a trava vencida (servidor
        que caiu) não tem índice e fazia o banco ler a tabela inteira a cada 5 s; o laço a inclui 1 vez por minuto."""
        presas = " or (situacao = 'executando' and travada_ate < now())" if travadas else ""
        reservadas = await self._pool.fetch(
            f"""update agentesia_acoes a set situacao = 'executando', travada_ate = now() + interval '5 minutes',
                      tentativas = tentativas + 1
               where a.id in (
                 select id from agentesia_acoes
                 where (situacao = 'pendente' and proxima_em <= now()){presas}
                 -- Mesmo instante (card e etiqueta do lead novo entram juntos): o card antes da etiqueta, que depende
                 -- dele para saber se o card nasceu agora (14/12: a ordem era sorteio e a etiqueta SDR às vezes caía).
                 order by criado_em, (tipo = 'etiquetar') limit $1 for update skip locked)
               returning a.*""", limite)
        # O UPDATE devolve as linhas na ordem que o banco quiser (não na do ORDER BY de dentro): sem isto a etiqueta
        # podia rodar antes do card e a 2ª parte de uma mensagem sair antes da 1ª.
        fila = sorted(reservadas, key=lambda a: (a["criado_em"], a["tipo"] == "etiquetar", a["proxima_em"]))
        for i, acao in enumerate(fila):
            if self._parar.is_set():
                # Desligando (deploy): o que ainda não começou volta já para a fila, sem gastar tentativa. Antes ficava
                # 'executando' e o servidor novo só pegava 5 min depois.
                await self._devolver(fila[i:])
                break
            if self._por_tras is not None and acao["tipo"] in POR_TRAS:
                # A ficha leva dezenas de segundos na IA: na fila, seguraria as mensagens de todos os leads.
                self._por_tras[acao["id"]] = asyncio.create_task(self._executar_por_tras(dict(acao)))
                continue
            try:
                await self._executar(dict(acao))
            except Exception:
                # O banco falhou ao gravar o resultado desta ação: as outras reservadas seguem (antes ficavam presas em
                # 'executando' por 5 min, com uma tentativa a menos).
                log.exception("falha ao registrar o resultado da ação %s", acao["id"])
        return len(reservadas)

    async def _devolver(self, acoes: list[Any]) -> None:
        try:
            await self._pool.execute(
                """update agentesia_acoes set situacao = 'pendente', travada_ate = null, tentativas = greatest(0, tentativas - 1)
                   where id = any($1::uuid[]) and situacao = 'executando'""", [a["id"] for a in acoes])
        except Exception:                                # a trava de 5 min ainda solta estas ações
            log.exception("falha ao devolver %d ação(ões) para a fila no desligamento", len(acoes))

    # ------------------------------------------------------------------ uma ação
    async def _executar(self, acao: dict[str, Any]) -> None:
        dados = acao["dados"] if isinstance(acao["dados"], dict) else json.loads(acao["dados"])
        dados = {**dados, "_id_acao": acao["id"]}            # para ações que criam outras (aviso -> envios)
        if (executar := getattr(self, "_" + acao["tipo"], None)) is None:
            await self._falhou(acao, f"tipo de ação desconhecido: {acao['tipo']}", definitiva=True, responsavel="lawchat")
            return
        if dados.get("envio_iniciado"):
            # O servidor (ou o banco) caiu entre o envio ao lead (_mandar_ao_lead) e gravar o resultado: a mensagem pode
            # ter saído. Mesma regra do envio sem confirmação: não manda de novo, registra e pede a conferência.
            await self._falhou(acao, "o servidor parou no meio deste envio; a mensagem pode ter saído", definitiva=True,
                               responsavel="lawchat")
            await self._conferir_chegada(acao)
            return
        try:
            if acao["id_lead"] and not await self._pool.fetchval(
                    "select true from agentesia_leads where id = $1::uuid and id_escritorio = $2::uuid",
                    acao["id_lead"], acao["id_escritorio"]):
                # Isolamento: ação com lead de OUTRO escritório (ou lead apagado) nunca envia nada.
                raise ErroDeCadastro("o lead da ação não é deste escritório (ou não existe mais)")
            if acao["tipo"] == "alertar_lawchat":           # sai pela conta da LawChat, não pela do escritório
                contexto = self._contexto_lawchat(str(acao["id_escritorio"]))
            elif acao["tipo"] in SEM_HELENA:                 # só banco e IA: não precisa do token da Helena
                contexto = {"id_escritorio": str(acao["id_escritorio"]),
                            "lead": {"id": str(acao["id_lead"])} if acao["id_lead"] else None}
            else:
                contexto = await self._contexto(str(acao["id_escritorio"]), str(acao["id_lead"]) if acao["id_lead"] else None)
            if acao["tipo"] in GASTAM_IA_SEM_ESPERA and await cobranca.bloqueado(self._pool, str(acao["id_escritorio"])):
                resultado = {"motivo": cobranca.MOTIVO}       # saldo da IA acabou: não gasta (e não volta em rajada)
            else:
                resultado = await executar(contexto, dados)
        except ErroDeCadastro as erro:
            await self._falhou(acao, str(erro), definitiva=True, responsavel="cadastro")
            return
        except EsperarDeNovo as espera:
            await self._pool.execute(
                """update agentesia_acoes set situacao = 'pendente', travada_ate = null, tentativas = greatest(0, tentativas - 1),
                          dados = dados || $2::jsonb, proxima_em = now() + make_interval(secs => $3) where id = $1""",
                acao["id"], json.dumps(espera.dados, ensure_ascii=False), float(espera.segundos))
            return
        except ErroZapSign as erro:
            await self._falhou(acao, f"{assinador.nome(contexto.get('assinador'))}: {erro}", definitiva=erro.do_escritorio,
                               responsavel="cliente" if erro.do_escritorio else "provedor")
            return
        except ErroHelenaApi as erro:
            if erro.motivo == "talvez_enviado" and acao["tipo"] in ENVIAM_MENSAGEM:
                if acao["tipo"] in AVISOS_DA_EQUIPE:
                    # Aviso interno perdido é pior que em dobro: repete, mas no máximo até a 3ª vez (não vira rajada).
                    await self._falhou(acao, str(erro), definitiva=acao["tentativas"] >= VEZES_DO_AVISO_INCERTO,
                                       responsavel="provedor")
                    return
                # A Helena demorou a responder, mas pode ter aceitado: repetir mandaria a mesma mensagem duas vezes.
                await self._falhou(acao, str(erro), definitiva=True, responsavel="provedor")
                await self._conferir_chegada(acao)
                return
            definitiva = erro.motivo in ("token_recusado", "nao_encontrado")
            await self._falhou(acao, str(erro), definitiva=definitiva,
                               responsavel="cliente" if erro.motivo == "token_recusado" else "provedor")
            return
        except Exception as erro:                     # nunca deixa a ação presa em "executando"
            log.exception("erro inesperado na ação %s", acao["id"])
            await self._falhou(acao, f"erro interno: {type(erro).__name__}", definitiva=False, responsavel="lawchat")
            return
        await self._pool.execute(
            "update agentesia_acoes set situacao = 'feita', resultado = $2::jsonb, erro = null where id = $1",
            acao["id"], json.dumps(resultado or {}, ensure_ascii=False))

    async def _falhou(self, acao: dict[str, Any], erro: str, definitiva: bool, responsavel: str) -> None:
        tentativa = acao["tentativas"]
        if zapi_fora(acao["tipo"], erro, acao["criado_em"]):
            await self._esperar_a_zapi(acao, erro)
            return
        if definitiva or tentativa > len(ESPERAS_MIN):
            await self._pool.execute(
                "update agentesia_acoes set situacao = 'falhou', erro = $2 where id = $1", acao["id"], erro[:500])
            if await self._card_nao_criado(acao, erro):
                return
            await self._pool.execute(
                """insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
                   values ($1, $2, $3, $4, 'erro', $5, $6, $7::jsonb)""",
                acao["id_escritorio"], acao["id_lead"], acao["id_turno"], "acao_falhou_" + acao["tipo"],
                responsavel,
                f"Não foi possível {DESCRICOES.get(acao['tipo'], acao['tipo'])} na Helena: {erro[:300]}",
                json.dumps({"id_acao": str(acao["id"]), "tentativas": tentativa}))
            return
        espera = ESPERAS_MIN[tentativa - 1]
        await self._pool.execute(
            """update agentesia_acoes set situacao = 'pendente', erro = $2, dados = dados - 'envio_iniciado',
                      proxima_em = now() + make_interval(mins => $3) where id = $1""", acao["id"], erro[:500], espera)

    async def _esperar_a_zapi(self, acao: dict[str, Any], erro: str) -> None:
        """22/12: a Z-API bloqueou o número às 9h04 e 26 avisos (3 contratos assinados) foram descartados em 2h30, sem
        ninguém saber. Agora o aviso fica na fila até o número voltar, e um evento crítico (1 a cada 6 h) conta o bloqueio."""
        import random

        await self._pool.execute(
            """update agentesia_acoes set situacao = 'pendente', erro = $2, dados = dados - 'envio_iniciado',
                      tentativas = least(tentativas, 1), proxima_em = now() + make_interval(mins => $3) where id = $1""",
            acao["id"], erro[:500], random.randint(*ZAPI_FORA_MIN))
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
               select $1, $2, 'zapi_fora', 'critico', 'lawchat', $3
               where not exists (select 1 from agentesia_eventos where tipo = 'zapi_fora' and criado_em > now() - interval '6 hours')""",
            acao["id_escritorio"], acao["id_lead"],
            "O número da LawChat (Z-API/Evolution) está bloqueado ou desconectado: nenhum aviso chega aos grupos das equipes. "
            f"Os avisos esperam na fila até {ZAPI_FORA_HORAS} h. Confira a conexão em Superadmin > Configurações > WhatsApp da LawChat. ({erro[:120]})")

    async def _conferir_chegada(self, acao: dict[str, Any]) -> None:
        """Mensagem ao lead que talvez tenha saído: nota no chat para a equipe conferir (sem nova tentativa)."""
        if not acao.get("id_lead"):
            return
        try:
            await self._pool.execute(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   select $1, $2, 'nota', $3, $4::jsonb from agentesia_leads
                   where id = $2 and id_sessao_helena is not null
                   on conflict (chave_unica) do nothing""",
                acao["id_escritorio"], acao["id_lead"], f"{acao['id']}:talvez_enviado",
                json.dumps({"texto": "📭 A IA tentou mandar uma mensagem ao lead e o WhatsApp não confirmou o envio "
                                     f"({DESCRICOES.get(acao['tipo'], acao['tipo'])}). Confira se a mensagem chegou; "
                                     "se não chegou, envie manualmente."}, ensure_ascii=False))
        except Exception:
            log.exception("falha ao agendar a nota de envio sem confirmação da ação %s", acao["id"])

    async def _card_nao_criado(self, acao: dict[str, Any], erro: str) -> bool:
        """Falha definitiva do card quando o lead ainda não tem card: evento 'card_nao_criado' e nota no chat.

        Devolve False quando não é o caso (o card já existe e só não se moveu: segue o evento comum)."""
        if acao["tipo"] != "mover_card" or not acao["id_lead"]:
            return False
        if await self._pool.fetchval("select exists(select 1 from agentesia_crm_cards where id_lead = $1)", acao["id_lead"]):
            return False
        from app import automacoes
        from app.banco.postgres import RepositorioPostgres

        motivo = f"a plataforma de atendimento não criou o card do lead ({erro[:200]})."      # nota do chat: sem "Helena"
        tentativa = acao["tentativas"]
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1, $2, $3, 'card_nao_criado', 'erro', 'cadastro', $4, $5::jsonb)""",
            acao["id_escritorio"], acao["id_lead"], acao["id_turno"], f"Card do lead não foi criado no CRM: {motivo}",
            json.dumps({"id_acao": str(acao["id"]), "tentativas": tentativa}))
        if await self._pool.fetchval("select id_sessao_helena from agentesia_leads where id = $1", acao["id_lead"]):
            await RepositorioPostgres(self._pool).nota_de_problema(
                id_escritorio=str(acao["id_escritorio"]), id_lead=str(acao["id_lead"]), tipo="card_nao_criado",
                texto=automacoes.NOTA_CARD_NAO_CRIADO.format(detalhe=motivo))
        return True

    async def _contexto(self, id_escritorio: str, id_lead: str | None) -> dict[str, Any]:
        from app.banco.postgres import token_helena
        token = await token_helena(self._pool, id_escritorio)     # mesma fonte do envio do turno e do follow-up
        if not token:
            raise ErroDeCadastro("escritório sem token da Helena (cadastro)")
        contexto: dict[str, Any] = {"helena": self._helena_por_token(token, self._url), "id_escritorio": id_escritorio}
        if id_lead:
            lead = await self._pool.fetchrow(
                """select l.id, l.id_sessao_helena, l.id_contato, c.id_contato_helena, c.nome, c.telefone_normalizado,
                          l.origem, l.criado_em
                   from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
                   where l.id = $1::uuid and l.id_escritorio = $2::uuid""", id_lead, id_escritorio)
            if not lead:
                raise ErroDeCadastro("o lead da ação não é deste escritório (ou não existe mais)")
            contexto["lead"] = dict(lead)
        return contexto

    async def _zapsign(self, id_escritorio: str, provedor: str | None = None) -> tuple[Any, dict[str, Any]]:
        """O assinador (ZapSign ou TramitaSign) e a config do contrato. Sem `provedor`: o que o escritório usa hoje. Contrato
        já gerado é lido e cancelado no provedor DELE, mesmo que o escritório tenha trocado de assinador depois."""
        linhas = {r["tipo"]: r for r in await self._pool.fetch(
            """select i.tipo, i.config, s.decrypted_secret as token from agentesia_integracoes i
               left join vault.decrypted_secrets s on s.id = i.id_segredo_vault
               where i.id_escritorio = $1::uuid and i.tipo in ('zapsign', 'tramitasign')""", id_escritorio)}
        configs = {t: r["config"] for t, r in linhas.items()}
        provedor = provedor or assinador.do_escritorio(configs)
        config = assinador.unir(configs, provedor)
        linha = linhas.get(provedor)
        if not linha or not linha["token"]:
            return None, config
        # Isolamento: token que também está noutro escritório (colado errado antes da trava do cadastro) não gera,
        # não cancela e não relê nada — o contrato de um escritório nunca sai na conta da ZapSign de outro.
        if await self._pool.fetchval(
                """select true from agentesia_integracoes i join vault.decrypted_secrets s on s.id = i.id_segredo_vault
                   where i.tipo = $3 and i.id_escritorio <> $1::uuid and s.decrypted_secret = $2 limit 1""",
                id_escritorio, linha["token"], provedor):
            raise ErroDeCadastro(f"a chave da {assinador.nome(provedor)} deste escritório também está noutro escritório; corrija em Integrações")
        if provedor == "tramitasign":
            return self._tramitasign_por_token(linha["token"], config.get("id_usuario")), config
        url = URL_SANDBOX if config.get("ambiente") == "sandbox" else URL_PRODUCAO
        return self._zapsign_por_token(linha["token"], url), config

    async def _assinador(self, contexto: dict[str, Any], provedor: str | None = None) -> tuple[Any, dict[str, Any]]:
        """_zapsign, guardando no contexto o nome que as notas e os eventos desta ação vão dizer."""
        cliente, config = await self._zapsign(contexto["id_escritorio"], *([provedor] if provedor else []))
        contexto["assinador"] = config.get("provedor") or "zapsign"
        return cliente, config

    async def _lead_completo(self, id_lead: str, id_escritorio: str | None = None) -> dict[str, Any]:
        """Lead com contato, canal e agente. Com id_escritorio, só se o lead for dele (senão a ação falha sem enviar).
        Sem ele, vale o _executar, que já recusa ação cujo lead não é do escritório da ação."""
        linha = await self._pool.fetchrow(
            """select l.*, ct.nome, ct.telefone_normalizado, ca.id_canal_helena, ca.tipo as tipo_canal, ag.config as config_agente, ag.produto, et.codigo as etapa
               from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
               join agentesia_canais ca on ca.id = l.id_canal
               left join agentesia_agentes ag on ag.id = l.id_agente
               left join agentesia_agente_etapas et on et.id = l.id_etapa
               where l.id = $1::uuid and ($2::uuid is null or l.id_escritorio = $2::uuid)""", id_lead, id_escritorio)
        if not linha:
            raise ErroDeCadastro("lead não encontrado neste escritório")
        lead = dict(linha)
        if isinstance(lead.get("config_agente"), str):
            lead["config_agente"] = json.loads(lead["config_agente"] or "{}")
        return lead

    async def _nome_do_caso(self, produto: str | None, config_agente: Any) -> str:
        """O benefício do agente para a nota e o aviso (agente do catálogo: o nome do produto da biblioteca)."""
        from app.contrato import resumo as cresumo

        if not isinstance(config_agente, dict):
            config_agente = json.loads(config_agente or "{}") if isinstance(config_agente, str) else {}
        return cresumo.nome_do_caso(produto, config_agente, await cresumo.nome_da_biblioteca(self._pool, config_agente))

    async def _enfileirar(self, contexto: dict[str, Any], tipo: str, chave: str, dados: dict[str, Any],
                          minutos: float = 0) -> None:
        await self._pool.execute(
            """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados, proxima_em)
               values ($1::uuid, $2::uuid, $3, $4, $5::jsonb, now() + make_interval(secs => $6))
               on conflict (chave_unica) do nothing""",
            contexto["id_escritorio"], (contexto.get("lead") or {}).get("id"), tipo, chave,
            json.dumps(dados, ensure_ascii=False), float(minutos * 60))

    async def _disparar(self, contexto: dict[str, Any], lead: dict[str, Any], gatilhos: list[str], origem: str,
                        so_avisos: bool | None = None, no_aviso: dict[str, Any] | None = None) -> None:
        """Gatilhos que nascem fora do turno (contrato gerado/assinado): mesmas automações do agente.
        so_avisos: None = tudo; False = tudo menos o aviso à equipe; True = só o aviso (o do contrato assinado espera o
        resumo, o card e as etiquetas não)."""
        from app import automacoes

        crm = await self._pool.fetchval(
            "select config from agentesia_integracoes where id_escritorio = $1::uuid and tipo = 'crm'", contexto["id_escritorio"])
        crm = crm if isinstance(crm, dict) else json.loads(crm or "{}")
        avisos = {r["tipo_evento"] for r in await self._pool.fetch(
            "select tipo_evento from agentesia_notificacoes where id_escritorio = $1::uuid and habilitada", contexto["id_escritorio"])}
        acoes = automacoes.montar_acoes(lead.get("config_agente") or {}, crm, gatilhos, id_lead=str(lead["id"]),
                                        id_turno=origem, avisos=avisos)
        for a in acoes:
            if so_avisos is not None and (a["tipo"] == "preparar_aviso") != so_avisos:
                continue
            extra = (no_aviso or {}) if a["tipo"] == "preparar_aviso" else {}     # ex.: por que o contrato não saiu
            await self._enfileirar(contexto, a["tipo"], a["chave_unica"], {**a["dados"], **extra})
        from app.webhooks import registro as webhooks
        await webhooks.dos_gatilhos(self._pool, contexto["id_escritorio"], lead, gatilhos, origem, motivo=(no_aviso or {}).get("motivo"))

    async def _midias_do_link(self, lead: dict[str, Any]) -> list[str]:
        """Áudio e vídeo de como assinar: os links da seção de mídias de assinatura do roteiro da etapa Assinatura do
        agente do lead. Desde os áudios dinâmicos (migração 021) o roteiro guarda o marcador [[audio:Nome]], não o link:
        o marcador vira a mídia de hoje do escritório (a mesma troca do turno) antes de procurar os links. Sem isso o
        contrato saía só com o texto (07/12). Falha aqui nunca impede o envio do link."""
        if not lead.get("id_agente"):
            return []
        try:
            linha = await self._pool.fetchrow(
                """select e.instrucao, a.id_escritorio, a.config from agentesia_agente_etapas e
                     join agentesia_agentes a on a.id = e.id_agente
                    where e.id_agente = $1::uuid and e.codigo = 'assinatura'""",
                str(lead["id_agente"]))
        except Exception:
            log.info("roteiro da assinatura indisponível", exc_info=True)
            return []
        if not linha:
            return []
        from app import ajustes
        from app.cerebro import catalogo
        from app.contrato import dados as cdados
        from app.gestao import midias_do_roteiro

        instrucao = linha["instrucao"] or ""
        config = linha["config"]
        if isinstance(config, str):
            try:
                config = json.loads(config)
            except ValueError:
                config = {}
        id_produto = midias_do_roteiro.id_produto_do_config(config)
        if id_produto and "[[" in instrucao.replace("\\[", "["):
            try:
                mapa = await midias_do_roteiro.midias_do_roteiro(self._pool, linha["id_escritorio"], id_produto)
                mapa = ajustes.midias(config, mapa)          # a mídia que o escritório trocou (Ajustes da conta)
                instrucao = catalogo.com_midias_do_roteiro(instrucao, mapa)
            except Exception:
                log.info("mídias do roteiro indisponíveis para a assinatura", exc_info=True)
        return cdados.midias_de_como_assinar(instrucao)

    async def _mensagem_ao_lead(self, contexto: dict[str, Any], lead: dict[str, Any], chave: str, texto: str) -> None:
        if lead.get("id_sessao_helena"):
            await self._enfileirar(contexto, "enviar_mensagem", chave, {"texto": texto})

    async def _nota_unica(self, contexto: dict[str, Any], lead: dict[str, Any], chave: str, texto: str) -> None:
        if lead.get("id_sessao_helena"):
            await self._enfileirar(contexto, "nota", chave, {"texto": assinador.falar(texto, contexto.get("assinador"))})

    async def _id_contato(self, contexto: dict[str, Any]) -> str:
        id_contato = await self._id_contato_sem_nome(contexto)
        await self._completar_nome(contexto, id_contato)
        return id_contato

    async def _completar_nome(self, contexto: dict[str, Any], id_contato: str) -> None:
        """O webhook da plataforma não traz o nome do lead: busca no cadastro do contato e guarda (sem sobrescrever).
        Sem isso o card, a nota e as telas mostravam 'Sem nome'. Falha aqui nunca derruba a ação."""
        lead = contexto.get("lead") or {}
        if lead.get("nome") or not lead.get("id_contato") or not hasattr(contexto.get("helena"), "nome_do_contato"):
            return
        try:
            nome = await contexto["helena"].nome_do_contato(id_contato)
        except Exception:
            log.info("nome do contato indisponível", exc_info=True)
            return
        if nome:
            await self._pool.execute("update agentesia_contatos set nome = coalesce(nullif(nome, ''), $2) where id = $1",
                                     lead["id_contato"], nome)
            lead["nome"] = nome

    async def _id_contato_sem_nome(self, contexto: dict[str, Any]) -> str:
        lead = contexto.get("lead") or {}
        if lead.get("id_contato_helena"):
            return lead["id_contato_helena"]
        if not lead.get("id_sessao_helena"):
            raise ErroDeCadastro("lead sem atendimento da Helena")
        id_contato = await contexto["helena"].contato_da_sessao(lead["id_sessao_helena"])
        if not id_contato:
            raise ErroHelenaApi("nao_encontrado", "atendimento sem contato")
        await self._pool.execute(
            """update agentesia_contatos set id_contato_helena = $2 where id = $1
               and not exists (select 1 from agentesia_contatos x where x.id_escritorio = agentesia_contatos.id_escritorio
                               and x.id_contato_helena = $2)""", lead["id_contato"], id_contato)
        lead["id_contato_helena"] = id_contato
        return id_contato

    # ------------------------------------------------------------------ tipos
    async def _mover_card(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Um lead, um card: usa o card guardado, procura um aberto do contato, ou cria."""
        lead = contexto["lead"]
        helena: HelenaConta = contexto["helena"]
        gatilho = str(dados.get("gatilho") or "")
        if atual := await self._etapa_mudou(lead["id"], gatilho):
            return {"acao": "ignorada", "motivo": f"o lead já está em {atual}; mover agora levaria o card para trás"}
        extra: dict[str, Any] = {}
        if gatilho in analise_manual.GATILHOS:
            # Etapa "Análise Manual" (dono, 27/12): decide agora se ainda vale e para qual coluna; nunca cria card.
            ver = await analise_manual.conferir(self._pool, contexto["id_escritorio"], lead["id"], dados)
            if ver.get("ignorar"):
                return {"acao": "ignorada", "motivo": ver["ignorar"]}
            dados = {**dados, "id_etapa_helena": ver["id_etapa_helena"]}
            extra = {"de": ver["de"], "etapa": ver["etapa"]}
        card = await self._pool.fetchrow("select * from agentesia_crm_cards where id_lead = $1", lead["id"])
        id_card = card["id_card_helena"] if card and card["id_painel_helena"] == dados["id_painel"] else None
        if extra and not id_card:
            return {"acao": "ignorada", "motivo": "o lead não tem card no painel da IA"}
        if gatilho == analise_manual.SAI and dados.get("_id_acao"):
            # A coluna de volta fica na ação antes de mover: é por ela que o aviso da Helena é reconhecido como nosso.
            await self._pool.execute("update agentesia_acoes set dados = dados || $2::jsonb where id = $1",
                                     dados["_id_acao"], json.dumps({"id_etapa_helena": dados["id_etapa_helena"]}))
        # Lead novo só cria o card. Se ele já existe (o turno da IA andou com ele enquanto esta ação esperava uma
        # nova tentativa), mover agora levaria o card de volta para a coluna SDR.
        if gatilho == "lead_novo" and id_card:
            return {"acao": "ignorada", "motivo": "o card do lead já existe; o lead novo só cria"}
        acao = "moveu"
        if not id_card:
            id_contato = await self._id_contato(contexto)
            id_card = await helena.card_do_contato(dados["id_painel"], id_contato)
            if id_card and gatilho == "lead_novo":
                return {"acao": "ignorada", "motivo": "o contato já tem card aberto neste painel; o lead novo só cria"}
            if not id_card:
                from app import automacoes

                origem = lead.get("origem")
                origem = json.loads(origem or "{}") if isinstance(origem, str) else (origem or {})
                id_card = await helena.criar_card(
                    id_etapa=dados["id_etapa_helena"], id_contato=id_contato, id_sessao=lead.get("id_sessao_helena"),
                    titulo=automacoes.titulo_do_card(lead.get("nome"), lead.get("telefone_normalizado")),
                    descricao=automacoes.descricao_do_card(origem, lead.get("criado_em")))
                acao = "criou"
        if acao == "moveu":
            await helena.mover_card(id_card, dados["id_etapa_helena"])
        # O card é do contato: uma conversa anterior dele (zerada, arquivada na troca de produto) pode ainda estar ligada
        # ao mesmo card. Ele passa para esta conversa (07/12: o insert batia no id_card_helena único e a ação falhava 5
        # vezes com UniqueViolationError, "card não criado").
        await self._pool.execute("delete from agentesia_crm_cards where id_card_helena = $1 and id_lead <> $2",
                                 id_card, lead["id"])
        await self._pool.execute(
            """insert into agentesia_crm_cards (id_escritorio, id_lead, id_card_helena, id_painel_helena, id_etapa_helena,
                                                situacao, sincronizado_em)
               values ($1::uuid, $2, $3, $4, $5, 'ok', now())
               on conflict (id_lead) do update set id_card_helena = excluded.id_card_helena,
                 id_painel_helena = excluded.id_painel_helena, id_etapa_helena = excluded.id_etapa_helena,
                 situacao = 'ok', erro = null, sincronizado_em = now()""",
            contexto["id_escritorio"], lead["id"], id_card, dados["id_painel"], dados["id_etapa_helena"])
        return {"card": id_card, "acao": acao, **extra}

    async def _etapa_mudou(self, id_lead: Any, gatilho: str) -> str | None:
        """Ação nascida de 'etapa:X' e o lead já está em outra etapa (a ação esperou uma nova tentativa): devolve a etapa
        atual, para a ação ser ignorada em vez de levar card ou etiquetas para trás."""
        if not gatilho.startswith("etapa:"):
            return None
        atual = await self._pool.fetchval(
            """select e.codigo from agentesia_leads l join agentesia_agente_etapas e on e.id = l.id_etapa
               where l.id = $1""", id_lead)
        return atual if atual and atual != gatilho.split(":", 1)[1] else None

    async def _etiquetar(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        if contexto.get("lead") and (atual := await self._etapa_mudou(contexto["lead"]["id"], str(dados.get("gatilho") or ""))):
            return {"acao": "ignorada", "motivo": f"o lead já está em {atual}; etiquetar agora voltaria as etiquetas"}
        id_contato = await self._id_contato(contexto)
        if dados.get("gatilho") == "lead_novo" and (motivo := await self._ja_tinha_card(contexto, dados, id_contato)):
            return {"acao": "ignorada", "motivo": motivo}
        remover = list(dados.get("remover", []))
        de_outros: set[str] = set()
        if remover and (lead := contexto.get("lead")) and lead.get("id"):
            de_outros = await self._etiquetas_de_outros_leads(lead["id"])
            remover = [e for e in remover if e not in de_outros]
        await contexto["helena"].etiquetar(id_contato, remover, remover=True)
        await contexto["helena"].etiquetar(id_contato, dados.get("adicionar", []))
        return {"contato": id_contato, **({"mantidas": sorted(de_outros & set(dados.get("remover", [])))}
                                         if de_outros & set(dados.get("remover", [])) else {})}

    async def _etiquetas_de_outros_leads(self, id_lead: Any) -> set[str]:
        """Etiquetas que outro lead ativo do MESMO contato pôs e não tirou. Na Helena a etiqueta é do contato, não do
        atendimento (teste do dono, 12/12, Paloma: o mesmo número em Salário-Maternidade e Auxílio-Acidente; um lead
        tirava a etiqueta do agente e da etapa do outro e o contato ficava com 'Comercial' e uma etiqueta de agente só)."""
        try:
            linhas = await self._pool.fetch(
                """select a.id_lead, a.dados from agentesia_acoes a
                     join agentesia_leads l2 on l2.id = a.id_lead
                     join agentesia_leads l on l.id = $1::uuid
                    where l2.id_contato = l.id_contato and l2.id_escritorio = l.id_escritorio and l2.id <> l.id
                      and l2.estado in ('ativo', 'pausado') and a.tipo = 'etiquetar' and a.situacao = 'feita'
                    order by a.criado_em""", str(id_lead))
        except Exception:                                      # extra: sem a leitura, etiqueta como antes
            log.exception("falha ao ler as etiquetas dos outros leads do contato (%s)", id_lead)
            return set()
        por_lead: dict[str, set[str]] = {}
        for linha in linhas:
            d = linha["dados"] if isinstance(linha["dados"], dict) else json.loads(linha["dados"] or "{}")
            atuais = por_lead.setdefault(str(linha["id_lead"]), set())
            atuais.difference_update(d.get("remover") or [])
            atuais.update(d.get("adicionar") or [])
        return set().union(*por_lead.values()) if por_lead else set()

    async def _ja_tinha_card(self, contexto: dict[str, Any], dados: dict[str, Any], id_contato: str) -> str | None:
        """Etiqueta do lead novo: o contato já tinha card (no banco ou aberto no painel) que NÃO foi criado por este
        mesmo lead novo? Devolve o motivo para ignorar, ou None para etiquetar."""
        if chave_card := dados.get("chave_card"):
            # O card do lead novo roda junto com esta etiqueta: espera ele terminar (até ~5 s) antes de decidir. Sem isso,
            # o card gravado antes de a ação dele virar 'feita' fazia a etiqueta achar que o lead "já tinha card".
            for _ in range(10):
                irma = await self._pool.fetchrow(
                    "select situacao, resultado from agentesia_acoes where chave_unica = $1", chave_card)
                if not irma or irma["situacao"] not in ("pendente", "executando"):
                    break
                await asyncio.sleep(0.5)
            if irma and irma["situacao"] == "feita":
                resultado = irma["resultado"] if isinstance(irma["resultado"], dict) else json.loads(irma["resultado"] or "{}")
                if resultado.get("acao") == "criou":
                    return None                          # o card nasceu agora, com este lead: etiqueta SDR vale
        lead = contexto.get("lead") or {}
        if lead.get("id") and await self._pool.fetchval(
                "select exists(select 1 from agentesia_crm_cards where id_lead = $1::uuid)", str(lead["id"])):
            return "o lead já tem card; a etiqueta SDR segue o card do lead novo"
        if dados.get("id_painel") and await contexto["helena"].card_do_contato(dados["id_painel"], id_contato):
            return "o contato já tem card aberto neste painel; a etiqueta SDR segue o card do lead novo"
        return None

    async def _nota(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        # Regra para todos os escritórios (dono, 14/12): canal sem agente de IA é atendimento manual e não recebe nota
        # nenhuma da IA. Vale para toda nota da fila, venha de onde vier.
        lead = contexto.get("lead") or {}
        if lead.get("id_canal") and not await self._pool.fetchval(
                "select exists(select 1 from agentesia_v_agente_canais where id_canal = $1::uuid)", str(lead["id_canal"])):
            return {"pulado": "canal sem agente de IA"}
        # Sem lead (contato sem número), a nota vai pela sessão que veio no webhook.
        sessao = (contexto.get("lead") or {}).get("id_sessao_helena") or dados.get("id_sessao")
        if not sessao:
            raise ErroDeCadastro("lead sem atendimento da Helena")
        if dados.get("inteira"):
            return await self._nota_inteira(contexto, sessao, dados)
        await contexto["helena"].nota(sessao, dados["texto"])
        return {}

    async def _nota_inteira(self, contexto: dict[str, Any], sessao: str, dados: dict[str, Any]) -> dict[str, Any]:
        """Anotação com a ficha: vai inteira, numa só. Se a plataforma recusar o tamanho, vai em partes; se guardar só um
        pedaço, o que faltou vai na seguinte. Cada parte é uma ação: repetir uma nunca repete as outras."""
        from app.contrato import ficha

        texto, volta = dados["texto"], int(dados.get("volta") or 0)

        async def enfileirar(partes: list[str]) -> int:
            for i, parte in enumerate(partes, 1):
                await self._enfileirar(contexto, "nota", f"{dados['_id_acao']}:parte:{i}",
                                       {"texto": parte, "inteira": True, "volta": volta + 1})
            return len(partes)

        if len(texto) > ficha.LIMITES_DA_NOTA[0]:
            return {"letras": len(texto), "partes": await enfileirar(ficha.dividir(texto, ficha.LIMITES_DA_NOTA[0]))}
        try:
            guardado = await contexto["helena"].nota_inteira(sessao, texto)
        except ErroHelenaApi as erro:
            vezes = await self._pool.fetchval("select tentativas from agentesia_acoes where id = $1", dados["_id_acao"])
            partes = ficha.depois_da_recusa(texto, erro.status, erro.detalhe, int(vezes or 1))
            if not partes:
                raise
            return {"letras": len(texto), "partes": await enfileirar(partes)}
        faltou = ficha.o_que_faltou(texto, guardado) if guardado and volta < 4 else None
        if not faltou:
            return {"letras": len(texto)}
        resto = await enfileirar(ficha.dividir(f"{ficha.CONTINUACAO}\n\n{faltou}", max(len(guardado), 500)))
        return {"letras": len(texto), "guardadas": len(guardado), "partes": 1 + resto}

    async def _transferir(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        sessao = (contexto.get("lead") or {}).get("id_sessao_helena")
        if not sessao:
            raise ErroDeCadastro("lead sem atendimento da Helena")
        equipe = dados.get("id_equipe")
        if not equipe and dados.get("equipe_nome"):
            # 11/12 (migração): a equipe da IA pelo nome ("🤖 Comercial IA"), achada na conta na hora
            from app.gestao.sincronizar_conta import _chave_nome
            alvo = _chave_nome(dados["equipe_nome"])
            equipe = next((e["id"] for e in await contexto["helena"].equipes() if _chave_nome(e.get("nome")) == alvo), None)
            if not equipe:
                return {"pulado": "equipe da IA não existe na conta"}
        try:
            await contexto["helena"].transferir(sessao, equipe)
        except ErroHelenaApi as erro:
            if not dados.get("esperar_reabrir") or not atendimento_concluido(erro):
                raise
            # 28/12 (Sousa & Costa, 88276030): o lead assinou pelo link dias depois de o atendimento ter sido concluído por
            # falta de resposta. A Helena não transfere atendimento concluído e a fila desistia em 2h36. Agora espera o
            # lead ou a equipe voltar a falar (a sessão reabre, ou o webhook troca a sessão do lead) e aí transfere.
            idade = await self._pool.fetchval(
                "select extract(epoch from now() - criado_em)::float8 from agentesia_acoes where id = $1", dados["_id_acao"])
            if (idade or 0) >= REABRIR_DIAS * 86400:
                raise ErroDeCadastro(f"o atendimento ficou concluído por {REABRIR_DIAS} dias; se o lead voltar, transfira à mão") from erro
            raise EsperarDeNovo(REABRIR_CADA_S, {}) from erro
        return {"equipe": equipe}

    async def _concluir_atendimento(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Conclui o atendimento do lead parado (app/conclusao.py). Confere de novo na hora: se o lead ou a equipe falou
        depois da mensagem que valeu para concluir, ou a IA foi pausada, não conclui."""
        from datetime import datetime

        from app import conclusao
        lead = contexto.get("lead") or {}
        desde = datetime.fromisoformat(dados["desde"])
        estado = await self._pool.fetchrow(
            """select l.estado, l.motivo_estado, l.id_sessao_helena,
                      exists(select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor in ('lead', 'humano')
                             and m.enviada_em > $2) as falaram,
                      (select m.id_externo from agentesia_mensagens m where m.id_lead = l.id and m.autor in ('ia', 'automacao')
                        and m.id_externo is not null order by m.enviada_em desc limit 1) as ultima_saida_externa
                 from agentesia_leads l where l.id = $1::uuid""", lead["id"], desde)
        if not estado or estado["falaram"]:
            return {"pulado": "o lead ou a equipe falou depois"}
        if estado["estado"] != "ativo" and estado["motivo_estado"] not in conclusao.MOTIVOS_DA_IA:
            return {"pulado": "lead com a equipe"}
        helena = contexto["helena"]
        sessao = estado["id_sessao_helena"]
        if estado["ultima_saida_externa"]:
            # O follow-up pode ter aberto um atendimento novo: conclui o atendimento em que a última mensagem caiu.
            try:
                nova = await helena.sessao_da_mensagem(str(estado["ultima_saida_externa"]))
            except ErroHelenaApi:
                nova = None
            if nova and nova != sessao:
                await self._pool.execute("update agentesia_leads set id_sessao_helena = $2 where id = $1::uuid", lead["id"], nova)
                sessao = nova
        if not sessao:
            raise ErroDeCadastro("lead sem atendimento da Helena")
        if dados.get("nota") and not dados.get("nota_enviada"):
            await helena.nota(sessao, dados["nota"])
            if dados.get("_id_acao") is not None:        # concluir falhou e a ação volta: a nota não sai de novo
                await self._pool.execute("update agentesia_acoes set dados = dados || '{\"nota_enviada\": true}'::jsonb where id = $1",
                                         dados["_id_acao"])
        try:
            await helena.concluir(sessao)
        except ErroHelenaApi as erro:
            # Já estava concluído (a equipe concluiu, ou a Helena encerrou): conta como feito.
            try:
                status = str((await helena.sessao_completa(sessao)).get("status") or "").upper()
            except ErroHelenaApi:
                raise erro from None
            if status not in ("COMPLETED", "CLOSED", "FINISHED"):
                raise
        motivo = dados.get("motivo") or "sem_interacao"
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3, 'info', 'lawchat', $4, $5::jsonb)""",
            contexto["id_escritorio"], lead["id"], conclusao.EVENTO, conclusao.MOTIVOS.get(motivo, motivo),
            json.dumps({"motivo": motivo, "id_sessao": sessao, "desde": dados["desde"]}, ensure_ascii=False))
        return {"concluido": sessao, "motivo": motivo}


    # ------------------------------------------------------------------ avisos à equipe
    async def _preparar_aviso(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Lê o aviso configurado para o evento, monta o texto e põe um envio por destinatário na fila.

        Separar em dois passos faz a nova tentativa repetir só o número que falhou."""
        from app import notificacoes

        aviso = await self._pool.fetchrow(
            """select * from agentesia_notificacoes where id_escritorio = $1::uuid and tipo_evento = $2""",
            contexto["id_escritorio"], dados["evento"])
        if not aviso or not aviso["habilitada"]:
            return {"enviados": 0, "motivo": "sem_aviso_configurado"}
        if await self._aviso_na_janela(contexto, dados["evento"], dados.get("_id_acao")):
            return {"enviados": 0, "motivo": "aviso_repetido_na_janela"}
        # A mensagem do lead é o que ele mandou no turno que disparou o aviso (as mensagens juntadas, como no n8n);
        # aviso que não nasce de turno (contrato assinado...) leva a última mensagem dele.
        info = await self._pool.fetchrow(
            """select ct.nome, ct.telefone_normalizado, ca.numero_normalizado as numero_canal, ca.tipo as tipo_canal,
                      ag.produto, ag.nome as agente, ag.config as config_agente, et.codigo as etapa, l.origem,
                      l.id_sessao_helena,
                      es.config as config_escritorio,
                      (select k.link from agentesia_contratos k where k.id_lead = l.id and k.situacao in ('gerado', 'assinado')
                        order by k.versao desc limit 1) as link_assinatura,
                      (select k.dados->>'valor' from agentesia_contratos k where k.id_lead = l.id
                        order by k.versao desc limit 1) as valor,
                      coalesce(
                        (select string_agg(coalesce(nullif(btrim(m.texto), ''), nullif(btrim(m.texto_extraido), '')), chr(10)
                                           order by m.enviada_em)
                           from agentesia_acoes a join agentesia_mensagens m on m.id_turno = a.id_turno
                          where a.id = $2::uuid and m.id_lead = l.id and m.autor = 'lead'),
                        (select coalesce(nullif(btrim(m.texto), ''), nullif(btrim(m.texto_extraido), ''))
                           from agentesia_mensagens m
                          where m.id_lead = l.id and m.autor = 'lead'
                            and coalesce(nullif(btrim(m.texto), ''), nullif(btrim(m.texto_extraido), '')) is not null
                          order by m.enviada_em desc limit 1)) as mensagem_lead
               from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
               join agentesia_canais ca on ca.id = l.id_canal
               join agentesia_escritorios es on es.id = l.id_escritorio
               left join agentesia_agentes ag on ag.id = l.id_agente
               left join agentesia_agente_etapas et on et.id = l.id_etapa
               where l.id = $1::uuid""", (contexto.get("lead") or {}).get("id"), dados.get("_id_acao"))
        if not info:
            raise ErroDeCadastro("lead do aviso não encontrado")
        from app import grupo_alerta

        # Grupo de alerta da conta (033, dono 17/12): o aviso vai UMA vez no grupo, pelo número da LawChat (Z-API),
        # com canal oficial ou não. Sem grupo, segue a lista antiga de números (ninguém usa; fica de reserva).
        id_grupo = await grupo_alerta.grupo_ativo(self._pool, contexto["id_escritorio"])
        destinatarios = notificacoes.filtrar_destinatarios(
            aviso["destinatarios"] if isinstance(aviso["destinatarios"], list) else json.loads(aviso["destinatarios"] or "[]"),
            info["numero_canal"])
        if not destinatarios and not id_grupo:
            await self._registrar_evento(contexto, "aviso_sem_destinatario", "aviso", "cadastro",
                                         f"O aviso \"{aviso['nome']}\" não tem número para receber.")
            return {"enviados": 0, "motivo": "sem_destinatarios"}
        from app.cerebro import sinais

        origem = info["origem"] if isinstance(info["origem"], dict) else json.loads(info["origem"] or "null") if info["origem"] else None
        config_escritorio = info["config_escritorio"]
        if not isinstance(config_escritorio, dict):
            config_escritorio = json.loads(config_escritorio or "{}")
        # {{produto}} é o nome do benefício (o do painel, "Auxílio-Acidente"), nunca o código ("catalogo").
        nome_produto = await self._nome_do_caso(info["produto"], info["config_agente"])
        valores = notificacoes.valores_do_aviso(
            evento=dados["evento"], nome=info["nome"], telefone=info["telefone_normalizado"],
            produto="" if nome_produto == "não informado" else nome_produto,
            etapa=notificacoes.NOMES_DE_EVENTO.get(f"etapa:{info['etapa']}") or _nome_da_etapa(info["produto"], info["config_agente"], info["etapa"]),
            valor=info["valor"], link_assinatura=info["link_assinatura"],
            origem=notificacoes.origem_do_lead(origem)[0], anuncio=notificacoes.origem_do_lead(origem)[1],
            caso="" if nome_produto == "não informado" else nome_produto,
            link_conversa=sinais.link_da_conversa(config_escritorio, info["id_sessao_helena"]),
            mensagem_lead=info["mensagem_lead"], gatilhos=_gatilhos_do_agente(info["produto"], info["config_agente"]),
            sinais=dados.get("sinais"), motivo=dados.get("motivo"))
        resumo_no_aviso = None
        modelo_aviso = aviso["modelo_mensagem"]
        if dados["evento"] == "contrato_falhou":            # quem usa o TramitaSign lia "erro na ZapSign" (24/12)
            modelo_aviso = assinador.falar(str(modelo_aviso or ""), (await self._assinador(contexto))[1])
        if dados["evento"] in ("contrato_assinado", "etapa:contrato_assinado"):
            # Modelo do escritório vazio ou o genérico: o aviso do n8n (cliente, telefone, link do chat, caso, resumo e
            # "Vamos pra cima"). {{resumo}}/{{caso}} no modelo próprio, ou o resumo no fim quando "resumo no aviso".
            from app.contrato import resumo as cresumo

            resumo_no_aviso = await self._pool.fetchval(
                """select resumo from agentesia_contratos where id_lead = $1::uuid and situacao = 'assinado'
                   order by versao desc limit 1""", (contexto.get("lead") or {}).get("id")) or dados.get("resumo")
            # dados["resumo"]: contrato fechado fora da ZapSign do sistema (card, equipe, conversa): o resumo veio pronto.
            config_agente = info["config_agente"] if isinstance(info["config_agente"], dict) else json.loads(info["config_agente"] or "{}")
            caso = await self._nome_do_caso(info["produto"], config_agente)
            valores["resumo"] = resumo_no_aviso or ""
            valores["caso"] = caso
            _, config_zapsign = await self._assinador(contexto)
            if not str(modelo_aviso or "").strip() or str(modelo_aviso).strip() == notificacoes.MODELO_PADRAO.strip():
                modelo_aviso = cresumo.MODELO_AVISO_ASSINADO
            if "resumo" in notificacoes._MARCADOR.findall(modelo_aviso or "") \
                    or not cresumo.configuracao(config_agente, config_zapsign, caso)["no_aviso"]:
                resumo_no_aviso = None
            if not cresumo.configuracao(config_agente, config_zapsign, caso)["no_aviso"]:
                valores["resumo"] = ""
        texto = notificacoes.renderizar_modelo(modelo_aviso, valores)
        if resumo_no_aviso:
            texto = cresumo.com_resumo_no_aviso(texto, resumo_no_aviso)
        # 29/12 (Sousa & Costa): o contrato assinado sai também no 2º grupo da conta, quando ela tem.
        if (so_assinado := grupo_alerta.grupo_do_assinado(config_escritorio, dados["evento"])) and so_assinado != id_grupo:
            await self._enfileirar_no_grupo(dados["_id_acao"], so_assinado, texto, dados["evento"], "grupo_assinado")
        if id_grupo:
            await self._enfileirar_no_grupo(dados["_id_acao"], id_grupo, texto, dados["evento"])
            return {"enviados": 1, "aviso": aviso["nome"], "grupo": True}
        envio = await self._numero_de_envio(contexto["id_escritorio"], info["numero_canal"], config_escritorio)
        if not envio:
            await self._sem_numero_de_envio(contexto)
            return {"enviados": 0, "motivo": "numero_de_envio_oficial"}
        de, tipo_de = envio
        destinatarios = [d for d in destinatarios if d.numero != de]          # nunca para o próprio número que envia
        await self._pool.executemany(
            """insert into agentesia_acoes (id_escritorio, id_lead, id_turno, tipo, chave_unica, dados)
               select id_escritorio, id_lead, id_turno, 'notificar', $2, $3::jsonb from agentesia_acoes where id = $1
               on conflict (chave_unica) do nothing""",
            [(dados["_id_acao"], f"{dados['_id_acao']}:{d.numero}",
              json.dumps({"de": de, "para": d.numero, "rotulo": d.rotulo, "texto": texto,
                          "tipo_canal": tipo_de, "evento": dados["evento"]}, ensure_ascii=False))
             for d in destinatarios])
        return {"enviados": len(destinatarios), "aviso": aviso["nome"]}

    async def _aviso_consumo(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Consumo da IA passou de uma faixa: evento no painel e WhatsApp para o aviso "consumo_limite"."""
        from app import notificacoes

        estourou = dados.get("faixa", 0) >= 100
        await self._registrar_evento(contexto, dados.get("tipo_evento") or ("limite_de_consumo" if estourou else "consumo_alto"),
                                     dados.get("gravidade") or ("critico" if estourou else "aviso"), "cliente",
                                     dados["texto"].replace("*", ""))
        aviso = await self._pool.fetchrow(
            "select * from agentesia_notificacoes where id_escritorio = $1::uuid and tipo_evento = 'consumo_limite' and habilitada",
            contexto["id_escritorio"])
        if not aviso:
            return {"enviados": 0, "motivo": "sem_aviso_configurado"}
        from app import grupo_alerta

        id_grupo = await grupo_alerta.grupo_ativo(self._pool, contexto["id_escritorio"])
        if id_grupo:
            await self._pool.execute(
                """insert into agentesia_acoes (id_escritorio, tipo, chave_unica, dados)
                   values ($1::uuid, 'notificar', $2, $3::jsonb) on conflict (chave_unica) do nothing""",
                contexto["id_escritorio"], f"{dados['_id_acao']}:grupo",
                json.dumps({"via": "grupo", "grupo": id_grupo, "para": id_grupo, "rotulo": "Grupo de alerta",
                            "texto": dados["texto"], "evento": "consumo_limite"}, ensure_ascii=False))
            return {"enviados": 1, "grupo": True}
        envio = await self._numero_de_envio(contexto["id_escritorio"], None)
        if not envio:
            await self._sem_numero_de_envio(contexto)
            return {"enviados": 0, "motivo": "numero_de_envio_oficial"}
        de, tipo_de = envio
        destinatarios = notificacoes.filtrar_destinatarios(
            aviso["destinatarios"] if isinstance(aviso["destinatarios"], list) else json.loads(aviso["destinatarios"] or "[]"),
            de)
        await self._pool.executemany(
            """insert into agentesia_acoes (id_escritorio, tipo, chave_unica, dados)
               values ($1::uuid, 'notificar', $2, $3::jsonb) on conflict (chave_unica) do nothing""",
            [(contexto["id_escritorio"], f"{dados['_id_acao']}:{d.numero}",
              json.dumps({"de": de, "para": d.numero, "rotulo": d.rotulo, "texto": dados["texto"],
                          "tipo_canal": tipo_de, "evento": "consumo_limite"}, ensure_ascii=False))
             for d in destinatarios])
        return {"enviados": len(destinatarios)}

    def _contexto_lawchat(self, id_escritorio: str) -> dict[str, Any]:
        from app import central_avisos
        cfg = central_avisos.configurada()
        if not cfg:
            raise ErroDeCadastro("central de avisos sem token ou números da LawChat no .env")
        return {"helena": self._helena_por_token(cfg["token"], self._url), "id_escritorio": id_escritorio, "central": cfg}

    async def _alertar_lawchat(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        cfg = contexto["central"]
        enviados = []
        ja = set(dados.get("enviados_para") or [])           # nova tentativa: não repete quem já recebeu
        for numero in cfg["para"]:
            if numero in ja:
                continue
            await contexto["helena"].enviar_sem_atendimento(de=cfg["de"], para=numero, texto=dados["texto"])
            ja.add(numero)
            enviados.append(numero[-4:])
            if dados.get("_id_acao") is not None:
                await self._pool.execute(
                    """update agentesia_acoes set dados = dados || jsonb_build_object('enviados_para', $2::jsonb)
                       where id = $1""", dados["_id_acao"], json.dumps(sorted(ja)))
        return {"enviados": enviados}

    async def _alertar_dono(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Falha da conta da LawChat no provedor de IA (crédito, limite, chave): WhatsApp para o dono pela Z-API da LawChat."""
        from app import grupo_alerta

        try:
            enviado = await self._enviar_pela_zapi(dados["para"], dados["texto"])
        except grupo_alerta.SemZapi as erro:
            raise ErroDeCadastro(f"alerta do dono: {erro}") from erro
        return {"id_mensagem": enviado.get("messageId") or enviado.get("zaapId"), "para": dados["para"][-4:], "via": "zapi"}

    async def _enviar_pela_zapi(self, destino: str, texto: str) -> dict[str, Any]:
        """Envio pela Z-API da LawChat, com os mesmos motivos da Helena: sem resposta depois de enviado = talvez saiu
        (antes virava "erro interno" e o mesmo aviso ia até 5 vezes para o grupo; agora até VEZES_DO_AVISO_INCERTO)."""
        from app import grupo_alerta
        from app.gestao.relatorio_diario import ErroZapi

        try:
            return await grupo_alerta.enviar(self._pool, destino, texto)
        except ErroZapi as erro:
            raise ErroHelenaApi("talvez_enviado" if erro.talvez_enviado else "indisponivel", f"Z-API: {erro}") from erro

    async def _criar_grupo_assinado(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Interna (dono, 29/12): cria e vincula o 2º grupo, só do contrato assinado. Falhou, não repete sozinha: criaria
        outro grupo."""
        from app import grupo_alerta
        from app.gestao.relatorio_diario import ErroZapi

        numeros = [n for n in (grupo_alerta.numero_valido(x) for x in dados.get("numeros") or []) if n]
        try:
            return await grupo_alerta.criar_do_assinado(self._pool, contexto["id_escritorio"], numeros)
        except (ErroZapi, grupo_alerta.SemZapi) as erro:
            raise ErroDeCadastro(f"grupo do contrato assinado: {erro}") from erro

    async def _enfileirar_no_grupo(self, id_acao: Any, id_grupo: str, texto: str, evento: str,
                                   qual: str = "grupo") -> None:
        await self._pool.execute(
            """insert into agentesia_acoes (id_escritorio, id_lead, id_turno, tipo, chave_unica, dados)
               select id_escritorio, id_lead, id_turno, 'notificar', $2, $3::jsonb from agentesia_acoes where id = $1
               on conflict (chave_unica) do nothing""",
            id_acao, f"{id_acao}:{qual}",
            json.dumps({"via": "grupo", "grupo": id_grupo, "para": id_grupo, "rotulo": "Grupo de alerta", "texto": texto,
                        "evento": evento}, ensure_ascii=False))

    async def _notificar(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Envia um aviso a um número da equipe. Na API oficial, conversa nova com número da equipe só abre com modelo
        aprovado pela Meta: o aviso nunca sai por número oficial. Se o 'de' gravado é oficial (aviso enfileirado antes,
        ou por outro caminho, como o lead quente), troca por um não oficial da conta; sem nenhum, registra e não envia.

        Aviso do grupo de alerta (via = 'grupo'): sai no grupo da conta pelo número da LawChat (Z-API)."""
        if dados.get("via") == "grupo":
            from app import grupo_alerta

            try:
                enviado = await self._enviar_pela_zapi(dados["grupo"], dados["texto"])
            except grupo_alerta.SemZapi as erro:
                raise ErroDeCadastro(f"grupo de alerta: {erro}") from erro
            return {"id_mensagem": enviado.get("messageId") or enviado.get("zaapId"), "para": "Grupo de alerta", "via": "zapi"}
        de = dados["de"]
        if not await self._numero_envia_aviso(contexto["id_escritorio"], de, dados.get("tipo_canal")):
            envio = await self._numero_de_envio(contexto["id_escritorio"], None)
            if not envio:
                await self._sem_numero_de_envio(contexto)
                return {"enviado": False, "motivo": "numero_de_envio_oficial"}
            de = envio[0]
            if de == dados["para"]:
                return {"enviado": False, "motivo": "destinatario_e_o_numero_de_envio"}
        id_mensagem = await contexto["helena"].enviar_sem_atendimento(de=de, para=dados["para"], texto=dados["texto"])
        return {"id_mensagem": id_mensagem, "para": dados.get("rotulo"), **({"de": de} if de != dados["de"] else {})}

    async def _dificuldade_na_assinatura(self, contexto: dict[str, Any], lead: dict[str, Any], contrato: dict[str, Any]) -> None:
        """O lead diz que assinou, a ZapSign mostra que ele abriu o link e não concluiu: é dificuldade na assinatura
        (no n8n, 'dificuldadenaassinatura'). Nota no atendimento e o gatilho sinal:dificuldade_assinatura (aviso à
        equipe e o que o escritório configurou nele), uma vez por contrato. A IA segue ajudando o lead (não pausa)."""
        from app import automacoes

        base = f"{lead['id']}:assinatura:{contrato['id']}"
        await self._nota_unica(contexto, lead, f"{base}:dificuldade",
                               f"✍️ Dificuldade na assinatura: vale ajudar o lead a concluir "
                               f"({automacoes.NOMES_SINAIS['dificuldade_assinatura']}).")
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
               select $1::uuid, $2::uuid, 'sinal_dificuldade_assinatura', 'aviso', 'lead', $3
               where not exists (select 1 from agentesia_eventos where id_lead = $2::uuid and tipo = 'sinal_dificuldade_assinatura'
                                 and descricao = $3)""",
            contexto["id_escritorio"], str(lead["id"]),
            f"Lead abriu o contrato v{contrato.get('versao') or '?'} e não concluiu a assinatura (ZapSign).")
        await self._disparar(contexto, lead, ["sinal:dificuldade_assinatura"], f"assinatura-travou-{contrato['id']}")

    async def _nota_da_consulta(self, contexto: dict[str, Any], lead: dict[str, Any], chave: str, leitura: Any, motivo: str,
                                feito: str) -> None:
        """Dono, 19/12: a equipe vê no atendimento que a IA consultou a ZapSign, o que achou e o que fez."""
        from app.cerebro.contexto import agora_em_brasilia

        abriu = "abriu o contrato e não concluiu" if leitura.abertura == "abriu_sem_assinar" else "ainda não abriu o link"
        await self._nota_unica(contexto, lead, chave,
                               f"🔎 Contrato consultado na ZapSign pela IA ({agora_em_brasilia():%d/%m às %H:%M}): ainda não "
                               f"assinado. O lead {abriu}. {motivo} {feito}")

    async def _aviso_na_janela(self, contexto: dict[str, Any], evento: str, id_acao: Any) -> bool:
        """O mesmo aviso (evento) já foi para este lead dentro da janela (notificacoes.JANELA_AVISO_H)? Conta o envio
        enfileirado ou feito; não conta os envios desta mesma preparação (nova tentativa) nem os que falharam."""
        from app import notificacoes

        id_lead = (contexto.get("lead") or {}).get("id")
        if not id_lead:
            return False
        config = await self._pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", contexto["id_escritorio"])
        horas = notificacoes.janela_do_aviso_h(config if isinstance(config, dict) else json.loads(config or "{}"))
        if horas <= 0:
            return False
        return bool(await self._pool.fetchval(
            """select exists(select 1 from agentesia_acoes
                             where id_lead = $1::uuid and tipo = 'notificar' and dados->>'evento' = any($2::text[])
                               and situacao in ('pendente', 'executando', 'feita')
                               and coalesce((resultado->>'enviado')::boolean, true)
                               and criado_em > now() - make_interval(secs => $3)
                               and left(chave_unica, length($4) + 1) <> $4 || ':')""",
            id_lead, notificacoes.eventos_do_mesmo_fato(evento), horas * 3600, str(id_acao or "-")))

    async def _numero_envia_aviso(self, id_escritorio: str, numero: str | None, tipo: str | None = None) -> bool:
        if tipo == "oficial" or not numero:
            return False
        from app import notificacoes

        canal = await self._pool.fetchrow(
            "select tipo, tipo_helena from agentesia_canais where id_escritorio = $1::uuid and numero_normalizado = $2 limit 1",
            id_escritorio, numero)
        return notificacoes.canal_envia_aviso(canal["tipo"], canal["tipo_helena"]) if canal else True

    async def _numero_de_envio(self, id_escritorio: str, numero_preferido: str | None,
                               config_escritorio: dict[str, Any] | None = None) -> tuple[str, str] | None:
        """Número de WhatsApp da conta que manda o aviso, nunca oficial. Ordem: o escolhido pelo escritório (config
        'avisos_numero_envio', número ou id do canal; se for oficial, não envia), o canal do lead, outro canal ativo não
        oficial da conta. None = não há número que possa enviar."""
        from app import notificacoes

        if config_escritorio is None:
            bruto = await self._pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", id_escritorio)
            config_escritorio = bruto if isinstance(bruto, dict) else json.loads(bruto or "{}")
        canais = [dict(c) for c in await self._pool.fetch(
            """select id::text, numero_normalizado, tipo, tipo_helena, ativo from agentesia_canais
               where id_escritorio = $1::uuid order by criado_em""", id_escritorio)]
        escolhido = str((config_escritorio or {}).get(notificacoes.CONFIG_NUMERO_ENVIO) or "").strip()
        if escolhido:
            numero = notificacoes.normalizar_numero(escolhido)
            canal = next((c for c in canais if escolhido == c["id"] or (numero and c["numero_normalizado"] == numero)), None)
            if canal:
                return (canal["numero_normalizado"], canal["tipo"]) \
                    if notificacoes.canal_envia_aviso(canal["tipo"], canal["tipo_helena"]) else None
        bons = [c for c in canais if c["numero_normalizado"] and notificacoes.canal_envia_aviso(c["tipo"], c["tipo_helena"])]
        preferido = next((c for c in bons if c["numero_normalizado"] == numero_preferido), None)
        canal = preferido or next((c for c in bons if c["ativo"]), None)
        return (canal["numero_normalizado"], canal["tipo"]) if canal else None

    async def _sem_numero_de_envio(self, contexto: dict[str, Any]) -> None:
        """Aviso que não saiu porque o número de envio é oficial: evento 1 vez por dia no escritório e nota 1 vez no
        atendimento do lead (não repete a cada aviso)."""
        from app import notificacoes

        if not await self._pool.fetchval(
                """select exists(select 1 from agentesia_eventos where id_escritorio = $1::uuid and tipo = 'aviso_numero_oficial'
                                 and criado_em > now() - interval '24 hours')""", contexto["id_escritorio"]):
            await self._registrar_evento(contexto, "aviso_numero_oficial", "aviso", "cadastro", notificacoes.TEXTO_NUMERO_OFICIAL)
        id_lead = (contexto.get("lead") or {}).get("id")
        if id_lead:
            await self._pool.execute(
                """insert into agentesia_acoes (id_escritorio, id_lead, tipo, chave_unica, dados)
                   select $1::uuid, $2::uuid, 'nota', $3, $4::jsonb from agentesia_leads
                   where id = $2::uuid and id_sessao_helena is not null
                   on conflict (chave_unica) do nothing""",
                contexto["id_escritorio"], id_lead, f"{id_lead}:aviso_numero_oficial",
                json.dumps({"texto": notificacoes.NOTA_NUMERO_OFICIAL}, ensure_ascii=False))

    async def _etapa_trocada(self, contexto: dict[str, Any], lead: dict[str, Any], para: str, motivo: str) -> None:
        """Histórico de troca de etapa feita fora do turno (contrato): o mesmo evento 'etapa_trocada' do pipeline."""
        de = lead.get("etapa")
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, 'etapa_trocada', 'info', 'lawchat', $3, $4::jsonb)""",
            contexto["id_escritorio"], str(lead["id"]), f"Etapa do lead: {de or '-'} → {para} ({motivo}).",
            json.dumps({"de": de, "para": para, "origem": "contrato", "motivo": motivo}, ensure_ascii=False))

    async def _registrar_evento(self, contexto: dict[str, Any], tipo: str, gravidade: str, responsavel: str,
                                descricao: str) -> None:
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
               values ($1::uuid, $2::uuid, $3, $4, $5, $6)""",
            contexto["id_escritorio"], (contexto.get("lead") or {}).get("id"), tipo, gravidade, responsavel,
            assinador.falar(descricao, contexto.get("assinador")))


    # ------------------------------------------------------------------ entrega das respostas da IA
    STATUS_PENDENTES = {"QUEUED", "PENDING", "SENDING", "PROCESSING"}

    async def _conferir_entrega(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Um minuto depois do turno: a Helena entregou as mensagens da IA? O envio é assíncrono (o POST só diz que
        entrou na fila). FAILED vira 'falhou' na mensagem, evento envio_falhou e nota no chat (1 a cada 6 h); mídia vai
        mais uma vez antes do aviso (repetir_midia).
        Ainda na fila: confere de novo uma vez, 5 minutos depois."""
        from app.banco.postgres import RepositorioPostgres

        repo = RepositorioPostgres(self._pool)
        falhas: list[dict[str, Any]] = []
        pendentes: list[str] = []
        repetidas = 0
        from app import sem_whatsapp
        # Primeiro consulta todas; só depois marca. Se uma consulta falhar no meio (5xx, limite), nada foi marcado e a
        # nova tentativa enxerga a falha de novo (marcar_envio_falhou só devolve a linha na primeira vez: marcar antes
        # e cair depois perdia o evento e a nota).
        consultas: list[tuple[str, dict[str, Any]]] = []
        for id_mensagem in dados.get("ids") or []:
            try:
                situacao = await contexto["helena"].status_da_mensagem(str(id_mensagem))
            except ErroHelenaApi as erro:
                if erro.motivo == "nao_encontrado":          # a Helena não conhece o id: nada a conferir
                    continue
                raise
            consultas.append((str(id_mensagem), situacao or {}))
        for id_mensagem, situacao in consultas:
            status = str(situacao.get("status") or "").upper()
            if status == "FAILED":
                motivo = str(situacao.get("failureReason") or "falha na entrega")
                linha = await repo.marcar_envio_falhou(id_escritorio=contexto["id_escritorio"], id_externo=str(id_mensagem),
                                                       erro=f"Helena: {motivo}")
                if linha and sem_whatsapp.sem_whatsapp(motivo) and await sem_whatsapp.encerrar(
                        self._pool, contexto["id_escritorio"], str(linha["id_lead"]), linha.get("id_turno"), motivo):
                    continue
                if linha and await repo.repetir_midia(contexto["id_escritorio"], linha):
                    repetidas += 1
                elif linha:
                    falhas.append({"id": str(id_mensagem), "motivo": motivo, "trecho": (linha.get("texto") or linha.get("url_midia") or "")[:200]})
            elif status in self.STATUS_PENDENTES:
                pendentes.append(str(id_mensagem))
        if falhas:
            await self._avisar_que_nao_chegou(contexto, dados.get("id_turno"), falhas)
        if pendentes and not dados.get("reconferencia"):
            await self._enfileirar(contexto, "conferir_entrega", f"{dados.get('id_turno') or dados.get('_id_acao')}:entrega:2",
                                   {"ids": pendentes, "id_turno": dados.get("id_turno"), "reconferencia": True}, minutos=5)
        return {"falhas": len(falhas), "na_fila": len(pendentes), "repetidas": repetidas}

    async def _avisar_que_nao_chegou(self, contexto: dict[str, Any], id_turno: Any, falhas: list[dict[str, Any]]) -> None:
        """Parte da resposta da IA que não chegou ao lead: evento envio_falhou e nota no chat."""
        from app.banco.postgres import RepositorioPostgres
        from app.pipeline import Atendimento

        lead = contexto.get("lead") or {}
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, id_turno, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3::uuid, 'envio_falhou', 'erro', 'provedor', $4, $5::jsonb)""",
            contexto["id_escritorio"], lead.get("id"), id_turno,
            f"A Helena não entregou {len(falhas)} parte(s) da resposta da IA ({falhas[0]['motivo'][:200]}).",
            json.dumps({"falhas": falhas}, ensure_ascii=False))
        if lead.get("id") and lead.get("id_sessao_helena"):
            await RepositorioPostgres(self._pool).nota_de_problema(
                id_escritorio=contexto["id_escritorio"], id_lead=str(lead["id"]), tipo="envio_falhou",
                texto=Atendimento.NOTAS_DE_PROBLEMA["envio_falhou"])

    # ------------------------------------------------------------------ resposta cortada por reinício
    async def _retomar_envio(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Agendada pelo envio do turno (pipeline._enviar) antes da 1ª parte. Se o servidor reiniciou no meio do envio
        (turno 'turno_interrompido'), manda as partes que faltaram, na ordem. Turno terminado normal: nada a fazer.
        28/11: saiu só o vídeo inicial; a apresentação e a pergunta se perderam e o lead ficou esperando."""
        id_turno = str(dados.get("id_turno") or "")
        partes = [p for p in dados.get("partes") or [] if isinstance(p, dict)]
        turno = await self._pool.fetchrow(
            "select situacao, motivo, iniciado_em, id_lead from agentesia_turnos where id = $1::uuid and id_escritorio = $2::uuid",
            id_turno, contexto["id_escritorio"])
        if not turno or not partes:
            return {"acao": "nada", "motivo": "turno não encontrado"}
        if turno["situacao"] == "processando":
            voltas = int(dados.get("volta") or 0)
            if voltas < 5:                              # o turno ainda corre (ou o servidor novo não varreu): confere depois
                await self._enfileirar(contexto, "retomar_envio", f"{id_turno}:retomar:{voltas + 1}",
                                       {**{k: v for k, v in dados.items() if k != "_id_acao"}, "volta": voltas + 1},
                                       minutos=1)
            return {"acao": "aguardando", "volta": voltas}
        if turno["motivo"] != "turno_interrompido":
            return {"acao": "nada", "motivo": "o envio terminou normal"}
        # O lead já falou de novo e outro turno respondeu: a resposta antiga ficou para trás.
        if await self._pool.fetchval("select exists(select 1 from agentesia_turnos where id_lead = $1 and iniciado_em > $2)",
                                     turno["id_lead"], turno["iniciado_em"]):
            return {"acao": "nada", "motivo": "a conversa já seguiu"}
        lead = await self._lead_completo(contexto["lead"]["id"])
        if (lead.get("estado") or "ativo") != "ativo":
            return {"acao": "nada", "motivo": "o lead saiu da IA"}
        saidas = await self._pool.fetch(
            "select texto, url_midia from agentesia_mensagens where id_turno = $1::uuid and autor = 'ia' order by enviada_em", id_turno)
        enviadas = self._ate_onde_saiu(partes, saidas)
        if not enviadas:
            # Nada saiu: as mensagens do lead voltaram para a fila (fechar_turnos_interrompidos) e um turno novo responde.
            # Mandar as partes antigas aqui, antes de ele abrir, respondia o lead em dobro.
            return {"acao": "nada", "motivo": "nada tinha saído: a IA responde de novo"}
        faltam = partes[enviadas:]
        for i, parte in enumerate(faltam):
            corpo = {"texto": parte["texto"]} if parte.get("texto") else {"url_arquivo": parte.get("url")}
            # A parte reenviada é fala da IA neste turno (12/12, Coelho: gravada como 'automacao' pelo eco, o lead
            # parecia sem resposta e a métrica não a contava).
            corpo["id_turno_ia"] = id_turno
            if not corpo.get("texto") and not corpo.get("url_arquivo"):
                continue
            await self._enfileirar(contexto, "enviar_mensagem", f"{id_turno}:retomar:parte:{enviadas + i}", corpo,
                                   minutos=i * 0.1)
        if faltam:
            await self._registrar_evento(contexto, "envio_retomado", "info", "lawchat",
                                         f"O servidor reiniciou no meio da resposta da IA; as {len(faltam)} parte(s) que "
                                         "faltavam foram enviadas.")
        return {"acao": "retomou", "partes": len(faltam)}

    @staticmethod
    def _ate_onde_saiu(partes: list[dict[str, Any]], saidas: list[Any]) -> int:
        """Posição da primeira parte que ainda não saiu. 20/12: contava só as mensagens gravadas; com uma parte pulada
        antes (vídeo fora do horário, link quebrado), a última que já tinha saído ia de novo."""
        proxima = 0
        for linha in saidas:
            iguais = [i for i, p in enumerate(partes) if (linha["texto"] and p.get("texto") == linha["texto"])
                      or (linha["url_midia"] and p.get("url") == linha["url_midia"])]
            if not iguais:
                proxima += 1                             # parte que não dá para reconhecer: vale a contagem
            elif achada := [i for i in iguais if i >= proxima]:
                proxima = achada[0] + 1
        return proxima

    # ------------------------------------------------------------------ mensagem ao lead
    async def _mandar_ao_lead(self, contexto: dict[str, Any], dados: dict[str, Any], lead: dict[str, Any], *,
                              texto: str | None = None, url_arquivo: str | None = None) -> Any:
        """Único ponto em que a fila fala com o lead. A marca 'envio_iniciado' entra na ação logo antes do envio (nada
        entre as duas coisas): ação presa COM a marca pode ter saído e não repete; SEM a marca nada saiu e ela roda de
        novo. Falha confirmada tira a marca (_falhou). Aviso à equipe não tem marca: perdido é pior que em dobro."""
        if dados.get("_id_acao") is not None:
            await self._pool.execute(
                "update agentesia_acoes set dados = dados || '{\"envio_iniciado\": true}'::jsonb where id = $1", dados["_id_acao"])
        return await contexto["helena"].enviar_no_atendimento(lead["id_sessao_helena"], texto=texto, url_arquivo=url_arquivo,
                                                              id_canal=lead["id_canal_helena"])

    async def _esperar_o_video(self, chave: str, id_acao: Any) -> None:
        """26/12 (Sousa & Costa): "Assista o vídeo acima" chegava antes do vídeo. A folga contava desde o pedido: com a fila
        atrasada, o link saía 1 s depois do vídeo, que leva até 30 s para chegar ao WhatsApp. Agora conta desde a saída do
        vídeo. O link nunca fica preso: vídeo que falhou não segura, e vídeo que não sai segura no máximo TETO_DO_VIDEO_S."""
        video = await self._pool.fetchrow(
            """select v.situacao, extract(epoch from now() - v.atualizado_em)::float8 as passou,
                      extract(epoch from now() - l.criado_em)::float8 as idade
               from agentesia_acoes l join agentesia_acoes v on v.chave_unica = $1 where l.id = $2""", chave, id_acao)
        if video is None:
            return
        if video["situacao"] == "feita" and video["passou"] < FOLGA_DO_VIDEO_S:
            raise EsperarDeNovo(FOLGA_DO_VIDEO_S - video["passou"], {})
        if video["situacao"] in ("pendente", "executando") and video["idade"] < TETO_DO_VIDEO_S:
            raise EsperarDeNovo(5, {})

    async def _enviar_mensagem(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        if dados.get("depois_de"):
            await self._esperar_o_video(str(dados["depois_de"]), dados["_id_acao"])
        lead = await self._lead_completo(contexto["lead"]["id"])
        if not lead.get("id_sessao_helena"):
            raise ErroDeCadastro("lead sem atendimento da Helena")
        segunda = bool(dados.get("segunda_tentativa"))       # mídia que o WhatsApp não entregou: só mais esta vez
        falha = {"id": None, "trecho": str(dados.get("url_arquivo") or "")[:200]}
        if segunda and (lead.get("estado") or "ativo") != "ativo":
            await self._avisar_que_nao_chegou(contexto, dados.get("id_turno_ia"), [{**falha, "motivo": "o lead saiu da IA"}])
            return {"acao": "nada", "motivo": "o lead saiu da IA"}
        try:
            id_mensagem = await self._mandar_ao_lead(contexto, dados, lead, texto=dados.get("texto"),
                                                     url_arquivo=dados.get("url_arquivo"))
        except ErroHelenaApi as erro:
            if not segunda or erro.motivo == "talvez_enviado":
                raise
            await self._avisar_que_nao_chegou(contexto, dados.get("id_turno_ia"), [{**falha, "motivo": str(erro)}])
            return {"acao": "falhou", "motivo": str(erro)[:200]}
        if dados.get("id_turno_ia"):
            try:
                await self._gravar_parte_da_ia(contexto, lead, dados, id_mensagem)
            except Exception:                            # a mensagem já saiu: falhar aqui faria a ação mandar de novo
                log.exception("a parte saiu, mas não foi gravada como fala da IA (turno %s)", dados["id_turno_ia"])
        if segunda and id_mensagem:
            try:
                await self._enfileirar(contexto, "conferir_entrega", f"{id_mensagem}:entrega",
                                       {"ids": [str(id_mensagem)], "id_turno": dados.get("id_turno_ia")}, minutos=1)
            except Exception:                            # idem: a mídia já saiu
                log.exception("falha ao agendar a conferência da mídia reenviada (turno %s)", dados.get("id_turno_ia"))
        return {"id_mensagem": id_mensagem}

    async def _gravar_parte_da_ia(self, contexto: dict[str, Any], lead: dict[str, Any], dados: dict[str, Any],
                                  id_mensagem: Any) -> None:
        """Parte de resposta reenviada (retomar_envio): grava como fala da IA no turno, como o envio normal faz (o eco
        da Helena com o mesmo id vira a mesma linha, sem 'automacao'), e marca a última resposta da IA."""
        from datetime import datetime, timezone

        from app.banco.postgres import _GRAVAR_MENSAGEM_DA_IA

        url = dados.get("url_arquivo")
        ext = str(url or "").rsplit(".", 1)[-1].lower()
        tipo = "texto" if dados.get("texto") else ("video" if ext in ("mp4", "mov", "webm") else
                                                   "audio" if ext in ("ogg", "mp3", "m4a", "wav", "opus") else
                                                   "imagem" if ext in ("jpg", "jpeg", "png", "webp") else "documento")
        await self._pool.execute(
            _GRAVAR_MENSAGEM_DA_IA, contexto["id_escritorio"], lead["id"], dados["id_turno_ia"],
            str(id_mensagem) if id_mensagem else None, "ia", tipo, dados.get("texto"), None, url, datetime.now(timezone.utc),
            "enviada", None)
        await self._pool.execute("update agentesia_leads set ultima_resposta_ia_em = now() where id = $1::uuid", lead["id"])

    # ------------------------------------------------------------------ contrato
    async def _gerar_contrato(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Valida, reserva a versão, cria na ZapSign, grava, manda o link e move o lead para 'assinatura'."""
        from datetime import datetime

        from app.cerebro.catalogo import contrato_por_caso
        from app.contrato import dados as cdados
        from app.contrato import escolha, servico
        from app.notificacoes import fuso

        lead = await self._lead_completo(contexto["lead"]["id"])
        zapsign, config = await self._assinador(contexto)
        chave_base = f"{lead['id']}:contrato:{dados.get('hash', '')[:16]}"
        if dados.get("_id_acao") is not None and await servico.geracao_obsoleta(self._pool, dados["_id_acao"]):
            # Voltou tarde (esperava nova tentativa) e o lead já corrigiu um dado: o pedido mais novo vale.
            await self._largar_envelope(contexto, dados)
            await self._etapa_da_geracao_que_caiu(contexto, lead, dados)
            return {"situacao": "obsoleta", "motivo": "há um pedido de contrato mais novo para este lead"}
        modelo = self._modelo_do_contrato(config, str(lead.get("id_agente") or ""))
        if zapsign is None or modelo is None:
            await self._contrato_falhou(contexto, lead, chave_base, "sem_integracao")
            return {"situacao": "sem_integracao"}
        casos, nota_do_modelo = escolha.modelos_por_caso(config, str(lead.get("id_agente") or ""),
                                                         contrato_por_caso(lead.get("config_agente"))), ""
        if casos:
            # Agente com 2 ou 3 modelos (criança, adulto, a rogo): o caso do lead escolhe qual (app/contrato/escolha.py).
            pedido = escolha.do_pedido(casos, dados.get("dados") or {}, await self._fatos_do_lead(lead["id"]),
                                       lead.get("telefone_normalizado"))
            valido, erros, modelo = pedido.dados, pedido.erros, casos.get(pedido.caso)
            if dados.get("envelope") and pedido.caso != (dados.get("dados") or {}).get("caso"):
                # O lead corrigiu um dado enquanto o TramitaSign preparava o link: aquele envelope é do contrato errado.
                # Em preparação ele ainda não aceita cancelar: espera ficar pronto, como se espera o link.
                esperas = int(dados.get("esperas_link") or 0) + 1
                if not await self._largar_envelope(contexto, dados) and esperas <= VEZES_LINK:
                    raise EsperarDeNovo(ESPERA_LINK_S, {"esperas_link": esperas})
                await self._pool.execute("update agentesia_acoes set dados = dados - 'envelope' - 'esperas_link' where id = $1",
                                         dados["_id_acao"])
                dados = {c: v for c, v in dados.items() if c not in ("envelope", "esperas_link")}
            if not erros and modelo is None:
                return await self._sem_modelo_do_caso(contexto, lead, chave_base, casos, pedido)
            if not erros and pedido.caso == escolha.A_ROGO and (sem := escolha.motivo_sem_testemunhas(config)):
                return await self._sem_modelo_do_caso(contexto, lead, chave_base, casos, pedido, motivo=sem)
            nota_do_modelo = escolha.nota_da_escolha(modelo, valido, pedido.motivo)
        else:
            valido, erros = cdados.validar_dados(dados.get("dados") or {}, lead.get("telefone_normalizado"),
                                                 modelo.get("obrigatorios") or cdados.OBRIGATORIOS_PADRAO)
        if erros:
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:corrigir", cdados.pedir_correcao(erros))
            await self._nota_unica(contexto, lead, f"{chave_base}:nota_corrigir",
                                   "A IA não gerou o contrato porque dados não conferem (" + ", ".join(e.campo for e in erros) + "). Ela pediu a correção ao lead.")
            return {"situacao": "dado_invalido", "campos": [e.campo for e in erros]}
        hash_dados = cdados.hash_dados(valido)
        if contato := await self._so_mudou_o_contato(contexto, lead, zapsign, config, valido, hash_dados, chave_base):
            return contato
        reserva = await servico.reservar(self._pool, id_escritorio=contexto["id_escritorio"], id_lead=str(lead["id"]),
                                         dados=valido, hash_dados=hash_dados, limite=int(config.get("limite_versoes") or 3),
                                         id_acao=str(dados["_id_acao"]))
        # Com mais de um modelo, contrato pronto e lead ainda fora de "assinatura": a geração caiu no meio (faltam testemunhas, link).
        if reserva.decisao == "mesmo" and ((casos and lead.get("etapa") != "assinatura") or await servico.gerado_por(
                self._pool, reserva.id_contrato, dados.get("_id_acao"))):
            # Foi esta mesma ação que gerou e ela caiu antes de mandar o link e mover o lead: termina daqui.
            return await self._depois_de_gerar(contexto, lead, config, reserva, reserva.link_atual, dados, retomando=True,
                                               nota_do_modelo=nota_do_modelo)
        if reserva.decisao == "mesmo":
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:mesmo", cdados.texto(config, "mesmo_link", link=reserva.link_atual))
            return {"situacao": "mesmo_link", "versao": reserva.versao}
        if reserva.decisao == "ja_assinado" and casos and await self._assinado_de_outro_caso(lead, valido.get("caso") or ""):
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:outro_caso", cdados.texto(config, "equipe_envia"))
            await self._nota_unica(contexto, lead, f"{chave_base}:nota_outro_caso",
                                   f"⚠️ O lead já assinou um contrato, mas pelo que ele contou agora o certo é o de "
                                   f"{escolha.NOMES[valido['caso']]} ({pedido.motivo}). A IA não fez outro: confira e refaça à mão.")
            return {"situacao": "assinado_de_outro_caso"}
        if reserva.decisao == "ja_assinado":
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:ja", cdados.texto(config, "ja_assinado"))
            return {"situacao": "ja_assinado"}
        if reserva.decisao == "gerando":
            raise ErroZapSign("fora_do_ar", "outra geração em andamento; tenta de novo em instantes")
        if reserva.decisao == "limite":
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:limite", cdados.texto(config, "limite"))
            await self._nota_unica(contexto, lead, f"{chave_base}:nota_limite",
                                   f"O lead pediu mais uma alteração no contrato, mas já foram gerados {reserva.documentos_feitos} contratos. A alteração precisa ser feita pela equipe.")
            return {"situacao": "limite"}
        if problema := await self._problema_no_plano(zapsign):
            # Sem crédito ou plano em atraso: a equipe é avisada em vez de a geração falhar calada (e não gasta tentativa).
            await servico.marcar_falha(self._pool, id_contrato=reserva.id_contrato or "", causa=problema,
                                       erro=cdados.NOTAS_CAUSA[problema])
            await self._contrato_falhou(contexto, lead, chave_base, problema)
            return {"situacao": f"zapsign_{problema}"}
        agora = datetime.now(fuso(config.get("fuso") or "America/Sao_Paulo"))
        tramita = config.get("provedor") == "tramitasign"
        extras: dict[str, Any] = {}
        a_rogo = valido.get("caso") == escolha.A_ROGO
        no_modelo = {**valido, **escolha.dados_das_testemunhas(config)} if a_rogo else valido
        if tramita:
            # Só os campos livres do modelo; o resto sai do cadastro do cliente. A data é a do pedido: na nova tentativa o
            # corpo tem de ser o mesmo, senão a chave de repetição não reconhece e sairiam documentos em dobro.
            pedido_em = await self._pool.fetchval("select criado_em from agentesia_acoes where id = $1", dados["_id_acao"]) or agora
            variaveis = cdados.montar_variaveis(no_modelo, modelo["mapeamento"], pedido_em.astimezone(agora.tzinfo)) if modelo.get("mapeamento") else []
            extras = {"dados": valido, "acao": str(dados["_id_acao"]), "envelope": dados.get("envelope"),
                      "obrigatorios": modelo.get("obrigatorios") or cdados.OBRIGATORIOS_PADRAO}
            if a_rogo:
                # Quem assina é outra pessoa, não o titular; as testemunhas (usuários da conta) entram já na criação: depois
                # do envio o TramitaSign não aceita mais ninguém.
                extras["assinante"] = {"nome": valido["rogo_nome"], "cpf": valido["rogo_cpf"], "telefone": valido.get("telefone")}
                extras["testemunhas"] = [t["id_usuario"] for t in escolha.testemunhas(config) if t.get("id_usuario")]
        else:
            variaveis = cdados.montar_variaveis(no_modelo, modelo.get("mapeamento") or cdados.MAPEAMENTO_PADRAO, agora)
        try:
            documento = await zapsign.criar_de_modelo(
                id_modelo=modelo["id_modelo"], id_externo=reserva.id_contrato or "", nome=escolha.quem_assina(valido),
                telefone=valido.get("telefone"), email=valido.get("email"), variaveis=variaveis, **extras)
        except LinkPendente as pendente:
            esperas = int(dados.get("esperas_link") or 0) + 1
            if esperas > VEZES_LINK:
                await servico.marcar_falha(self._pool, id_contrato=reserva.id_contrato or "", causa="fora_do_ar", erro=str(pendente))
                await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:imprevisto", cdados.texto(config, "imprevisto"))
                raise
            raise EsperarDeNovo(ESPERA_LINK_S, {"envelope": pendente.envelope, "esperas_link": esperas}) from pendente
        except ErroZapSign as erro:
            await servico.marcar_falha(self._pool, id_contrato=reserva.id_contrato or "", causa=erro.motivo, erro=str(erro))
            if erro.motivo == "email_recusado":
                # O e-mail do lead não existe para o assinador: pede outro. Com a resposta, o motor gera de novo sozinho
                # (turno._correcao_do_contrato_respondida). Antes ia para a equipe como "modelo não encontrado".
                await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:email", cdados.pedir_correcao(
                    [cdados.CampoInvalido("email", cdados.PEDIR["email"])]))
                await self._registrar_evento(contexto, "contrato_email_recusado", "aviso", "lawchat",
                                             "Contrato não gerado: o assinador recusou o e-mail do lead. A IA pediu outro e-mail.")
                return {"situacao": "email_recusado"}
            if erro.do_escritorio:
                await self._contrato_falhou(contexto, lead, chave_base, erro.motivo, detalhe=erro.detalhe if tramita else None)
                return {"situacao": f"zapsign_{erro.motivo}"}
            await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:imprevisto", cdados.texto(config, "imprevisto"))
            raise                                         # fora do ar: o executor tenta de novo (1, 5, 30, 120 min)
        await servico.gravar_gerado(self._pool, id_contrato=reserva.id_contrato or "", documento=documento,
                                    id_modelo=modelo["id_modelo"], provedor="tramitasign" if tramita else "zapsign")
        link = await self._pool.fetchval("select link from agentesia_contratos where id = $1::uuid", reserva.id_contrato) \
            or documento.link
        return await self._depois_de_gerar(contexto, lead, config, reserva, link, dados, nota_do_modelo=nota_do_modelo)

    async def _sem_modelo_do_caso(self, contexto: dict[str, Any], lead: dict[str, Any], chave_base: str,
                                  casos: dict[str, dict[str, Any]], pedido: Any, motivo: str = "") -> dict[str, Any]:
        """O caso do lead não tem modelo neste agente (ou é da equipe): nunca vai o contrato errado. O lead ouve que a equipe
        cuida do contrato, e a equipe recebe o motivo. Se já havia um contrato de outro caso (o lead corrigiu a idade), ele
        é cancelado: o link antigo continuaria valendo."""
        from app.contrato import escolha

        await self._largar_de_outro_caso(contexto, lead, pedido.caso)
        await self._contrato_falhou(contexto, lead, chave_base, "sem_modelo_do_caso",
                                    motivo_pronto=motivo or escolha.motivo_sem_modelo(pedido.caso, casos, pedido.motivo))
        return {"situacao": "sem_modelo_do_caso", "caso": pedido.caso}

    async def _largar_de_outro_caso(self, contexto: dict[str, Any], lead: dict[str, Any], caso: str) -> int:
        from app.contrato import servico

        antigas = await servico.substituir_de_outro_caso(self._pool, id_lead=str(lead["id"]), caso=caso)
        if antigas:
            await servico.cancelar_lembretes(self._pool, str(lead["id"]))
        for antiga in antigas:
            await self._enfileirar(contexto, "cancelar_contrato", f"zapsign:cancelar:{antiga['id_documento_externo']}",
                                   {"id_contrato": str(antiga["id"]), "token_documento": antiga["id_documento_externo"],
                                    "motivo": "O lead corrigiu um dado e o contrato certo é outro"})
        return len(antigas)

    async def _caso_mudou_na_geracao(self, contexto: dict[str, Any], lead: dict[str, Any], reserva: Any) -> str:
        """O lead corrigiu a idade nos segundos em que o contrato era gerado: o link errado não sai e o contrato é cancelado. A
        conversa segue em Contratos e pede o que falta para o certo. "" = nada mudou."""
        from app.contrato import escolha

        gravado = await self._pool.fetchval("select dados from agentesia_contratos where id = $1::uuid", reserva.id_contrato)
        gravado = gravado if isinstance(gravado, dict) else json.loads(gravado or "{}")
        agora = escolha.escolher(await self._fatos_do_lead(lead["id"])).caso
        if not agora or agora == escolha.caso_dos_dados(gravado):
            return ""
        await self._largar_de_outro_caso(contexto, lead, agora)
        return agora

    async def _largar_contrato(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """O lead corrigiu a idade (ou contou que não lê) com o link na mão: o contrato que está com ele é do caso errado e deixa
        de valer já, sem esperar os dados que faltam para o certo."""
        lead = await self._lead_completo(contexto["lead"]["id"])
        largados = await self._largar_de_outro_caso(contexto, lead, str(dados.get("caso") or ""))
        if largados:
            await self._nota_unica(contexto, lead, f"{lead['id']}:contrato:largado:{dados.get('_id_acao')}",
                                   "📄 O contrato que estava com o lead foi cancelado: " + str(dados.get("motivo") or "o lead corrigiu um dado")
                                   + ". A IA está juntando o que falta para mandar o certo.")
        return {"largados": largados}

    async def _assinado_de_outro_caso(self, lead: dict[str, Any], caso: str) -> bool:
        from app.contrato import escolha

        dados = await self._pool.fetchval(
            "select dados from agentesia_contratos where id_lead = $1 and situacao = 'assinado' order by versao desc limit 1", lead["id"])
        dados = dados if isinstance(dados, dict) else json.loads(dados or "{}")
        return bool(caso) and escolha.caso_dos_dados(dados) != caso

    async def _largar_envelope(self, contexto: dict[str, Any], dados: dict[str, Any]) -> bool:
        """Pedido velho que já tinha enviado o envelope e esperava o link: cancela lá (o lead nunca recebeu este link) e solta
        a reserva para o pedido novo. Se não der para cancelar, registra e devolve False."""
        if not dados.get("envelope"):
            return True
        await self._pool.execute(
            """update agentesia_contratos set situacao = 'erro', causa_erro = 'pedido_mais_novo', reservado_ate = null
               where id_acao = $1::uuid and situacao = 'reservado'""", str(dados["_id_acao"]))
        try:
            cliente, _ = await self._assinador(contexto, "tramitasign")
            if cliente is not None:
                await cliente.cancelar(str(dados["envelope"]), "Substituído por um pedido mais novo")
        except ErroZapSign as erro:
            log.warning("envelope %s ficou sem cancelar no TramitaSign: %s", dados["envelope"], erro)
            return False
        return True

    async def _depois_de_gerar(self, contexto: dict[str, Any], lead: dict[str, Any], config: dict[str, Any], reserva: Any,
                               link: str | None, dados: dict[str, Any], retomando: bool = False,
                               nota_do_modelo: str = "") -> dict[str, Any]:
        """Contrato criado na ZapSign: cancela a versão antiga, manda o link, move o lead para 'assinatura', dispara as
        automações e agenda os lembretes. Tudo com chave única: rodar de novo depois de uma queda só completa o que faltou."""
        from app.contrato import dados as cdados
        from app.contrato import servico

        if not retomando:                                # na retomada cancelaria os lembretes desta própria versão
            await servico.cancelar_lembretes(self._pool, str(lead["id"]))
        if config.get("cancelar_versao_anterior", True):
            # A versão substituída continuava assinável na ZapSign: cancela depois de gravar a nova (fila, sem avisar o lead).
            for antiga in await servico.versoes_para_cancelar(self._pool, id_lead=str(lead["id"]),
                                                              id_contrato_novo=reserva.id_contrato or ""):
                await self._enfileirar(contexto, "cancelar_contrato", f"zapsign:cancelar:{antiga['id_documento_externo']}",
                                       {"id_contrato": str(antiga["id"]), "token_documento": antiga["id_documento_externo"],
                                        "motivo": f"Substituído pela versão {reserva.versao}"})
        chave_versao = f"{lead['id']}:contrato:v{reserva.versao}"
        if nota_do_modelo and (mudou := await self._caso_mudou_na_geracao(contexto, lead, reserva)):
            return {"situacao": "caso_mudou", "caso": mudou, "versao": reserva.versao}
        if nota_do_modelo and not await self._testemunhas_no_contrato(contexto, lead, config, reserva):
            return {"situacao": "sem_testemunhas", "versao": reserva.versao}
        # 1ª versão: o próprio sistema manda o áudio e o vídeo de como assinar (os da seção de mídias de assinatura do
        # roteiro do agente) e só depois o link, na ordem áudio → vídeo → texto + link. Antes quem mandava era a IA, e
        # a mídia podia sair sem o contrato ter sido gerado, ou só na próxima mensagem do lead.
        midias = await self._midias_do_link(lead) if (reserva.versao or 1) == 1 and lead.get("id_sessao_helena") else []
        # Varredura de 07/12 (Coelho): o texto "Assista o vídeo acima" chegou antes do vídeo, que demora mais para
        # subir no WhatsApp. Depois de um vídeo, o próximo envio espera mais (0,5 min); depois de áudio, 3 s.
        espera, depois_de = 0.0, None
        for i, url in enumerate(midias):
            await self._enfileirar(contexto, "enviar_mensagem", f"{chave_versao}:midia:{i}", {"url_arquivo": url},
                                   minutos=espera)
            video = re.search(r"\.(?:mp4|mov|webm|m4v|3gp)(?:\?|$)", url, re.I)
            espera += 0.5 if video else 0.05
            depois_de = f"{chave_versao}:midia:{i}" if video else depois_de
        chave_texto = "nova_versao" if (reserva.versao or 1) > 1 else ("link_com_midia" if midias and not cdados.mensagem_do_escritorio(config, "link") else "link")
        texto = cdados.texto(config, chave_texto, link=link)
        if lead.get("id_sessao_helena"):
            await self._enfileirar(contexto, "enviar_mensagem", f"{chave_versao}:link",
                                   {"texto": texto, **({"depois_de": depois_de} if depois_de else {})},
                                   minutos=espera)
        nota = "Acompanhar lead pois acabou de gerar um contrato." \
            + (f" (versão {reserva.versao})" if (reserva.versao or 1) > 1 else "")
        if nota_do_modelo:
            nota += "\n\n" + nota_do_modelo
            nota += await self._testemunhas_do_contrato(config, reserva)
        await self._nota_unica(contexto, lead, f"{chave_versao}:nota", nota)
        # De onde esta ação tirou o lead fica gravado ANTES de mover: se ela cair depois, a nova tentativa já o encontra em
        # 'assinatura' e, sem isso, o gatilho da etapa (card, etiquetas, aviso "Aguardando assinatura") não saía nunca.
        moveu_de = dados.get("moveu_de")
        if moveu_de is None and lead.get("etapa") != "assinatura" and dados.get("_id_acao") is not None:
            await self._pool.execute("update agentesia_acoes set dados = dados || jsonb_build_object('moveu_de', $2::text) where id = $1",
                                     dados["_id_acao"], lead.get("etapa") or "")
        motivo = f"contrato gerado (versão {reserva.versao})"
        moveu = await servico.mover_lead_para_etapa(self._pool, str(lead["id"]), "assinatura")
        if not moveu and moveu_de is not None and lead.get("etapa") == "assinatura":
            moveu, lead = True, {**lead, "etapa": moveu_de or None}
        if moveu and not (moveu_de is not None and await self._troca_registrada(lead, motivo)):
            await self._etapa_trocada(contexto, lead, "assinatura", motivo)
        await self._disparar(contexto, lead, ["contrato_gerado"] + (["etapa:assinatura"] if moveu else []), f"contrato-v{reserva.versao}")
        lembretes = config.get("lembretes") or {"ativo": True, "horas": [2, 24, 72]}
        if lembretes.get("ativo", True):
            for horas in lembretes.get("horas") or []:
                await self._enfileirar(contexto, "lembrar_assinatura", f"{chave_versao}:lembrete:{horas}",
                                       {"id_contrato": reserva.id_contrato}, minutos=float(horas) * 60)
        return {"situacao": "gerado", "versao": reserva.versao, "link": link}

    async def _testemunhas_no_contrato(self, contexto: dict[str, Any], lead: dict[str, Any], config: dict[str, Any],
                                       reserva: Any) -> bool:
        """Contrato a rogo na ZapSign: as duas testemunhas entram ANTES de o link sair. Se quem assina abrisse e assinasse primeiro, o
        documento fecharia sem elas e não teria validade. Recusadas de vez: o contrato não vai ao lead, a equipe assume."""
        caso = await self._pool.fetchval("select dados->>'caso' from agentesia_contratos where id = $1::uuid", reserva.id_contrato)
        if caso != "a_rogo" or config.get("provedor") == "tramitasign":
            return True
        feito = await self._adicionar_testemunhas(contexto, {"id_contrato": reserva.id_contrato})
        if not feito.get("motivo"):
            return True
        await self._largar_de_outro_caso(contexto, lead, "")
        await self._contrato_falhou(contexto, lead, f"{reserva.id_contrato}:testemunhas", "sem_modelo_do_caso",
                                    motivo_pronto="a ZapSign não aceitou as testemunhas do contrato a rogo. Confira o e-mail delas no contrato do produto.")
        return False

    async def _testemunhas_do_contrato(self, config: dict[str, Any], reserva: Any) -> str:
        """Contrato a rogo: quem do escritório ainda assina como testemunha (linha da nota)."""
        from app.contrato import escolha

        caso = await self._pool.fetchval("select dados->>'caso' from agentesia_contratos where id = $1::uuid", reserva.id_contrato)
        if caso != escolha.A_ROGO:
            return ""
        return "\n" + escolha.nota_das_testemunhas(config)

    async def _adicionar_testemunhas(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """ZapSign: põe no contrato a rogo as testemunhas cadastradas no produto; cada uma recebe o link por e-mail. Rodar de
        novo não duplica (relê quem já está no documento). Recusa da ZapSign vira nota: a equipe põe à mão."""
        from app.contrato import dados as cdados
        from app.contrato import escolha

        contrato = await self._pool.fetchrow("select * from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
                                             dados["id_contrato"], contexto["id_escritorio"])
        if not contrato or contrato["situacao"] not in ("gerado", "assinado") or not contrato["id_documento_externo"]:
            return {"testemunhas": 0, "motivo": f"contrato {contrato['situacao'] if contrato else 'inexistente'}"}
        zapsign, config = await self._assinador(contexto, contrato["provedor"])
        if zapsign is None:
            raise ErroDeCadastro(f"escritório sem chave da {assinador.nome(contrato['provedor'])}")
        documento = await zapsign.documento(contrato["id_documento_externo"])
        no_documento = {str(a.email or "").lower() for a in documento.assinantes} | {cdados._sem_acento(a.nome) for a in documento.assinantes}
        postas = 0
        for t in escolha.testemunhas(config):
            if not t.get("email") or t["email"].lower() in no_documento or cdados._sem_acento(t["nome"]) in no_documento:
                continue
            try:
                await zapsign.adicionar_assinante(contrato["id_documento_externo"], nome=t["nome"], email=t["email"],
                                                  qualificacao="testemunha")
            except ErroZapSign as erro:
                if erro.motivo == "fora_do_ar":
                    raise                                 # a fila tenta de novo; quem já entrou não repete
                lead = await self._lead_completo(str(contrato["id_lead"]), contexto["id_escritorio"])
                await self._nota_unica(contexto, lead, f"{contrato['id']}:testemunhas:nota",
                                       f"⚠️ A ZapSign não aceitou {t['nome']} como testemunha do contrato ({erro.detalhe[:200] or erro.motivo}). "
                                       "Ponha as testemunhas neste contrato pela ZapSign e confira o e-mail delas no contrato do produto.")
                return {"testemunhas": postas, "motivo": erro.motivo}
            postas += 1
        return {"testemunhas": postas}

    async def _troca_registrada(self, lead: dict[str, Any], motivo: str) -> bool:
        return bool(await self._pool.fetchval(
            """select exists (select 1 from agentesia_eventos where id_lead = $1::uuid and tipo = 'etapa_trocada'
                              and detalhe->>'motivo' = $2)""", str(lead["id"]), motivo))

    async def _etapa_da_geracao_que_caiu(self, contexto: dict[str, Any], lead: dict[str, Any], dados: dict[str, Any]) -> None:
        """Geração que moveu o lead, caiu e ficou obsoleta (o lead corrigiu um dado): a ação nova já o encontra em
        'assinatura' e não dispara a etapa. O que faltou dela sai daqui; as chaves são as da versão que moveu."""
        if dados.get("moveu_de") is None or lead.get("etapa") != "assinatura":
            return
        versao = await self._pool.fetchval("select versao from agentesia_contratos where id_acao = $1::uuid order by versao desc limit 1",
                                           str(dados["_id_acao"]))
        if versao is None:
            return
        motivo = f"contrato gerado (versão {versao})"
        if not await self._troca_registrada(lead, motivo):
            await self._etapa_trocada(contexto, {**lead, "etapa": dados["moveu_de"] or None}, "assinatura", motivo)
        await self._disparar(contexto, lead, ["etapa:assinatura"], f"contrato-v{versao}")

    async def _so_mudou_o_contato(self, contexto: dict[str, Any], lead: dict[str, Any], zapsign: ZapSign,
                                  config: dict[str, Any], valido: dict[str, str], hash_dados: str,
                                  chave_base: str) -> dict[str, Any] | None:
        """O lead corrigiu só o telefone ou o e-mail depois do link: atualiza o signatário na ZapSign, sem contrato novo
        (sem gastar versão nem crédito). None = não é o caso (segue a geração normal)."""
        from app.contrato import dados as cdados
        from app.contrato import servico

        if config.get("atualizar_contato_sem_nova_versao") is False:
            return None
        vigente = await self._pool.fetchrow(
            """select id, versao, dados, dados_hash, link, id_assinante_externo, provedor from agentesia_contratos
               where id_lead = $1 and situacao = 'gerado'""", lead["id"])
        if not vigente or not vigente["id_assinante_externo"] or vigente["dados_hash"] == hash_dados:
            return None
        if vigente["provedor"] != (config.get("provedor") or "zapsign"):
            return None                     # o escritório trocou de assinador: contrato novo, no assinador de agora
        antigos = vigente["dados"] if isinstance(vigente["dados"], dict) else json.loads(vigente["dados"] or "{}")
        contato = ("telefone", "email")
        if {k: v for k, v in antigos.items() if k not in contato} != {k: v for k, v in valido.items() if k not in contato}:
            return None
        telefone = valido.get("telefone") if valido.get("telefone") != antigos.get("telefone") else None
        email = valido.get("email") if valido.get("email") != antigos.get("email") else None
        if not telefone and not email:
            return None
        try:
            await zapsign.atualizar_signatario(vigente["id_assinante_externo"], telefone=telefone, email=email)
        except ErroZapSign as erro:
            if erro.motivo == "fora_do_ar":
                raise
            return None                     # o signatário não aceita mais mudança (assinou, recusou): versão nova
        await servico.atualizar_contato(self._pool, id_contrato=str(vigente["id"]), dados=valido, hash_dados=hash_dados)
        campos = [n for n, v in (("telefone", telefone), ("e-mail", email)) if v]
        await self._mensagem_ao_lead(contexto, lead, f"{chave_base}:contato",
                                     cdados.texto(config, "contato_atualizado", link=vigente["link"]))
        await self._nota_unica(contexto, lead, f"{chave_base}:nota_contato",
                               f"O lead corrigiu o {' e o '.join(campos)} do contrato. O signatário foi atualizado na ZapSign "
                               f"sem gerar contrato novo (continua a versão {vigente['versao']}). Se o modelo mostra o "
                               "contato no texto, o texto continua com o contato antigo.")
        return {"situacao": "contato_atualizado", "versao": vigente["versao"], "campos": campos}

    async def _problema_no_plano(self, zapsign: ZapSign) -> str | None:
        """Plano e créditos (GET /info-plan) antes de gerar. Só trava com resposta clara (sem crédito, pagamento
        pendente); sem a informação (conta sem o endpoint, 404, fora do ar) a geração segue. Plano ok fica 5 min em cache."""
        import time

        from app.canal.zapsign import problema_do_plano

        chave = getattr(zapsign, "chave_cache", None)
        agora = time.monotonic()
        if chave and agora - _PLANOS_OK.get(chave, float("-inf")) < 300:
            return None
        try:
            plano = await zapsign.plano()
        except ErroZapSign:
            return None
        problema = problema_do_plano(plano)
        if chave and problema is None:
            _PLANOS_OK[chave] = agora
        return problema

    @staticmethod
    def _modelo_do_contrato(config: dict[str, Any], id_agente: str) -> dict[str, Any] | None:
        """O modelo do agente vale mais que o padrão do escritório."""
        from app.contrato import escolha

        return escolha.item_do_agente(config, id_agente)

    async def _contrato_falhou(self, contexto: dict[str, Any], lead: dict[str, Any], chave: str, causa: str,
                               detalhe: str | None = None, motivo_pronto: str | None = None) -> None:
        from app.contrato import dados as cdados

        _, config = await self._assinador(contexto)
        motivo = assinador.falar(motivo_pronto or cdados.NOTAS_CAUSA.get(causa, causa), config)
        if detalhe:                                      # o TramitaSign diz o que faltou (permissão, campo, plano)
            motivo = f"{motivo.rstrip('.')} ({detalhe.strip()[:300]})."
        await self._mensagem_ao_lead(contexto, lead, f"{chave}:equipe", cdados.texto(config, "equipe_envia"))
        await self._nota_unica(contexto, lead, f"{chave}:nota_falha",
                               f"⚠️ A IA tentou gerar o contrato deste lead e NÃO conseguiu: {motivo} "
                               "Enquanto isso, o contrato deste lead precisa ser gerado manualmente.")
        await self._registrar_evento(contexto, f"contrato_{causa}", "erro",
                                     "cadastro" if causa in ("sem_integracao", "sem_modelo_do_caso") else "cliente",
                                     f"Contrato não gerado: {motivo}")
        await self._disparar(contexto, lead, ["contrato_falhou"], f"contrato-falhou-{chave[-16:]}",
                             no_aviso={"motivo": motivo[:1].upper() + motivo[1:]})

    @staticmethod
    def _caso_do_contrato(contrato: dict[str, Any]) -> str:
        """crianca | adulto | a_rogo, só no agente com mais de um modelo; vazio nos outros."""
        dados = contrato.get("dados")
        dados = dados if isinstance(dados, dict) else json.loads(dados or "{}")
        return str(dados.get("caso") or "")

    async def _ler_documento(self, zapsign: ZapSign, contrato: dict[str, Any], lead: dict[str, Any]):
        """Relê o documento e acha o lead entre os assinantes (token guardado, telefone, external_id, nome)."""
        from app.contrato import assinatura, escolha

        documento = await zapsign.documento(contrato["id_documento_externo"])
        dados = contrato.get("dados")
        dados = dados if isinstance(dados, dict) else json.loads(dados or "{}")
        quem, _como = assinatura.identificar_lead(documento, contrato.get("id_assinante_externo"),
                                                  lead.get("telefone_normalizado"), str(contrato["id"]),
                                                  escolha.quem_assina(dados))
        return documento, quem, assinatura.ler(documento, quem)

    @staticmethod
    def _leitura_para_ia(leitura: Any, config: dict[str, Any]) -> dict[str, Any]:
        """O que fica no resultado da ação: a leitura e a linha (sistema) que vai para a IA no próximo turno."""
        from datetime import datetime

        from app.contrato import assinatura
        from app.notificacoes import fuso

        quando = datetime.now(fuso(config.get("fuso") or "America/Sao_Paulo")).strftime("%d/%m %H:%M")
        return {"leitura": leitura.como_dict(), "linha_ia": assinador.falar(assinatura.linha_para_ia(leitura, quando), config)}

    async def _contrato_encerrado(self, contexto: dict[str, Any], lead: dict[str, Any], contrato: dict[str, Any],
                                  leitura: Any, config: dict[str, Any], *, chave_lead: str | None) -> dict[str, Any]:
        """Documento recusado/cancelado, excluído ou vencido na ZapSign. Contrato vigente: vira 'cancelado', para os
        lembretes, deixa nota, pausa a IA neste lead e avisa a equipe (uma vez). Versão já substituída (o cancelamento
        automático da versão antiga): só registra. chave_lead: manda ao lead o aviso (sem link) com esta chave."""
        from app.contrato import dados as cdados
        from app.contrato import servico

        causa = leitura.situacao
        if contrato["situacao"] == "substituido":
            return {"resultado": f"versao_antiga_{causa}"}
        nomes = {"cancelado": "cancelado ou recusado", "excluido": "excluído", "expirado": "vencido (passou do prazo)"}
        primeira = contrato["situacao"] == "gerado" and await servico.marcar_encerrado(
            self._pool, id_contrato=str(contrato["id"]), causa=causa, motivo=leitura.motivo)
        if primeira:
            await servico.cancelar_lembretes(self._pool, str(lead["id"]))
            pausou = await servico.pausar_ia(self._pool, str(lead["id"]), f"contrato_{causa}")
            motivo = f" Motivo na ZapSign: {leitura.motivo}." if leitura.motivo else ""
            await self._nota_unica(contexto, lead, f"{lead['id']}:contrato:{contrato['id']}:encerrado",
                                   f"⚠️ O contrato (versão {contrato['versao']}) foi {nomes[causa]} na ZapSign e não pode mais "
                                   f"ser assinado.{motivo} Os lembretes foram cancelados"
                                   + (" e a IA foi pausada nesta conversa" if pausou else "")
                                   + ". Uma pessoa da equipe precisa falar com o lead (e gerar um contrato novo, se for o caso).")
            await self._registrar_evento(contexto, f"contrato_{causa}", "aviso", "cliente",
                                         f"Contrato {nomes[causa]} na ZapSign (versão {contrato['versao']}). Lembretes cancelados"
                                         + (" e IA pausada nesse lead." if pausou else "."))
            await self._disparar(contexto, lead, ["contrato_recusado"], f"contrato-encerrado-{contrato['id']}")
        if chave_lead:
            await self._mensagem_ao_lead(contexto, lead, chave_lead, cdados.texto(config, "cancelado"))
        return {"resultado": causa, "primeira": bool(primeira)}

    async def _verificar_assinatura(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Relê o documento na ZapSign (nunca confia só no aviso) e decide: assinado (efeitos uma vez), recusado/excluído/
        vencido (encerra), ou pendente (no "já assinei": nunca abriu -> link de novo; abriu e não concluiu -> onde travou).
        A leitura volta no resultado como a linha (sistema) que a IA recebe no próximo turno."""
        from app.contrato import dados as cdados
        from app.contrato import escolha
        from app.contrato import ficha as cficha
        from app.contrato import resumo as cresumo
        from app.contrato import servico

        contrato = await servico.contrato_para_verificar(
            self._pool, id_escritorio=contexto["id_escritorio"], id_lead=(contexto.get("lead") or {}).get("id"),
            token_documento=dados.get("token_documento"))
        if not contrato:
            if dados.get("origem") == "verificacao" and (contexto.get("lead") or {}).get("id"):
                return await self._ja_assinei_sem_documento(contexto)
            return {"resultado": "sem_contrato"}
        if not contexto.get("lead"):
            contexto["lead"] = {"id": str(contrato["id_lead"])}
        lead = await self._lead_completo(str(contrato["id_lead"]), contexto["id_escritorio"])
        verificacao = dados.get("origem") == "verificacao"
        zapsign, config = await self._assinador(contexto, contrato["provedor"])
        if zapsign is None:
            raise ErroDeCadastro(f"escritório sem chave da {assinador.nome(contrato['provedor'])}")
        documento, quem, leitura = await self._ler_documento(zapsign, contrato, lead)
        situacao = leitura.situacao
        para_ia = self._leitura_para_ia(leitura, config)
        base = f"{lead['id']}:assinatura:{contrato['id']}"
        if situacao == "assinado":
            # Os efeitos abaixo são ~15 gravações. Se o banco ou o servidor caísse no meio, a nova tentativa via o contrato
            # já assinado e parava: ficavam faltando a confirmação ao lead, a nota, o resumo ou o aviso à equipe. A marca na
            # própria ação faz a nova tentativa terminar (cada efeito tem chave única: o que já entrou não repete).
            retomando = bool(dados.get("assinando"))
            if contrato["situacao"] != "assinado" and not retomando:
                await self._pool.execute(
                    """update agentesia_acoes set dados = dados || jsonb_build_object('assinando', true, 'situacao_antes', $2::text)
                       where id = $1""", dados["_id_acao"], contrato["situacao"])
            # Na retomada o contrato já está 'assinado': o alerta de versão substituída ou cancelada vem do que era antes.
            # Ainda não assinado (a queda foi antes de marcar): vale a de agora, que pode ter mudado nesse meio tempo.
            situacao_antes = contrato["situacao"]
            if situacao_antes == "assinado":
                situacao_antes = dados.get("situacao_antes") or "assinado"
            primeira = await servico.marcar_assinado(
                self._pool, id_contrato=str(contrato["id"]), lead_assinou_em=quem.assinou_em if quem else None,
                concluido=documento.status == "signed",
                arquivo=documento.arquivo_assinado if str(documento.arquivo_assinado or "").startswith("http") else None,
                signatarios=[{"nome": a.nome, "status": a.status, "assinou_em": a.assinou_em, "lead": a is quem}
                             for a in documento.assinantes]) or retomando
            a_rogo = self._caso_do_contrato(contrato) == "a_rogo"
            if not primeira:
                if a_rogo and documento.status == "signed" and config.get("guardar_pdf", True) and not _pdf_guardado(contrato["arquivo_assinado"]):
                    # A última testemunha pode assinar dias depois de quem assinou a rogo, quando a espera do PDF já acabou.
                    await self._enfileirar(contexto, "guardar_pdf_assinado", f"{contrato['id']}:pdf:todos_assinaram",
                                           {"id_contrato": str(contrato["id"])})
                if verificacao:
                    await self._mensagem_ao_lead(contexto, lead, f"{base}:ja:{dados['_id_acao']}", cdados.texto(config, "ja_assinado"))
                return {"resultado": "ja_estava_assinado", **para_ia}
            # Fluxo CONTRATO ASSINADO (n8n B5-B13), efeitos uma vez: lembretes e follow-ups cancelados, etapa
            # "contrato assinado" (IA encerrada no lead), mensagem ao lead, transferência, card/etiquetas pelas
            # automações, PDF, resumo pela IA, nota "📄 Contrato Assinado!" e o aviso à equipe (que espera o resumo).
            await servico.cancelar_lembretes(self._pool, str(lead["id"]))
            await servico.cancelar_followups(self._pool, str(lead["id"]))
            if await servico.mover_lead_para_etapa(self._pool, str(lead["id"]), "contrato_assinado",
                                                   estado="encerrado", motivo_estado="contrato_assinado") \
                    and lead.get("etapa") != "contrato_assinado":
                await self._etapa_trocada(contexto, lead, "contrato_assinado", "contrato assinado")
            midia = await self._midia_pos_assinatura_do_roteiro(
                contexto["id_escritorio"], lead, (config.get("midia_pos_assinatura") or {}).get("url"))
            midia = await self._midia_sem_auxilio_doenca(config, lead) or midia
            if midia:
                await self._enfileirar(contexto, "enviar_mensagem", f"{base}:video", {"url_arquivo": midia})
            await self._enfileirar(contexto, "enviar_mensagem", f"{base}:confirmacao",
                                   {"texto": self._texto_pos_assinatura(config, lead)},
                                   minutos=self._espera_da_midia(midia))
            segunda = str((config.get("midia_depois_da_confirmacao") or {}).get("url") or "").strip()
            if segunda:                                  # Veronica Meira, 23/12: vídeo, texto e, por último, o áudio dela
                await self._enfileirar(contexto, "enviar_mensagem", f"{base}:segunda_midia", {"url_arquivo": segunda},
                                       minutos=self._espera_da_midia(midia) + 0.15)
            config_contrato = (lead.get("config_agente") or {}).get("contrato")
            id_equipe = (config_contrato if isinstance(config_contrato, dict) else {}).get("id_equipe_assinado") \
                or config.get("id_equipe_assinado")
            if id_equipe and lead.get("id_sessao_helena"):
                await self._enfileirar(contexto, "transferir", f"{base}:transferir",
                                       {"id_equipe": str(id_equipe), "esperar_reabrir": True})
            avisos_nota = []
            if verificacao:
                avisos_nota.append("✔️ Assinatura confirmada pela verificação na ZapSign (o lead disse que assinou).")
            if dados.get("achado_por"):
                avisos_nota.append(f"⚠️ O documento assinado não tinha o id do nosso contrato: foi ligado a este lead pelo "
                                   f"{dados['achado_por']} do signatário. Confira na ZapSign.")
            if situacao_antes == "substituido":
                avisos_nota.append(f"⚠️ Atenção: o lead assinou a versão {contrato['versao']}, que já tinha sido substituída por uma mais nova. Confira qual versão vale.")
            if situacao_antes == "cancelado":
                avisos_nota.append("⚠️ Atenção: este contrato constava como cancelado no sistema. Confira na ZapSign.")
            if (do_contrato := self._caso_do_contrato(contrato)) and (
                    agora_e := escolha.escolher(await self._fatos_do_lead(lead["id"]))).caso not in ("", do_contrato):
                avisos_nota.append(f"⚠️ O contrato assinado é o de {escolha.NOMES[do_contrato]}, mas pelo que o lead contou "
                                   f"({agora_e.motivo}) ele não é o certo. Confira antes de dar andamento.")
            if a_rogo and (faltam := [a.nome for a in documento.assinantes if a is not quem and a.status != "signed"]):
                avisos_nota.append("✍️ Contrato a rogo: ainda falta a assinatura de " + " e ".join(faltam) + ".")
            if config.get("guardar_pdf", True):
                # O signed_file vence em 60 min: o PDF vai para o nosso armazenamento (link permanente no contrato).
                await self._enfileirar(contexto, "guardar_pdf_assinado", f"{contrato['id']}:pdf:1", {"id_contrato": str(contrato["id"])})
            caso = await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
            ajustes = cresumo.configuracao(lead.get("config_agente"), config, caso)
            # Resumo do contrato é do plano Ouro para cima (dono, 11/12): abaixo, a nota e o aviso saem sem ele.
            resumir = ajustes["ativo"] and self._modelo is not None                 and await cobranca.libera_no_plano(self._pool, contexto["id_escritorio"], cobranca.PLANO_OURO)
            # Resumo no aviso "contrato assinado": o aviso espera o resumo (que dispara no fim, com ou sem resumo).
            # Card, etiquetas e o resto das automações não esperam.
            aviso_depois = resumir and ajustes["no_aviso"]
            await self._disparar(contexto, lead, ["contrato_assinado", "etapa:contrato_assinado"], f"assinado-{contrato['id']}",
                                 so_avisos=False if aviso_depois else None)
            # Ficha cadastral embaixo do resumo, na mesma nota (dono, 27/12): em todas as contas, com ou sem o resumo do Ouro.
            chave_ficha = f"{base}:ficha" if cficha.ligada(lead.get("config_agente"), config) else None
            if resumir:
                await self._enfileirar(contexto, "resumir_contrato", f"{base}:resumo",
                                       {"id_contrato": str(contrato["id"]), "aviso_depois": aviso_depois, "chave_ficha": chave_ficha,
                                        "chave_nota": f"{base}:nota", "avisos_nota": avisos_nota, "caso": caso})
            else:
                await self._nota_do_assinado(contexto, lead, str(contrato["id"]), f"{base}:nota", chave_ficha,
                                             cresumo.nota(None, caso, avisos_nota))
            await self._registrar_evento(contexto, "contrato_assinado", "info", "lead",
                                         f"Contrato assinado (versão {contrato['versao']})"
                                         + (", confirmado pela verificação." if verificacao else "."))
            return {"resultado": "assinado", "versao": contrato["versao"], **para_ia}
        if situacao in ("cancelado", "excluido", "expirado"):
            resultado = await self._contrato_encerrado(
                contexto, lead, contrato, leitura, config,
                chave_lead=f"{base}:encerrado:{dados['_id_acao']}" if verificacao else None)
            return {**resultado, **para_ia}
        if situacao == "so_o_escritorio_assinou":
            await self._nota_unica(contexto, lead, f"{base}:so_escritorio", "O escritório assinou o contrato. A assinatura do lead ainda está pendente.")
        elif situacao == "nao_reconhecido":
            await self._nota_unica(contexto, lead, f"{base}:nao_reconhecido",
                                   "⚠️ Houve uma assinatura neste contrato, mas não foi possível identificar se quem assinou foi o lead. Confira na ZapSign.")
            await self._registrar_evento(contexto, "assinatura_nao_reconhecida", "aviso", "lawchat", "Assinatura não reconhecida na ZapSign.")
        if verificacao:
            link = contrato.get("link") or documento.link_de(contrato.get("id_assinante_externo"))
            chave_texto = "travou" if leitura.abertura == "abriu_sem_assinar" else "pendente"
            await self._mensagem_ao_lead(contexto, lead, f"{base}:pendente:{dados['_id_acao']}",
                                         cdados.texto(config, chave_texto, link=link))
            await self._nota_da_consulta(contexto, lead, f"{base}:consulta:{dados['_id_acao']}", leitura,
                                         "Ele disse que já tinha assinado.", "A IA mandou o link de novo e ofereceu ajuda.")
            if chave_texto == "travou":
                await self._dificuldade_na_assinatura(contexto, lead, contrato)
        return {"resultado": situacao, "abertura": leitura.abertura, **para_ia}

    async def _cancelar_contrato(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Cancela na ZapSign uma versão já substituída (POST /refuse/), para o link velho não ser mais assinável.
        Relê antes: se o lead assinou essa versão, não cancela (a verificação decide e avisa a equipe)."""
        contrato = await self._pool.fetchrow("select * from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
                                             dados["id_contrato"], contexto["id_escritorio"])
        if not contrato or contrato["situacao"] != "substituido":
            return {"cancelado": False, "motivo": f"contrato {contrato['situacao'] if contrato else 'inexistente'}"}
        zapsign, _ = await self._assinador(contexto, contrato["provedor"])
        if zapsign is None:
            raise ErroDeCadastro(f"escritório sem chave da {assinador.nome(contrato['provedor'])}")
        lead = await self._lead_completo(str(contrato["id_lead"]), contexto["id_escritorio"])
        _, _, leitura = await self._ler_documento(zapsign, dict(contrato), lead)
        if leitura.situacao == "assinado":
            await self._enfileirar(contexto, "verificar_assinatura", f"zapsign:{contrato['id_documento_externo']}:antiga-assinada",
                                   {"token_documento": contrato["id_documento_externo"], "origem": "zapsign"})
            return {"cancelado": False, "motivo": "o lead assinou esta versão"}
        if leitura.situacao in ("cancelado", "excluido", "expirado"):
            return {"cancelado": False, "motivo": f"já estava {leitura.situacao}"}
        try:
            await zapsign.cancelar(contrato["id_documento_externo"], dados.get("motivo") or "Substituído por uma versão mais nova")
        except ErroZapSign as erro:
            if erro.motivo == "nao_encontrado":
                return {"cancelado": False, "motivo": "a ZapSign não deixou cancelar (já assinado, já cancelado ou inexistente)"}
            raise
        await self._pool.execute("update agentesia_contratos set causa_erro = 'cancelado_na_zapsign' where id = $1",
                                 contrato["id"])
        return {"cancelado": True, "versao": contrato["versao"]}

    async def _guardar_pdf_assinado(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Baixa o PDF assinado (o signed_file da ZapSign vence em 60 min) e guarda no bucket de mídia (modo supabase ou
        local); o link permanente vai para agentesia_contratos.arquivo_assinado. Espera o documento concluir (todos
        assinarem): tenta de novo a cada 6 h, até 8 vezes."""
        import secrets

        from app import armazenamento
        from app.contrato import servico

        contrato = await self._pool.fetchrow("select * from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
                                             dados["id_contrato"], contexto["id_escritorio"])
        if not contrato or contrato["situacao"] != "assinado" or not contrato["id_documento_externo"]:
            return {"pdf": "sem_contrato_assinado"}
        if _pdf_guardado(contrato["arquivo_assinado"]):
            return {"pdf": "ja_guardado"}
        zapsign, _ = await self._assinador(contexto, contrato["provedor"])
        if zapsign is None:
            raise ErroDeCadastro(f"escritório sem chave da {assinador.nome(contrato['provedor'])}")
        documento = await zapsign.documento(contrato["id_documento_externo"])
        tentativa = int(dados.get("tentativa") or 1)
        if documento.status != "signed" or not documento.arquivo_assinado:
            if tentativa < 8:
                await self._enfileirar(contexto, "guardar_pdf_assinado", f"{contrato['id']}:pdf:{tentativa + 1}",
                                       {"id_contrato": str(contrato["id"]), "tentativa": tentativa + 1}, minutos=360)
            return {"pdf": "aguardando_conclusao", "tentativa": tentativa}
        bruto = await zapsign.baixar(documento.arquivo_assinado)
        if not bruto.startswith(b"%PDF"):
            raise ErroZapSign("fora_do_ar", "o arquivo baixado da ZapSign não é um PDF")
        caminho = f"contratos/{contexto['id_escritorio']}/{contrato['id']}-{secrets.token_hex(8)}.pdf"
        url = await armazenamento.do_ambiente().enviar(caminho, bruto, "application/pdf")
        await servico.guardar_arquivo(self._pool, id_contrato=str(contrato["id"]), url=url)
        return {"pdf": "guardado", "url": url, "bytes": len(bruto)}

    async def _midia_pos_assinatura_do_roteiro(self, id_escritorio: str, lead: dict[str, Any],
                                               url_da_zapsign: str | None = None) -> str | None:
        """Mídia que vai ao lead quando o contrato é assinado. A escolhida na ZapSign (config.midia_pos_assinatura) vale,
        salvo quando ela é o link que o próprio roteiro gravou lá (gravar a parte "contrato_assinado" ou usar a voz pronta
        preenche a ZapSign): aí vai a de hoje da parte (a LawChat corrigiu o áudio da voz: vale o novo). Sem nada na
        ZapSign: a de hoje da parte geral "contrato_assinado" do produto do agente (gravação própria > áudio atual da voz
        pronta > nada), pela regra do motor (app/gestao/midias_do_roteiro.py). Erro na leitura: fica a da ZapSign (ou
        nenhuma) e a confirmação segue do mesmo jeito."""
        from app.gestao import midias_do_roteiro

        url_da_zapsign = str(url_da_zapsign or "").strip() or None
        config_agente = lead.get("config_agente")
        if isinstance(config_agente, str):
            try:
                config_agente = json.loads(config_agente or "{}")
            except ValueError:
                config_agente = {}
        id_produto = midias_do_roteiro.id_produto_do_config(config_agente)
        if not id_produto:
            return url_da_zapsign
        try:
            midia = await midias_do_roteiro.midia_da_parte_geral(self._pool, id_escritorio, id_produto,
                                                                 midias_do_roteiro.CHAVE_POS_ASSINATURA)
        except Exception:                                # noqa: BLE001 - a mídia é extra; a confirmação segue
            log.warning("falha ao ler a mídia pós-assinatura do roteiro", exc_info=True)
            return url_da_zapsign
        if url_da_zapsign and (not midia or url_da_zapsign not in (midia.get("url"), midia.get("url_biblioteca"))):
            # Link que veio do próprio roteiro (uma gravação ou um áudio de voz pronta): vale a mídia de hoje da parte,
            # mesmo que seja nenhuma (não se mistura voz: no modo "gravar" sem gravação, nada da IA; nos áudios
            # prontos, nada da voz do escritório). Outro link é escolha do escritório na ZapSign: fica.
            try:
                do_roteiro = await midias_do_roteiro.link_do_roteiro(self._pool, id_escritorio, url_da_zapsign)
            except Exception:                            # noqa: BLE001 - na dúvida, a escolha da ZapSign fica
                do_roteiro = False
            if not do_roteiro:
                return url_da_zapsign
        if not midia or not midia.get("url"):
            return None
        return str(midia["url"])

    async def _midia_sem_auxilio_doenca(self, config: dict[str, Any], lead: dict[str, Any]) -> str | None:
        """Vídeo pós-assinatura de quem NÃO recebeu auxílio-doença (config.midia_pos_assinatura_sem_auxilio_doenca), que não
        tem laudo nem carta de concessão para mandar (pedido da Kamilla Lacerda, 27/11). Só com o "não" na ficha: sem
        resposta ou com erro na leitura, vai a mídia de sempre. Escritório sem esse vídeo: nada muda."""
        url = str(((config or {}).get("midia_pos_assinatura_sem_auxilio_doenca") or {}).get("url") or "").strip()
        if not url:
            return None
        try:
            fatos = await self._fatos_do_lead(lead["id"])
        except Exception:                                # noqa: BLE001 - a mídia é extra; a confirmação segue
            log.warning("falha ao ler a ficha para o vídeo pós-assinatura", exc_info=True)
            return None
        return url if str(fatos.get("auxilio_doenca") or "") == "nao" else None

    @staticmethod
    def _espera_da_midia(url: str | None) -> float:
        """Minutos entre a mídia pós-assinatura e o texto. Vídeo leva uns 10 s para chegar ao WhatsApp: com 2 ou 3 s de
        folga o texto chegava antes (13 de 15 contratos da Kamilla no n8n, conferido em 22/12)."""
        if not url:
            return 0
        return 0.5 if str(url).split("?")[0].lower().endswith((".mp4", ".mov", ".webm")) else 0.05

    def _texto_pos_assinatura(self, config: dict[str, Any], lead: dict[str, Any]) -> str:
        """Mensagem ao lead quando o contrato é assinado: a do escritório (Integrações > ZapSign > mensagens), senão a
        frase de entrada (mensagem_troca) do papel "contrato assinado" do agente, senão a padrão."""
        from app.contrato import dados as cdados

        if ((config or {}).get("mensagens") or {}).get("pos_assinatura"):
            return cdados.texto(config, "pos_assinatura")
        papeis = ((lead.get("config_agente") or {}).get("catalogo") or {}).get("papeis") or {}
        cfg = papeis.get("contrato_assinado") if isinstance(papeis, dict) else None
        frase = str((cfg or {}).get("mensagem_troca") or "").strip() if isinstance(cfg, dict) else ""
        if frase and "[[" in frase.replace("\\[", "["):
            # Áudios dinâmicos (migração 021): a frase guarda o marcador; aqui ela vai só como texto (a mídia vai antes,
            # pela parte "contrato_assinado"): o marcador sai e o lead nunca vê "[[audio:...]]".
            from app.cerebro import catalogo
            frase = catalogo.sem_marcadores_de_midia(frase).strip()
        if frase and "{{" in frase:
            try:
                from app.cerebro import catalogo
                frase = catalogo.preencher_variaveis(frase, {"nome": str(lead.get("nome") or "").split(" ")[0]})[0].strip()
            except Exception:                            # variável que não dá para trocar: fica a padrão
                frase = ""
        return frase if frase and "{{" not in frase else cdados.texto(config, "pos_assinatura")

    async def _ja_assinei_sem_documento(self, contexto: dict[str, Any]) -> dict[str, Any]:
        """"Já assinei" sem documento nosso para conferir (contrato feito fora da IA): como o n8n, desliga a IA do lead
        (pelo controle da IA, sem etiqueta nem nota desde 18/12) e pede para a equipe conferir na ZapSign."""
        from app import ia_controle
        from app.contrato import dados as cdados

        lead = await self._lead_completo(contexto["lead"]["id"])
        _, config = await self._assinador(contexto)
        await ia_controle.mudar_ia(self._pool, contexto["id_escritorio"], ligar=False,
                                 origem="porque o lead disse que assinou e não há contrato da IA para conferir",
                                 id_lead=str(lead["id"]))
        base = f"{lead['id']}:ja_assinei_sem_contrato"
        await self._nota_unica(contexto, lead, f"{base}:nota",
                               "Lead disse que assinou o contrato, por favor verifique dentro do ZapSign se o contrato dele está assinado")
        await self._mensagem_ao_lead(contexto, lead, f"{base}:lead", cdados.texto(config, "conferir"))
        await self._registrar_evento(contexto, "ja_assinei_sem_contrato", "aviso", "cliente",
                                     "O lead disse que assinou, mas não há contrato gerado pela IA para conferir. A IA foi desligada nesse lead.")
        return {"resultado": "sem_contrato", "ia": "desligada"}

    async def _resumir_contrato(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Resumo do caso quando o contrato é assinado (uma vez por contrato): lê a conversa (até 300 mensagens), pede o
        resumo à IA com o prompt do agente (ou do escritório, ou o de fábrica), conta os tokens (agentesia_chamadas_ia,
        papel contrato_resumo) e guarda no contrato. No fim, com ou sem resumo: a nota "📄 Contrato Assinado!" no
        atendimento e, com 'aviso_depois', o aviso à equipe. A IA tenta de novo uma vez; depois segue sem resumo
        (nunca trava o contrato assinado)."""
        try:
            resultado = await self._fazer_resumo(contexto, dados)
        except ErroHelenaApi:
            raise                                          # nova tentativa da IA: a nota e o aviso esperam
        except Exception as erro:                          # erro inesperado: segue sem resumo
            log.exception("falha no resumo do contrato assinado")
            resultado = {"resumo": "erro", "motivo": str(erro)[:200]}
            await self._registrar_evento(contexto, "resumo_contrato_falhou", "aviso", "lawchat",
                                         "O resumo do contrato assinado não foi feito (erro interno). O resto da assinatura seguiu normal.")
        await self._depois_do_resumo(contexto, dados)
        return resultado

    async def _depois_do_resumo(self, contexto: dict[str, Any], dados: dict[str, Any]) -> None:
        from app.contrato import resumo as cresumo

        if not contexto.get("lead"):
            return
        try:
            lead = await self._lead_completo(contexto["lead"]["id"])
            resumo = await self._pool.fetchval(
                "select resumo from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
                dados["id_contrato"], contexto["id_escritorio"])
            if dados.get("chave_nota"):
                caso = dados.get("caso") or await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
                await self._nota_do_assinado(contexto, lead, dados["id_contrato"], dados["chave_nota"], dados.get("chave_ficha"),
                                             cresumo.nota(resumo, caso, dados.get("avisos_nota")))
            if dados.get("aviso_depois"):
                await self._disparar(contexto, lead, ["contrato_assinado", "etapa:contrato_assinado"],
                                     f"assinado-{dados['id_contrato']}", so_avisos=True)
            elif dados.get("disparar_depois"):           # ação enfileirada antes desta versão: todas as automações
                await self._disparar(contexto, lead, ["contrato_assinado", "etapa:contrato_assinado"],
                                     f"assinado-{dados['id_contrato']}")
        except Exception:
            log.exception("falha na nota/aviso do contrato assinado depois do resumo")

    async def _nota_do_assinado(self, contexto: dict[str, Any], lead: dict[str, Any], id_contrato: str, chave_nota: str,
                                chave_ficha: str | None, texto: str) -> None:
        """A nota "📄 Contrato Assinado!" (já pronta em `texto`): direto para a fila ou, com a ficha ligada, pela ação
        ficha_contrato, que a manda com a ficha embaixo (ou sozinha, se a ficha não sair)."""
        if not chave_ficha or self._modelo is None or not lead.get("id_sessao_helena"):
            await self._nota_unica(contexto, lead, chave_nota, texto)
            return
        await self._enfileirar(contexto, "ficha_contrato", chave_ficha, {
            "id_contrato": id_contrato, "chave_nota": chave_nota, "nota": assinador.falar(texto, contexto.get("assinador"))})

    async def _ficha_contrato(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Ficha cadastral do contrato assinado (dono, 27/12), com o modelo cadastrado no app de resumo (app/contrato/ficha.py).
        Sai uma vez por contrato, embaixo do resumo, na mesma nota. Falhou: a nota de hoje sai sozinha na hora e a ficha é
        tentada de novo depois ('so_ficha'), numa nota dela. O log e o resultado da ação só têm contagem, nunca o dado."""
        from app.contrato import ficha as cficha

        lead, so_ficha = contexto["lead"], bool(dados.get("so_ficha"))
        try:
            feita = await asyncio.wait_for(self._fazer_ficha(contexto, dados), cficha.PRAZO_S)
        except Exception as erro:
            motivo = str(erro)[:120] if isinstance(erro, ErroHelenaApi) else type(erro).__name__      # sem o texto do erro: pode ter dado do cliente
            if so_ficha:                                       # as tentativas da fila (1, 5, 30 e 120 min); no fim vira evento
                raise ErroHelenaApi("indisponivel", f"a ficha cadastral não saiu ({motivo})") from None
            log.warning("ficha do contrato %s não saiu agora (%s): a nota vai sem ela", dados.get("id_contrato"), motivo)
            await self._nota_unica(contexto, lead, dados["chave_nota"], dados["nota"])
            await self._enfileirar(contexto, "ficha_contrato", f"{dados['chave_nota']}:ficha_depois",
                                   {"id_contrato": dados["id_contrato"], "chave_nota": f"{dados['chave_nota']}:so_ficha", "so_ficha": True},
                                   minutos=cficha.DE_NOVO_EM_MIN)
            return {"ficha": "falhou", "motivo": motivo, "de_novo": True}
        texto = feita.pop("texto", None)
        if texto:
            texto = texto if so_ficha else f"{dados['nota']}\n\n{cficha.SEPARADOR}\n\n{texto}"
            await self._enfileirar(contexto, "nota", dados["chave_nota"], {"texto": texto, "inteira": True})
        elif not so_ficha:                                     # produto sem ficha, conta sem saldo...: a nota sai como sempre
            await self._nota_unica(contexto, lead, dados["chave_nota"], dados["nota"])
        return feita

    async def _fazer_ficha(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """{ficha, texto, contagens} ou {ficha: motivo} quando não é para fazer. A IA que falha sobe como ErroHelenaApi."""
        import time

        from app.contrato import ficha as cficha
        from app.modelo import ErroModelo

        inicio = time.monotonic()
        contrato = await self._pool.fetchrow(
            """select id_lead, dados, coalesce(lead_assinou_em, assinado_em) as assinado_em from agentesia_contratos
               where id = $1::uuid and id_escritorio = $2::uuid""", dados["id_contrato"], contexto["id_escritorio"])
        if not contrato or self._modelo is None:
            return {"ficha": "sem_contrato" if not contrato else "sem_modelo_configurado"}
        lead = await self._lead_completo(str(contrato["id_lead"]), contexto["id_escritorio"])
        config_agente = lead.get("config_agente") or {}
        caso = await self._nome_do_caso(lead.get("produto"), config_agente)
        modelo = await cficha.modelo_do_produto(self._pool, lead.get("produto"), config_agente, caso)
        if not modelo:
            nomes = cficha.nomes_do_produto(lead.get("produto"), config_agente, caso)
            if familia := cficha.familia(next((n for n in nomes if cficha.familia(n)), None)):      # tinha ficha: apagaram do app de resumo
                await self._registrar_evento(contexto, "ficha_contrato_sem_modelo", "aviso", "lawchat",
                                             f"A ficha cadastral deste produto ({familia}) não está mais no app de resumo: a nota do contrato "
                                             "assinado sai só com o resumo.")
            return {"ficha": "produto_sem_ficha"}
        if await cobranca.bloqueado(self._pool, contexto["id_escritorio"]):
            return {"ficha": cobranca.MOTIVO}
        ficha = cficha.ler_modelo(modelo["nome"], modelo["prompt"])
        if len(ficha.campos) < cficha.MINIMO_DE_CAMPOS:             # tentar de novo não resolve: é o texto do modelo
            await self._registrar_evento(contexto, "ficha_contrato_modelo_ilegivel", "aviso", "lawchat",
                                         f"O modelo \"{modelo['nome']}\" do app de resumo está sem os campos no formato \"Rótulo: (orientação)\": a "
                                         "nota do contrato assinado sai só com o resumo.")
            return {"ficha": "modelo_ilegivel", "modelo_da_ficha": str(modelo["id"])}
        mensagens = [dict(m) for m in reversed(await self._pool.fetch(
            """select autor, tipo, coalesce(nullif(btrim(texto_extraido), ''), texto) as texto, enviada_em from agentesia_mensagens
               where id_lead = $1 and coalesce(nullif(btrim(texto_extraido), ''), texto) is not null
               order by enviada_em desc limit $2""", lead["id"], cficha.MENSAGENS))]
        if not any(m["autor"] == "ia" for m in mensagens):         # lead migrado: a conversa com a IA ficou na plataforma
            mensagens = [{**m, "texto": m.get("texto_extraido") or m.get("texto")}
                         for m in await self._conversa_da_helena(contexto, lead)] or mensagens
        dados_contrato = contrato["dados"] if isinstance(contrato["dados"], dict) else json.loads(contrato["dados"] or "{}")
        material = await asyncio.to_thread(cficha.Material, dados_contrato, mensagens, whatsapp=lead.get("telefone_normalizado"),
                                           assinado_em=contrato["assinado_em"], fatos=await self._fatos_do_lead(lead["id"]))
        atendente = await self._pool.fetchval("select nome from agentesia_agentes where id = $1", lead.get("id_agente"))
        esforco = "low" if dados.get("so_ficha") else cficha.ESFORCO     # a de depois é mais leve: a 1ª pode ter falhado por demorar
        chamadas: list[Any] = []

        async def ler(conteudo: str, validar: Any) -> dict[str, Any]:
            falhou = None
            try:
                resultado = await self._modelo.gerar(papel=cficha.PAPEL_IA, sistema=cficha.sistema(ficha), conteudo=conteudo,
                                                     esquema=cficha.ESQUEMA, modelo=cficha.MODELO_IA, esforco=esforco,
                                                     validar=validar, max_tokens=cficha.MAX_TOKENS)
                novas = resultado.chamadas
            except ErroModelo as erro:
                falhou, novas = erro.motivo, getattr(erro, "chamadas", None) or []
            chamadas.extend(novas)                                 # o gasto fica na conta, com ou sem ficha
            await cobranca.gravar_chamadas(self._pool, id_escritorio=contexto["id_escritorio"], chamadas=novas,
                                           id_lead=str(lead["id"]), id_agente=str(lead["id_agente"]) if lead.get("id_agente") else None,
                                           codigo_etapa="contrato_assinado")
            if falhou:
                raise ErroHelenaApi("indisponivel", f"IA da ficha: {falhou}")
            return resultado.dados

        async def pedir(conteudo: str, validar: Any) -> dict[str, Any]:
            """Passou do prazo: quem espera desiste, mas a leitura já paga termina e o gasto dela entra na conta."""
            leitura = asyncio.create_task(ler(conteudo, validar))
            self._leituras.add(leitura)
            leitura.add_done_callback(lambda t: (self._leituras.discard(t), t.cancelled() or t.exception()))
            return await asyncio.shield(leitura)

        async def conferir(lido: dict[str, Any]) -> Any:           # noutra linha: conversa enorme levaria até 1,5 s do laço
            return await asyncio.to_thread(cficha.preencher, ficha, lido, material, atendente=atendente)

        lido = await pedir(material.texto, cficha.validar)
        feita = await conferir(lido)
        resta = cficha.PRAZO_S - (time.monotonic() - inicio) - 10
        if feita.sem_prova and resta > 20:                         # 2ª leitura, só do que veio sem prova; se falhar, vale a 1ª
            recusados = feita.sem_prova
            try:
                de_novo = await asyncio.wait_for(pedir(material.texto + cficha.pedir_prova(ficha, recusados), None), resta)
                feita = await conferir(cficha.juntar(lido, de_novo, recusados, ficha))
            except Exception as erro:
                log.warning("conferência da ficha do contrato %s não saiu: %s", dados.get("id_contrato"), type(erro).__name__)
        return {"ficha": "feita", "texto": feita.texto, "modelo_da_ficha": str(modelo["id"]), "campos": feita.campos,
                "preenchidos": feita.preenchidos, "na_fala": feita.na_fala_do_cliente, "sem_prova": feita.sem_prova,
                "diferencas": feita.diferencas, "tokens_entrada": sum(int(c.tokens_entrada or 0) + int(c.tokens_cache or 0) for c in chamadas),
                "tokens_saida": sum(int(c.tokens_saida or 0) for c in chamadas)}

    async def _fazer_resumo(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        from app.contrato import resumo as cresumo
        from app.modelo import ErroModelo

        contrato = await self._pool.fetchrow(
            "select id, id_lead, resumo from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
            dados["id_contrato"], contexto["id_escritorio"])
        if not contrato or contrato["resumo"]:
            return {"resumo": "ja_existe"}
        if self._modelo is None:
            return {"resumo": "sem_modelo_configurado"}
        if await cobranca.bloqueado(self._pool, contexto["id_escritorio"]):
            return {"resumo": cobranca.MOTIVO}             # sem saldo: segue sem resumo (a nota e o aviso saem)
        lead = await self._lead_completo(str(contrato["id_lead"]), contexto["id_escritorio"])
        caso = dados.get("caso") or await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
        feito = await self._gerar_resumo(contexto, lead, caso, dados.get("_id_acao"))
        if "texto" not in feito:
            return feito
        resumo, tokens = feito["texto"], feito["tokens"]
        gravou = await self._pool.fetchval(
            "update agentesia_contratos set resumo = $2 where id = $1 and resumo is null returning id", contrato["id"], resumo)
        if not gravou:
            return {"resumo": "ja_existe"}
        if not dados.get("chave_nota") and lead.get("id_sessao_helena"):
            # Ação enfileirada antes desta versão (sem a nota única do assinado): a nota do resumo sozinha.
            await self._enfileirar(contexto, "nota", f"{contrato['id']}:resumo:nota", {"texto": cresumo.nota(resumo, caso)})
        if await self._pool.fetchval("select exists(select 1 from agentesia_crm_cards where id_lead = $1)", lead["id"]):
            await self._enfileirar(contexto, "descrever_card", f"{contrato['id']}:resumo:card", {"resumo": resumo})
        return {"resumo": "feito", "caracteres": len(resumo), "prompt": feito["prompt"], "modelo": feito["modelo"], **tokens}

    async def _conversa_da_helena(self, contexto: dict[str, Any], lead: dict[str, Any]) -> list[dict[str, Any]]:
        """A conversa do lead lida da Helena (só leitura), para o resumo do lead migrado. Falha: lista vazia."""
        from app import conversa_helena
        from app.banco.postgres import token_helena
        from app.canal.helena import ClienteHelena

        id_contato = lead.get("id_contato_helena") or await self._pool.fetchval(
            "select id_contato_helena from agentesia_contatos where id = $1::uuid", lead.get("id_contato"))
        if not id_contato:
            return []
        leitor = getattr(self, "_leitor_helena", None)            # os testes põem um falso
        cliente = leitor or ClienteHelena(self._url)
        try:
            token = await token_helena(self._pool, contexto["id_escritorio"])
            if not token:
                return []
            return await conversa_helena.conversa_da_helena(cliente, token, id_contato=str(id_contato),
                                                            id_atendimento=lead.get("id_sessao_helena"))
        except Exception:  # noqa: BLE001
            log.exception("resumo: não leu a conversa da Helena (lead %s)", lead.get("id"))
            return []
        finally:
            if leitor is None:
                await cliente.fechar()

    async def _gerar_resumo(self, contexto: dict[str, Any], lead: dict[str, Any], caso: str | None,
                            id_acao: Any) -> dict[str, Any]:
        """O resumo do caso pela IA, com o prompt do produto (ou o do agente/escritório): {texto, tokens, prompt, modelo}
        ou {resumo: motivo} quando não fez. O custo vai para o consumo da PRÓPRIA conta (agentesia_chamadas_ia)."""
        from app.contrato import resumo as cresumo
        from app.modelo import ErroModelo

        if self._modelo is None:
            return {"resumo": "sem_modelo_configurado"}
        if await cobranca.bloqueado(self._pool, contexto["id_escritorio"]):
            return {"resumo": cobranca.MOTIVO}
        _, config = await self._assinador(contexto)
        ajustes = cresumo.configuracao(lead.get("config_agente"), config, caso)
        if not ajustes["ativo"]:
            return {"resumo": "desligado"}
        if not await cobranca.libera_no_plano(self._pool, contexto["id_escritorio"], cobranca.PLANO_OURO):
            return {"resumo": "plano_sem_resumo"}
        mensagens = await self._pool.fetch(
            """select autor, coalesce(texto_extraido, texto) as texto from agentesia_mensagens
               where id_lead = $1 and coalesce(texto_extraido, texto) is not null order by enviada_em desc limit 300""", lead["id"])
        lista = [dict(m) for m in reversed(mensagens)]
        if not any(m["autor"] == "ia" for m in lista):
            # Lead migrado do n8n (dono, 18/12): a conversa com a IA ficou na Helena, aqui só a equipe e o lead.
            lista = await self._conversa_da_helena(contexto, lead) or lista
        conversa = cresumo.conversa_para_resumo(lista)
        if not conversa:
            return {"resumo": "sem_conversa"}

        async def gravar(chamadas: list[Any]) -> None:   # custo no consumo do escritório, por agente
            await cobranca.gravar_chamadas(self._pool, id_escritorio=contexto["id_escritorio"], chamadas=chamadas,
                                           id_lead=str(lead["id"]), id_agente=str(lead["id_agente"]) if lead.get("id_agente") else None,
                                           codigo_etapa="contrato_assinado")
        try:
            resultado = await self._modelo.gerar(
                papel=cresumo.PAPEL_IA, sistema=ajustes["prompt"], conteudo="Conversa:\n\n" + conversa,
                esquema=cresumo.ESQUEMA_RESUMO,
                modelo=ajustes["modelo"], esforco="low")
        except ErroModelo as erro:
            await gravar(getattr(erro, "chamadas", []) or [])
            tentativas = await self._pool.fetchval("select tentativas from agentesia_acoes where id = $1", id_acao) or 99
            if tentativas < 2:
                raise ErroHelenaApi("indisponivel", f"IA do resumo: {erro.motivo}") from erro
            await self._registrar_evento(contexto, "resumo_contrato_falhou", "aviso", "provedor",
                                         f"O resumo do contrato assinado não foi feito (IA: {erro.motivo}). O resto da assinatura seguiu normal.")
            return {"resumo": "falhou", "motivo": str(erro.motivo)}
        await gravar(resultado.chamadas)
        tokens = {"tokens_entrada": sum(int(getattr(c, "tokens_entrada", 0) or 0) for c in resultado.chamadas),
                  "tokens_saida": sum(int(getattr(c, "tokens_saida", 0) or 0) for c in resultado.chamadas)}
        resumo = cresumo.montar_resumo(resultado.dados)
        if not resumo:
            return {"resumo": "vazio", **tokens}
        return {"texto": resumo, "tokens": tokens, "prompt": ajustes["origem"], "modelo": ajustes["modelo"]}

    async def _aviso_contrato_fechado(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Contrato que conta no Placar mas não passou pela ZapSign do sistema (card em assinado, equipe moveu o card,
        assinatura vista na conversa, conferido "assinou"): faz o resumo do caso pela IA (custo na conta) e põe o aviso
        "contrato assinado" na fila com ele. Sem resumo (sem saldo, plano, IA fora), o aviso sai sem o resumo."""
        lead = await self._lead_completo(contexto["lead"]["id"], contexto["id_escritorio"])
        caso = await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
        try:
            feito = await self._gerar_resumo(contexto, lead, caso, dados.get("_id_acao"))
        except ErroHelenaApi:
            raise                                          # IA fora: nova tentativa (o aviso espera)
        except Exception:
            log.exception("falha no resumo do contrato fechado")
            feito = {"resumo": "erro"}
        await self._enfileirar(contexto, "preparar_aviso", f"{lead['id']}:fechado:aviso",
                               {"evento": "contrato_assinado", **({"resumo": feito["texto"]} if feito.get("texto") else {})})
        return {"resumo": "feito" if feito.get("texto") else feito.get("resumo"), "aviso": "na_fila"}

    async def _resumir_qualificacao(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """11/12 (dono): o lead qualificado entrou no Closer. A IA resume a conversa até ali, focada na qualificação, para
        quem da equipe vai assumir: nota no atendimento e na descrição do card, com "📝 Resumo da conversa" no topo.
        Tokens no consumo do escritório (papel resumo_qualificacao). Uma nova tentativa se a IA falhar; depois desiste
        calada (é ajuda, não trava nada)."""
        from app.contrato import resumo as cresumo
        from app.contrato import resumo_closer
        from app.modelo import ErroModelo

        if not contexto.get("lead"):
            return {"resumo": "sem_lead"}
        if self._modelo is None:
            return {"resumo": "sem_modelo_configurado"}
        if await cobranca.bloqueado(self._pool, contexto["id_escritorio"]):
            return {"resumo": cobranca.MOTIVO}
        lead = await self._lead_completo(str(contexto["lead"]["id"]), contexto["id_escritorio"])
        if not resumo_closer.ligado(lead.get("config_agente")):
            return {"resumo": "desligado"}
        mensagens = await self._pool.fetch(
            """select autor, coalesce(texto_extraido, texto) as texto from agentesia_mensagens
               where id_lead = $1 and coalesce(texto_extraido, texto) is not null order by enviada_em desc limit 300""", lead["id"])
        conversa = cresumo.conversa_para_resumo([dict(m) for m in reversed(mensagens)])
        if not conversa:
            return {"resumo": "sem_conversa"}

        async def gravar(chamadas: list[Any]) -> None:   # custo no consumo do escritório, por agente
            await cobranca.gravar_chamadas(self._pool, id_escritorio=contexto["id_escritorio"], chamadas=chamadas,
                                           id_lead=str(lead["id"]), id_agente=str(lead["id_agente"]) if lead.get("id_agente") else None,
                                           codigo_etapa=lead.get("etapa") or "closer")
        try:
            resultado = await self._modelo.gerar(
                papel=resumo_closer.PAPEL_IA, sistema=resumo_closer.PROMPT, conteudo="Conversa:\n\n" + conversa,
                esquema={"type": "object", "additionalProperties": False, "properties": {"resumo": {"type": "string"}}, "required": ["resumo"]},
                modelo=resumo_closer.MODELO_PADRAO, esforco="low")
        except ErroModelo as erro:
            await gravar(getattr(erro, "chamadas", []) or [])
            tentativas = await self._pool.fetchval("select tentativas from agentesia_acoes where id = $1", dados.get("_id_acao")) or 99
            if tentativas < 2:
                raise ErroHelenaApi("indisponivel", f"IA do resumo da conversa: {erro.motivo}") from erro
            return {"resumo": "falhou", "motivo": str(erro.motivo)}
        await gravar(resultado.chamadas)
        resumo = cresumo.limpar_resumo(resultado.dados.get("resumo"))
        if not resumo:
            return {"resumo": "vazio"}
        caso = await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
        await self._nota_unica(contexto, lead, f"{lead['id']}:{resumo_closer.CHAVE}:nota", resumo_closer.nota(resumo, caso))
        if await self._pool.fetchval("select exists(select 1 from agentesia_crm_cards where id_lead = $1)", lead["id"]):
            await self._enfileirar(contexto, "descrever_card", f"{lead['id']}:{resumo_closer.CHAVE}:card",
                                   {"resumo": resumo, "titulo": resumo_closer.TITULO})
        return {"resumo": "feito", "caracteres": len(resumo)}

    async def _conferir_desqualificacao(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Dono, 19/12 (app/conferencia_desq.py): relê o lead que a IA desqualificou; se parece ter direito, avisa o dono no
        WhatsApp. Não muda o lead nem fala com ele. Voltou a outra etapa ou foi para a equipe: nada a conferir."""
        from app import central_avisos, conferencia_desq
        from app.cerebro import catalogo
        from app.modelo import ErroModelo
        from app.notificacoes import formatar_telefone

        if self._modelo is None or not contexto.get("lead"):
            return {"conferencia": "sem_modelo_ou_lead"}
        lead = await self._lead_completo(str(contexto["lead"]["id"]), contexto["id_escritorio"])
        if "desqualific" not in str(lead.get("etapa") or ""):
            return {"conferencia": "ja_saiu_do_desqualificado"}
        linhas = await self._pool.fetch(
            """select autor, coalesce(texto_extraido, texto) as texto from agentesia_mensagens
               where id_lead = $1 and coalesce(texto_extraido, texto) is not null order by enviada_em desc limit 200""", lead["id"])
        mensagens = [dict(m) for m in reversed(linhas)]
        if not any(m["autor"] == "lead" for m in mensagens):
            return {"conferencia": "sem_conversa"}
        caso = await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
        regra = catalogo.triagem_bpc(lead.get("config_agente"))              # a triagem própria do escritório vale mais que a régua
        da_casa = regra.para_quem_confere(await self._fatos_do_lead(lead["id"])) if regra else ""
        try:
            resultado = await self._modelo.gerar(
                papel=conferencia_desq.PAPEL_IA, sistema=conferencia_desq.SISTEMA, esquema=conferencia_desq.ESQUEMA,
                conteudo=conferencia_desq.conteudo(caso, mensagens, da_casa), modelo=conferencia_desq.modelo(), esforco="medium")
        except ErroModelo as erro:
            tentativas = await self._pool.fetchval("select tentativas from agentesia_acoes where id = $1", dados.get("_id_acao")) or 99
            if tentativas < 3:
                raise ErroHelenaApi("indisponivel", f"IA da conferência do desqualificado: {erro.motivo}") from erro
            return {"conferencia": "falhou", "motivo": str(erro.motivo)}
        v = resultado.dados
        veredito = str(v.get("veredito") or "duvida")
        detalhe = {"veredito": veredito, "motivo_usado": str(v.get("motivo_usado") or "")[:200], "prova": str(v.get("prova") or "")[:300],
                   "explicacao": str(v.get("explicacao") or "")[:500], "modelo": conferencia_desq.modelo(),
                   "custo_usd": round(sum(float(c.custo_usd or 0) for c in resultado.chamadas), 5)}
        errada = veredito == "errada"
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3, $4, 'lawchat', $5, $6::jsonb)""",
            contexto["id_escritorio"], str(lead["id"]),
            conferencia_desq.EVENTO_ERRADA if errada else conferencia_desq.EVENTO_CERTA, "aviso" if errada else "info",
            ("Desqualificado que parece ter direito: " if errada else "Desqualificação conferida: ") + detalhe["explicacao"][:300],
            json.dumps(detalhe, ensure_ascii=False))
        if errada:
            escritorio = await self._pool.fetchval("select nome from agentesia_escritorios where id = $1::uuid", contexto["id_escritorio"])
            texto = conferencia_desq.aviso(escritorio=str(escritorio or ""), nome=str(lead.get("nome") or ""), veredito=detalhe,
                                           telefone=formatar_telefone(lead["telefone_normalizado"]) if lead.get("telefone_normalizado") else "")
            for numero in central_avisos.numeros_do_dono():
                await self._enfileirar(contexto, "alertar_dono", f"{dados.get('_id_acao')}:desq:{numero}", {"para": numero, "texto": texto})
        return {"conferencia": veredito}

    async def _fatos_do_lead(self, id_lead: Any, ate: Any = None) -> dict[str, Any]:
        """Os fatos do lead valendo na hora `ate` (a da troca), ou os de agora."""
        linhas = await self._pool.fetch(
            """select distinct on (chave) chave, valor from agentesia_lead_fatos where id_lead = $1
                 and ($2::timestamptz is null or (criado_em <= $2::timestamptz + interval '1 minute'
                      and (substituido_em is null or substituido_em > $2::timestamptz)))
                 and ($2::timestamptz is not null or substituido_em is null) order by chave, criado_em desc""", id_lead, ate)
        return {r["chave"]: json.loads(r["valor"]) if isinstance(r["valor"], str) else r["valor"] for r in linhas}

    async def _supervisionar_troca(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Supervisor em silêncio (app/supervisor.py, dono 20/12): julga a troca que a IA acabou de fazer e grava o veredito
        para o Placar. Não muda o lead nem fala com ele."""
        from app import supervisor
        from app.modelo import ErroModelo

        if self._modelo is None or not contexto.get("lead"):
            return {"supervisor": "sem_modelo_ou_lead"}
        de, para = str(dados.get("de") or ""), str(dados.get("para") or "")
        lead = await self._lead_completo(str(contexto["lead"]["id"]), contexto["id_escritorio"])
        criada = await self._pool.fetchval("select criado_em from agentesia_acoes where id = $1", dados.get("_id_acao"))
        # Só a conversa até a troca: o que o lead disse depois não estava na mão da IA quando ela decidiu.
        linhas = await self._pool.fetch(
            """select autor, coalesce(texto_extraido, texto) as texto from agentesia_mensagens
               where id_lead = $1 and coalesce(texto_extraido, texto) is not null
                 and ($2::timestamptz is null or coalesce(enviada_em, registrada_em) <= $2::timestamptz + interval '2 minutes')
               order by coalesce(enviada_em, registrada_em) desc limit 200""", lead["id"], criada)
        mensagens = [dict(m) for m in reversed(linhas)]
        if not any(m["autor"] == "lead" for m in mensagens):
            return {"supervisor": "sem_conversa"}
        roteiro = await self._pool.fetchval(
            "select instrucao from agentesia_agente_etapas where id_agente = $1 and codigo = $2", lead.get("id_agente"), de)
        caso = await self._nome_do_caso(lead.get("produto"), lead.get("config_agente"))
        try:
            resultado = await self._modelo.gerar(
                papel=supervisor.PAPEL_IA, sistema=supervisor.SISTEMA, esquema=supervisor.ESQUEMA, modelo=supervisor.modelo(),
                esforco="medium", conteudo=supervisor.conteudo(caso=caso, de=de, para=para, roteiro=roteiro, mensagens=mensagens,
                                                             regras=supervisor.regras_da_troca(
                                                                 lead.get("config_agente"), await self._fatos_do_lead(lead["id"], criada))))
        except ErroModelo as erro:
            tentativas = await self._pool.fetchval("select tentativas from agentesia_acoes where id = $1", dados.get("_id_acao")) or 99
            if tentativas < 3:
                raise ErroHelenaApi("indisponivel", f"IA do supervisor: {erro.motivo}") from erro
            return {"supervisor": "falhou", "motivo": str(erro.motivo)}
        d = supervisor.detalhe(resultado.dados, de=de, para=para, modo_atual="silencioso", chamadas=resultado.chamadas)
        # Dono, 20/12: o custo do supervisor vai na conta do escritório, como "Supervisor" no relatório de consumo.
        from app import cobranca
        await cobranca.gravar_chamadas(self._pool, id_escritorio=contexto["id_escritorio"], chamadas=resultado.chamadas,
                                       id_lead=str(lead["id"]), id_agente=str(lead["id_agente"]) if lead.get("id_agente") else None,
                                       codigo_etapa=de)
        await self._pool.execute(
            """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe)
               values ($1::uuid, $2::uuid, $3, $4, 'lawchat', $5, $6::jsonb)""",
            contexto["id_escritorio"], str(lead["id"]), supervisor.EVENTO, "aviso" if d["veredito"] == "errada" else "info",
            supervisor.descricao(d), json.dumps({**d, "agiu": ""}, ensure_ascii=False))
        return {"supervisor": d["veredito"]}

    async def _descrever_card(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Resumo do contrato na descrição do card do lead no CRM (a descrição de sempre + o resumo)."""
        from app import automacoes
        from app.contrato import resumo as cresumo

        lead = contexto.get("lead") or {}
        card = await self._pool.fetchrow("select id_card_helena from agentesia_crm_cards where id_lead = $1", lead.get("id"))
        if not card or not card["id_card_helena"]:
            return {"card": "sem_card"}
        origem = lead.get("origem")
        origem = json.loads(origem or "{}") if isinstance(origem, str) else (origem or {})
        base = automacoes.descricao_do_card(origem, lead.get("criado_em"))
        await contexto["helena"].descrever_card(card["id_card_helena"], cresumo.descricao_do_card(
            base, dados["resumo"], **({"titulo": dados["titulo"]} if dados.get("titulo") else {})))
        return {"card": card["id_card_helena"]}

    async def _resumir_conversa(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Refaz a ficha de memória do lead com as mensagens antigas fora da janela de 40 (bloco 11 do Weaver)."""
        from app import memoria
        from app.banco.postgres import RepositorioPostgres
        from app.modelo import ErroModelo

        if self._modelo is None:
            return {"resumo": "sem_modelo_configurado"}
        if not contexto.get("lead"):
            raise ErroDeCadastro("resumo da conversa sem lead")
        async def gravar(chamadas: list[Any]) -> None:   # antes da ficha: o gasto fica gravado mesmo se a ficha falhar
            await self._gravar_chamadas(contexto, chamadas)

        try:
            resultado, _chamadas = await memoria.resumir(RepositorioPostgres(self._pool), self._modelo,
                                                         contexto["lead"]["id"], gravar_chamadas=gravar)
        except ErroModelo as erro:
            await self._gravar_chamadas(contexto, getattr(erro, "chamadas", []))
            raise ErroHelenaApi("indisponivel", f"IA do resumo da conversa: {erro.motivo}") from erro
        return resultado

    async def _buscar_origem(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """De onde o lead veio (10/12): o evento TRACK da Helena não chega pelo webhook, mas a sessão do atendimento
        guarda o utm do anúncio (campanha, anúncio, título, link, clid). Lido uma vez, no lead novo; primeiro toque."""
        from app import origem as origens

        lead = contexto.get("lead") or {}
        atual = lead.get("origem")
        atual = atual if isinstance(atual, dict) else json.loads(atual or "{}")
        if atual:
            return {"motivo": "ja_tem_origem"}
        if not lead.get("id_sessao_helena"):
            return {"motivo": "sem_sessao"}
        utm = await contexto["helena"].utm_da_sessao(lead["id_sessao_helena"])
        origem = origens.ler_origem({"utm": utm}) if utm else None
        if not origem:
            return {"motivo": "sem_anuncio"}
        gravou = await self._pool.fetchval(
            """update agentesia_leads set origem = $2::jsonb
                where id = $1::uuid and (origem is null or origem = '{}'::jsonb) returning true""",
            lead["id"], json.dumps(origem, ensure_ascii=False))
        if not gravou:
            return {"motivo": "ja_tem_origem"}
        await self._enfileirar(contexto, "nota", f"{lead['id']}:origem", {"texto": origens.nota_da_origem(origem)})
        if any(origem.get(c) for c in ("campanha", "titulo", "conteudo", "termo")):
            await self._enfileirar(contexto, "classificar_origem", f"{lead['id']}:origem:produto", {})
        return {"origem": origem.get("origem"), "campanha": origem.get("campanha")}

    async def _classificar_origem(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Qual benefício o anúncio oferece (o antigo "UTM -> PRODUTO"). Mesmo anúncio = mesma resposta, sem chamar a IA."""
        from app import origem as origens
        from app.modelo import ErroModelo

        lead = await self._lead_completo(contexto["lead"]["id"])
        origem = lead["origem"] if isinstance(lead["origem"], dict) else json.loads(lead["origem"] or "{}")
        if origem.get("produto"):
            return {"produto": origem["produto"], "motivo": "ja_classificado"}
        chave = origens.chave_do_anuncio(origem)
        anterior = await self._pool.fetchrow(
            """select origem->>'produto' as produto, (origem->>'confianca')::float8 as confianca from agentesia_leads
               where id_escritorio = $1::uuid and origem->>'chave_anuncio' = $2 and origem ? 'produto' limit 1""",
            contexto["id_escritorio"], chave) if chave else None
        if anterior:
            produto, confianca, fonte = anterior["produto"], anterior["confianca"], "mesmo_anuncio"
        elif self._modelo is None:
            return {"motivo": "sem_modelo_configurado"}
        else:
            try:
                resultado = await self._modelo.gerar(
                    papel="origem_produto", sistema=origens.PROMPT_PRODUTO, conteudo=origens.dados_para_classificar(origem),
                    esquema=origens.ESQUEMA_PRODUTO, modelo="gpt-6-luna", esforco="low")
            except ErroModelo as erro:
                await self._gravar_chamadas(contexto, getattr(erro, "chamadas", []))   # a tentativa que falhou também foi paga
                raise ErroHelenaApi("indisponivel", f"IA da origem: {erro.motivo}") from erro
            await self._gravar_chamadas(contexto, resultado.chamadas)
            produto = resultado.dados.get("produto") if resultado.dados.get("produto") in origens.PRODUTOS else "nao_sei"
            confianca, fonte = float(resultado.dados.get("confianca") or 0), "ia"
        await self._pool.execute(
            """update agentesia_leads set origem = origem || jsonb_build_object('produto', $2::text, 'confianca', $3::float8,
                      'chave_anuncio', $4::text) where id = $1""", lead["id"], produto, confianca, chave)
        if produto in ("nao_sei", "outro") or (confianca or 0) < 0.6:
            return {"produto": produto, "fonte": fonte, "etiqueta": False}
        config = await self._pool.fetchval("select config from agentesia_escritorios where id = $1::uuid", contexto["id_escritorio"])
        config = config if isinstance(config, dict) else json.loads(config or "{}")
        etiqueta = (config.get("etiquetas_por_produto") or {}).get(produto)
        if lead.get("id_sessao_helena"):
            await self._enfileirar(contexto, "nota", f"{lead['id']}:origem:produto:nota",
                                   {"texto": f"🏷️ Anúncio de: {origens.PRODUTOS[produto]}"})
            if etiqueta:
                await self._enfileirar(contexto, "etiquetar", f"{lead['id']}:origem:produto:etiqueta",
                                       {"adicionar": [etiqueta], "remover": []})
        return {"produto": produto, "fonte": fonte, "etiqueta": bool(etiqueta)}

    async def _gravar_chamadas(self, contexto: dict[str, Any], chamadas: list[Any]) -> None:
        await cobranca.gravar_chamadas(self._pool, id_escritorio=contexto["id_escritorio"], chamadas=chamadas,
                                       id_lead=(contexto.get("lead") or {}).get("id"))

    async def _reenviar_link(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Relê o documento antes: não manda link de contrato cancelado, excluído ou vencido (nem de quem já assinou).
        Com a ZapSign fora do ar, manda o link guardado mesmo assim."""
        from app.contrato import dados as cdados

        lead = await self._lead_completo(contexto["lead"]["id"])
        _, config = await self._assinador(contexto)
        contrato = await self._pool.fetchrow(
            "select * from agentesia_contratos where id_lead = $1 and situacao = 'gerado' order by versao desc limit 1", lead["id"])
        if not contrato or not contrato["link"]:
            if await self._pool.fetchval(
                    "select exists(select 1 from agentesia_contratos where id_lead = $1 and situacao = 'cancelado')", lead["id"]):
                await self._mandar_ao_lead(contexto, dados, lead, texto=cdados.texto(config, "cancelado"))
                return {"reenviado": False, "motivo": "contrato_encerrado"}
            return {"reenviado": False, "motivo": "sem_contrato_gerado"}
        zapsign, _ = await self._assinador(contexto, contrato["provedor"])
        para_ia: dict[str, Any] = {}
        if zapsign is not None and contrato["id_documento_externo"]:
            try:
                _, _, leitura = await self._ler_documento(zapsign, dict(contrato), lead)
            except ErroZapSign:
                leitura = None
            if leitura is not None:
                para_ia = self._leitura_para_ia(leitura, config)
                if leitura.situacao == "assinado":
                    await self._enfileirar(contexto, "verificar_assinatura", f"{lead['id']}:link-viu-assinado:{contrato['id']}",
                                           {"token_documento": contrato["id_documento_externo"], "origem": "verificacao"})
                    return {"reenviado": False, "motivo": "ja_assinou", **para_ia}
                if leitura.situacao in ("cancelado", "excluido", "expirado"):
                    await self._contrato_encerrado(contexto, lead, dict(contrato), leitura, config, chave_lead=None)
                    await self._mandar_ao_lead(contexto, dados, lead, texto=cdados.texto(config, "cancelado"))
                    return {"reenviado": False, "motivo": leitura.situacao, **para_ia}
        await self._mandar_ao_lead(contexto, dados, lead, texto=cdados.texto(config, "mesmo_link", link=contrato["link"]))
        return {"reenviado": True, "versao": contrato["versao"], **para_ia}

    async def _lembrar_assinatura(self, contexto: dict[str, Any], dados: dict[str, Any]) -> dict[str, Any]:
        """Lembrete contextual: relê o documento; assinado -> verificação; cancelado/excluído/vencido -> encerra sem
        lembrar; abriu há menos de 1 h -> adia 1 h (uma vez); abriu e não concluiu -> texto de "travou?"."""
        from app.contrato import dados as cdados

        contrato = await self._pool.fetchrow("select * from agentesia_contratos where id = $1::uuid and id_escritorio = $2::uuid",
                                             dados["id_contrato"], contexto["id_escritorio"])
        lead = await self._lead_completo(contexto["lead"]["id"])
        if not contrato or contrato["situacao"] != "gerado" or lead.get("etapa") != "assinatura" or lead.get("estado") != "ativo":
            return {"lembrete": "nao_precisa"}
        from app.followup import servico as followup
        if pausa_ate := await followup.pausa_do_lead_ate(self._pool, lead["id"]):
            # 14/12 (Alves, 4e003cd7): o lead pediu um tempo e o lembrete da ZapSign saiu mesmo assim. A pausa que segura
            # o follow-up da IA segura este também. 27/12: ele não se perde, sai quando a pausa acaba (um só: se o próximo
            # lembrete deste contrato já cai até 12 h depois, é ele que sai).
            if not await self._pool.fetchval(
                    """select 1 from agentesia_acoes where id_lead = $1::uuid and tipo = 'lembrar_assinatura' and situacao = 'pendente'
                       and id is distinct from $2::uuid and dados ->> 'id_contrato' = $3 and proxima_em <= $4::timestamptz limit 1""",
                    str(lead["id"]), dados.get("_id_acao"), str(contrato["id"]), pausa_ate + timedelta(hours=12)):
                await self._enfileirar(contexto, "lembrar_assinatura", f"{contrato['id']}:lembrete-pausa:{int(pausa_ate.timestamp())}",
                                       {**{k: v for k, v in dados.items() if k != "_id_acao"}},
                                       minutos=max(1.0, (pausa_ate - datetime.now(timezone.utc)).total_seconds() / 60))
            return {"lembrete": "pausa_do_lead", "pausa_ate": pausa_ate.isoformat()}
        # 26/12 (Cleyton 96074cda): o lembrete de 2 h saiu às 3h22. Fora das 8h às 20h, espera a próxima manhã.
        if espera := minutos_ate_o_horario(datetime.now(timezone.utc)):
            await self._enfileirar(contexto, "lembrar_assinatura", f"{dados.get('_id_acao')}:lembrete-horario",
                                   {**{k: v for k, v in dados.items() if k != "_id_acao"}}, minutos=espera)
            return {"lembrete": "fora_do_horario", "sai_em_min": espera}
        zapsign, config = await self._assinador(contexto, contrato["provedor"])
        if zapsign is None:
            return {"lembrete": "sem_zapsign"}
        _, _, leitura = await self._ler_documento(zapsign, dict(contrato), lead)
        para_ia = self._leitura_para_ia(leitura, config)
        if leitura.situacao == "assinado":
            await self._enfileirar(contexto, "verificar_assinatura", f"{lead['id']}:lembrete-viu-assinado:{contrato['id']}",
                                   {"token_documento": contrato["id_documento_externo"], "origem": "lembrete"})
            return {"lembrete": "ja_assinou", **para_ia}
        if leitura.situacao in ("cancelado", "excluido", "expirado"):
            await self._contrato_encerrado(contexto, lead, dict(contrato), leitura, config, chave_lead=None)
            return {"lembrete": f"contrato_{leitura.situacao}", **para_ia}
        if leitura.abriu_ha_menos_de(60):
            if not dados.get("adiado"):
                await self._enfileirar(contexto, "lembrar_assinatura", f"{dados.get('_id_acao')}:lembrete-adiado",
                                       {"id_contrato": str(contrato["id"]), "adiado": True}, minutos=60)
            return {"lembrete": "adiado", "motivo": "o lead abriu o link há menos de 1 h", **para_ia}
        if lead.get("tipo_canal") == "oficial" and (
                not lead.get("ultima_mensagem_lead_em")
                or datetime.now(timezone.utc) - lead["ultima_mensagem_lead_em"] >= timedelta(hours=24)):
            # 28/12 (Sousa & Costa, 88276030): no número oficial, depois de 24 h sem o lead falar, este texto não chega. Ele
            # ficava preso e saía quando o lead voltava, até depois de assinar (de 19 em 10 dias, 17 nunca chegaram).
            # Sem mandar, também não segura o follow-up, que usa a mensagem aprovada.
            try:
                await self._nota_da_consulta(contexto, lead, f"{lead['id']}:assinatura:{contrato['id']}:consulta:{dados.get('_id_acao')}",
                                             leitura, "", "O lembrete com o link não saiu: o lead está há mais de 24 h sem falar, e o "
                                                          "número oficial só entrega mensagem aprovada.")
            except Exception:
                log.exception("falha ao pôr a nota do lembrete do lead %s na fila", lead["id"])
            return {"lembrete": "janela_fechada", **para_ia}
        chave = "lembrete_abriu" if leitura.abertura == "abriu_sem_assinar" else "lembrete"
        await self._mandar_ao_lead(contexto, dados, lead, texto=cdados.texto(config, chave, link=contrato["link"]))
        try:
            await self._nota_da_consulta(contexto, lead, f"{lead['id']}:assinatura:{contrato['id']}:consulta:{dados.get('_id_acao')}",
                                         leitura, "", "A IA mandou um lembrete com o link.")
        except Exception:                                # o lembrete já saiu: falhar aqui mandaria o lembrete de novo
            log.exception("falha ao pôr a nota do lembrete do lead %s na fila", lead["id"])
        return {"lembrete": "enviado", "texto": chave, **para_ia}


POR_TRAS = {"ficha_contrato"}          # rodam fora do laço da fila: demoram na IA e ninguém espera por elas
GASTAM_IA_SEM_ESPERA = {"resumir_conversa", "classificar_origem"}    # sem saldo: pula (feita, motivo sem_saldo)
SEM_HELENA = {"alertar_dono", "criar_grupo_assinado", "conferir_desqualificacao", "supervisionar_troca", "resumir_conversa", "cancelar_contrato", "guardar_pdf_assinado", "aviso_contrato_fechado",
              "adicionar_testemunhas", "largar_contrato"}      # ações que não falam com a Helena
TRAVADAS_S = 60                        # de quanto em quanto tempo o laço procura ação presa por queda do servidor
CONSULTA_ZAPSIGN_S = 300               # de quanto em quanto tempo o executor agenda a consulta periódica da ZapSign
_PLANOS_OK: dict[str, float] = {}      # conta ZapSign (resumo do token) -> quando o plano foi visto ok (cache de 5 min)


def _pdf_guardado(url: str | None) -> bool:
    """O arquivo_assinado já é o nosso (bucket ou /midia), não o link de 60 min da ZapSign."""
    return bool(url) and "/contratos/" in str(url) and "zapsign" not in str(url).lower()
# Ações que mandam mensagem a alguém: envio sem confirmação (timeout de leitura) não é repetido.
HORARIO_DO_LEMBRETE = (8, 20)                        # de Brasília, o mesmo do follow-up; todos os dias


def minutos_ate_o_horario(agora: datetime) -> int:
    """0 se o lembrete pode sair agora; senão, os minutos até as 8h."""
    from app.notificacoes import fuso

    local = agora.astimezone(fuso())
    inicio, fim = HORARIO_DO_LEMBRETE
    if inicio <= local.hour < fim:
        return 0
    abre = (local + timedelta(days=1 if local.hour >= fim else 0)).replace(hour=inicio, minute=5, second=0, microsecond=0)
    return max(1, int((abre - local).total_seconds() // 60))


ENVIAM_MENSAGEM = {"enviar_mensagem", "reenviar_link", "lembrar_assinatura", "notificar", "alertar_lawchat", "alertar_dono"}
AVISOS_DA_EQUIPE = {"notificar", "alertar_lawchat", "alertar_dono"}
VEZES_DO_AVISO_INCERTO = 3             # aviso à equipe sem confirmação de entrega: quantas vezes tenta


FOLGA_DO_VIDEO_S = 35                  # do envio do vídeo até o link (o vídeo leva até 30 s para chegar ao WhatsApp)
TETO_DO_VIDEO_S = 180                  # vídeo que não sai: depois disso o link vai sozinho


REABRIR_CADA_S, REABRIR_DIAS = 900, 30     # transferência do assinado com o atendimento concluído: de quanto em quanto, até quando


def atendimento_concluido(erro: ErroHelenaApi) -> bool:
    """A Helena recusou porque o atendimento está concluído ("Não é possível transferir uma sessão encerrada")."""
    return bool(re.search(r"sess[aã]o encerrada", str(erro), re.I))


class EsperarDeNovo(Exception):
    """Ainda não terminou lá fora (o TramitaSign prepara o link): volta para a fila em segundos, sem gastar tentativa."""

    def __init__(self, segundos: float, dados: dict[str, Any]) -> None:
        super().__init__("esperando")
        self.segundos, self.dados = segundos, dados


class ErroDeCadastro(Exception):
    """Falta algo no cadastro: repetir não resolve."""


DESCRICOES = {"mover_card": "mover o card do CRM", "etiquetar": "trocar as etiquetas",
              "nota": "escrever a nota no atendimento", "transferir": "transferir o atendimento",
              "concluir_atendimento": "concluir o atendimento do lead parado",
              "preparar_aviso": "preparar o aviso à equipe", "criar_grupo_assinado": "criar o grupo do contrato assinado", "notificar": "enviar o aviso à equipe",
              "enviar_mensagem": "enviar a mensagem ao lead", "gerar_contrato": "gerar o contrato na ZapSign",
              "verificar_assinatura": "conferir a assinatura na ZapSign", "lembrar_assinatura": "lembrar o lead de assinar",
              "reenviar_link": "reenviar o link do contrato", "resumir_contrato": "fazer o resumo do contrato assinado",
              "ficha_contrato": "fazer a ficha cadastral do contrato assinado",
              "resumir_qualificacao": "fazer o resumo da conversa para o Closer",
              "aviso_consumo": "avisar do consumo da IA", "alertar_lawchat": "avisar a equipe LawChat", "alertar_dono": "avisar o dono (IA parada)", "classificar_origem": "descobrir o benefício do anúncio", "buscar_origem": "ler o anúncio de origem do lead",
              "conferir_desqualificacao": "conferir a desqualificação do lead",
              "supervisionar_troca": "o supervisor julgar a troca de etapa",
              "resumir_conversa": "refazer a ficha de memória da conversa",
              "conferir_entrega": "conferir a entrega das mensagens da IA",
              "cancelar_contrato": "cancelar a versão antiga do contrato na ZapSign",
              "guardar_pdf_assinado": "guardar o PDF do contrato assinado",
              "adicionar_testemunhas": "pôr as testemunhas no contrato a rogo",
              "largar_contrato": "cancelar o contrato feito para o caso errado",
              "descrever_card": "pôr o resumo do contrato no card do CRM",
              "retomar_envio": "mandar o resto da resposta cortada por um reinício"}
