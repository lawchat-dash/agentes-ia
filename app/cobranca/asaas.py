"""Recarga de créditos de IA pelo Asaas (11/12, dono: "Pix, cartão, recarga automática, Pix Automático, tudo da API").

Ligado com AGENTESIA_GATEWAY_RECARGA=asaas e AGENTESIA_ASAAS_API_KEY (chave de produção do Asaas; AGENTESIA_ASAAS_URL
troca para o sandbox: https://api-sandbox.asaas.com). O webhook (POST /api/pagamentos/asaas/webhook) confirma o
pagamento com AGENTESIA_ASAAS_WEBHOOK_TOKEN.

Como a cobrança aparece no Asaas (dono: "identificável e filtrável para ver quanto faturo com token"):
  - descrição sempre começa com "Créditos de IA LawChat" (DESCRICAO), seguida do escritório e do valor;
  - externalReference = "recarga_ia:<id da recarga>" (PREFIXO_REF): filtrável na API e no relatório;
  - o cliente do Asaas é criado com externalReference "lawchat_escritorio:<id>" e no grupo "LawChat IA" (GRUPO).

Formas de pagar:
  - Pix avulso: cobrança PIX + QR Code e copia e cola na tela; o webhook credita.
  - Cartão: os dados do cartão passam pelo servidor só para virar token no Asaas (POST /v3/creditCard/tokenizeCreditCard);
    número e CVV nunca são gravados nem registrados em log. Guardamos o token, a bandeira e os 4 últimos dígitos.
  - Link do Asaas (fatura com Pix, cartão ou boleto à escolha do cliente).
  - Recarga automática: saldo disponível abaixo do gatilho -> cobra o valor escolhido no cartão salvo (um por vez, com
    teto por mês; 3 recusas seguidas desligam e avisam).
  - Pix Automático: autorização mensal de valor fixo (o cliente autoriza no app do banco pagando o primeiro Pix); o
    Asaas cria as cobranças do mês e o webhook credita cada uma.

Os dados do Asaas do escritório ficam em agentesia_escritorios.config->'asaas' (sem tabela nova):
  {cliente_id, documento, cartao:{token, bandeira, final, titular, ip, salvo_em, valido},
   recarga_auto:{ligada, gatilho_brl, valor_brl, limite_mes_brl, falhas, ultima_falha},
   pix_automatico:{id, status, valor_brl, payload, qr, assinatura, criada_em, atualizada_em}}
O token do cartão nunca sai para o painel.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

log = logging.getLogger(__name__)

DESCRICAO = "Créditos de IA LawChat"
PREFIXO_REF = "recarga_ia:"
PREFIXO_CLIENTE = "lawchat_escritorio:"
GRUPO = "LawChat IA"
URL_PADRAO = "https://api.asaas.com"
FALHAS_PARA_DESLIGAR = 3
INTERVALO_AUTO_MIN = 20           # minutos entre duas recargas automáticas do mesmo escritório


class ErroAsaas(Exception):
    """Erro devolvido pelo Asaas, com a mensagem pronta para mostrar ao cliente."""

    def __init__(self, mensagem: str, status: int | None = None, codigo: str | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem, self.status, self.codigo = mensagem, status, codigo


def ligado() -> bool:
    return (os.environ.get("AGENTESIA_GATEWAY_RECARGA") or "").strip().lower() == "asaas" and bool(chave())


def chave() -> str:
    return (os.environ.get("AGENTESIA_ASAAS_API_KEY") or "").strip()


def referencia(id_recarga: str) -> str:
    return f"{PREFIXO_REF}{id_recarga}"


def id_da_referencia(ref: str | None) -> str | None:
    """'recarga_ia:<uuid>' -> uuid (aceita também o uuid puro, das recargas antigas)."""
    if not ref:
        return None
    ref = str(ref)
    if ref.startswith(PREFIXO_REF):
        ref = ref[len(PREFIXO_REF):]
    return ref if re.fullmatch(r"[0-9a-fA-F-]{36}", ref) else None


def so_digitos(texto: Any) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def documento_valido(doc: str) -> bool:
    d = so_digitos(doc)
    if len(d) == 11 and len(set(d)) > 1:
        for n in (9, 10):
            soma = sum(int(d[i]) * (n + 1 - i) for i in range(n))
            if (soma * 10 % 11) % 10 != int(d[n]):
                return False
        return True
    if len(d) == 14 and len(set(d)) > 1:
        for n, pesos in ((12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]), (13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])):
            resto = sum(int(d[i]) * pesos[i] for i in range(n)) % 11
            if (0 if resto < 2 else 11 - resto) != int(d[n]):
                return False
        return True
    return False


# ============================================================================ cliente HTTP
class ApiAsaas:
    """Chamadas à API v3 do Asaas. Cabeçalho `access_token`; tempo longo para o cartão (o Asaas pede >= 60 s)."""

    def __init__(self, chave_api: str | None = None, url: str | None = None, http: httpx.AsyncClient | None = None) -> None:
        self._chave = chave_api if chave_api is not None else chave()
        self._url = (url or os.environ.get("AGENTESIA_ASAAS_URL") or URL_PADRAO).rstrip("/")
        self._http = http

    async def pedir(self, metodo: str, caminho: str, corpo: dict[str, Any] | None = None,
                    params: dict[str, Any] | None = None, tempo_s: float = 30.0) -> dict[str, Any]:
        if not self._chave:
            raise ErroAsaas("Pagamento online ainda não configurado. Fale com a equipe LawChat.")
        cabecalhos = {"access_token": self._chave, "User-Agent": "LawChat-IA", "Content-Type": "application/json"}
        url = f"{self._url}/v3/{caminho.lstrip('/')}"
        dono = self._http is None
        http = self._http or httpx.AsyncClient(timeout=tempo_s)
        try:
            resposta = await http.request(metodo, url, headers=cabecalhos, json=corpo, params=params, timeout=tempo_s)
        except httpx.HTTPError as erro:
            log.warning("asaas: falha de rede em %s %s: %s", metodo, caminho, type(erro).__name__)
            raise ErroAsaas("Não foi possível falar com o Asaas agora. Tente de novo em instantes.") from erro
        finally:
            if dono:
                await http.aclose()
        try:
            dados = resposta.json() if resposta.content else {}
        except ValueError:
            dados = {}
        if resposta.status_code >= 400:
            erros = dados.get("errors") if isinstance(dados, dict) else None
            primeiro = erros[0] if isinstance(erros, list) and erros else {}
            descricao = (primeiro.get("description") if isinstance(primeiro, dict) else None) or "Pagamento recusado."
            log.info("asaas: %s %s -> %s (%s)", metodo, caminho, resposta.status_code,
                     primeiro.get("code") if isinstance(primeiro, dict) else None)
            raise ErroAsaas(descricao, resposta.status_code, primeiro.get("code") if isinstance(primeiro, dict) else None)
        return dados if isinstance(dados, dict) else {"data": dados}


# ============================================================================ config do escritório
async def config_asaas(conexao: Any, id_escritorio: str) -> dict[str, Any]:
    bruto = await conexao.fetchval("select config->'asaas' from agentesia_escritorios where id = $1::uuid", id_escritorio)
    if isinstance(bruto, str):
        bruto = json.loads(bruto)
    return bruto if isinstance(bruto, dict) else {}


async def gravar_config(conexao: Any, id_escritorio: str, parte: dict[str, Any]) -> None:
    """Junta `parte` em config.asaas (chave a chave no primeiro nível; None apaga a chave)."""
    atual = await config_asaas(conexao, id_escritorio)
    for k, v in parte.items():
        if v is None:
            atual.pop(k, None)
        else:
            atual[k] = v
    await conexao.execute(
        """update agentesia_escritorios set config = jsonb_set(coalesce(config, '{}'::jsonb), '{asaas}', $2::jsonb, true),
                  atualizado_em = now() where id = $1::uuid""",
        id_escritorio, json.dumps(atual, ensure_ascii=False, default=str))


def para_painel(cfg: dict[str, Any]) -> dict[str, Any]:
    """O que o painel pode ver (sem token do cartão, sem payload interno)."""
    cartao = cfg.get("cartao") or {}
    auto = cfg.get("recarga_auto") or {}
    pix = cfg.get("pix_automatico") or {}
    return {
        "cartao": {"bandeira": cartao.get("bandeira"), "final": cartao.get("final"), "titular": cartao.get("titular"),
                   "salvo_em": cartao.get("salvo_em"), "valido": cartao.get("valido", True)} if cartao.get("token") else None,
        "recarga_auto": {"ligada": bool(auto.get("ligada")), "gatilho_brl": auto.get("gatilho_brl"),
                         "valor_brl": auto.get("valor_brl"), "limite_mes_brl": auto.get("limite_mes_brl"),
                         "falhas": auto.get("falhas") or 0, "ultima_falha": auto.get("ultima_falha")},
        "pix_automatico": ({k: pix.get(k) for k in ("status", "valor_brl", "payload", "qr", "criada_em", "atualizada_em")}
                           if pix.get("id") else None),
        "tem_documento": bool(cfg.get("documento") or cfg.get("cliente_id")),
    }


async def _dados_da_conta(conexao: Any, id_escritorio: str) -> dict[str, Any]:
    linha = await conexao.fetchrow(
        "select nome, coalesce(dados_helena->'conta', '{}'::jsonb) as conta from agentesia_escritorios where id = $1::uuid",
        id_escritorio)
    if not linha:
        raise ErroAsaas("Escritório não encontrado.")
    conta = linha["conta"]
    if isinstance(conta, str):
        conta = json.loads(conta)
    return {"nome": linha["nome"], **(conta if isinstance(conta, dict) else {})}


async def garantir_cliente(conexao: Any, api: ApiAsaas, id_escritorio: str, documento: str | None = None) -> str:
    """Id do cliente (cus_...) do escritório no Asaas: o guardado, o achado pela referência ou um novo."""
    cfg = await config_asaas(conexao, id_escritorio)
    if cfg.get("cliente_id"):
        return str(cfg["cliente_id"])
    ref = f"{PREFIXO_CLIENTE}{id_escritorio}"
    achados = await api.pedir("GET", "customers", params={"externalReference": ref, "limit": 1})
    existentes = [c for c in achados.get("data") or [] if isinstance(c, dict) and not c.get("deleted")]
    conta = await _dados_da_conta(conexao, id_escritorio)
    doc = so_digitos(documento or cfg.get("documento") or conta.get("documento"))
    if not existentes and documento_valido(doc):
        # 11/12 (dono): o escritório pode já ser cliente no Asaas (mesmo CNPJ): usa o cadastro que existe
        pelo_doc = await api.pedir("GET", "customers", params={"cpfCnpj": doc, "limit": 10})
        existentes = [c for c in pelo_doc.get("data") or [] if isinstance(c, dict) and not c.get("deleted")]
    if existentes:
        cliente_id = str(existentes[0]["id"])
        if doc and not cfg.get("documento"):
            await gravar_config(conexao, id_escritorio, {"documento": doc})
    else:
        if not documento_valido(doc):
            raise ErroAsaas("Informe o CPF ou CNPJ do escritório para emitir a cobrança.", 422, "sem_documento")
        endereco = conta.get("endereco") if isinstance(conta.get("endereco"), dict) else {}
        corpo = {"name": (conta.get("razao_social") or conta.get("nome") or "Escritório")[:100], "cpfCnpj": doc,
                 "externalReference": ref, "groupName": GRUPO, "notificationDisabled": True,
                 "observations": "Cliente LawChat IA (recarga de créditos de IA)"}
        if conta.get("email_contato"):
            corpo["email"] = conta["email_contato"]
        if so_digitos(conta.get("telefone")):
            corpo["mobilePhone"] = so_digitos(conta.get("telefone"))[-11:]
        if so_digitos(endereco.get("zipcode")):
            corpo["postalCode"] = so_digitos(endereco.get("zipcode"))
            corpo["addressNumber"] = str(endereco.get("number") or "s/n")[:10]
        criado = await api.pedir("POST", "customers", corpo)
        cliente_id = str(criado["id"])
        doc_guardar = doc
        await gravar_config(conexao, id_escritorio, {"documento": doc_guardar})
    await gravar_config(conexao, id_escritorio, {"cliente_id": cliente_id})
    return cliente_id


CAMPOS_TITULAR = ("name", "email", "cpfCnpj", "postalCode", "addressNumber", "phone")


async def dados_titular(conexao: Any, id_escritorio: str) -> dict[str, str]:
    """Titular do cartão a partir da conta (dados da Helena + documento guardado): o cliente não digita de novo."""
    cfg = await config_asaas(conexao, id_escritorio)
    conta = await _dados_da_conta(conexao, id_escritorio)
    endereco = conta.get("endereco") if isinstance(conta.get("endereco"), dict) else {}
    doc = so_digitos(cfg.get("documento") or conta.get("documento"))
    titular = {"name": (conta.get("razao_social") or conta.get("nome") or "").strip(),
               "email": (conta.get("email_contato") or "").strip(),
               "cpfCnpj": doc if documento_valido(doc) else "",
               "postalCode": so_digitos(endereco.get("zipcode")) if len(so_digitos(endereco.get("zipcode"))) == 8 else "",
               "addressNumber": str(endereco.get("number") or "").strip()[:10],
               "phone": so_digitos(conta.get("telefone"))[-11:] if len(so_digitos(conta.get("telefone"))) >= 10 else ""}
    return titular


def titular_para_painel(t: dict[str, str]) -> dict[str, Any]:
    """O que a tela mostra do titular (documento e telefone mascarados) e o que falta pedir."""
    doc = t.get("cpfCnpj") or ""
    return {"nome": t.get("name") or None, "email": t.get("email") or None,
            "documento": (f"{doc[:2]}.***.***/****-{doc[-2:]}" if len(doc) == 14 else f"***.{doc[3:6]}.***-{doc[-2:]}") if doc else None,
            "faltando": [k for k in CAMPOS_TITULAR if not t.get(k)]}


def _descricao(nome_escritorio: str, valor: float, extra: str = "") -> str:
    texto = f"{DESCRICAO} · {nome_escritorio} · R$ {valor:.2f}".replace(".", ",", 0)
    return (texto + (f" · {extra}" if extra else ""))[:500]


def _hoje() -> date:
    return datetime.now(timezone(timedelta(hours=-3))).date()


# ============================================================================ cobranças
async def cobrar_pix(conexao: Any, api: ApiAsaas, recarga: dict[str, Any], nome_escritorio: str,
                     documento: str | None = None) -> dict[str, Any]:
    """Cobrança Pix: devolve os campos para gravar na recarga (id_externo, link, copia e cola, QR, vencimento)."""
    cliente = await garantir_cliente(conexao, api, str(recarga["id_escritorio"]), documento)
    pagamento = await api.pedir("POST", "payments", {
        "customer": cliente, "billingType": "PIX", "value": float(recarga["valor_brl"]),
        "dueDate": (_hoje() + timedelta(days=1)).isoformat(),
        "description": _descricao(nome_escritorio, float(recarga["valor_brl"]), "Pix"),
        "externalReference": referencia(str(recarga["id"]))})
    qr = await api.pedir("GET", f"payments/{pagamento['id']}/pixQrCode")
    return {"id_externo": pagamento["id"], "metodo": "pix", "url_pagamento": pagamento.get("invoiceUrl"),
            "pix_copia_cola": qr.get("payload"), "pix_qr_base64": qr.get("encodedImage"),
            "vencimento": _data_hora(qr.get("expirationDate")) or _data_hora(pagamento.get("dueDate")),
            "status": pagamento.get("status")}


async def cobrar_link(conexao: Any, api: ApiAsaas, recarga: dict[str, Any], nome_escritorio: str,
                      documento: str | None = None) -> dict[str, Any]:
    """Fatura do Asaas em que o cliente escolhe Pix, cartão ou boleto (billingType UNDEFINED)."""
    cliente = await garantir_cliente(conexao, api, str(recarga["id_escritorio"]), documento)
    pagamento = await api.pedir("POST", "payments", {
        "customer": cliente, "billingType": "UNDEFINED", "value": float(recarga["valor_brl"]),
        "dueDate": (_hoje() + timedelta(days=3)).isoformat(),
        "description": _descricao(nome_escritorio, float(recarga["valor_brl"]), "fatura"),
        "externalReference": referencia(str(recarga["id"]))})
    return {"id_externo": pagamento["id"], "metodo": "boleto", "url_pagamento": pagamento.get("invoiceUrl"),
            "vencimento": _data_hora(pagamento.get("dueDate")), "status": pagamento.get("status")}


async def tokenizar_cartao(conexao: Any, api: ApiAsaas, id_escritorio: str, cartao: dict[str, Any],
                           titular: dict[str, Any], ip: str, guardar: bool = True) -> dict[str, Any]:
    """Transforma o cartão em token no Asaas e guarda só token, bandeira e final. Os dados do cartão não ficam.
    Com guardar=False (cartão só desta vez) nem o token fica: volta para quem chamou cobrar."""
    base = await dados_titular(conexao, id_escritorio)
    titular = {k: (titular.get(k) or base.get(k) or "") for k in CAMPOS_TITULAR}
    faltando = [k for k in CAMPOS_TITULAR if not titular.get(k)]
    if faltando:
        raise ErroAsaas("Complete os dados do titular do cartão.", 422, "titular_incompleto")
    cliente = await garantir_cliente(conexao, api, id_escritorio, titular.get("cpfCnpj"))
    resposta = await api.pedir("POST", "creditCard/tokenizeCreditCard", {
        "customer": cliente,
        "creditCard": {"holderName": cartao["titular"], "number": so_digitos(cartao["numero"]),
                       "expiryMonth": str(cartao["mes"]).zfill(2), "expiryYear": str(cartao["ano"]),
                       "ccv": so_digitos(cartao["cvv"])},
        "creditCardHolderInfo": {k: v for k, v in titular.items() if v},
        "remoteIp": ip}, tempo_s=60.0)
    salvo = {"token": resposta["creditCardToken"], "bandeira": resposta.get("creditCardBrand"),
             "final": resposta.get("creditCardNumber"), "titular": cartao["titular"][:60], "ip": ip,
             "salvo_em": datetime.now(timezone.utc).isoformat(), "valido": True}
    if guardar:
        await gravar_config(conexao, id_escritorio, {"cartao": salvo})
    return salvo


async def cobrar_cartao_salvo(conexao: Any, api: ApiAsaas, recarga: dict[str, Any], nome_escritorio: str,
                              ip: str | None = None, automatica: bool = False,
                              cartao: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cobra a recarga no cartão salvo, ou no `cartao` recebido (na hora; recusa = ErroAsaas e a cobrança não fica no
    Asaas)."""
    id_escritorio = str(recarga["id_escritorio"])
    cfg = await config_asaas(conexao, id_escritorio)
    cartao = cartao or cfg.get("cartao") or {}
    if not cartao.get("token"):
        raise ErroAsaas("Nenhum cartão salvo. Cadastre um cartão primeiro.", 422, "sem_cartao")
    cliente = await garantir_cliente(conexao, api, id_escritorio)
    pagamento = await api.pedir("POST", "payments", {
        "customer": cliente, "billingType": "CREDIT_CARD", "value": float(recarga["valor_brl"]),
        "dueDate": _hoje().isoformat(),
        "description": _descricao(nome_escritorio, float(recarga["valor_brl"]),
                                  "recarga automática" if automatica else "cartão"),
        "externalReference": referencia(str(recarga["id"])),
        "creditCardToken": cartao["token"], "remoteIp": ip or cartao.get("ip") or "127.0.0.1"}, tempo_s=60.0)
    return {"id_externo": pagamento["id"], "metodo": "cartao", "url_pagamento": pagamento.get("invoiceUrl"),
            "status": pagamento.get("status")}


