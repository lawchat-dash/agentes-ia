"""Chamadas à API da Helena usadas pelo painel de gestão (ver docs/HELENA_API.md).

Cada função recebe o token já lido do cofre. Erro vira `ErroHelenaApi` com um
motivo curto, para o painel mostrar o que fazer.
"""

from __future__ import annotations

from typing import Any

import httpx

# Etiqueta liga/desliga a IA; MESSAGE_UPDATED traz o status da entrega (FAILED vira 'falhou' + nota na hora);
# PANEL_CARD_STEP_CHANGE: a equipe moveu o card de coluna e o lead passa para o agente daquela etapa (app/troca_etapa.py).
EVENTOS_DO_ATENDIMENTO = ["MESSAGE_RECEIVED", "MESSAGE_SENT", "MESSAGE_UPDATED", "CONTACT_TAG_UPDATE", "PANEL_CARD_STEP_CHANGE"]
# Alguém assumiu, transferiu ou encerrou a conversa: a aba Atendimento anda junto (app/atendimento_helena.py). São um
# complemento: se a Helena recusar, a assinatura que traz as mensagens continua como está.
EVENTOS_DA_EQUIPE = ["SESSION_UPDATE", "SESSION_COMPLETE"]
NOME_DA_ASSINATURA = "LawChat IA (agentesia)"


class ErroHelenaApi(Exception):
    def __init__(self, motivo: str, detalhe: str = "", status: int | None = None) -> None:
        super().__init__(f"{motivo}: {detalhe}" if detalhe else motivo)
        self.motivo, self.detalhe, self.status = motivo, detalhe, status


def situacao_do_modelo(status: Any) -> str:
    """Status do modelo na Helena/Meta -> aprovado | em_analise | pausado | desativado | rejeitado | desconhecido."""
    s = str(status or "").strip().lower()
    if s in ("approved", "aprovado", "active", "ativo"):
        return "aprovado"
    if s in ("pending", "in_appeal", "pendente", "em_analise", "submitted", "inrevision", "in_revision", "in_review", "inreview"):   # 17/12: a Helena manda INREVISION
        return "em_analise"
    if s in ("paused", "pausado"):
        return "pausado"
    if s in ("disabled", "desativado", "deleted", "archived"):
        return "desativado"
    if s in ("rejected", "rejeitado"):
        return "rejeitado"
    return "desconhecido"


def categoria_do_modelo(categoria: Any) -> str | None:
    c = str(categoria or "").strip().lower()
    return {"marketing": "marketing", "utility": "utilidade", "authentication": "autenticacao"}.get(c)


# Pedido que com certeza não chegou à Helena: repetir é seguro.
_NAO_CHEGOU = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol)
PAGINAS_DE_MODELOS = 20                  # até 2.000 modelos por número


