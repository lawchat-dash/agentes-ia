"""Evolution API (v2) no lugar da Z-API (dono, 22/12): o mesmo número da LawChat, num servidor nosso.

Mesma interface do cliente ZApi (relatorio_diario.ZApi): status, grupos, criar grupo, nome, foto, descrição, membros,
admin, link de convite, envio de texto e de PDF. Assim o relatório diário, os grupos de alerta e os avisos não mudam.

Identificador dos grupos: o sistema guarda no formato da Z-API ("120363...-group"; grupo antigo "5531...-1623..."). Este
cliente aceita os dois formatos e devolve sempre o da Z-API, então os grupos já vinculados continuam valendo e dá para
voltar à Z-API pela tela sem converter nada.

Erros saem como ErroZapi (o mesmo tipo), com o "talvez enviado" e o "not connected" que a fila de avisos já entende.
"""

from __future__ import annotations

import base64
import random
import re
from typing import Any
from urllib.parse import quote

import httpx

from app.gestao.relatorio_diario import ErroZapi, ZApi


def para_evolution(id_grupo_ou_numero: str) -> str:
    """Grupo no formato da Z-API (ou já @g.us) vira o JID da Evolution; número fica só com os dígitos."""
    valor = str(id_grupo_ou_numero or "").strip()
    if valor.endswith("@g.us") or valor.endswith("@s.whatsapp.net"):
        return valor
    if valor.endswith("-group"):
        return valor[: -len("-group")] + "@g.us"
    if re.fullmatch(r"\d+-\d+", valor):               # grupo antigo: dono-criacao
        return valor + "@g.us"
    return re.sub(r"\D", "", valor)


def para_zapi(jid: str) -> str:
    """JID da Evolution no formato que o sistema guarda (o da Z-API)."""
    valor = str(jid or "")
    if not valor.endswith("@g.us"):
        return valor
    base = valor[: -len("@g.us")]
    return base if re.fullmatch(r"\d+-\d+", base) else base + "-group"


def _so_base64(imagem: str) -> str:
    """A Evolution aceita URL ou base64 puro (sem o 'data:image/...;base64,')."""
    return imagem.split(",", 1)[1] if imagem.startswith("data:") and "," in imagem else imagem


PRAZO_DOS_GRUPOS_S = 240

_DESCONECTADO = re.compile(r"connection closed|not connected|disconnected|instance.*(not|does not) exist|\bclose\b", re.I)