def _data_hora(valor: Any) -> datetime | None:
    if not valor:
        return None
    texto = str(valor)
    for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto[:19] if " " in texto else texto[:10], formato).replace(
                tzinfo=timezone(timedelta(hours=-3)))
        except ValueError:
            continue
    return None


PAGO = {"CONFIRMED", "RECEIVED", "RECEIVED_IN_CASH"}


# ============================================================================ Pix Automático
async def criar_pix_automatico(conexao: Any, api: ApiAsaas, id_escritorio: str, valor: float,
                               nome_escritorio: str) -> dict[str, Any]:
    """Autorização mensal de valor fixo (SUBSCRIPTION: o Asaas cria a cobrança de cada mês). O cliente autoriza pagando
    o primeiro Pix (QR devolvido aqui); depois, cada mês, o webhook credita a recarga."""
    cliente = await garantir_cliente(conexao, api, id_escritorio)
    contrato = f"LCIA{id_escritorio.replace('-', '')[:24]}{datetime.now().strftime('%m%y')}"[:35]
    resposta = await api.pedir("POST", "pix/automatic/authorizations", {
        "customerId": cliente, "frequency": "MONTHLY", "contractId": contrato,
        "startDate": (_hoje() + timedelta(days=30)).isoformat(), "value": round(valor, 2),
        "paymentCreationMode": "SUBSCRIPTION", "description": DESCRICAO[:35],
        "immediateQrCode": {"expirationSeconds": 86400, "originalValue": round(valor, 2),
                            "description": _descricao(nome_escritorio, valor, "1ª recarga do Pix Automático")[:140]}})
    salvo = {"id": resposta.get("id"), "status": resposta.get("status") or "CREATED", "valor_brl": round(valor, 2),
             "contrato": contrato, "payload": resposta.get("payload"), "qr": resposta.get("encodedImage"),
             "assinatura": resposta.get("subscriptionId"),
             "criada_em": datetime.now(timezone.utc).isoformat(), "atualizada_em": datetime.now(timezone.utc).isoformat()}
    await gravar_config(conexao, id_escritorio, {"pix_automatico": salvo})
    return salvo


