"""Registro do que aconteceu: a única parte dos webhooks que o motor chama.

Regras desta porta:
  - nunca levanta erro e nunca espera mais que TETO_S: falhou, vira uma linha de log e o atendimento segue;
  - webhook que caiu sozinho (falhas) continua anotando: a linha nasce como falha e espera a pessoa religar e reenviar;
  - só grava linhas na fila (agentesia_webhook_envios) dos webhooks daquela conta que querem aquele evento. Conta
    sem webhook = um comando que não grava nada. Quem monta o pacote e envia é a fila (app/webhooks/fila.py);
  - o mesmo acontecimento entra uma vez só por webhook (chave única), por mais vezes que seja chamado;
  - sem a migração 040 não faz nada.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from app.webhooks import eventos as catalogo

log = logging.getLogger("agentesia.webhooks")

TETO_S = 3.0
REPETIR_S = 30.0                 # banco ocupado na hora: mais uma vez, por fora do atendimento
_REPETINDO: set[asyncio.Task[Any]] = set()
# O pedido do resumo entra na fila de ações logo depois deste registro; a folga deixa a fila dos webhooks ver que ele
# está a caminho e esperar por ele (fila._falta_esperar).
ESPERA_S = 3.0
ESPERA_DO_ASSINADO_S = 10.0
_ESPACO = uuid.UUID("5e0a1f86-4a43-4a0e-9b0b-0d9a7f6f3b38")      # fixo: o mesmo acontecimento dá sempre o mesmo código
_TABELA: dict[str, float | bool] = {"existe": False, "conferida": 0.0}

_SQL = f"""
insert into agentesia_webhook_envios (id_webhook, id_escritorio, id_lead, evento, chave, id_evento, dados, ocorrido_em, proxima_em,
                                      situacao, erro)
select w.id, w.id_escritorio, $2::uuid, e.evento, e.chave, e.id_evento, e.dados, coalesce($4::timestamptz, now()),
       now() + make_interval(secs => e.espera), case when w.ativo then 'pendente' else 'falhou' end,
       case when not w.ativo then 'Aconteceu com o webhook desligado: ligue de novo e reenvie.' end
  from agentesia_webhooks w
  cross join jsonb_to_recordset($3::jsonb) as e(evento text, chave text, id_evento text, dados jsonb, espera float8, janela boolean)
 where w.id_escritorio = $1::uuid and (w.ativo or w.motivo_desligado in ('falhas', 'endereco_desativado')) and (w.todos or e.evento = any(w.eventos))
   and w.ligado_em <= coalesce($4::timestamptz, now())
   and not (e.janela and exists (
        select 1 from agentesia_webhook_envios x
         where x.id_webhook = w.id and x.id_lead = $2::uuid and x.evento = e.evento and not x.teste
           and x.criado_em > now() - interval '{catalogo.JANELA_H} hours'))
