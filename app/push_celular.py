"""Notificações do painel no celular (dono, 27/12): os avisos do sininho chegam na tela do aparelho.

Vale para quem colocou o painel na tela inicial e ligou em Mais > Notificações (no iPhone, a Apple só permite assim). Os
avisos no grupo de WhatsApp continuam iguais.

- A fonte é a MESMA do sininho (app/gestao/rotas_central_notificacoes._SQL): nada novo é gravado sobre o lead.
- O texto não leva nome, telefone nem assunto do lead: a tela bloqueada fica à vista de qualquer um.
- A pessoa só recebe da conta dela; a equipe LawChat recebe das contas que escolher.
- Por enquanto só a equipe LawChat pode ligar. AGENTESIA_PUSH_CLIENTES=1 libera para os escritórios (com o ok do dono).
- A chave fica só no servidor, em AGENTESIA_PUSH_CHAVE (criar com `python -m app.push_celular`). Sem ela, tudo fica
  desligado e a opção nem aparece no painel.

A cifra segue a RFC 8291 (aes128gcm) e a identificação do servidor a RFC 8292 (VAPID), com o cryptography que o projeto já
usa: as bibliotecas prontas pedem outra versão dele e trazem mais dois clientes HTTP.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import asyncpg
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

log = logging.getLogger("agentesia.push")

INTERVALO_S = 20
JANELA = timedelta(minutes=5)        # aviso mais velho que isso não toca mais (servidor que ficou fora do ar)
VALIDADE_S = 4 * 3600                # celular desligado: a Apple e o Google guardam por até 4 h
JUNTAR_A_PARTIR = 4                  # muitos avisos de uma vez viram um só, com a conta
FALHAS_MAX = 20
POR_VEZ = 8

GRUPOS: tuple[dict[str, str], ...] = (
    {"codigo": "precisa", "nome": "Lead precisa da equipe", "descricao": "Pediu atendente, IA pausada ou algo para a equipe ver"},
    {"codigo": "assinado", "nome": "Contrato assinado", "descricao": "O lead assinou o contrato"},
    {"codigo": "contrato", "nome": "Contrato enviado", "descricao": "O link do contrato foi para o lead"},
    {"codigo": "qualificado", "nome": "Lead qualificado", "descricao": "Passou da triagem para a proposta"},
)
PADRAO = ("precisa", "assinado")
PADRAO_LAWCHAT = ("assinado",)         # dono, 29/12: contrato assinado de todas as contas; o resto, só se a pessoa marcar
CODIGOS = tuple(g["codigo"] for g in GRUPOS)
# O aviso no título e a conta embaixo (dono, 29/12). O iPhone escreve "from LawChat" entre os dois; não dá para tirar.
_TITULO = {"precisa": "🙋 Um lead precisa da equipe", "assinado": "📝 Alerta de contrato assinado", "contrato": "📨 Contrato enviado",
           "qualificado": "⭐ Lead qualificado"}
_VARIOS = {"precisa": "🙋 {n} leads precisam da equipe", "assinado": "📝 {n} contratos assinados", "contrato": "📨 {n} contratos enviados",
           "qualificado": "⭐ {n} leads qualificados"}

# Só os serviços de notificação dos navegadores: o endereço vem do aparelho, e sem esta lista o servidor poderia ser usado
# para chamar qualquer endereço.
SERVICOS = ("fcm.googleapis.com", "web.push.apple.com", "updates.push.services.mozilla.com")
SERVICOS_FINAL = (".push.apple.com", ".notify.windows.com")


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _ponto(publica: ec.EllipticCurvePublicKey) -> bytes:
    return publica.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def endereco_valido(endereco: str) -> bool:
    try:
        u = urlsplit(endereco)
        porta = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return (u.scheme == "https" and porta in (None, 443) and not u.username and len(endereco) <= 1000
            and (host in SERVICOS or host.endswith(SERVICOS_FINAL)))


def chaves_validas(chave: str, segredo: str) -> bool:
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _de_b64(chave))
        return len(_de_b64(segredo)) == 16
    except Exception:  # noqa: BLE001  (texto qualquer vindo do navegador)
        return False


# ------------------------------------------------------------------------------------------------ chave do servidor
@dataclass
class Chave:
    privada: ec.EllipticCurvePrivateKey
    contato: str
    _assinaturas: dict[str, tuple[str, float]] = field(default_factory=dict)

    @property
    def publica(self) -> str:
        return _b64(_ponto(self.privada.public_key()))

    def autorizacao(self, endereco: str, agora: float | None = None) -> str:
        """`Authorization` do serviço. A Apple pede para não assinar de novo a cada envio: vale por 6 h."""
        agora = time.time() if agora is None else agora
        u = urlsplit(endereco)
        origem = f"{u.scheme}://{u.netloc}"
        valor, ate = self._assinaturas.get(origem, ("", 0.0))
        if agora < ate:
            return valor
        parte = lambda d: _b64(json.dumps(d, separators=(",", ":")).encode())  # noqa: E731
        corpo = f'{parte({"typ": "JWT", "alg": "ES256"})}.{parte({"aud": origem, "exp": int(agora) + 12 * 3600, "sub": self.contato})}'
        r, s = decode_dss_signature(self.privada.sign(corpo.encode(), ec.ECDSA(hashes.SHA256())))
        valor = f"vapid t={corpo}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.publica}"
        self._assinaturas[origem] = (valor, agora + 6 * 3600)
        return valor


_chave: tuple[str, Chave | None] | None = None


def chave() -> Chave | None:
    """A chave do ambiente, ou None (notificações desligadas)."""
    global _chave
    texto = os.environ.get("AGENTESIA_PUSH_CHAVE", "").strip()
    contato = os.environ.get("AGENTESIA_PUSH_CONTATO", "").strip() or url_do_painel()
    if _chave and _chave[0] == texto + contato:
        return _chave[1]
    nova = None
    if texto:
        try:
            nova = Chave(ec.derive_private_key(int.from_bytes(_de_b64(texto), "big"), ec.SECP256R1()),
                         contato if contato.startswith(("https://", "mailto:")) else f"mailto:{contato}")
        except Exception:  # noqa: BLE001
            log.warning("AGENTESIA_PUSH_CHAVE inválida: notificações no celular desligadas (criar com python -m app.push_celular)")
    _chave = (texto + contato, nova)
    return nova


def url_do_painel() -> str:
    return (os.environ.get("AGENTESIA_URL_PAINEL") or "https://painel.lawchat.com.br").rstrip("/")


def liberado(papel: str) -> bool:
    return papel in ("dono_lawchat", "admin_lawchat") or os.environ.get("AGENTESIA_PUSH_CLIENTES", "").lower() in ("1", "true", "sim")


# ------------------------------------------------------------------------------------------------ envio
def cifrar(corpo: bytes, chave_aparelho: str, segredo: str, *, sal: bytes | None = None,
           efemera: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """RFC 8291: só o aparelho abre; a Apple e o Google não leem o texto."""
    sal = sal or os.urandom(16)
    efemera = efemera or ec.generate_private_key(ec.SECP256R1())
    do_aparelho = _de_b64(chave_aparelho)
    minha = _ponto(efemera.public_key())
    comum = efemera.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), do_aparelho))
    derivar = lambda sal_, base, info, n: HKDF(hashes.SHA256(), n, sal_, info).derive(base)  # noqa: E731
    base = derivar(_de_b64(segredo), comum, b"WebPush: info\0" + do_aparelho + minha, 32)
    cifra = AESGCM(derivar(sal, base, b"Content-Encoding: aes128gcm\0", 16)).encrypt(
        derivar(sal, base, b"Content-Encoding: nonce\0", 12), corpo + b"\x02", None)
    return sal + (4096).to_bytes(4, "big") + bytes([len(minha)]) + minha + cifra


def mensagem(titulo: str, detalhe: str, caminho: str, marca: str) -> bytes:
    """Formato do iPhone (Declarative Web Push): ele mostra sozinho. No Android quem lê o mesmo texto é o painel/public/sw.js."""
    return json.dumps({"web_push": 8030, "notification": {
        "title": titulo, "body": detalhe, "navigate": url_do_painel() + caminho, "tag": marca, "lang": "pt-BR"}},
        ensure_ascii=False).encode()


_esperar_ate: dict[str, float] = {}          # serviço que pediu para esperar (429): host -> até quando


async def enviar(http: httpx.AsyncClient, minha: Chave, aparelho: Any, corpo: bytes, codigos: list[int] | None = None) -> str:
    """'ok' | 'apagar' (o aparelho saiu) | 'depois' (falha passageira)."""
    endereco = aparelho["endereco"]
    host = urlsplit(endereco).netloc
    if time.time() < _esperar_ate.get(host, 0):
        return "depois"
    try:
        r = await http.post(endereco, content=cifrar(corpo, aparelho["chave"], aparelho["segredo"]), headers={
            "Authorization": minha.autorizacao(endereco), "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": str(VALIDADE_S), "Urgency": "high"})
    except httpx.HTTPError as erro:
        log.warning("notificação no celular: sem resposta de %s (%s)", host, type(erro).__name__)
        return "depois"
    if codigos is not None:
        codigos.append(r.status_code)
    if r.status_code in (200, 201, 202):
        return "ok"
    if r.status_code in (404, 410):
        return "apagar"
    if r.status_code == 429:
        espera = r.headers.get("retry-after", "")
        _esperar_ate[host] = time.time() + min(int(espera) if espera.isdigit() else 60, 3600)
    log.warning("notificação no celular: %s respondeu %s", host, r.status_code)      # o endereço do aparelho não vai ao log
    return "depois"


async def _entregar(pool: Any, http: httpx.AsyncClient, minha: Chave, aparelhos: list[Any], corpo: bytes,
                    codigos: list[int] | None = None) -> bool:
    """Manda para todos os aparelhos da pessoa. True se chegou a pelo menos um serviço."""
    respostas = await asyncio.gather(*(enviar(http, minha, a, corpo, codigos) for a in aparelhos))
    por = {r: [a["id"] for a, x in zip(aparelhos, respostas) if x == r] for r in ("ok", "apagar", "depois")}
    if por["ok"]:
        await pool.execute("update agentesia_push_inscricoes set enviado_em = now(), falhas = 0 where id = any($1::uuid[])", por["ok"])
    if por["apagar"]:
        await pool.execute("delete from agentesia_push_inscricoes where id = any($1::uuid[])", por["apagar"])
    if por["depois"]:
        await pool.execute("update agentesia_push_inscricoes set falhas = falhas + 1 where id = any($1::uuid[])", por["depois"])
        await pool.execute("delete from agentesia_push_inscricoes where id = any($1::uuid[]) and falhas >= $2", por["depois"], FALHAS_MAX)
    return bool(por["ok"])


# ------------------------------------------------------------------------------------------------ o que avisar
def grupo_do_tipo(tipo: str) -> str | None:
    from app.gestao.rotas_central_notificacoes import pede_acao
    if pede_acao(tipo):
        return "precisa"
    return {"contrato_assinado": "assinado", "contrato_enviado": "contrato", "lead_qualificado": "qualificado"}.get(tipo)


def _sql_eventos() -> str:
    """A consulta do sininho para várias contas de uma vez."""
    from app.gestao.rotas_central_notificacoes import _SQL
    trecho = "id_escritorio = $1::uuid"
    assert trecho in _SQL
    return _SQL.replace(trecho, "id_escritorio = any($1::uuid[])") + """
        select i.chave, i.tipo, i.momento, i.id_lead::text as id_lead, l.id_escritorio::text as id_escritorio, e.nome as escritorio
          from itens i join agentesia_leads l on l.id = i.id_lead join agentesia_escritorios e on e.id = l.id_escritorio
         where i.momento is not null order by i.momento"""


def padrao(lawchat: bool) -> tuple[str, ...]:
    return PADRAO_LAWCHAT if lawchat else PADRAO


def _conta(nome: str) -> str:
    return f"🏢 Conta: {nome}"


def montar(eventos: list[Any], lawchat: bool) -> list[tuple[list[str], bytes]]:
    """(chaves, mensagem) de cada notificação. Poucos avisos saem um a um, abrindo a conversa; muitos viram um resumo.
    Equipe LawChat: a conta vai embaixo ("🏢 Conta: Sousa & Costa") e contrato assinado nunca entra em resumo."""
    def caminho(ev: Any) -> str:
        return f"/atendimento?lead={ev['id_lead']}" + (f"&escritorio={ev['id_escritorio']}" if lawchat else "")
    def uma(ev: Any) -> tuple[list[str], bytes]:
        o_que = _TITULO[grupo_do_tipo(ev["tipo"])]                                                           # type: ignore[index]
        return [ev["chave"]], mensagem(o_que, _conta(ev["escritorio"]) if lawchat else "Toque para abrir a conversa", caminho(ev), ev["chave"])
    if lawchat:
        assinados = [ev for ev in eventos if grupo_do_tipo(ev["tipo"]) == "assinado"]
        eventos = [ev for ev in eventos if grupo_do_tipo(ev["tipo"]) != "assinado"]
        if assinados:
            return [uma(ev) for ev in assinados] + montar(eventos, lawchat)
    if len(eventos) < JUNTAR_A_PARTIR:
        return [uma(ev) for ev in eventos]
    por_grupo: dict[str, list[Any]] = {}
    for ev in eventos:
        por_grupo.setdefault(grupo_do_tipo(ev["tipo"]) or "", []).append(ev)
    saida = []
    for grupo, evs in por_grupo.items():
        if len(evs) == 1:
            saida += montar(evs, lawchat)
            continue
        contas = list(dict.fromkeys(ev["escritorio"] for ev in evs))
        detalhe = "Toque para ver" if not lawchat else ("🏢 " + ", ".join(contas[:3]) + (f" e mais {len(contas) - 3}" if len(contas) > 3 else ""))
        destino = "/atendimento" + (f"?escritorio={evs[-1]['id_escritorio']}" if lawchat and len(contas) == 1 else "")
        saida.append(([ev["chave"] for ev in evs], mensagem(_VARIOS[grupo].format(n=len(evs)), detalhe, destino, f"varios:{grupo}")))
    return saida


async def varrer(pool: Any, http: httpx.AsyncClient, agora: datetime | None = None) -> int:
    """Uma passada: o que aconteceu nos últimos minutos e ainda não foi para cada pessoa. Devolve quantas saíram."""
    minha = chave()
    if minha is None:
        return 0
    linhas = await pool.fetch(
        """select i.id::text as id, i.id_usuario::text as id_usuario, i.endereco, i.chave, i.segredo, i.criado_em, u.papel,
                  u.id_escritorio::text as id_escritorio, p.grupos, p.contas::text[] as contas
             from agentesia_push_inscricoes i
             join agentesia_usuarios u on u.id = i.id_usuario and u.ativo
             left join agentesia_escritorios e on e.id = u.id_escritorio
             left join agentesia_push_preferencias p on p.id_usuario = i.id_usuario
            where e.id is null or e.situacao is distinct from 'encerrado'""")
    pessoas: dict[str, list[Any]] = {}
    for linha in linhas:
        if liberado(linha["papel"]):
            pessoas.setdefault(linha["id_usuario"], []).append(linha)
    if not pessoas:
        return 0
    todas = any(a[0]["id_escritorio"] is None and a[0]["contas"] is None for a in pessoas.values())
    contas = [str(r["id"]) for r in await pool.fetch("select id from agentesia_escritorios where situacao is distinct from 'encerrado'")] \
        if todas else sorted({c for a in pessoas.values() for c in ([a[0]["id_escritorio"]] if a[0]["id_escritorio"] else a[0]["contas"])})
    if not contas:
        return 0
    from app.gestao.rotas_central_notificacoes import PAUSAS
    agora = agora or datetime.now(timezone.utc)
    eventos = await pool.fetch(_sql_eventos(), contas, agora - JANELA, list(PAUSAS), None)
    saidas = 0
    for id_usuario, aparelhos in pessoas.items():
        dela = aparelhos[0]
        grupos = set(padrao(dela["id_escritorio"] is None) if dela["grupos"] is None else dela["grupos"])
        das_contas = {dela["id_escritorio"]} if dela["id_escritorio"] else (None if dela["contas"] is None else set(dela["contas"]))
        desde = min(a["criado_em"] for a in aparelhos)                      # ligou agora: não recebe o que já tinha passado
        meus = [ev for ev in eventos if grupo_do_tipo(ev["tipo"]) in grupos and ev["momento"] >= desde
                and (das_contas is None or ev["id_escritorio"] in das_contas)]
        if not meus:
            continue
        # Quem grava a linha é quem manda: outro servidor no ar (troca de versão) não repete.
        novas = {r["chave"] for r in await pool.fetch(
            """insert into agentesia_push_enviados (id_usuario, chave) select $1::uuid, unnest($2::text[])
               on conflict do nothing returning chave""", id_usuario, [ev["chave"] for ev in meus])}
        for chaves, corpo in montar([ev for ev in meus if ev["chave"] in novas], dela["id_escritorio"] is None):
            if await _entregar(pool, http, minha, aparelhos, corpo):
                saidas += 1
            else:                                                           # nada saiu: a próxima passada tenta de novo
                await pool.execute("delete from agentesia_push_enviados where id_usuario = $1::uuid and chave = any($2::text[])",
                                   id_usuario, chaves)
    return saidas


def mensagem_de_teste(lawchat: bool) -> bytes:
    """Equipe LawChat: igual ao aviso de contrato assinado de verdade, com "teste" no texto (dono, 29/12). A marca muda a cada
    envio: com a mesma, o celular só troca a notificação anterior, sem tocar."""
    marca = f"teste:{time.time_ns()}"
    if lawchat:
        return mensagem(_TITULO["assinado"], _conta("Escritório de exemplo (teste)"), "/atendimento", marca)
    return mensagem("Notificações ligadas", "É assim que os avisos vão chegar.", "/atendimento", marca)


async def testar(pool: Any, id_usuario: str, endereco: str | None = None, lawchat: bool = False) -> list[dict[str, Any]]:
    """Manda a de teste para um aparelho da pessoa ou, sem endereço, para todos os dela (dono, 29/12: "dispara agora").
    Devolve o que o serviço de cada aparelho respondeu (201 = aceitou; quem mostra é o celular). Nunca devolve o endereço."""
    minha = chave()
    if minha is None:
        return []
    aparelhos = await pool.fetch(
        """select id, endereco, chave, segredo, aparelho, criado_em from agentesia_push_inscricoes
            where id_usuario = $1::uuid and ($2::text is null or endereco = $2) order by criado_em desc""", id_usuario, endereco)
    saida = []
    async with httpx.AsyncClient(timeout=10) as http:
        for a in aparelhos:
            codigos: list[int] = []
            ok = await _entregar(pool, http, minha, [a], mensagem_de_teste(lawchat), codigos)
            saida.append({"aparelho": a["aparelho"], "ligado_em": a["criado_em"].isoformat(), "ok": ok,
                          "resposta": codigos[0] if codigos else None})
    return saida


async def rodar(pool: Any) -> None:
    if chave() is None:
        log.info("notificações no celular desligadas (sem AGENTESIA_PUSH_CHAVE)")
        return
    limpeza = 0.0
    async with httpx.AsyncClient(timeout=10, limits=httpx.Limits(max_connections=POR_VEZ)) as http:
        while True:
            try:
                await varrer(pool, http)
                if time.monotonic() - limpeza > 3600:
                    limpeza = time.monotonic()
                    await pool.execute("delete from agentesia_push_enviados where criado_em < now() - interval '2 days'")
            except asyncpg.UndefinedTableError:
                log.info("notificações no celular: falta a migração 041")
                await asyncio.sleep(600)
            except Exception:
                log.exception("falha nas notificações do celular")
            await asyncio.sleep(INTERVALO_S)


if __name__ == "__main__":
    nova = ec.generate_private_key(ec.SECP256R1())
    print("AGENTESIA_PUSH_CHAVE=" + _b64(nova.private_numbers().private_value.to_bytes(32, "big")))