async def cancelar_pix_automatico(conexao: Any, api: ApiAsaas, id_escritorio: str) -> None:
    cfg = await config_asaas(conexao, id_escritorio)
    pix = cfg.get("pix_automatico") or {}
    if pix.get("id") and pix.get("status") in ("CREATED", "ACTIVE"):
        await api.pedir("DELETE", f"pix/automatic/authorizations/{pix['id']}")
    await gravar_config(conexao, id_escritorio, {"pix_automatico": None})


async def escritorio_do_pix_automatico(conexao: Any, id_autorizacao: str | None = None, assinatura: str | None = None,
                                       contrato: str | None = None) -> str | None:
    if not (id_autorizacao or assinatura or contrato):
        return None
    valor = await conexao.fetchval(
        """select id::text from agentesia_escritorios
            where ($1::text is not null and config->'asaas'->'pix_automatico'->>'id' = $1)
               or ($2::text is not null and config->'asaas'->'pix_automatico'->>'assinatura' = $2)
               or ($3::text is not null and config->'asaas'->'pix_automatico'->>'contrato' = $3)
            limit 1""", id_autorizacao, assinatura, contrato)
    return str(valor) if valor else None


async def evento_pix_automatico(conexao: Any, corpo: dict[str, Any]) -> str:
    """Webhook PIX_AUTOMATIC_RECURRING_*: atualiza a situação da autorização do escritório."""
    evento = str(corpo.get("event") or "")
    aut = corpo.get("authorization") if isinstance(corpo.get("authorization"), dict) else {}
    instrucao = corpo.get("paymentInstruction") if isinstance(corpo.get("paymentInstruction"), dict) else {}
    id_aut = aut.get("id") or ((instrucao.get("authorization") or {}).get("id") if isinstance(instrucao.get("authorization"), dict) else None)
    id_escritorio = await escritorio_do_pix_automatico(conexao, id_aut, contrato=aut.get("contractId"))
    if not id_escritorio:
        return "pix_automatico_nao_encontrado"
    cfg = await config_asaas(conexao, id_escritorio)
    pix = dict(cfg.get("pix_automatico") or {})
    if aut.get("status"):
        pix["status"] = aut["status"]
    if aut.get("subscriptionId"):
        pix["assinatura"] = aut["subscriptionId"]
    if evento.endswith("PAYMENT_INSTRUCTION_REFUSED"):
        pix["ultima_recusa"] = datetime.now(timezone.utc).isoformat()
    if aut.get("cancellationReason"):
        pix["motivo_cancelamento"] = aut["cancellationReason"]
    if pix.get("status") in ("ACTIVE",):
        pix.pop("qr", None)
        pix.pop("payload", None)
    pix["atualizada_em"] = datetime.now(timezone.utc).isoformat()
    await gravar_config(conexao, id_escritorio, {"pix_automatico": pix})
    if evento.endswith(("AUTHORIZATION_CANCELLED", "AUTHORIZATION_EXPIRED", "AUTHORIZATION_REFUSED",
                        "PAYMENT_INSTRUCTION_REFUSED")):
        await _avisar(conexao, id_escritorio, "pix_automatico",
                      {"AUTHORIZATION_CANCELLED": "O Pix Automático da recarga de créditos foi cancelado.",
                       "AUTHORIZATION_EXPIRED": "A autorização do Pix Automático expirou sem ser confirmada.",
                       "AUTHORIZATION_REFUSED": "O banco recusou a autorização do Pix Automático.",
                       "PAYMENT_INSTRUCTION_REFUSED": "O banco recusou a cobrança do Pix Automático deste mês."}
                      [evento.split("RECURRING_", 1)[-1]])
    return "pix_automatico_" + str(pix.get("status") or "atualizado").lower()