class HelenaConta:
    def __init__(self, token: str, url_base: str = "https://api.helena.run",
                 http: httpx.AsyncClient | None = None) -> None:
        self._token = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        self._url = url_base.rstrip("/")
        self._http = http or httpx.AsyncClient(timeout=20)

    async def _pedir(self, metodo: str, caminho: str, **kwargs: Any) -> Any:
        try:
            resposta = await self._http.request(
                metodo, f"{self._url}/{caminho.lstrip('/')}",
                headers={"Authorization": self._token, "Accept": "application/json"}, **kwargs)
        except httpx.HTTPError as erro:
            if metodo.upper() == "POST" and not isinstance(erro, _NAO_CHEGOU):
                # O pedido pode já ter entrado na Helena (mensagem ao lead na fila): repetir mandaria duas vezes.
                raise ErroHelenaApi("talvez_enviado", type(erro).__name__) from erro
            raise ErroHelenaApi("sem_conexao", type(erro).__name__) from erro
        if metodo.upper() == "POST" and resposta.status_code in (502, 504):
            # Vêm do proxy na frente da Helena: o pedido pode ter sido aceito (a mesma regra do ClienteHelena.enviar).
            raise ErroHelenaApi("talvez_enviado", f"HTTP {resposta.status_code}", resposta.status_code)
        if resposta.status_code in (401, 403):
            raise ErroHelenaApi("token_recusado", "a Helena recusou o token", resposta.status_code)
        if resposta.status_code == 404:
            raise ErroHelenaApi("nao_encontrado", caminho, 404)
        if resposta.status_code == 429:
            raise ErroHelenaApi("limite_de_uso", "muitas chamadas; tente em alguns minutos", 429)
        if resposta.status_code >= 400:
            raise ErroHelenaApi("erro_helena", f"HTTP {resposta.status_code}: {resposta.text[:500]}", resposta.status_code)
        if not resposta.content:
            return None
        try:
            return resposta.json()
        except ValueError:
            return None

    # ---------------------------------------------------------------- canais
    async def canais(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "chat/v1/channel", params={"ChannelType": "All"})
        if not isinstance(dados, list):
            # 13/12: corpo vazio ou fora do formato virava "0 números", e a sincronização desligava todos os números do
            # escritório (as mensagens passavam a ser descartadas como canal não cadastrado).
            raise ErroHelenaApi("resposta_invalida", "a LawChat não devolveu a lista de números; tente de novo", 502)
        return [{
            "id": c.get("id"),
            "ativo": bool(c.get("active", True)),
            "tipo": "oficial" if str(c.get("type", "")).lower().startswith("cloudapi") else "nao_oficial",
            "tipo_helena": c.get("type"),
            "numero": c.get("number") or "",
            "numero_formatado": c.get("numberFormatted") or c.get("number") or "",
            "nome": (c.get("identity") or {}).get("displayName") or "",
            "foto": (c.get("identity") or {}).get("pictureUrl"),
            "provedor": (c.get("identity") or {}).get("provider"),
        } for c in dados if isinstance(c, dict)]

    async def id_da_conta(self) -> str | None:
        """companyId da conta dona do token (vem nos canais e nos painéis do CRM). None se a Helena não mandar."""
        for caminho, params in (("chat/v1/channel", {"ChannelType": "All"}), ("crm/v2/panel", {"PageSize": 1})):
            try:
                dados = await self._pedir("GET", caminho, params=params)
            except ErroHelenaApi as erro:
                if erro.motivo == "token_recusado":
                    raise
                continue
            itens = dados.get("items") if isinstance(dados, dict) else dados
            for item in itens if isinstance(itens, list) else []:
                if isinstance(item, dict) and item.get("companyId"):
                    return str(item["companyId"]).strip().lower()
        return None

    # ---------------------------------------------------------------- webhook
    async def assinaturas(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "core/v1/webhook/subscription") or []
        saida = []
        for item in dados:
            eventos = [e.get("event") if isinstance(e, dict) else e for e in item.get("events") or []]
            saida.append({"id": item.get("id"), "nome": item.get("name"), "url": item.get("url"),
                          "ativa": bool(item.get("enabled")), "eventos": eventos})
        return saida

    async def garantir_assinatura(self, url: str, id_existente: str | None = None, *, nome: str = NOME_DA_ASSINATURA,
                                  eventos: list[str] | None = None) -> dict[str, Any]:
        """Cria ou corrige a assinatura de webhook que traz as mensagens para o nosso servidor. nome/eventos: outra
        assinatura da mesma conta (o Mensagem Agendada tem a dele, independente da IA)."""
        from app.atendimento_helena import ligado
        extras = [] if eventos or not ligado() else EVENTOS_DA_EQUIPE
        minimos = list(eventos or EVENTOS_DO_ATENDIMENTO)
        eventos = [*minimos, *extras]
        atuais = await self.assinaturas()
        nossa = next((a for a in atuais if a["id"] == id_existente), None) or \
            next((a for a in atuais if a["nome"] == nome), None)
        if nossa:
            certa = nossa["url"] == url and nossa["ativa"] and set(eventos) <= set(nossa["eventos"])
            if certa:
                return {**nossa, "acao": "ja_estava_certa"}
            funcionava = nossa["url"] == url and nossa["ativa"] and set(minimos) <= set(nossa["eventos"])

            async def mudar(lista: list[str]) -> None:
                await self._pedir("PUT", f"core/v1/webhook/subscription/{nossa['id']}", json={
                    "fields": ["Url", "Events", "Enabled"], "url": url,
                    "events": lista, "enabled": True,
                })
            try:
                await mudar(eventos)
            except ErroHelenaApi:
                if funcionava:                                   # só faltava o complemento: as mensagens seguem chegando
                    return {**nossa, "acao": "ja_estava_certa"}
                if not extras:
                    raise
                eventos = minimos
                await mudar(eventos)
            return {**nossa, "url": url, "ativa": True, "eventos": eventos, "acao": "corrigida", "so_eventos": funcionava}

        async def criar(lista: list[str]) -> dict[str, Any]:
            return await self._pedir("POST", "core/v1/webhook/subscription", json={
                "name": nome, "url": url, "events": lista, "enabled": True,
            }) or {}
        try:
            criada = await criar(eventos)
        except ErroHelenaApi:
            if not extras:
                raise
            eventos = minimos
            criada = await criar(eventos)
        return {"id": criada.get("id"), "nome": nome, "url": url, "ativa": True,
                "eventos": eventos, "acao": "criada"}

    async def remover_assinatura(self, id_assinatura: str) -> None:
        await self._pedir("DELETE", f"core/v1/webhook/subscription/{id_assinatura}")

    # ---------------------------------------------------------------- CRM
    async def paineis(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "crm/v2/panel", params={"IncludeDetails": "Steps", "PageSize": 100}) or {}
        saida = []
        for painel in dados.get("items", []) if isinstance(dados, dict) else []:
            etapas = sorted(painel.get("steps") or [], key=lambda e: e.get("position") or 0)
            saida.append({
                "id": painel.get("id"), "titulo": painel.get("title"), "tipo": painel.get("type"),
                "etapas": [{"id": e.get("id"), "titulo": e.get("title"), "inicial": bool(e.get("isInitial")),
                            "final": bool(e.get("isFinal"))} for e in etapas if not e.get("archived")],
            })
        return saida

    async def etiquetas(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "core/v1/tag") or []
        return [{"id": t.get("id"), "nome": t.get("name"), "cor": t.get("color")} for t in dados]

    async def atendente(self, id_usuario: str) -> dict[str, Any] | None:
        """Confere se o usuário existe NESTA conta da Helena. Aceita o id do atendente ou do usuário."""
        try:
            dados = await self._pedir("GET", f"core/v1/agent/{id_usuario}")
        except ErroHelenaApi as erro:
            if erro.motivo != "nao_encontrado":
                raise
            dados = None
        if not dados:
            try:
                lista = await self._pedir("GET", "core/v1/agent", params={"PageSize": 100}) or []
            except ErroHelenaApi as erro:
                if erro.motivo != "nao_encontrado":
                    raise
                lista = []
            itens = lista.get("items", []) if isinstance(lista, dict) else lista
            dados = next((a for a in itens if id_usuario in (a.get("id"), a.get("userId"))), None)
        if not dados:
            return None
        return {"id": dados.get("id"), "id_usuario": dados.get("userId") or dados.get("id"),
                "nome": dados.get("name") or dados.get("shortName") or "Usuário da Helena",
                "email": (dados.get("email") or "").strip().lower() or None}

    # ---------------------------------------------------------------- ações do atendimento
    async def arquivo_da_mensagem(self, id_mensagem: str) -> str | None:
        """Link do arquivo de uma mensagem (10/12: áudio ou vídeo que a equipe manda pelo celular chega no webhook sem o
        arquivo; consultada depois, a mensagem já traz o publicUrl)."""
        dados = await self._pedir("GET", f"chat/v1/message/{id_mensagem}") or {}
        arquivo = (dados.get("details") or {}).get("file") or {}
        return arquivo.get("publicUrl") or arquivo.get("publicUrlDownload") if isinstance(arquivo, dict) else None

    async def utm_da_sessao(self, id_sessao: str) -> dict[str, Any] | None:
        """O anúncio de origem da conversa (10/12: o TRACK não chega pelo webhook, mas a sessão guarda o utm)."""
        dados = await self._pedir("GET", f"chat/v2/session/{id_sessao}") or {}
        utm = dados.get("utm")
        return utm if isinstance(utm, dict) and utm else None

    async def sessao_completa(self, id_sessao: str) -> dict[str, Any]:
        """O atendimento com contato e canal (Mensagem Agendada): quem é, por qual número, e se a janela de 24 h do
        número oficial está aberta (windowStatus ACTIVE/EXPIRED)."""
        dados = await self._pedir("GET", f"chat/v2/session/{id_sessao}",
                                  params=[("includeDetails", "ContactDetails"), ("includeDetails", "ChannelDetails")]) or {}
        if not isinstance(dados, dict) or not dados.get("id"):
            raise ErroHelenaApi("nao_encontrado", f"atendimento {id_sessao}", 404)
        contato = dados.get("contactDetails") or {}
        canal = dados.get("channelDetails") or {}
        return {
            "id": str(dados["id"]), "status": dados.get("status"), "janela": dados.get("windowStatus"),
            "id_contato": dados.get("contactId") or contato.get("id"), "id_canal": dados.get("channelId") or canal.get("id"),
            "id_equipe": dados.get("departmentId"), "id_usuario": dados.get("userId"),
            "nome_contato": contato.get("name") or contato.get("nameWhatsapp") or None,
            "telefone": contato.get("phonenumber") or contato.get("phoneNumber") or None,
            "numero_canal": canal.get("humanId") or canal.get("number") or None,
            "tipo_canal_helena": canal.get("type") or None, "provedor": canal.get("provider") or None,
        }

    async def em_atendimento(self, max_paginas: int = 10) -> tuple[dict[str, str], bool]:
        """As conversas que alguém da equipe pegou (o "Meus" e o "Outros" da plataforma): {atendimento: id de quem atende}.
        O segundo valor diz se a lista veio inteira. O filtro é conferido aqui também: se vier outra situação, não conta."""
        pegas: dict[str, str] = {}
        for pagina in range(1, max_paginas + 1):
            dados = await self._pedir("GET", "chat/v2/session", params={"Status": "IN_PROGRESS", "PageNumber": pagina, "PageSize": 100}) or {}
            if not isinstance(dados, dict) or not isinstance(dados.get("items"), list):
                raise ErroHelenaApi("erro_helena", "a lista de atendimentos veio em outro formato")
            for s in dados["items"]:
                if s.get("id") and s.get("userId") and str(s.get("status") or "").upper() == "IN_PROGRESS":
                    pegas[str(s["id"])] = str(s["userId"])
            if not dados.get("hasMorePages") or not dados["items"]:
                return pegas, True
        return pegas, False

    async def ultima_do_contato(self, id_sessao: str) -> Any:
        """Hora da última mensagem que o CONTATO mandou neste atendimento (direção FROM_HUB), ou None. Mensagem Agendada:
        no número oficial a janela de 24 h fecha 24 h depois dela."""
        from datetime import datetime
        dados = await self._pedir("GET", f"chat/v1/session/{id_sessao}/message",
                                  params={"PageNumber": 1, "PageSize": 50, "OrderDirection": "DESCENDING"}) or {}
        itens = dados.get("items", []) if isinstance(dados, dict) else dados if isinstance(dados, list) else []
        mais_nova = None
        for item in itens:
            if not isinstance(item, dict) or str(item.get("direction") or "").upper() != "FROM_HUB":
                continue
            bruto = item.get("timestamp") or item.get("createdAt") or item.get("date")
            try:
                quando = datetime.fromisoformat(str(bruto).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if quando.tzinfo and (mais_nova is None or quando > mais_nova):
                mais_nova = quando
        return mais_nova

    async def enviar_por_numero(self, *, de: str, para: str, texto: str | None = None, url_arquivo: str | None = None,
                                id_modelo: str | None = None, parametros: dict[str, str] | None = None) -> str | None:
        """Mensagem para um telefone sem atendimento aberto (Mensagem Agendada pelo painel): abre o atendimento.
        No número oficial a conversa nova só começa com modelo aprovado."""
        from app.canal.sem_marca import sem_lawchat

        corpo: dict[str, Any]
        if id_modelo:
            corpo = {"templateId": id_modelo, **({"parameters": {k: sem_lawchat(v) for k, v in parametros.items()}}
                                                 if parametros else {})}
        elif url_arquivo:
            corpo = {"fileUrl": url_arquivo}
        else:
            corpo = {"text": sem_lawchat(texto)}
        dados = await self._pedir("POST", "chat/v1/message/send", json={
            "from": de, "to": para, "body": corpo, "options": {"forceStartSession": True}}) or {}
        return dados.get("id") if isinstance(dados, dict) else None

    async def contato_da_sessao(self, id_sessao: str) -> str | None:
        dados = await self._pedir("GET", f"chat/v2/session/{id_sessao}") or {}
        return dados.get("contactId")

    async def nome_do_contato(self, id_contato: str) -> str | None:
        """O webhook de mensagem não traz o nome; o cadastro do contato traz (nome salvo ou o do WhatsApp)."""
        dados = await self._pedir("GET", f"core/v1/contact/{id_contato}") or {}
        for valor in (dados.get("name"), dados.get("nameWhatsapp"), dados.get("nickName")):
            texto = str(valor or "").strip()
            if texto and not texto.replace("+", "").replace(" ", "").replace("-", "").isdigit():
                return texto[:120]
        return None

    async def card(self, id_card: str) -> dict[str, Any] | None:
        """Um card pelo id (GET v1). A listagem do painel pula card com a mesma hora de atualização de outros (paginação
        por data com empate): a varredura busca um por um os cards ligados que ficaram de fora (Alves, 12/12)."""
        dados = await self._pedir("GET", f"crm/v1/panel/card/{id_card}")
        return dados if isinstance(dados, dict) and dados.get("id") else None

    async def card_do_contato(self, id_painel: str, id_contato: str) -> str | None:
        dados = await self._pedir("GET", "crm/v2/panel/card", params={
            "PanelId": id_painel, "ContactId": id_contato, "PageSize": 5,
            "OrderBy": "createdAt", "OrderDirection": "DESCENDING"}) or {}
        itens = dados.get("items", []) if isinstance(dados, dict) else []
        abertos = [c for c in itens if c.get("status", "OPEN") == "OPEN"] or itens
        return abertos[0].get("id") if abertos else None

    async def criar_card(self, *, id_etapa: str, titulo: str, id_contato: str | None,
                         id_sessao: str | None, descricao: str | None = None) -> str:
        corpo: dict[str, Any] = {"stepId": id_etapa, "title": titulo[:500]}
        if descricao:
            corpo["description"] = descricao[:4000]
        if id_contato:
            corpo["contactIds"] = [id_contato]
        if id_sessao:
            corpo["sessionId"] = id_sessao
        dados = await self._pedir("POST", "crm/v2/panel/card", json=corpo) or {}
        if not dados.get("id"):
            raise ErroHelenaApi("erro_helena", "a Helena não devolveu o card criado")
        return dados["id"]

    async def mover_card(self, id_card: str, id_etapa: str) -> None:
        await self._pedir("PUT", f"crm/v3/panel/card/{id_card}", json={"fields": ["StepId"], "stepId": id_etapa})

    async def descrever_card(self, id_card: str, descricao: str) -> None:
        """Troca a descrição do card (o resumo do contrato assinado vai nela). Mesmo PUT v3 do mover_card, com o campo
        Description (suposição: o v3 aceita "fields": ["Description"] como aceita ["StepId"])."""
        await self._pedir("PUT", f"crm/v3/panel/card/{id_card}", json={"fields": ["Description"], "description": descricao[:4000]})

    @staticmethod
    def chave_da_etiqueta(nome: Any) -> str:
        """Nome da etiqueta sem emoji, acento, espaço e caixa: "📄 Contrato em Elaboração" = "Contrato em elaboracao"."""
        import unicodedata
        texto = unicodedata.normalize("NFKD", str(nome or "").casefold())
        return "".join(c for c in texto if c.isalnum() and not unicodedata.combining(c))

    async def ids_das_etiquetas(self, nomes: list[str], *, todas: bool = False) -> tuple[list[str], list[str]]:
        """(ids das etiquetas que já existem na conta com nome parecido, nomes que não existem). Sem isto, o nome com
        emoji diferente do da conta criava uma etiqueta repetida (26/11: "Contrato em Elaboração" duas vezes).

        A conta pode ter várias etiquetas com o mesmo nome (28/11: oito "🛒 Comercial" na conta da LawChat, criadas
        repetidas antes). Pôr usa a de nome exato e, sem ela, sempre a mesma (a última da lista, como antes e como sincronizar_conta.ids_das_etiquetas_padrao); `todas=True` (remover) devolve todas as cópias:
        remover só uma deixava no lead a "Comercial" de outra cópia depois de ele passar para Contratos."""
        if not hasattr(self, "_etiquetas_da_conta"):
            mapa: dict[str, list[str]] = {}
            exatos: dict[str, str] = {}
            try:
                for t in await self.etiquetas():
                    if t.get("id") and t.get("nome"):
                        mapa.setdefault(self.chave_da_etiqueta(t["nome"]), []).append(t["id"])
                        exatos[str(t["nome"]).strip()] = t["id"]
            except ErroHelenaApi:
                mapa, exatos = {}, {}
            self._etiquetas_da_conta = mapa
            self._etiquetas_exatas = exatos
        ids, faltam = [], []
        for nome in nomes:
            achados = self._etiquetas_da_conta.get(self.chave_da_etiqueta(nome)) or []
            # 16/12 (Gasparotto): a conta tinha "Desqualificado" (do n8n) e "❌ Desqualificado" (a nossa), mesma chave;
            # a última da lista era a antiga e o lead ganhava a etiqueta errada. Pôr prefere o nome exato.
            exato = getattr(self, "_etiquetas_exatas", {}).get(str(nome).strip())
            if not achados:
                faltam.append(nome)
            elif todas:
                ids += achados
            else:
                ids.append(exato if exato in achados else achados[-1])
        return list(dict.fromkeys(ids)), faltam

    async def etiquetar(self, id_contato: str, nomes: list[str], *, remover: bool = False) -> None:
        """Pelo id da etiqueta da conta (como o n8n). Nome que a conta não tem vai pelo nome (pôr cria; remover não)."""
        if not nomes:
            return
        operacao = "DeleteIfExists" if remover else "InsertIfNotExists"
        ids, faltam = await self.ids_das_etiquetas(nomes, todas=remover)
        if faltam and not remover:
            ids, faltam = await self._criar_padrao_com_cor(ids, faltam)
        if ids:
            await self._pedir("POST", f"core/v1/contact/{id_contato}/tags", json={"tagIds": ids, "operation": operacao})
        if faltam:                                   # remover pelo nome nunca cria; pôr pelo nome só a que a conta não tem
            await self._pedir("POST", f"core/v1/contact/{id_contato}/tags", json={"tagNames": faltam, "operation": operacao})

    async def _criar_padrao_com_cor(self, ids: list[str], faltam: list[str]) -> tuple[list[str], list[str]]:
        """Etiqueta padrão da LawChat que a conta ainda não tem (ex.: "🟠 IA Pausada" na 1ª pausa): cria com a cor dela
        antes de pôr (pelo nome, a Helena criaria sem cor). Falhou: segue pelo nome, como antes."""
        from app.gestao.sincronizar_conta import ETIQUETAS_PADRAO, criar_etiqueta
        cores = {self.chave_da_etiqueta(n): c for n, c in ETIQUETAS_PADRAO}
        restam: list[str] = []
        for nome in faltam:
            cor = cores.get(self.chave_da_etiqueta(nome))
            feita: dict[str, Any] = {}
            if cor:
                try:
                    feita = await criar_etiqueta(self, nome, cor)
                except ErroHelenaApi:
                    feita = {}
            if feita.get("id"):
                ids.append(feita["id"])
                getattr(self, "_etiquetas_da_conta", {}).setdefault(self.chave_da_etiqueta(nome), []).append(feita["id"])
                getattr(self, "_etiquetas_exatas", {})[str(nome).strip()] = feita["id"]
            else:
                restam.append(nome)
        return ids, restam

    async def nota(self, id_sessao: str, texto: str) -> None:
        await self._pedir("POST", f"chat/v1/session/{id_sessao}/note", json={"text": texto[:4000]})

    async def nota_inteira(self, id_sessao: str, texto: str) -> str | None:
        """A nota sem o corte acima (ele é nosso: a documentação da plataforma não diz o máximo). Devolve o texto que ficou
        guardado (o da resposta ou, se ela não trouxe, o da nota lida de volta), para quem chama conferir se entrou tudo;
        None se não deu para saber."""
        dados = await self._pedir("POST", f"chat/v1/session/{id_sessao}/note", json={"text": texto})

        def guardado(d: Any) -> str | None:
            t = d.get("text") if isinstance(d, dict) else None
            return t if isinstance(t, str) and t.strip() else None
        if guardado(dados) or not isinstance(dados, dict) or not dados.get("id"):
            return guardado(dados)
        try:
            return guardado(await self._pedir("GET", f"chat/v1/session/note/{dados['id']}"))
        except ErroHelenaApi:                            # a nota já entrou: a conferência nunca derruba a ação
            return None

    async def transferir(self, id_sessao: str, id_equipe: str) -> None:
        await self._pedir("PUT", f"chat/v1/session/{id_sessao}/transfer", json={
            "type": "DEPARTMENT", "newDepartmentId": id_equipe, "options": {"stopBotInExecution": True}})

    async def concluir(self, id_sessao: str) -> None:
        """Conclui o atendimento; reabre sozinho se o lead voltar a falar (app/conclusao.py)."""
        await self._pedir("PUT", f"chat/v1/session/{id_sessao}/complete",
                          json={"reactivateOnNewMessage": True, "stopBotInExecution": False})

    async def sessao_da_mensagem(self, id_mensagem: str) -> str | None:
        """O atendimento em que uma mensagem enviada caiu (o envio pode ter aberto um atendimento novo)."""
        dados = await self._pedir("GET", f"chat/v1/message/{id_mensagem}") or {}
        if not isinstance(dados, dict):
            return None
        sessao = dados.get("session") if isinstance(dados.get("session"), dict) else {}
        valor = dados.get("sessionId") or sessao.get("id")
        return str(valor) if valor else None

    async def enviar_no_atendimento(self, id_sessao: str, *, texto: str | None = None, url_arquivo: str | None = None,
                                    id_canal: str | None = None) -> str | None:
        """Mensagem no atendimento do lead (link do contrato, confirmação de assinatura, lembrete)."""
        from app.canal.sem_marca import sem_lawchat

        texto = sem_lawchat(texto)              # "LawChat" nunca vai ao lead (regra do dono, 07/12)
        corpo: dict[str, Any] = {"text": texto} if texto is not None else {"fileUrl": url_arquivo}
        if id_canal:
            corpo["channelId"] = id_canal
        dados = await self._pedir("POST", f"chat/v1/session/{id_sessao}/message", json=corpo) or {}
        return dados.get("id") if isinstance(dados, dict) else None

    async def status_da_mensagem(self, id_mensagem: str) -> dict[str, Any]:
        """Entrega de uma mensagem enviada (o envio é assíncrono): status (QUEUED, SENT, DELIVERED, READ, FAILED)
        e failureReason."""
        dados = await self._pedir("GET", f"chat/v1/message/{id_mensagem}/status")
        return dados if isinstance(dados, dict) else {}

    async def enviar_modelo_no_atendimento(self, id_sessao: str, id_modelo: str, parametros: dict[str, str] | None = None) -> str | None:
        """Modelo aprovado no atendimento: único jeito de falar no número oficial depois de 24 h sem resposta."""
        from app.canal.sem_marca import sem_lawchat

        parametros = {k: (sem_lawchat(v) if isinstance(v, str) else v) for k, v in (parametros or {}).items()}
        dados = await self._pedir("POST", f"chat/v1/session/{id_sessao}/message",
                                  json={"templateId": id_modelo, **({"parameters": parametros} if parametros else {})}) or {}
        return dados.get("id") if isinstance(dados, dict) else None

    async def modelos_aprovados(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "chat/v1/template", params={"ApprovedOnly": "true", "PageSize": 100}) or {}
        itens = dados.get("items", dados) if isinstance(dados, dict) else dados
        return [{"id": t.get("id"), "nome": t.get("name"), "texto": t.get("text"), "canal": t.get("channelId"),
                 "parametros": [p.get("name") for p in t.get("params") or [] if isinstance(p, dict)]}
                for t in itens or [] if isinstance(t, dict)]

    async def modelos_do_canal(self, id_canal_helena: str | None) -> list[dict[str, Any]]:
        """Modelos (mensagens aprovadas pela Meta) de UM número, aprovados ou não, para o follow-up do número oficial
        escolher por etapa (docs/API_OFICIAL.md, 5.2). A rota antiga (modelos_aprovados) traz os da conta inteira, e um
        modelo de outro número falha no envio."""
        params: dict[str, Any] = {"PageSize": 100, "IncludeDetails": "All"}
        if id_canal_helena:
            params["ChannelId"] = id_canal_helena
        # Página a página (17/12: o Sousa & Costa tem de 107 a 502 modelos por número; só a 1ª página escondia a
        # cadência de follow-up). Para na página incompleta ou quando a Helena repete a mesma página.
        itens: list[Any] = []
        vistos: set[str] = set()
        for pagina in range(1, PAGINAS_DE_MODELOS + 1):
            dados = await self._pedir("GET", "chat/v1/template", params={**params, "PageNumber": pagina}) or {}
            lote = dados.get("items") if isinstance(dados, dict) else dados
            lote = lote if isinstance(lote, list) else []
            novos = [t for t in lote if isinstance(t, dict) and t.get("id") and str(t["id"]) not in vistos]
            vistos.update(str(t["id"]) for t in novos)
            itens += novos
            if len(lote) < 100 or not novos:
                break
        saida = []
        for t in itens:
            if not isinstance(t, dict) or not t.get("id"):
                continue
            canal = t.get("channelId")
            if id_canal_helena and canal and str(canal) != str(id_canal_helena):
                continue
            saida.append({"id": str(t["id"]), "nome": t.get("name") or "", "texto": t.get("text") or "",
                          "situacao": situacao_do_modelo(t.get("status")), "categoria": categoria_do_modelo(t.get("category")),
                          "parametros": [p.get("name") for p in t.get("params") or [] if isinstance(p, dict)]})
        return saida

    async def enviar_sem_atendimento(self, *, de: str, para: str, texto: str, ref_id: str | None = None) -> str | None:
        """Mensagem para um número fora de atendimento aberto (aviso à equipe), sem abrir atendimento visível."""
        dados = await self._pedir("POST", "chat/v1/message/send", json={
            "from": de, "to": para, "body": {"text": texto, **({"refId": ref_id} if ref_id else {})},
            "options": {"enableBot": False, "hiddenSession": True, "forceStartSession": True}}) or {}
        return dados.get("id") if isinstance(dados, dict) else None

    async def contato_com_etiqueta(self, *, telefone: str, nome: str | None, etiquetas: list[str]) -> str | None:
        """Cria ou atualiza o contato pelo telefone (upsert, como o CRIA O CONTATO do n8n da Inlead) e põe as etiquetas
        sem tirar as que ele já tem. Devolve o id do contato."""
        corpo: dict[str, Any] = {"phoneNumber": telefone, "options": {
            "upsert": True, "upsertTagOperation": "INSERTIFNOTEXISTS", "tagNames": etiquetas}}
        if nome:
            corpo["name"] = nome
        dados = await self._pedir("POST", "core/v1/contact", json=corpo) or {}
        return dados.get("id") if isinstance(dados, dict) else None

    async def login_integrado(self, *, email: str, id_conta: str, destino: str | None = None) -> dict[str, Any]:
        """POST auth/v1/login/authenticate (Login integrado): devolve o link de uso único que abre a Helena já
        logada na conta id_conta (tenantId) como o usuário do e-mail. Só no servidor: o token não vai ao navegador.
        O link (urlRedirect) carrega um código de acesso: nunca registrar em log."""
        corpo: dict[str, Any] = {"email": email, "tenantId": id_conta}
        if destino:
            corpo["redirectUrl"] = destino
        dados = await self._pedir("POST", "auth/v1/login/authenticate", json=corpo)
        return dados if isinstance(dados, dict) else {}

    async def equipes(self) -> list[dict[str, Any]]:
        dados = await self._pedir("GET", "core/v2/department", params={"PageSize": 100}) or {}
        itens = dados.get("items", dados) if isinstance(dados, dict) else dados
        return [{"id": d.get("id"), "nome": d.get("name"), "padrao": bool(d.get("isDefault"))} for d in itens or []]


class HelenaParceiro(HelenaConta):
    """Token de Parceiro: gestão de contas (só a equipe LawChat usa)."""

    async def empresas(self, busca: str = "", pagina: int = 1, por_pagina: int = 50) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"PageSize": por_pagina, "PageNumber": pagina}
        if busca:
            params["SearchableText"] = busca
        dados = await self._pedir("GET", "core/v1/company", params=params) or {}
        return [{"id": c.get("id"), "nome": c.get("name") or c.get("legalName"), "ativa": bool(c.get("active")),
                 "email": c.get("email"), "telefone": c.get("phoneNumberFormatted") or c.get("phoneNumber")}
                for c in (dados.get("items", []) if isinstance(dados, dict) else [])]

    async def todas_as_empresas_completas(self, limite_paginas: int = 20) -> list[dict[str, Any]]:
        """Todas as contas do parceiro como a Helena devolve (documentId, legalName, address...), página a página
        (100 por página, até limite_paginas). Sem repetir id."""
        vistas: dict[str, dict[str, Any]] = {}
        for pagina in range(1, limite_paginas + 1):
            dados = await self._pedir("GET", "core/v1/company", params={"PageSize": 100, "PageNumber": pagina}) or {}
            lote = [c for c in (dados.get("items", []) if isinstance(dados, dict) else dados or []) if isinstance(c, dict)]
            novas = [c for c in lote if c.get("id") and str(c["id"]) not in vistas]
            for c in novas:
                vistas[str(c["id"])] = c
            if len(lote) < 100 or not novas:        # última página (ou a Helena ignorou a paginação)
                break
        return list(vistas.values())

    async def todas_as_empresas(self, limite_paginas: int = 20) -> list[dict[str, Any]]:
        """Todas as contas do parceiro, resumidas (id, nome, ativa, e-mail, telefone)."""
        return [{"id": c.get("id"), "nome": c.get("name") or c.get("legalName"), "ativa": bool(c.get("active")),
                 "email": c.get("email"), "telefone": c.get("phoneNumberFormatted") or c.get("phoneNumber")}
                for c in await self.todas_as_empresas_completas(limite_paginas)]

    async def criar_token(self, id_empresa: str, nome: str = "LawChat IA") -> str:
        dados = await self._pedir("POST", f"core/v1/company/{id_empresa}/tokens", json={"name": nome}) or {}
        token = dados.get("token")
        if not token:
            raise ErroHelenaApi("erro_helena", "a Helena não devolveu o token")
        return token
