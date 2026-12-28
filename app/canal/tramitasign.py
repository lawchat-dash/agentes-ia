"""Cliente da API do TramitaSign (Tramitação Inteligente): o segundo assinador do sistema, ao lado da ZapSign.

Mesma interface de app/canal/zapsign.py: devolve DocumentoZapSign/Assinante e lança ErroZapSign, para o resto do motor
(versões, lembretes, "já assinei", resumo) não precisar saber qual assinador o escritório usa. Documentação pública:
planilha.tramitacaointeligente.com.br/api/docs?produto=tramitasign.

O que muda em relação à ZapSign:
- Um contrato é um ENVELOPE com um documento por modelo (contrato, procuração, declaração...). Por isso o "id do modelo"
  aqui é a lista de ids separados por vírgula ("301,302,303"), na ordem em que o lead assina.
- Os dados do lead vão para o cadastro de clientes do escritório, e o modelo puxa as variáveis cliente_* de lá. Só os
  campos LIVRES do modelo (os que o escritório inventou) vão com valor na geração.
- O link é assíncrono: depois do envio os PDFs são preparados em segundo plano (~30 s). Enquanto não sai, LinkPendente:
  a fila volta em segundos e só consulta o envelope que já existe.
- Todo POST leva Idempotency-Key (vale 48 h): repetir a mesma ação nunca cria dois documentos nem dois envelopes.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import re
import uuid
from dataclasses import replace
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.canal.zapsign import (LIMITE_PDF, USER_AGENT, Assinante, DocumentoZapSign, ErroZapSign, _data, _inteiro)

log = logging.getLogger("agentesia.tramitasign")

URL_BASE = "https://planilha.tramitacaointeligente.com.br/api"
EVENTOS = ["envelope.signed", "envelope.completed", "envelope.canceled", "envelope.failed"]
_COM_LINK = ("aguardando_assinaturas", "finalizando", "finalizado")
_NAO_INFORMADO = "não informado"

AREAS = {"customers": "Clientes", "documents": "Documentos e modelos", "signatures": "Assinaturas", "users": "Usuários e permissões",
         "webhooks": "Webhooks", "full_access": "Acesso total"}


class LinkPendente(ErroZapSign):
    """O envelope foi enviado e o TramitaSign ainda prepara os PDFs: sem link por enquanto. Volta com o mesmo envelope."""

    def __init__(self, envelope: str) -> None:
        super().__init__("link_pendente", "o TramitaSign ainda está preparando o link de assinatura")
        self.envelope = envelope


def permissao(codigo: Any) -> str:
    """'customers:edit' -> 'Clientes (leitura e edição)', como a página de chaves mostra."""
    area, _, nivel = str(codigo or "").partition(":")
    nome = AREAS.get(area, area)
    return f"{nome} ({'leitura e edição' if nivel == 'edit' else 'leitura'})" if nivel else nome


def ids_dos_modelos(id_modelo: Any) -> list[int]:
    return [int(x) for x in dict.fromkeys(re.findall(r"\d+", str(id_modelo or "")))]


def campo_do_cliente(nome: Any, rotulo: Any = None) -> str | None:
    """Variável do cadastro (cliente_*) -> campo do contrato que a IA coleta. None = a IA não coleta (ex.: PIS)."""
    from app.contrato import dados as cdados

    curto = re.sub(r"^cliente_|_cnpj$", "", str(nome or "").strip().lower())      # cliente_cpf_cnpj é o CPF
    return cdados.campo_da_variavel(curto) or cdados.campo_da_variavel(re.sub(r"(?i)\bd[oa] cliente\b", "", str(rotulo or "")))


def _status_do_envelope(e: dict[str, Any]) -> str:
    status = str(e.get("status") or "").lower()
    if status == "finalizado":
        return "signed"
    if status in ("recusado", "cancelado", "falhou"):
        return "refused"
    if status == "expirado" or (e.get("is_expired") and status != "finalizando"):
        return "expired"
    return "pending"


def _documento(e: dict[str, Any]) -> DocumentoZapSign:
    assinantes = []
    for s in e.get("signers") or []:
        if not isinstance(s, dict):
            continue
        visto = _data(s.get("last_viewed_documents_at"))
        vezes = _inteiro(s.get("viewed_documents_count"))
        if s.get("all_documents_signed"):
            status = "signed"
        else:
            status = "link-opened" if visto or vezes else "new"
        assinantes.append(Assinante(
            token=str(s.get("id") or ""), nome=str(s.get("full_name") or ""), status=status,
            telefone=str(s.get("phone_number") or "") or None, link=s.get("signature_link") or None, assinou_em=None,
            vezes_visto=vezes, ultimo_acesso=visto, email=str(s.get("email") or "") or None))
    motivo = next((str(d["failure_reason"]) for d in e.get("documents") or [] if isinstance(d, dict) and d.get("failure_reason")), None)
    if str(e.get("status") or "") == "falhou":
        motivo = f"o TramitaSign não conseguiu preparar os documentos ({motivo or 'sem detalhe'})"
    status = _status_do_envelope(e)
    ident = str(e.get("id") or "")
    return DocumentoZapSign(token=ident, status=status, arquivo_assinado=f"tramitasign:{ident}" if status == "signed" else None,
                            assinantes=assinantes, motivo_recusa=motivo,
                            prazo=_data(e.get("deadline_at")) if status == "pending" else None)


def _erro(resposta: httpx.Response) -> ErroZapSign:
    status, texto = resposta.status_code, resposta.text[:500]
    try:
        corpo = resposta.json()
    except ValueError:
        corpo = {}
    corpo = corpo if isinstance(corpo, dict) else {}
    razao = str(corpo.get("reason") or "")
    detalhe = str(corpo.get("message") or corpo.get("error") or texto)[:400]
    if status == 402:
        return ErroZapSign("limite" if "cota_mensal" in razao else "pagamento", detalhe, status)
    if status == 403 and corpo.get("required_permission"):
        return ErroZapSign("chave", f"falta a permissão {permissao(corpo['required_permission'])} na chave", status)
    if status in (401, 403):
        return ErroZapSign("chave", detalhe, status)
    if status == 404:
        return ErroZapSign("nao_encontrado", detalhe, status)
    if status in (408, 409, 425, 429) or status >= 500:      # 409: o mesmo pedido ainda está sendo processado
        return ErroZapSign("fora_do_ar", detalhe, status)
    erros = corpo.get("errors")
    if erros:
        detalhe = f"{detalhe} {json.dumps(erros, ensure_ascii=False)}"[:400]
        if all(re.search(r"(?i)e-?mail.{0,40}(?:n[ãa]o [ée] v[áa]lid|inv[áa]lid)", str(e)) for e in (erros if isinstance(erros, list) else [erros])):
            return ErroZapSign("email_recusado", detalhe, status)     # 24/12 (b42416f7): só o e-mail do lead, não o modelo
    return ErroZapSign("modelo", detalhe, status)


def _telefone(valor: Any) -> str | None:
    d = re.sub(r"\D", "", str(valor or ""))
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]                                            # só dígitos = número brasileiro, sem o 55
    return d if len(d) in (10, 11) else None


def com_o_telefone_certo(texto: str, telefone: Any) -> str:
    """27/12 (5 contratos assinados do Frederico Martins): a variável de telefone do TramitaSign sai com o 55 do país no
    lugar do DDD e sem o fim do número: "(55) 21987-6543". Troca só esse número; o dia em que eles corrigirem, não acha nada."""
    certo = _telefone(telefone)
    if not certo:
        return texto

    def trocar(m: re.Match[str]) -> str:
        cortado = re.sub(r"\D", "", m[0])
        if len(cortado) >= len(certo) + 2 or not f"55{certo}".startswith(cortado):
            return m[0]
        return f"({certo[:2]}) {certo[2:-4]}-{certo[-4:]}"
    return re.sub(r"\(55\)\s?\d{4,5}-\d{4}(?!\d)", trocar, texto)


def _igual(a: Any, b: Any) -> bool:
    from app.contrato import dados as cdados

    return bool(b) and cdados._sem_acento(a) == cdados._sem_acento(b)


def _informado(valor: Any) -> str:
    texto = str(valor or "").strip()
    return "" if texto.lower() == _NAO_INFORMADO else texto


def cadastro(dados: dict[str, Any]) -> dict[str, str]:
    """Os dados confirmados pelo lead no formato do cadastro de clientes. Só o que foi informado."""
    numero = " - ".join(x for x in (_informado(dados.get("numero")), _informado(dados.get("complemento"))) if x)
    campos = {"name": _informado(dados.get("nome")), "email": _informado(dados.get("email")),
              "phone_mobile": _telefone(dados.get("telefone")) or "", "marital_status": _informado(dados.get("estado_civil")),
              "profession": _informado(dados.get("profissao")), "rg_numero": _informado(dados.get("rg")),
              "zipcode": _informado(dados.get("cep")), "street": _informado(dados.get("endereco")), "street_number": numero,
              "neighborhood": _informado(dados.get("bairro")), "city": _informado(dados.get("cidade")),
              "state": _informado(dados.get("estado"))}
    return {k: v for k, v in campos.items() if v}


def _valor(texto: str) -> str:
    """Campo livre vazio é recusado (422); a data de geração do sistema (22-12-2026 15:30) vai como DD/MM/AAAA."""
    if m := re.fullmatch(r"(\d{2})-(\d{2})-(\d{4}) \d{2}:\d{2}", texto.strip()):
        return "/".join(m.groups())
    return texto.strip() or "Não informado"


class TramitaSign:
    provedor = "tramitasign"

    def __init__(self, token: str, url_base: str = URL_BASE, http: httpx.AsyncClient | None = None, *,
                 id_usuario: str | None = None) -> None:
        self._token = token.strip()
        self._url = url_base.rstrip("/")
        self._http = http or httpx.AsyncClient(timeout=45)
        self.id_usuario = id_usuario

    async def fechar(self) -> None:
        await self._http.aclose()

    @property
    def chave_cache(self) -> str:
        return hashlib.sha256(f"{self._url}|{self._token}".encode()).hexdigest()[:24]

    async def _pedir(self, metodo: str, caminho: str, *, tentativas: int = 1, acao: str | None = None, **kwargs: Any) -> Any:
        cabecalhos = {"Authorization": f"Bearer {self._token}", "Accept": "application/json", "User-Agent": USER_AGENT}
        if acao:
            corpo = json.dumps(kwargs.get("json"), ensure_ascii=False, sort_keys=True)
            cabecalhos["Idempotency-Key"] = f"{acao}:{hashlib.sha256(f'{caminho}|{corpo}'.encode()).hexdigest()[:24]}"
        ultimo: ErroZapSign | None = None
        for _ in range(max(1, tentativas)):
            try:
                resposta = await self._http.request(metodo, f"{self._url}/{caminho.lstrip('/')}", headers=cabecalhos, **kwargs)
            except httpx.HTTPError as erro:
                ultimo = ErroZapSign("fora_do_ar", type(erro).__name__)
                continue
            if resposta.status_code < 300:
                try:
                    return resposta.json()
                except ValueError:
                    return {}
            ultimo = _erro(resposta)
            if ultimo.motivo != "fora_do_ar":
                break
        assert ultimo is not None
        raise ultimo

    # ------------------------------------------------------------------ geração
    async def _cliente(self, dados: dict[str, Any], acao: str) -> int:
        """O cliente do lead no cadastro do escritório (achado pelo CPF ou criado), com os dados que ele confirmou agora:
        cadastro antigo com o endereço velho faria o contrato sair errado."""
        cpf = re.sub(r"\D", "", str(dados.get("cpf") or ""))
        achados = (await self._pedir("GET", "v1/clientes", tentativas=2, params={"cpf_cnpj": cpf}) or {}).get("customers") or []
        campos = cadastro(dados)

        async def gravar(corpo: dict[str, str]) -> int:
            if achados:
                ident = int(achados[0]["id"])
                await self._pedir("PATCH", f"v1/clientes/{ident}", tentativas=2, json={"customer": corpo})
                return ident
            novo = await self._pedir("POST", "v1/clientes", tentativas=2, acao=acao,
                                     json={"customer": {**corpo, "cpf_cnpj": cpf, "customer_type": "cliente"}}) or {}
            return int((novo.get("customer") or novo)["id"])

        try:
            return await gravar(campos)
        except ErroZapSign as erro:
            # Telefone que eles não reconhecem não pode impedir o contrato (o link vai pelo WhatsApp da conversa).
            if erro.status != 422 or "phone_mobile" not in campos or not re.search(r"(?i)phone|telefone|celular", erro.detalhe):
                raise
            return await gravar({k: v for k, v in campos.items() if k != "phone_mobile"})
        except (KeyError, TypeError, ValueError) as erro:
            raise ErroZapSign("fora_do_ar", "o TramitaSign não devolveu o cliente criado") from erro

    async def _contato(self, pessoa: dict[str, Any], acao: str) -> int:
        """Quem assina a rogo, no cadastro do escritório (achado pelo CPF ou criado como contato, não como cliente). Cadastro
        que já existe não é mexido: a filha que assina pela mãe pode ser cliente deles em outro processo."""
        cpf = re.sub(r"\D", "", str(pessoa.get("cpf") or ""))
        achados = (await self._pedir("GET", "v1/clientes", tentativas=2, params={"cpf_cnpj": cpf}) or {}).get("customers") or []
        try:
            if achados:
                return int(achados[0]["id"])
            corpo = {"name": pessoa["nome"], "cpf_cnpj": cpf, "customer_type": "contato"}
            novo = await self._pedir("POST", "v1/clientes", tentativas=2, acao=acao, json={"customer": corpo}) or {}
            return int((novo.get("customer") or novo)["id"])
        except (KeyError, TypeError, ValueError) as erro:
            raise ErroZapSign("fora_do_ar", "o TramitaSign não devolveu o contato criado") from erro

    async def _corrigir_telefone(self, documento: dict[str, Any], telefone: Any) -> None:
        """Nunca impede o contrato: se não der para corrigir, ele segue como o TramitaSign escreveu."""
        for leitura in range(2):
            texto = str(documento.get("content") or "")
            novo = com_o_telefone_certo(texto, telefone)
            if novo == texto or documento.get("lock_version") is None:
                return
            try:
                await self._pedir("PATCH", f"v1/documentos/{documento['id']}", tentativas=2,
                                  json={"document": {"content": novo, "lock_version": documento["lock_version"]}})
                return
            except ErroZapSign as erro:
                if leitura or erro.status != 409:                 # 409 = já corrigido numa tentativa anterior: relê e confere
                    log.warning("telefone do contrato não foi corrigido no TramitaSign (%s %s)", erro.motivo, erro.status)
                    return
            try:
                documento = (await self._pedir("GET", f"v1/documentos/{documento['id']}", tentativas=2) or {}).get("document") or {}
            except ErroZapSign:
                return

    async def criar_de_modelo(self, *, id_modelo: str, id_externo: str, nome: str, telefone: str | None, email: str | None,
                              variaveis: list[tuple[str, str]], pais: str = "55", dados: dict[str, Any] | None = None,
                              acao: str | None = None, envelope: str | None = None,
                              obrigatorios: list[str] | tuple[str, ...] = (), assinante: dict[str, Any] | None = None,
                              testemunhas: list[str] | tuple[str, ...] = ()) -> DocumentoZapSign:
        """Cadastro do cliente -> um documento por modelo -> envelope -> envio -> link. `envelope`: já enviado antes, só
        falta o link. Sem link ainda: LinkPendente. Contrato a rogo: `assinante` é quem assina no lugar do titular (o cliente
        continua sendo o titular) e `testemunhas` são os usuários da conta que assinam junto."""
        if envelope:
            return await self._com_link(envelope, nome)
        modelos = ids_dos_modelos(id_modelo)
        if not modelos:
            raise ErroZapSign("modelo", "nenhum modelo de documento escolhido")
        if not self.id_usuario:
            raise ErroZapSign("modelo", "falta escolher o responsável pelos contratos")
        acao = acao or id_externo
        dados = dados or {"nome": nome, "telefone": telefone, "email": email}
        cliente = await self._cliente(dados, acao)
        quem_assina = await self._contato(assinante, acao) if assinante else cliente
        valores = {k: _valor(v) for k, v in variaveis}
        criados = await asyncio.gather(*(self._pedir("POST", "v1/documentos", tentativas=2, acao=acao, json={"document": {
            "user_id": self.id_usuario, "template_id": m, "customer_id": cliente, "values": valores}}) for m in modelos))
        blocos, em_branco = [], set()
        for resposta in criados:
            documento = (resposta or {}).get("document") or {}
            if not documento.get("id"):
                raise ErroZapSign("fora_do_ar", "o TramitaSign não devolveu o documento criado")
            blocos.append(documento["id"])
            em_branco |= set(((resposta.get("template_usage") or documento.get("template_usage") or {}).get("blank_variables")) or [])
        # Dado do cadastro que ficou em branco: barra o que o modelo exige e o que é do escritório (o contrato sairia sem o
        # nome do advogado). O que a IA não coleta (RG, PIS...) passa: a tela já avisou ao escolher o modelo.
        faltam = sorted(v for v in em_branco if not v.startswith("cliente_") or campo_do_cliente(v) in set(obrigatorios) - {"rg"})
        if faltam:
            raise ErroZapSign("dados_em_branco", "o contrato sairia em branco em: " + ", ".join(faltam))
        await asyncio.gather(*(self._corrigir_telefone(r["document"], dados.get("telefone") or telefone) for r in criados))
        rascunho = await self._pedir("POST", "v2/assinaturas", tentativas=2, acao=acao, json={"envelope": {
            "user_id": self.id_usuario, "name": f"Documentos para assinatura - {nome}"[:200], "block_id": blocos[0],
            "signers": [{"signer_type": "customer", "customer_id": quem_assina},
                        *({"signer_type": "user", "user_id": t, "signature_type": "testemunha"} for t in testemunhas)]}}) or {}
        ident = str((rascunho.get("envelope") or rascunho).get("id") or "")
        if not ident:
            raise ErroZapSign("fora_do_ar", "o TramitaSign não devolveu o envelope criado")
        for bloco in blocos[1:]:                             # em sequência: é a ordem que o lead vê
            await self._pedir("POST", f"v2/assinaturas/{ident}/documentos", tentativas=2, acao=acao, json={"document": {"block_id": bloco}})
        await self._pedir("POST", f"v2/assinaturas/{ident}/envio", tentativas=2, acao=acao)
        return await self._com_link(ident, nome)

    async def _envelope(self, ident: str) -> dict[str, Any]:
        dados = await self._pedir("GET", f"v2/assinaturas/{ident}", tentativas=3) or {}
        return dados.get("envelope") or dados

    async def _com_link(self, ident: str, nome: str = "") -> DocumentoZapSign:
        try:
            envelope = await self._envelope(ident)
        except ErroZapSign as erro:
            if erro.motivo == "fora_do_ar":
                raise LinkPendente(ident) from erro          # já foi enviado: volta para buscar o link deste mesmo envelope
            raise
        documento = _documento(envelope)
        if documento.status != "pending":
            raise ErroZapSign("modelo", documento.motivo_recusa or f"o envelope ficou como {envelope.get('status')}")
        link = documento.link
        if len(documento.assinantes) > 1:                    # com testemunhas: o link que importa é o de quem é do lead
            link = next((a.link for a in documento.assinantes if _igual(a.nome, nome)), link)
        if envelope.get("status") not in _COM_LINK or not str(link or "").startswith("http"):
            raise LinkPendente(ident)
        return documento

    # ------------------------------------------------------------------ leitura
    async def documento(self, token_documento: str) -> DocumentoZapSign:
        return _documento(await self._envelope(token_documento))

    async def assinantes_dos_links(self, codigos: set[str]) -> dict[str, Assinante]:
        """{código do link (.../assinar/<código>): assinante}, com a data em que o envelope terminou. A API não busca pelo
        link: percorre a lista de envelopes até achar todos. Código ausente = de outra conta ou cancelado."""
        saida: dict[str, Assinante] = {}
        for pagina in range(1, 11):
            if not codigos - saida.keys():
                break
            dados = await self._pedir("GET", "v2/assinaturas", tentativas=2, params={"per_page": 100, "page": pagina}) or {}
            for e in dados.get("envelopes") or []:
                fim = max((d for d in (_data(x.get("finished_at")) for x in e.get("documents") or []) if d), default=None) or _data(e.get("updated_at"))
                brutos = [s for s in e.get("signers") or [] if isinstance(s, dict)]
                for bruto, quem in zip(brutos, _documento(e).assinantes):
                    codigo = str(bruto.get("uuid") or "").lower()
                    if codigo in codigos:
                        saida[codigo] = replace(quem, assinou_em=fim if quem.status == "signed" else None)
            if pagina >= _inteiro((dados.get("pagination") or {}).get("pages") or 1):
                break
        return saida

    async def modelos(self) -> list[dict[str, Any]]:
        """Modelos de documento do escritório (também serve para testar a chave)."""
        saida: list[dict[str, Any]] = []
        for pagina in range(1, 21):
            dados = await self._pedir("GET", "v1/documentos", tentativas=2,
                                      params={"scope": "modelos", "per_page": 100, "page": pagina}) or {}
            lista = dados.get("documents") or []
            saida += [{"id": str(m["id"]), "nome": m.get("title") or f"Modelo {m['id']}"} for m in lista if isinstance(m, dict) and m.get("id")]
            paginas = dados.get("pagination") or {}
            if not lista or pagina >= _inteiro(paginas.get("total_pages") or paginas.get("pages") or 1):
                break
        return saida

    async def campos_dos_modelos(self, id_modelo: str) -> dict[str, Any]:
        """O que os modelos escolhidos pedem: livres (o escritório liga a um dado do lead), do_cliente (saem do cadastro;
        `campo` None = a IA não coleta e sai em branco) e erros do próprio texto do modelo."""
        lidos = await asyncio.gather(*(self._pedir("GET", f"v1/documentos/{m}", tentativas=2) for m in ids_dos_modelos(id_modelo)))
        livres: dict[str, dict[str, Any]] = {}
        cliente: dict[str, dict[str, Any]] = {}
        erros: list[str] = []
        for resposta in lidos:
            documento = (resposta or {}).get("document") or resposta or {}
            for v in documento.get("variables") or []:
                nome = str(v.get("name") or "").strip()
                if not nome:
                    continue
                if v.get("free"):
                    livres[nome] = {"nome": nome, "rotulo": v.get("label") or nome, "tipo": v.get("type") or "text",
                                    "opcoes": v.get("options") or []}
                elif v.get("group") == "cliente" or nome.startswith("cliente_"):
                    cliente[nome] = {"nome": nome, "rotulo": v.get("label") or nome, "campo": campo_do_cliente(nome, v.get("label"))}
            for e in documento.get("syntax_errors") or []:
                erros.append(f"{documento.get('title') or 'Modelo'}: {e.get('message') if isinstance(e, dict) else e}")
        return {"livres": list(livres.values()), "do_cliente": list(cliente.values()), "erros": erros}

    async def variaveis_do_modelo(self, id_modelo: str) -> list[str]:
        return [v["nome"] for v in (await self.campos_dos_modelos(id_modelo))["livres"]]

    async def usuarios(self) -> list[dict[str, str]]:
        dados = await self._pedir("GET", "v2/usuarios", tentativas=2) or {}
        return [{"id": str(u["id"]), "nome": str(u.get("name") or u.get("email") or u["id"]), "email": str(u.get("email") or "")}
                for u in dados.get("users") or [] if isinstance(u, dict) and u.get("id")]

    # ------------------------------------------------------------------ mudanças
    async def cancelar(self, token_documento: str, motivo: str) -> None:
        """Só cancela envelope sem nenhuma assinatura; o resto volta 422 (como na ZapSign: nada a repetir)."""
        # Chave nova a cada pedido: com a mesma, a recusa de antes ("ainda em preparação") voltaria repetida por 48 h.
        try:
            await self._pedir("POST", f"v2/assinaturas/{token_documento}/cancelamento", tentativas=2,
                              acao=f"cancelar-{token_documento}-{uuid.uuid4().hex[:8]}")
        except ErroZapSign as erro:
            if erro.status == 422:
                raise ErroZapSign("nao_encontrado", erro.detalhe, 422) from erro
            raise

    async def atualizar_signatario(self, token_assinante: str, **_: Any) -> bool:
        """Não existe trocar o contato de quem já recebeu o envelope: quem chama gera a versão nova."""
        raise ErroZapSign("nao_encontrado", "o TramitaSign não troca o contato do assinante depois do envio")

    async def criar_webhook(self, url: str, cabecalhos: dict[str, str] | None = None) -> str | None:
        """Aviso de assinatura. A URL já leva o segredo (o TramitaSign não manda cabeçalho nosso). Reaproveita o que existe."""
        existentes = (await self._pedir("GET", "v1/webhooks/endpoints", tentativas=2) or {}).get("webhook_endpoints") or []
        ja = next((w for w in existentes if isinstance(w, dict) and w.get("url") == url and w.get("enabled", True)), None)
        if ja:
            return str(ja.get("id"))
        dados = await self._pedir("POST", "v1/webhooks/endpoints", json={"webhook_endpoint": {
            "name": "LawChat: contrato assinado", "url": url, "subscribed_events": EVENTOS, "enabled": True}}) or {}
        ident = (dados.get("webhook_endpoint") or dados).get("id")
        return str(ident) if ident is not None else None

    async def remover_webhook(self, url: str) -> None:
        """Tira da conta só o aviso com a nossa URL (os outros são do escritório)."""
        existentes = (await self._pedir("GET", "v1/webhooks/endpoints", tentativas=2) or {}).get("webhook_endpoints") or []
        for w in existentes:
            if isinstance(w, dict) and w.get("url") == url and w.get("id") is not None:
                await self._pedir("DELETE", f"v1/webhooks/endpoints/{w['id']}")

    async def plano(self) -> dict[str, Any]:
        return {}                                            # sem consulta de plano: a falta de cota volta na geração (402)

    async def baixar(self, url: str) -> bytes:
        """Os PDFs assinados do envelope num arquivo só ('tramitasign:<id>', o que documento() devolve)."""
        envelope = await self._envelope(url.removeprefix("tramitasign:"))
        documentos = sorted((d for d in envelope.get("documents") or [] if isinstance(d, dict)), key=lambda d: _inteiro(d.get("order")))
        enderecos = [d.get("signed_file_url") for d in documentos]
        if not enderecos or not all(enderecos):
            raise ErroZapSign("fora_do_ar", "o TramitaSign ainda não liberou todos os PDFs assinados")
        partes = [await self._pdf(str(e)) for e in enderecos]
        if len(partes) == 1:
            return partes[0]
        return await asyncio.to_thread(_juntar, partes)

    async def _pdf(self, endereco: str) -> bytes:
        nosso = urlsplit(self._url)
        for _ in range(5):
            alvo = urlsplit(endereco)
            if alvo.scheme != nosso.scheme and alvo.scheme != "https":
                raise ErroZapSign("nao_encontrado", "endereço do PDF sem https")
            cabecalhos = {"User-Agent": USER_AGENT}
            if (alvo.scheme, alvo.netloc) == (nosso.scheme, nosso.netloc):
                cabecalhos["Authorization"] = f"Bearer {self._token}"      # a chave nunca sai para outro endereço
            try:
                resposta = await self._http.get(endereco, headers=cabecalhos, follow_redirects=False)
            except httpx.HTTPError as erro:
                raise ErroZapSign("fora_do_ar", type(erro).__name__) from erro
            if resposta.status_code in (301, 302, 303, 307, 308) and resposta.headers.get("location"):
                endereco = urljoin(endereco, resposta.headers["location"])
                continue
            if resposta.status_code >= 300:
                raise _erro(resposta)
            if len(resposta.content) > LIMITE_PDF:
                raise ErroZapSign("nao_encontrado", "PDF maior que 10 MB")
            return resposta.content
        raise ErroZapSign("fora_do_ar", "o download do PDF não terminou")


def _juntar(partes: list[bytes]) -> bytes:
    from pypdf import PdfReader, PdfWriter

    saida = PdfWriter()
    for parte in partes:
        for pagina in PdfReader(io.BytesIO(parte)).pages:
            saida.add_page(pagina)
    memoria = io.BytesIO()
    saida.write(memoria)
    return memoria.getvalue()