async def recarga_do_pix_automatico(conexao: Any, pagamento: dict[str, Any]) -> str | None:
    """Pagamento criado pelo Pix Automático (sem a nossa referência): cria a recarga do escritório para ser creditada."""
    id_escritorio = await escritorio_do_pix_automatico(
        conexao, pagamento.get("pixAutomaticAuthorizationId"), assinatura=pagamento.get("subscription"))
    if not id_escritorio:
        return None
    existente = await conexao.fetchval(
        "select id::text from agentesia_recargas where gateway = 'asaas' and id_externo = $1", pagamento.get("id"))
    if existente:
        return str(existente)
    valor = float(pagamento.get("value") or 0)
    if valor <= 0:
        return None
    return str(await conexao.fetchval(
        """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, id_externo, url_pagamento, detalhe)
           values ($1::uuid, $2, 'asaas', 'pix', $3, $4, $5::jsonb) returning id""",
        id_escritorio, valor, pagamento.get("id"), pagamento.get("invoiceUrl"),
        json.dumps({"origem": "pix_automatico"})))


# ============================================================================ cartão inválido / recusado
async def cartao_invalido(conexao: Any, id_escritorio: str) -> None:
    cfg = await config_asaas(conexao, id_escritorio)
    if cfg.get("cartao"):
        cartao = dict(cfg["cartao"])
        cartao["valido"] = False
        await gravar_config(conexao, id_escritorio, {"cartao": cartao})
        await _avisar(conexao, id_escritorio, "cartao_invalido",
                      "O cartão salvo para a recarga de créditos não é mais aceito. Cadastre outro cartão.")


