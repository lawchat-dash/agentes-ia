"""TramitaSign de mentira, só para teste local, com as regras da documentação pública que podem nos pegar: chave de
repetição (mesma chave com outro corpo = 422), campo livre vazio = 422, link só depois de alguns segundos, envio sem corpo,
cancelar com assinatura = 422. Uso: como transporte do httpx nos testes, ou `python db/testes/tramitasign_falso.py 8099`."""

from __future__ import annotations

import io
import json
import re
from urllib.parse import parse_qs, urlsplit

BASE = "https://planilha.tramitacaointeligente.com.br/api"
_CLIENTE = [("cliente_nome", "name"), ("cliente_cpf", "cpf_cnpj"), ("cliente_estado_civil", "marital_status"),
            ("cliente_profissao", "profession"), ("cliente_rg", "rg_numero"), ("cliente_endereco", "street")]


def _var(nome, rotulo, grupo="cliente", **extra):
    return {"name": nome, "label": rotulo, "group": grupo, "free": grupo == "livre", "type": "text" if grupo == "livre" else None, **extra}


class TramitaFalso:
    def __init__(self, leituras_ate_o_link: int = 2):
        self.clientes, self.documentos, self.envelopes, self.webhooks = {}, {}, {}, []
        self.guardadas, self.pedidos = {}, []
        self.leituras_ate_o_link = leituras_ate_o_link
        self.sem_permissao: set[str] = set()
        self.fora_do_ar: set[str] = set()         # caminhos que respondem 503 uma vez
        self.sem_cota = False
        self.numero = 40
        base = [_var("cliente_nome", "Nome do cliente"), _var("cliente_cpf", "CPF do cliente"), _var("cliente_endereco", "Endereço do cliente"),
                _var("cliente_estado_civil", "Estado civil do cliente"), _var("cliente_profissao", "Profissão do cliente"),
                _var("cliente_rg", "RG do cliente")]
        self.modelos = {
            301: {"title": "Contrato de honorários", "variables": [*base, _var("data_do_contrato", "Data do contrato", "livre", type="date"),
                                                                    _var("foro", "Foro", "livre")]},
            302: {"title": "Procuração", "variables": base}, 303: {"title": "Declaração de hipossuficiência", "variables": base[:3]},
            304: {"title": "Termo de representação INSS", "variables": [*base[:2], _var("cliente_pis", "PIS do cliente")]}}
        self.usuarios = [{"id": "user_1", "name": "Dra. Ana Souza", "email": "ana@exemplo.com"}, {"id": "user_2", "name": "Bruno Lima", "email": "bruno@exemplo.com"}]

    def assinar(self, ident, concluir=True):
        e = self.envelopes[int(ident)]
        e["signers"][0]["all_documents_signed"] = True
        e["status"] = "finalizado" if concluir else "finalizando"
        if concluir:
            for d in e["documents"]:
                d["finished_at"] = "2026-12-24T15:49:03-03:00"

    # ------------------------------------------------------------------ pedidos
    def responder(self, metodo: str, url: str, cabecalhos: dict, corpo: bytes) -> tuple[int, dict | bytes]:
        caminho = urlsplit(url).path.split("/api/", 1)[-1].strip("/")
        busca = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        dados = json.loads(corpo) if corpo and corpo != b"null" else None
        cab = {k.lower(): v for k, v in cabecalhos.items()}
        self.pedidos.append((metodo, caminho, dados))
        if not cab.get("authorization", "").startswith("Bearer chave-"):
            return 401, {"error": "Não autorizado"}
        if caminho in self.fora_do_ar:
            self.fora_do_ar.discard(caminho)
            return 503, {"error": "indisponível"}
        area = {"clientes": "customers", "documentos": "documents", "usuarios": "users", "assinaturas": "signatures", "webhooks": "webhooks"}[caminho.split("/")[1]]
        if area in self.sem_permissao:
            return 403, {"error": "Permissão insuficiente", "reason": "api_key_permission_missing", "message": "sem permissão",
                         "required_permission": f"{area}:{'read' if metodo == 'GET' else 'edit'}"}
        chave = cab.get("idempotency-key")
        if metodo == "POST" and chave:
            if chave in self.guardadas:
                antes, resposta = self.guardadas[chave]
                return resposta if antes == corpo else (422, {"error": "chave de idempotência com outro corpo"})
        resposta = self._rota(metodo, caminho, busca, dados)
        if metodo == "POST" and chave and resposta[0] < 500:
            self.guardadas[chave] = (corpo, resposta)
        return resposta

    def _rota(self, metodo, caminho, busca, dados):
        if caminho == "v2/usuarios":
            return 200, {"users": self.usuarios, "pagination": {"pages": 1}}
        if caminho == "v1/webhooks/endpoints":
            if metodo == "GET":
                return 200, {"webhook_endpoints": self.webhooks, "pagination": {"pages": 1}}
            self.webhooks.append({"id": f"wh_{len(self.webhooks) + 1}", **dados["webhook_endpoint"]})
            return 201, {"webhook_endpoint": self.webhooks[-1]}
        if caminho.startswith("v1/webhooks/endpoints/") and metodo == "DELETE":
            self.webhooks[:] = [w for w in self.webhooks if w["id"] != caminho.rsplit("/", 1)[1]]
            return 204, {}
        if caminho == "v1/clientes":
            if metodo == "GET":
                return 200, {"customers": [c for c in self.clientes.values() if c["cpf_cnpj"] == busca.get("cpf_cnpj")]}
            c = dados["customer"]
            if re.search(r"\D", c.get("phone_mobile", "")) or c.get("phone_mobile", "").startswith("0"):
                return 422, {"errors": {"phone_mobile": ["é inválido"]}}
            c = {"id": 9000 + len(self.clientes), **c}
            self.clientes[c["id"]] = c
            return 201, {"customer": c}
        if m := re.fullmatch(r"v1/clientes/(\d+)", caminho):
            self.clientes[int(m[1])].update(dados["customer"])
            return 200, {"customer": self.clientes[int(m[1])]}
        if caminho == "v1/documentos" and metodo == "GET":
            return 200, {"documents": [{"id": i, "title": m["title"]} for i, m in self.modelos.items()], "pagination": {"pages": 1}}
        if (m := re.fullmatch(r"v1/documentos/(\d+)", caminho)) and int(m[1]) in self.documentos:
            d = self.documentos[int(m[1])]
            if metodo == "PATCH":
                if dados["document"].get("lock_version") != d["lock_version"]:
                    return 409, {"error": "O documento mudou", "lock_version": d["lock_version"]}
                d.update(content=dados["document"]["content"], lock_version=d["lock_version"] + 1)
            return 200, {"document": {"id": int(m[1]), "content": d["content"], "lock_version": d["lock_version"]}}
        if m := re.fullmatch(r"v1/documentos/(\d+)", caminho):
            modelo = self.modelos.get(int(m[1]))
            return (200, {"document": {"id": int(m[1]), "syntax_errors": [], **modelo}}) if modelo else (404, {"error": "Documento não encontrado"})
        if caminho == "v1/documentos":
            d = dados["document"]
            modelo, cliente = self.modelos.get(d["template_id"]), self.clientes.get(d["customer_id"])
            if not modelo or not cliente or d["user_id"] not in [u["id"] for u in self.usuarios]:
                return 400, {"error": "template_id, customer_id ou user_id inválido"}
            for v in modelo["variables"]:
                valor = d["values"].get(v["name"], "")
                if v["free"] and not valor:
                    return 422, {"errors": {v["name"]: [f"{v['label']}: precisa ser preenchido"]}}
                if v["type"] == "date" and not re.fullmatch(r"\d{2}/\d{2}/\d{4}", valor):
                    return 422, {"errors": {v["name"]: ["data inválida"]}}
            campos = dict(_CLIENTE)
            branco = [v["name"] for v in modelo["variables"] if not v["free"] and not cliente.get(campos.get(v["name"], ""))]
            ident = 500 + len(self.documentos)
            # O erro real deles (27/12): o 55 do país vira DDD e o fim do número some.
            t = ("55" + cliente["phone_mobile"])[:11] if cliente.get("phone_mobile") else ""
            d.update(content=f"<p>Telefone: {f'({t[:2]}) {t[2:7]}-{t[7:]}' if t else ''}, escritório (55) 99999-1234</p>", lock_version=0)
            self.documentos[ident] = d
            return 201, {"document": {"id": ident, "title": modelo["title"], "content": d["content"], "lock_version": 0}, "template_usage": {"blank_variables": branco}}
        if caminho == "v2/assinaturas":
            if metodo == "GET":
                return 200, {"envelopes": list(self.envelopes.values()), "pagination": {"pages": 1}}
            e = dados["envelope"]
            self.numero += 1
            cliente = self.clientes[e["signers"][0]["customer_id"]]
            self.envelopes[self.numero] = {
                "id": self.numero, "name": e["name"], "status": "rascunho", "is_expired": False, "leituras": 0,
                "signers": [{"id": f"signer_{self.numero}", "uuid": f"00000000-0000-4000-8000-{self.numero:012d}", "full_name": cliente["name"], "phone_number": cliente.get("phone_mobile"),
                             "all_documents_signed": False, "viewed_documents_count": 0, "last_viewed_documents_at": None, "signature_link": None}],
                "documents": [{"id": "sigdoc_1", "order": 1, "block_id": e["block_id"], "failure_reason": None}]}
            for n, t in enumerate(e["signers"][1:], start=2):     # testemunhas do contrato a rogo: usuários da conta
                quem = next((u for u in self.usuarios if u["id"] == t.get("user_id")), None)
                if not quem:
                    del self.envelopes[self.numero]
                    return 422, {"errors": {"signers": ["usuário inválido"]}}
                self.envelopes[self.numero]["signers"].append({
                    "id": f"signer_{self.numero}_{n}", "uuid": f"00000000-0000-4000-9000-{self.numero:08d}{n:04d}", "full_name": quem["name"],
                    "signature_type": t.get("signature_type"), "all_documents_signed": False, "viewed_documents_count": 0,
                    "last_viewed_documents_at": None, "signature_link": None})
            return 201, {"envelope": self.envelopes[self.numero]}
        ident, _, resto = caminho.removeprefix("v2/assinaturas/").partition("/")
        e = self.envelopes.get(int(ident))
        if not e:
            return 404, {"error": "Envelope não encontrado"}
        if resto == "documentos":
            e["documents"].append({"id": f"sigdoc_{len(e['documents']) + 1}", "order": len(e["documents"]) + 1, "block_id": dados["document"]["block_id"]})
        elif resto == "envio":
            if dados is not None:
                return 400, {"error": "o envio não aceita corpo"}
            if self.sem_cota:
                return 402, {"error": "Plano necessário", "reason": "cota_mensal_de_envelopes_esgotada", "message": "Os envelopes do mês acabaram"}
            e["status"] = "em_preparacao"
            return 202, {"envelope": e}
        elif resto == "cancelamento":
            if e["status"] != "aguardando_assinaturas" or e["signers"][0]["all_documents_signed"]:
                return 422, {"error": "não pode ser cancelado"}
            e["status"] = "cancelado"
        elif resto.endswith("/arquivo-assinado"):
            return 200, _pdf()
        elif metodo == "GET" and e["status"] == "em_preparacao":
            e["leituras"] += 1
            if e["leituras"] >= self.leituras_ate_o_link:
                e["status"] = "aguardando_assinaturas"
                e["signers"][0]["signature_link"] = f"https://planilha.tramitacaointeligente.com.br/assinar/uuid-{ident}/documentos"
        if e["status"] == "finalizado":
            for d in e["documents"]:
                d["signed_file_url"] = f"{BASE}/v2/assinaturas/{ident}/documentos/{d['id']}/arquivo-assinado"
        return 200, {"envelope": e}

    def __call__(self, pedido):                              # transporte do httpx
        import httpx

        status, corpo = self.responder(pedido.method, str(pedido.url), dict(pedido.headers), pedido.content)
        return httpx.Response(status, content=corpo) if isinstance(corpo, bytes) else httpx.Response(status, json=corpo)


def _pdf() -> bytes:
    from pypdf import PdfWriter

    saida, memoria = PdfWriter(), io.BytesIO()
    saida.add_blank_page(200, 200)
    saida.write(memoria)
    return memoria.getvalue()


if __name__ == "__main__":
    import sys
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    falso = TramitaFalso()

    class Pedido(BaseHTTPRequestHandler):
        def _tudo(self):
            corpo = self.rfile.read(int(self.headers.get("content-length") or 0))
            status, saida = falso.responder(self.command, self.path, dict(self.headers), corpo)
            bruto = saida if isinstance(saida, bytes) else json.dumps(saida).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(bruto)))
            self.end_headers()
            self.wfile.write(bruto)
        do_GET = do_POST = do_PATCH = _tudo

        def log_message(self, *a):
            pass

    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Pedido).serve_forever()