on conflict (id_webhook, chave) do nothing
returning id"""


async def tabela_existe(pool: Any) -> bool:
    """A migração 040 está aplicada? O "sim" fica guardado; o "não" é conferido de novo a cada minuto."""
    if _TABELA["existe"]:
        return True
    if time.monotonic() - float(_TABELA["conferida"]) < 60 and _TABELA["conferida"]:
        return False
    _TABELA["existe"] = bool(await pool.fetchval("select to_regclass('public.agentesia_webhook_envios') is not null"))
    _TABELA["conferida"] = time.monotonic()
    return bool(_TABELA["existe"])


def chave_do(id_lead: str, evento: str, origem: str) -> str:
    """Contrato assinado: um por cliente, não importa por onde o sistema soube (assinador, equipe, conferência)."""
    return f"{id_lead}:{evento}" if evento == catalogo.ASSINADO else f"{id_lead}:{origem}:{evento}"


async def registrar(pool: Any, *, id_escritorio: Any, id_lead: Any, origem: str, eventos: dict[str, str | None] | Iterable[str],
                    de: str | None = None, para: str | None = None, por: str = "sistema", ocorrido_em: datetime | None = None,
                    **extra: Any) -> int:
    """Põe os eventos na fila dos webhooks que os querem. Devolve quantas linhas entraram (0 em qualquer falha).
    eventos: {evento: motivo em português ou None} (ou só a lista). `origem` identifica o acontecimento (o turno, a
    versão do contrato...): repetir a chamada com a mesma origem não repete o envio."""
    pedidos = eventos if isinstance(eventos, dict) else dict.fromkeys(eventos)
    if pool is None or not pedidos or not id_lead:
        return 0
    agora = datetime.now(timezone.utc)
    try:
        gravar = lambda quando: _gravar(pool, str(id_escritorio), str(id_lead), origem, pedidos, quando, {      # noqa: E731
            "de": de if de and de != para else None, "para": para, "por": por, **extra})
        return await asyncio.wait_for(gravar(ocorrido_em), TETO_S)
    except asyncio.CancelledError:
        raise
    except Exception as erro:  # noqa: BLE001 - integração de fora nunca atrapalha o atendimento
        log.warning("webhook não registrado (lead %s): %s; tento de novo em %.0f s", id_lead, type(erro).__name__, REPETIR_S)
        tarefa = asyncio.create_task(_mais_uma_vez(gravar, ocorrido_em or agora, id_lead))
        _REPETINDO.add(tarefa)
        tarefa.add_done_callback(_REPETINDO.discard)
        return 0


async def _mais_uma_vez(gravar: Any, quando: datetime, id_lead: Any) -> None:
    """A chave do acontecimento é a mesma: se a primeira tiver entrado, esta não repete nada."""
    await asyncio.sleep(REPETIR_S)
    try:
        await asyncio.wait_for(gravar(quando), 15)
    except Exception as erro:  # noqa: BLE001
        log.error("webhook perdido (lead %s): %s", id_lead, type(erro).__name__)


async def _gravar(pool: Any, id_escritorio: str, id_lead: str, origem: str, pedidos: dict[str, str | None],
                  ocorrido_em: datetime | None, dados: dict[str, Any]) -> int:
    if not await tabela_existe(pool):
        return 0
    linhas = []
    for evento, motivo in pedidos.items():
        chave = chave_do(id_lead, evento, origem)
        linhas.append({
            "evento": evento, "chave": chave, "id_evento": "evt_" + uuid.uuid5(_ESPACO, chave).hex,
            "dados": {k: v for k, v in {**dados, "motivo": motivo}.items() if v not in (None, "", False)},
            "espera": ESPERA_DO_ASSINADO_S if evento == catalogo.ASSINADO else ESPERA_S,
            "janela": evento not in catalogo.SEM_JANELA})
    return len(await pool.fetch(_SQL, id_escritorio, id_lead, json.dumps(linhas, ensure_ascii=False), ocorrido_em))


# ---------------------------------------------------------------------------- pontos do motor
def _pool(repo: Any) -> Any:
    """O banco por trás do repositório do motor; None no repositório em memória dos testes."""
    return getattr(repo, "_pool", None) or getattr(repo, "pool", None)


async def do_turno(repo: Any, id_escritorio: Any, agente: Any, lead: Any, id_turno: str, saida: Any,
                   gatilhos: list[str], modo: str) -> int:
    """O que aconteceu neste turno da IA: os avisos (pelos mesmos gatilhos), a troca de departamento e a saída da IA."""
    try:
        pool = _pool(repo)
        if pool is None:
            return 0
        de, para = saida.etapa_antes or None, saida.etapa_depois or saida.etapa_antes or None
        achados: dict[str, str | None] = {e: _motivo_do_sinal(e, saida.sinais) for e in catalogo.dos_gatilhos(gatilhos)}
        if de and para and de != para:
            achados[catalogo.MUDOU] = None
            if "desqualific" in para:
                achados[catalogo.MUDOU] = _motivo_desqualificado(agente, saida)
                if "desqualificado" in achados:
                    achados["desqualificado"] = achados[catalogo.MUDOU]
        if saida.estado_lead == "pausado" and lead.estado == "ativo":
            achados[catalogo.PAUSADA] = motivo_da_pausa(saida.motivo_estado)
        for evento in ("trava", "analise_manual"):
            if evento in achados:
                achados[evento] = motivo_da_pausa(saida.motivo_estado)
        return await registrar(pool, id_escritorio=id_escritorio, id_lead=lead.id, origem=id_turno, eventos=achados,
                               de=de, para=para, por="ia", turno=id_turno, teste=modo == "teste")
    except Exception:  # noqa: BLE001 - idem: nada daqui chega ao turno
        log.warning("webhooks do turno não registrados (lead %s)", getattr(lead, "id", None), exc_info=True)
        return 0


async def dos_gatilhos(pool: Any, id_escritorio: Any, lead: dict[str, Any], gatilhos: list[str], origem: str, *,
                       motivo: str | None = None, por: str = "sistema") -> int:
    """Gatilhos que nascem fora do turno (contrato, follow-up, troca pela equipe). lead["etapa"] = onde ele estava."""
    try:
        para = next((g.split(":", 1)[1] for g in gatilhos if g.startswith("etapa:")), None)
        de = lead.get("etapa")
        achados: dict[str, str | None] = dict.fromkeys(catalogo.dos_gatilhos(gatilhos), motivo)
        if para and de != para:
            achados[catalogo.MUDOU] = None
        extra = {}
        if achado := re.search(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$", origem):
            extra["id_contrato"] = achado.group(1)
        elif achado := re.fullmatch(r"contrato-v(\d+)", origem):
            extra["versao_contrato"] = int(achado.group(1))
        return await registrar(pool, id_escritorio=id_escritorio, id_lead=lead.get("id"), origem=origem, eventos=achados,
                               de=de, para=para or de, por=por, **extra)
    except Exception:  # noqa: BLE001
        log.warning("webhooks de %s não registrados", origem, exc_info=True)
        return 0


async def da_suspeita(repo: Any, id_escritorio: Any, id_lead: Any, motivo: str, carimbo: str) -> int:
    """A IA saiu porque a conversa parece de robô (mensagem repetida, só figurinhas)."""
    return await registrar(_pool(repo), id_escritorio=id_escritorio, id_lead=id_lead, origem=f"{motivo}-{carimbo}",
                           eventos={catalogo.PAUSADA: motivo_da_pausa(motivo)})


async def ia_desligada(pool: Any, id_escritorio: Any, leads: list[dict[str, Any]], origem: str, codigo: str) -> int:
    """A IA foi desligada numa conversa (painel, link, contato salvo como cliente). Trocar só o prazo de quem já estava
    desligado não conta, e o filtro de teste também não."""
    total = 0
    try:
        from app import ia_controle

        for lead in leads if origem != "filtro_teste" else ():
            if lead.get("estado") == "pausado" and (
                    lead.get("motivo_estado") in (ia_controle.MOTIVO, ia_controle.MOTIVO_SUSPEITO)
                    or ia_controle.pausa_da_lawchat(lead.get("motivo_estado"))):
                continue
            cliente, sozinha = origem == "cliente_pelo_nome", origem.startswith("porque ")
            motivo = (motivo_da_pausa(origem) if cliente else f"A IA foi desligada {origem}" if sozinha
                      else motivo_da_pausa(ia_controle.MOTIVO))
            if lead.get("ate"):
                motivo = f"{motivo} até {ia_controle._quando(lead['ate'])}"
            achados: dict[str, str | None] = {catalogo.PAUSADA: motivo, **({"cliente_antigo": motivo} if cliente else {})}
            total += await registrar(pool, id_escritorio=id_escritorio, id_lead=lead["id"], origem=f"ia-{codigo}", eventos=achados,
                                     por="sistema" if cliente or sozinha else "equipe")
    except Exception:  # noqa: BLE001
        log.warning("webhooks da IA desligada não registrados (%s)", codigo, exc_info=True)
    return total


# ---------------------------------------------------------------------------- motivos em português
_PAUSAS = {
    "pediu_humano": "O cliente pediu para falar com uma pessoa",
    "analise_manual": "O caso precisa da análise da equipe",
    "trava_persistente": "A conversa travou e precisa da equipe",
    "pedido_repetido": "A IA ia repetir um pedido que o cliente já respondeu",
    "fora_do_tema_repetido": "A conversa saiu do tema do atendimento",
    "contrato_correcao_repetida": "Os dados do contrato precisam da conferência da equipe",
    "formato_invalido": "A IA não conseguiu responder",
    "trocas_demais": "A conversa mudou de departamento muitas vezes no mesmo dia",
    "lead_suspeito": "Parece robô, mensagem repetida ou só figurinhas",
    "desativada_pela_equipe": "A equipe desligou a IA nesta conversa",
    "cliente_pelo_nome": "O contato já está salvo como cliente do escritório",
}
_SINAIS = {"analise_humana": "O caso precisa da análise da equipe", "cliente_antigo": "Já é cliente do escritório"}


def _sinal(codigo: str) -> str:
    from app.automacoes import NOMES_SINAIS

    return _SINAIS.get(codigo) or "O cliente " + NOMES_SINAIS.get(codigo, codigo.replace("_", " "))


def _motivo_do_sinal(evento: str, sinais: list[str]) -> str | None:
    gatilhos = catalogo.por_chave().get(evento, {}).get("gatilhos") or ()
    return "; ".join(dict.fromkeys(_sinal(s) for s in sinais or [] if f"sinal:{s}" in gatilhos)) or None


def motivo_da_pausa(codigo: str | None) -> str | None:
    base, _, resto = str(codigo or "").partition(":")
    if base == "sinal" and resto:
        return "; ".join(dict.fromkeys(_sinal(s.strip()) for s in resto.split(",") if s.strip())) or None
    return _PAUSAS.get(base) or (_PAUSAS["analise_manual"] if codigo else None)


# Os fatos que desqualificam (catalogo.MOTIVOS_DE_DESQUALIFICAR), na língua de quem lê. "campo=valor" vale antes de "campo".
_DESQUALIFICA = {
    "aposentado": "Já é aposentado", "aposentadoria_pedida": "Já deu entrada na aposentadoria",
    "categoria": "É servidor público estatutário", "documentos_rurais": "Trabalho rural sem documento que comprove",
    "rural_tem_documento": "Trabalho rural sem documento que comprove",
    "ja_recebe_auxilio_acidente": "Já recebe ou recebeu o auxílio-acidente",
    "ja_recebeu_por_esse_filho": "Já recebeu o salário-maternidade por esse filho",
    "menor_16_no_parto": "Tinha menos de 16 anos no parto", "recebe_bpc": "Já recebe o BPC",
    "recebe_beneficio=aposentadoria": "Já recebe aposentadoria", "recebe_beneficio=bpc": "Já recebe o BPC",
    "recebe_beneficio=pensao_morte": "Já recebe pensão por morte", "recebe_beneficio": "Já recebe outro benefício",
    "sequela": "Não ficou com sequela", "situacao_bpc": "O BPC já voltou a ser pago",
    "tem_advogado_no_caso": "Já tem advogado cuidando deste caso",
    "vinculo_na_data=nunca_trabalhou": "Nunca trabalhou com carteira assinada",
    "vinculo_na_data=servidor_estatutario": "Era servidor público estatutário",
}


def _motivo_desqualificado(agente: Any, saida: Any) -> str | None:
    """O fato que desqualificou, em português; sem fato conhecido, None (nunca o código cru)."""
    if getattr(agente, "produto", None) != "catalogo":
        return None
    try:
        from app.cerebro.catalogo import motivo_de_desqualificar

        achado = motivo_de_desqualificar(agente.config, saida.fatos_depois or {})
    except Exception:  # noqa: BLE001 - sem o motivo o evento vai do mesmo jeito
        log.warning("motivo da desqualificação não encontrado", exc_info=True)
        return None
    if not achado:
        return None
    campo, valor = achado
    return _DESQUALIFICA.get(f"{campo}={valor}") or _DESQUALIFICA.get(campo)