async def _avisar(conexao: Any, id_escritorio: str, tipo: str, texto: str) -> None:
    await conexao.execute(
        """insert into agentesia_eventos (id_escritorio, tipo, gravidade, responsavel, descricao, detalhe)
           values ($1::uuid, $2, 'aviso', 'cliente', $3, $4::jsonb)""",
        id_escritorio, f"recarga_{tipo}", texto, json.dumps({"origem": "asaas"}))


# ============================================================================ recarga automática
def _valor_ok(v: Any, minimo: float, maximo: float) -> float | None:
    try:
        f = round(float(v), 2)
    except (TypeError, ValueError):
        return None
    return f if minimo <= f <= maximo else None


def validar_recarga_auto(dados: dict[str, Any]) -> dict[str, Any]:
    gatilho = _valor_ok(dados.get("gatilho_brl"), 5, 5000)
    valor = _valor_ok(dados.get("valor_brl"), 20, 10000)
    limite = _valor_ok(dados.get("limite_mes_brl"), 20, 100000) if dados.get("limite_mes_brl") not in (None, "") else None
    if dados.get("ligada") and (gatilho is None or valor is None):
        raise ErroAsaas("Escolha o saldo que dispara a recarga (R$ 5 a R$ 5.000) e o valor (R$ 20 a R$ 10.000).", 422)
    if limite is not None and valor is not None and limite < valor:
        raise ErroAsaas("O limite do mês precisa ser maior que o valor de cada recarga.", 422)
    return {"ligada": bool(dados.get("ligada")), "gatilho_brl": gatilho, "valor_brl": valor, "limite_mes_brl": limite}