class Evolution(ZApi):
    NOME = "Evolution"

    def __init__(self, url: str, instancia: str, chave: str, http: httpx.AsyncClient | None = None) -> None:
        super().__init__("-", "-", None, http)
        self.base = url.rstrip("/") + "/"
        self.instancia = instancia
        self.headers = {"apikey": chave}
        self._meu: str | None = None

    def _i(self, caminho: str, grupo: str | None = None) -> str:
        rota = f"{caminho}/{quote(self.instancia, safe='')}"
        return rota + (f"?groupJid={quote(para_evolution(grupo), safe='')}" if grupo else "")

    async def _pedir(self, metodo: str, caminho: str, **kw: Any) -> Any:
        try:
            return await super()._pedir(metodo, caminho, **kw)
        except ErroZapi as erro:
            texto = str(erro).replace("a Z-API não respondeu", "a Evolution não respondeu")
            if _DESCONECTADO.search(texto):
                texto = f"o número da LawChat na Evolution não está conectado (not connected). {texto}"
            novo = ErroZapi(texto)
            novo.talvez_enviado = erro.talvez_enviado
            raise novo from erro

    async def status(self) -> dict[str, Any]:
        dados = await self._pedir("GET", self._i("instance/connectionState"))
        estado = ((dados or {}).get("instance") or {}).get("state") if isinstance(dados, dict) else None
        return {"connected": estado == "open", "estado": estado}

    async def meu_numero(self) -> str | None:
        """O número conectado na instância (ele já é o dono dos grupos: não entra como participante)."""
        if self._meu is None:
            try:
                dados = await self._pedir("GET", f"instance/fetchInstances?instanceName={quote(self.instancia, safe='')}")
                item = (dados[0] if isinstance(dados, list) and dados else dados) or {}
                dono = str(item.get("ownerJid") or (item.get("instance") or {}).get("owner") or "")
                self._meu = re.sub(r"\D", "", dono.split("@")[0]) or ""
            except ErroZapi:
                self._meu = ""
        return self._meu or None

    async def _sem_mim(self, telefones: list[str]) -> list[str]:
        meu = await self.meu_numero()
        numeros = [para_evolution(t) for t in telefones]
        return [n for n in numeros if n and not (meu and (n == meu or n[-10:] == meu[-10:]))]

    async def grupos(self) -> list[dict[str, str]]:
        # 26/12: com todos os grupos do número, a Evolution leva bem mais que os 20 s dos outros pedidos.
        dados = await self._pedir("GET", self._i("group/fetchAllGroups") + "?getParticipants=false", timeout=PRAZO_DOS_GRUPOS_S)
        achados = {para_zapi(str(g.get("id"))): str(g.get("subject") or g.get("id"))
                   for g in (dados if isinstance(dados, list) else []) if isinstance(g, dict) and str(g.get("id", "")).endswith("@g.us")}
        return sorted(({"id": k, "nome": v} for k, v in achados.items()), key=lambda g: g["nome"].lower())

    async def criar_grupo(self, nome: str, telefones: list[str]) -> dict[str, Any]:
        participantes = await self._sem_mim(telefones)
        dados = await self._pedir("POST", self._i("group/create"), json={"subject": nome, "participants": participantes})
        jid = str((dados or {}).get("id") or "") if isinstance(dados, dict) else ""
        if not jid.endswith("@g.us"):
            raise ErroZapi(f"a Evolution não criou o grupo ({str(dados)[:150]})")
        id_grupo = para_zapi(jid)
        dentro = {re.sub(r"\D", "", str(p.get("id") or p.get("jid") or "").split("@")[0])
                  for p in (dados.get("participants") or []) if isinstance(p, dict)}
        fora = [n for n in participantes if dentro and n not in dentro]
        link = None
        if fora:                                       # como o autoInvite da Z-API: quem não entrou recebe o convite
            link = await self._convidar(id_grupo, fora, nome)
        return {"phone": id_grupo, "invitationLink": link, "phonesNotAdded": fora}

    async def _convidar(self, id_grupo: str, numeros: list[str], nome: str | None = None) -> str | None:
        try:
            link = await self.link_do_grupo(id_grupo)
        except ErroZapi:
            return None
        if link:
            for n in numeros:
                try:
                    await self.enviar_texto(n, f"Você foi convidado para o grupo{f' *{nome}*' if nome else ''}. Entre por aqui: {link}")
                except ErroZapi:
                    pass
        return link

    async def foto_do_grupo(self, id_grupo: str, imagem: str) -> bool:
        await self._pedir("POST", self._i("group/updateGroupPicture", id_grupo), json={"image": _so_base64(imagem)})
        return True

    async def descricao_do_grupo(self, id_grupo: str, texto: str) -> bool:
        await self._pedir("POST", self._i("group/updateGroupDescription", id_grupo), json={"description": texto})
        return True

    async def renomear_grupo(self, id_grupo: str, nome: str) -> bool:
        await self._pedir("POST", self._i("group/updateGroupSubject", id_grupo), json={"subject": nome})
        return True

    async def _participantes(self, id_grupo: str, acao: str, telefones: list[str]) -> Any:
        numeros = await self._sem_mim(telefones)
        if not numeros:
            return True
        return await self._pedir("POST", self._i("group/updateParticipant", id_grupo),
                                 json={"action": acao, "participants": numeros})

    async def adicionar_ao_grupo(self, id_grupo: str, telefones: list[str]) -> bool:
        dados = await self._participantes(id_grupo, "add", telefones)
        lista = (dados or {}).get("updateParticipants") if isinstance(dados, dict) else None
        fora = [re.sub(r"\D", "", str(p.get("jid") or "").split("@")[0]) for p in (lista or [])
                if isinstance(p, dict) and str(p.get("status")) not in ("200", "201")]
        if fora:
            await self._convidar(id_grupo, [f for f in fora if f])
        return True

    async def promover_admin(self, id_grupo: str, telefones: list[str]) -> bool:
        await self._participantes(id_grupo, "promote", telefones)
        return True

    async def link_do_grupo(self, id_grupo: str) -> str | None:
        dados = await self._pedir("GET", self._i("group/inviteCode", id_grupo))
        if not isinstance(dados, dict):
            return None
        return dados.get("inviteUrl") or (f"https://chat.whatsapp.com/{dados['inviteCode']}" if dados.get("inviteCode") else None)

    async def novo_link_do_grupo(self, id_grupo: str) -> str | None:
        dados = await self._pedir("POST", self._i("group/revokeInviteCode", id_grupo))
        codigo = (dados or {}).get("inviteCode") if isinstance(dados, dict) else None
        return f"https://chat.whatsapp.com/{codigo}" if codigo else await self.link_do_grupo(id_grupo)

    async def enviar_texto(self, destino: str, texto: str) -> dict[str, Any]:
        # "digitando…" por alguns segundos antes de sair, como na Z-API (cadência anti-banimento, dono 15/12)
        dados = await self._pedir("POST", self._i("message/sendText"),
                                  json={"number": para_evolution(destino), "text": texto, "delay": random.randint(4, 9) * 1000,
                                        "linkPreview": False})       # 26/12: o link do anúncio virava "Entrar no Facebook" no aviso
        chave = ((dados or {}).get("key") or {}).get("id") if isinstance(dados, dict) else None
        if not chave:
            raise ErroZapi(f"a Evolution não confirmou o envio ({str(dados)[:150]})")
        return {**dados, "messageId": chave, "id": chave}

    async def enviar_documento(self, destino: str, arquivo: bytes, nome: str, legenda: str = "") -> dict[str, Any]:
        """Um PDF, com a mensagem como legenda (relatórios em PDF, 27/12). O arquivo vai em base64 puro, com o nome."""
        dados = await self._pedir("POST", self._i("message/sendMedia"), timeout=90, json={
            "number": para_evolution(destino), "mediatype": "document", "mimetype": "application/pdf",
            "media": base64.b64encode(arquivo).decode(), "fileName": nome, "caption": legenda, "delay": random.randint(4, 9) * 1000})
        chave = ((dados or {}).get("key") or {}).get("id") if isinstance(dados, dict) else None
        if not chave:
            raise ErroZapi(f"a Evolution não confirmou o envio ({str(dados)[:150]})")
        return {**dados, "messageId": chave, "id": chave}


def chave_valida(chave: str) -> bool:
    return bool(chave) and len(chave) >= 8 and not chave.isspace()


