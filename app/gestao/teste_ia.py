"""Testar IA: confere o agente de um cliente SEM gastar tokens, antes e logo depois da ativação (pedido do dono, 28/11).

O que a conferência de ativação (ativacao.preparar) não via e só aparecia no primeiro lead:
1. Variáveis {{X}} sem valor nos prompts e nas mensagens de entrada (nome do escritório, OAB, honorários...).
2. Marcador de mídia [[audio:...]] sem mídia hoje (áudio do roteiro sem gravação nem voz pronta). Com os áudios
   dinâmicos (migração 021) o prompt guarda o marcador e o motor troca pela mídia de hoje do escritório: aqui vale o
   mesmo mapa (app/gestao/midias_do_roteiro.py).
3. Link de áudio, vídeo ou imagem do roteiro que não abre (404, arquivo apagado, link digitado errado).
4. Replay sem tokens: as respostas que a IA já deu neste agente passam de novo pelas conferências do motor atual
   (texto interno vazado, mídia fora do roteiro, promessa de resultado, duas perguntas juntas, "enviei" sem enviar,
   anúncio de que não dá para seguir sem passar). Mostra o que o motor de hoje teria barrado ou corrigido.
Nada aqui chama IA: só banco, código do motor e um HEAD em cada link de mídia.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from app.gestao.ativacao import Passo

_URL_DE_MIDIA = re.compile(r"https?://[^\s<>\"')\]]+\.(?:ogg|oga|opus|mp3|m4a|wav|aac|mp4|mov|webm|jpe?g|png|webp|pdf)"
                           r"(?:\?[^\s<>\"')\]]*)?", re.I)
LIMITE_DE_LINKS = 40
LIMITE_DE_TURNOS = 60


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, dict):
        return valor
    try:
        return json.loads(valor or "{}") or {}
    except (TypeError, ValueError):
        return {}


def textos_do_agente(agente: dict[str, Any]) -> dict[str, str]:
    """Todos os textos que a IA usa: o prompt de cada etapa e as mensagens de entrada e boas-vindas dos papéis."""
    config = _json(agente.get("config"))
    textos = {f"etapa {e.get('codigo')}": str(e.get("instrucao") or "") for e in agente.get("etapas") or []}
    for papel, cfg in ((config.get("catalogo") or {}).get("papeis") or {}).items():
        if isinstance(cfg, dict):
            for chave in ("mensagem_troca", "boas_vindas"):
                if cfg.get(chave):
                    textos[f"{chave} de {papel}"] = str(cfg[chave])
    conhecimento = config.get("conhecimento") or {}
    if conhecimento.get("honorarios"):
        textos["honorários"] = str(conhecimento["honorarios"])
    return textos


def variaveis_sem_valor(agente: dict[str, Any], nome_escritorio: str | None) -> list[str]:
    from app.cerebro import catalogo

    config = _json(agente.get("config"))
    valores = catalogo.valores_das_variaveis(agente.get("nome"), nome_escritorio,
                                             str((config.get("conhecimento") or {}).get("honorarios") or "") or None, config)
    return catalogo.variaveis_sem_valor(list(textos_do_agente(agente).values()), valores)


def marcadores_sem_gravacao(agente: dict[str, Any], midias: dict[str, Any] | None = None) -> list[str]:
    """Marcadores que o motor não tem como trocar: os que o mapa de mídias de hoje (`midias`) cobre não contam."""
    from app.cerebro import catalogo

    achados: list[str] = []
    for onde, texto in textos_do_agente(agente).items():
        for marcador in catalogo._MARCADOR_DE_MIDIA.findall(catalogo.com_midias_do_roteiro(texto, midias)):
            if not marcador.split(":", 1)[1].strip(" ]\\"):
                continue        # "[[audio:]]" sem nome é texto de regra ("os [[audio:]] ficam como estão"), não ponto de mídia
            achados.append(f"{marcador.strip()} ({onde})")
    return list(dict.fromkeys(achados))


def links_de_midia(agente: dict[str, Any], midias: dict[str, Any] | None = None) -> list[str]:
    """Links de mídia dos textos (com os marcadores já trocados pela mídia de hoje) e de config.midias."""
    from app.cerebro import catalogo

    config = _json(agente.get("config"))
    textos = [catalogo.com_midias_do_roteiro(t, midias) for t in textos_do_agente(agente).values()]
    textos.append(json.dumps(config.get("midias") or {}, ensure_ascii=False))
    return list(dict.fromkeys(u.rstrip(".,;") for t in textos for u in _URL_DE_MIDIA.findall(t)))[:LIMITE_DE_LINKS]


async def links_quebrados(links: list[str], http: Any = None) -> list[str]:
    """Os links que não abrem (HEAD; sem HEAD, GET de 1 byte). Sem rede, não acusa nada (não é culpa do link)."""
    if not links:
        return []
    import httpx

    cliente = http or httpx.AsyncClient(timeout=8.0, follow_redirects=True)

    async def conferir(url: str) -> str | None:
        try:
            r = await cliente.head(url)
            if r.status_code in (403, 405):
                r = await cliente.get(url, headers={"Range": "bytes=0-0"})
            return None if r.status_code < 400 else f"{url} (HTTP {r.status_code})"
        except httpx.HTTPError as erro:
            return f"{url} ({type(erro).__name__})"

    try:
        resultados = await asyncio.gather(*(conferir(u) for u in links))
    finally:
        if http is None:
            await cliente.aclose()
    return [r for r in resultados if r]


# ---------------------------------------------------------------------------- replay sem tokens
def conferir_resposta(raw: dict[str, Any], etapa: str, sistema: str, config: dict[str, Any]) -> list[str]:
    """O que o motor de hoje acusaria numa resposta já dada pela IA (só as conferências que não precisam de IA)."""
    from app.cerebro import catalogo, turno

    textos = [str(m.get("texto") or "").strip() for m in raw.get("mensagens") or [] if str(m.get("texto") or "").strip()]
    if not textos:
        return []
    mensagens = catalogo.separar_midias(textos)
    so_texto = [m["texto"] for m in mensagens if m["tipo"] == "texto"]
    achados = [f"conferência: {e}" for e in catalogo.conferir(mensagens, etapa)]
    fora = catalogo.midias_fora_do_roteiro(mensagens, catalogo.midias_permitidas(sistema, config=config))
    if fora:
        achados.append("mídia fora do roteiro: " + ", ".join(fora[:2]))
    if turno._perguntas_juntas(so_texto, sistema, etapa in ("contratos", "assinatura")) > 1:
        achados.append("duas perguntas juntas")
    if any(turno._disse_que_enviou(t) for t in so_texto) and not any(
            m["tipo"] == "midia" for m in mensagens) and raw.get("ferramenta") != "zapsign":
        achados.append("disse que enviou algo que não foi enviado")
    if (not raw.get("transferir_para") and etapa != "desqualificado"
            and any(turno._ANUNCIA_QUE_NAO_SEGUE.search(turno.normalizar_texto(t)) for t in so_texto)):
        achados.append("disse que não dá para seguir sem encerrar")
    return achados


async def replay(pool: Any, id_agente: str, config: dict[str, Any], limite: int = LIMITE_DE_TURNOS) -> dict[str, Any]:
    linhas = await pool.fetch(
        """select t.id, t.etapa_antes, t.iniciado_em, t.contexto->'etapa' as etapa
           from agentesia_turnos t join agentesia_leads l on l.id = t.id_lead
           where l.id_agente = $1::uuid and t.contexto ? 'etapa'
           order by t.iniciado_em desc limit $2""", id_agente, limite)
    problemas: list[dict[str, Any]] = []
    conferidos = 0
    for linha in linhas:
        etapa = _json(linha["etapa"])
        raw = _json(etapa.get("resposta"))
        if not raw:
            continue
        conferidos += 1
        for achado in conferir_resposta(raw, str(linha["etapa_antes"] or ""), str(etapa.get("sistema") or ""), config):
            textos = " | ".join(str(m.get("texto") or "")[:120] for m in raw.get("mensagens") or [])
            problemas.append({"id_turno": str(linha["id"]), "etapa": linha["etapa_antes"], "problema": achado,
                              "resposta": textos[:300], "quando": linha["iniciado_em"].isoformat()})
    return {"respostas_conferidas": conferidos, "problemas": problemas[:30], "total_problemas": len(problemas)}


async def midias_de_hoje(pool: Any, id_escritorio: str, agente: dict[str, Any]) -> dict[str, str]:
    """O mesmo mapa que o motor usa a cada resposta (sem o cache curto: o teste mostra o estado de agora)."""
    from app.gestao import midias_do_roteiro

    id_produto = midias_do_roteiro.id_produto_do_config(_json(agente.get("config")))
    if not id_produto:
        return {}
    try:
        mapa = await midias_do_roteiro.mapa_de_midias(pool, id_escritorio, id_produto)
    except Exception:                                # noqa: BLE001 - sem o mapa, os marcadores aparecem como faltando
        return {}
    return {nome: m["url"] for nome, m in mapa.items()}


async def testar(pool: Any, id_escritorio: str, agente: dict[str, Any], *, conferencia: Any = None,
                 http: Any = None, com_replay: bool = True) -> dict[str, Any]:
    """Resultado no formato da conferência de ativação ({pronto, passos}) + o replay. `conferencia` é o
    ativacao.Resultado já calculado (Helena, canal, webhook, etapas, ZapSign), que entra junto."""
    nome_escritorio = await pool.fetchval("select nome from agentesia_escritorios where id = $1::uuid", id_escritorio)
    passos: list[Passo] = list(getattr(conferencia, "passos", []) or [])
    faltam = variaveis_sem_valor(agente, nome_escritorio)
    passos.append(Passo("variaveis", "Dados do escritório nos textos da IA", "erro" if faltam else "ok",
                        ("Sem valor: " + ", ".join("{{" + v + "}}" for v in faltam[:12])
                         + ". Preencha em Dados do seu escritório; a linha com o campo vazio sai do texto da IA.")
                        if faltam else "Todas as variáveis dos textos têm valor."))
    midias = await midias_de_hoje(pool, id_escritorio, agente)
    marcadores = marcadores_sem_gravacao(agente, midias)
    passos.append(Passo("gravacoes", "Áudios e vídeos do roteiro", "aviso" if marcadores else "ok",
                        ("Sem gravação: " + "; ".join(marcadores[:8]) + ". Sem a gravação, a IA segue por texto nesses "
                         "pontos.") if marcadores else "Todos os pontos de mídia do roteiro têm gravação."))
    links = links_de_midia(agente, midias)
    quebrados = await links_quebrados(links, http)
    passos.append(Passo("links_de_midia", "Links de mídia abrem", "erro" if quebrados else "ok",
                        ("Não abrem: " + "; ".join(quebrados[:6]) + ". O lead receberia um arquivo quebrado.")
                        if quebrados else f"{len(links)} link(s) conferido(s), todos abrem."))
    resultado: dict[str, Any] = {"pronto": not any(p.situacao == "erro" for p in passos),
                                 "passos": [asdict(p) for p in passos],
                                 "conferido_em": datetime.now(timezone.utc).isoformat()}
    if com_replay:
        resultado["replay"] = await replay(pool, str(agente["id"]), _json(agente.get("config")))
    return resultado