async def _disponivel(conexao: Any, id_escritorio: str) -> float:
    valor = await conexao.fetchval(
        """select (c.saldo_brl + c.bonus_brl - coalesce((select sum(ch.custo_brl) from agentesia_chamadas_ia ch
                    where ch.id_escritorio = c.id_escritorio and ch.cobranca = 'pendente'), 0))::float8
             from agentesia_carteiras c where c.id_escritorio = $1::uuid""", id_escritorio)
    return float(valor or 0)


async def verificar_recargas_automaticas(pool: Any, api: ApiAsaas | None = None) -> int:
    """Volta do cobrador: para cada escritório com recarga automática ligada e cartão válido, se o disponível caiu
    abaixo do gatilho, cobra o valor no cartão (uma por vez, respeitando o teto do mês). Devolve quantas cobrou."""
    if not ligado():
        return 0
    escritorios = await pool.fetch(
        """select id::text as id, nome from agentesia_escritorios
            where situacao = 'ativo'              -- conta desabilitada nunca é cobrada no cartão (21/12)
              and not coalesce((config->>'saldo_infinito')::boolean, false)   -- saldo infinito não recarrega
              and (config->'asaas'->'recarga_auto'->>'ligada')::boolean is true
              and config->'asaas'->'cartao'->>'token' is not null
              and coalesce((config->'asaas'->'cartao'->>'valido')::boolean, true)""")
    feitas = 0
    api = api or ApiAsaas()
    for e in escritorios:
        try:
            feitas += await _talvez_recarregar(pool, api, e["id"], e["nome"])
        except Exception:  # noqa: BLE001 - um escritório não derruba os outros
            log.exception("recarga automática: falha no escritório %s", e["id"])
    return feitas


async def _talvez_recarregar(pool: Any, api: ApiAsaas, id_escritorio: str, nome: str) -> int:
    async with pool.acquire() as conexao:
        async with conexao.transaction():
            # trava a linha do escritório: dois servidores não criam duas recargas automáticas ao mesmo tempo
            await conexao.execute("select 1 from agentesia_escritorios where id = $1::uuid for update", id_escritorio)
            cfg = await config_asaas(conexao, id_escritorio)
            auto = cfg.get("recarga_auto") or {}
            gatilho, valor, limite = auto.get("gatilho_brl"), auto.get("valor_brl"), auto.get("limite_mes_brl")
            if not auto.get("ligada") or not gatilho or not valor:
                return 0
            if await _disponivel(conexao, id_escritorio) >= float(gatilho):
                return 0
            recente = await conexao.fetchval(
                # pendente sem cobrança no Asaas há mais de um dia = o servidor caiu no meio: não segura as próximas
                f"""select 1 from agentesia_recargas where id_escritorio = $1::uuid and detalhe->>'automatica' = 'true'
                     and ((situacao = 'pendente' and (id_externo is not null or criado_em > now() - interval '1 day'))
                          or criado_em > now() - interval '{INTERVALO_AUTO_MIN} minutes') limit 1""",
                id_escritorio)
            if recente:
                return 0
            if limite:
                no_mes = float(await conexao.fetchval(
                    """select coalesce(sum(valor_brl), 0)::float8 from agentesia_recargas
                        where id_escritorio = $1::uuid and detalhe->>'automatica' = 'true' and situacao = 'paga'
                          and criado_em >= date_trunc('month', now() at time zone 'America/Sao_Paulo') at time zone 'America/Sao_Paulo'""",
                    id_escritorio) or 0)
                if no_mes + float(valor) > float(limite):
                    return 0
            recarga = dict(await conexao.fetchrow(
                """insert into agentesia_recargas (id_escritorio, valor_brl, gateway, metodo, observacao, detalhe)
                   values ($1::uuid, $2, 'asaas', 'cartao', 'Recarga automática', '{"automatica": true}'::jsonb)
                   returning id, id_escritorio, valor_brl""", id_escritorio, float(valor)))
        # fora da transação: a chamada ao Asaas pode levar até 60 s
        try:
            cob = await cobrar_cartao_salvo(conexao, api, recarga, nome, automatica=True)
        except ErroAsaas as erro:
            # relê: o cliente pode ter desligado ou mudado a recarga automática enquanto o Asaas respondia (até 60 s)
            auto = (await config_asaas(conexao, id_escritorio)).get("recarga_auto") or {}
            falhas = int(auto.get("falhas") or 0) + 1
            await conexao.execute(
                """update agentesia_recargas set situacao = 'cancelada', encerrada_em = now(),
                          detalhe = detalhe || $2::jsonb where id = $1""",
                recarga["id"], json.dumps({"erro": erro.mensagem[:300]}))
            novo = {**auto, "falhas": falhas, "ultima_falha": erro.mensagem[:200]}
            if falhas >= FALHAS_PARA_DESLIGAR:
                novo["ligada"] = False
            await gravar_config(conexao, id_escritorio, {"recarga_auto": novo})
            await _avisar(conexao, id_escritorio, "automatica_recusada",
                          f"A recarga automática de R$ {float(valor):.2f} foi recusada no cartão: {erro.mensagem}"
                          + (" A recarga automática foi desligada; confira o cartão." if falhas >= FALHAS_PARA_DESLIGAR else ""))
            return 0
        await conexao.execute(
            """update agentesia_recargas set id_externo = $2, url_pagamento = $3 where id = $1""",
            recarga["id"], cob["id_externo"], cob.get("url_pagamento"))
        auto = (await config_asaas(conexao, id_escritorio)).get("recarga_auto") or {}
        if auto.get("falhas"):
            await gravar_config(conexao, id_escritorio, {"recarga_auto": {**auto, "falhas": 0, "ultima_falha": None}})
        if cob.get("status") in PAGO:
            from app import cobranca
            await cobranca.confirmar_recarga(conexao, str(recarga["id"]), id_externo=cob["id_externo"],
                                             detalhe={"gateway": "asaas", "evento": "cartao_aprovado", "automatica": True})
        return 1
