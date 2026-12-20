"""Mensagem Agendada de demonstração: a tela do botão com um contato inventado, sem banco e sem Helena (tudo em memória).

Rodar:  .venv/Scripts/python -m uvicorn app.agendador.demo:app --port 8033
Abrir:  http://localhost:8033/?id_da_conta=demo&id_da_sessao=demo&id_do_usuario=demo
        id_da_sessao=oficial: número oficial com a janela de 24 h FECHADA (só modelo)
        id_da_sessao=oficial-aberta: número oficial com a janela ABERTA (mensagem comum até fechar + modelo)
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi.responses import Response

from app.agendador import regras
from app.agendador.servico import Agendador
from app.canal.helena_conta import ErroHelenaApi
from app.entrada_agendador import criar_app

_ARQUIVOS: dict[str, tuple[bytes, str]] = {}


class _HelenaDemo:
    async def sessao_completa(self, id_sessao):
        if id_sessao == "nome-sujo":                  # nome do WhatsApp só com símbolo e emoji
            return {"id": id_sessao, "janela": "ACTIVE", "id_contato": "contato-sujo", "id_canal": "canal-comum",
                    "telefone": "+55 62 98101-3748", "nome_contato": "N° ☝🏼"}
        if id_sessao not in ("demo", "oficial", "oficial-aberta"):
            raise ErroHelenaApi("nao_encontrado", id_sessao, 404)
        oficial = id_sessao.startswith("oficial")
        return {"id": id_sessao, "janela": "EXPIRED" if id_sessao == "oficial" else "ACTIVE", "id_contato": "contato-demo",
                "id_canal": "canal-oficial" if oficial else "canal-comum", "telefone": "+55 47 99290-5629", "nome_contato": "Maria Aparecida"}

    async def ultima_do_contato(self, _):
        return regras.agora_utc() - timedelta(hours=19, minutes=30)      # a janela fecha em 4 h 30 min

    async def nota(self, *_):
        return None

    async def etiquetar(self, *_, **__):
        return None

    async def contato_com_etiqueta(self, **_):
        return "contato-demo"

    async def atendente(self, _):
        return {"nome": "Ana (equipe)"}

    async def modelos_do_canal(self, _):
        return [{"id": "m1", "nome": "retomada_atendimento", "texto": "Olá {{nome}}, tudo bem? Podemos continuar a sua análise?",
                 "situacao": "aprovado", "categoria": "utilidade", "parametros": ["nome"]},
                {"id": "m2", "nome": "lembrete_documentos", "texto": "Oi {{nome}}! Ainda faltam os documentos do seu pedido.",
                 "situacao": "aprovado", "categoria": "utilidade", "parametros": ["nome"]},
                {"id": "m3", "nome": "oferta_revisao_beneficio", "texto": "{{nome}}, temos uma novidade sobre a revisão do seu benefício. Quer saber?",
                 "situacao": "em_analise", "categoria": "marketing", "parametros": ["nome"]},
                {"id": "m4", "nome": "cobranca_documentos_v1", "texto": "Faltam documentos. Envie hoje.",
                 "situacao": "rejeitado", "categoria": "marketing", "parametros": []}]

    async def garantir_assinatura(self, *_, **__):
        return {"acao": "ja_estava_certa"}


class _RepoDemo:
    def __init__(self) -> None:
        self.fila: dict[str, dict[str, Any]] = {}
        self.biblioteca: list[dict[str, Any]] = [
            {"id": "b1", "nome": "lembrete-documentos", "tipo": "audio", "url": "https://exemplo/lembrete.ogg", "tamanho_bytes": 182_000,
             "pasta": "Mensagens agendadas", "criado_em": regras.agora_utc() - timedelta(days=3)},
            {"id": "b2", "nome": "passo-a-passo-meu-inss", "tipo": "documento", "url": "https://exemplo/passo-a-passo.pdf",
             "tamanho_bytes": 640_000, "pasta": "Mensagens agendadas", "criado_em": regras.agora_utc() - timedelta(days=1)},
            {"id": "b3", "nome": "video-boas-vindas", "tipo": "video", "url": "https://exemplo/boas-vindas.mp4", "tamanho_bytes": 4_200_000,
             "pasta": None, "criado_em": regras.agora_utc() - timedelta(days=9)}]
        self.execs: dict[str, dict[str, Any]] = {}
        agora = regras.agora_utc()
        self.seqs = {
            "s1": {"id": "s1", "nome": "Follow-up de documentos", "descricao": "Três lembretes em uma semana", "tipo_canal": "nao_oficial",
                   "ativa": True, "etiqueta": "📅 Follow-up ativo", "parar_ao_responder": True, "janela": regras.JANELA_PADRAO,
                   "passos": [{"qtd": 1, "unidade": "dia", "tipo": "texto", "texto": "Oi, Maria! Conseguiu separar os documentos?"},
                              {"qtd": 3, "unidade": "dia", "tipo": "audio", "midia_url": "https://exemplo/audio.ogg", "midia_nome": "lembrete.ogg"},
                              {"qtd": 7, "unidade": "dia", "tipo": "texto", "texto": "Última mensagem por aqui: quer continuar?"}]},
            "s2": {"id": "s2", "nome": "Reativação oficial", "descricao": None, "tipo_canal": "oficial", "id_canal_helena": "canal-oficial",
                   "ativa": True, "etiqueta": None,
                   "parar_ao_responder": True, "janela": {},
                   "passos": [{"qtd": 0, "unidade": "hora", "tipo": "modelo_oficial", "id_modelo_oficial": "m1", "nome_modelo_oficial": "retomada_atendimento"}]},
        }
        base = {"id_escritorio": "demo", "id_canal_helena": "canal-comum", "tipo_canal": "nao_oficial", "numero_canal": "5511900000000",
                "id_sessao_helena": "demo", "telefone": "5547992905629", "nome_contato": "Maria Aparecida", "id_execucao": None,
                "passo": None, "total_passos": None, "midia_url": None, "midia_nome": None, "parametros": {}, "criado_por": "Carlos",
                "origem": "conversa", "tentativas": 0}
        for i, extra in enumerate([
            {"tipo": "texto", "texto": "Bom dia, Maria! Só lembrando da perícia amanhã às 9h.", "agendada_para": agora + timedelta(hours=20), "situacao": "pendente"},
            {"tipo": "texto", "texto": "Recebemos seus documentos, obrigado!", "agendada_para": agora - timedelta(days=2), "situacao": "lida",
             "enviada_em": agora - timedelta(days=2), "respondeu_em": agora - timedelta(days=2) + timedelta(hours=1)},
            {"tipo": "imagem", "texto": "Segue o passo a passo", "midia_nome": "passo-a-passo.jpg", "midia_url": "https://exemplo/x.jpg",
             "agendada_para": agora - timedelta(days=1), "situacao": "conferir",
             "motivo": "sem resposta da LawChat no envio (ReadTimeout); talvez tenha saído"},
        ]):
            self.fila[f"x{i}"] = {**base, **extra, "id": f"x{i}"}

    async def liberado(self):
        return True

    async def token(self, _):
        return "demo"

    async def escritorio(self, _):
        return {"id": "demo", "nome": "Advocacia Demonstração", "fuso": "America/Sao_Paulo", "situacao": "ativo", "id_conta_helena": "demo"}

    async def escritorio_por_conta(self, conta):
        return await self.escritorio("demo") if conta == "demo" else None

    async def canais(self, _):
        return [{"id": "canal-comum", "numero": "5511900000000", "tipo": "nao_oficial", "ativo": True, "nome": "Comercial"},
                {"id": "canal-oficial", "numero": "5511911112222", "tipo": "oficial", "ativo": True, "nome": "Oficial"}]

    async def canal(self, e, c):
        return next((x for x in await self.canais(e) if x["id"] == c), None)

    async def sequencia(self, _, id_seq):
        return self.seqs.get(id_seq)

    async def sequencias(self, _, so_ativas=False):
        return list(self.seqs.values())

    async def salvar_sequencia(self, _, dados, id_sequencia=None, quem=None):
        i = id_sequencia or uuid.uuid4().hex[:8]
        self.seqs[i] = {**dados, "id": i}
        return i

    async def apagar_sequencia(self, _, id_sequencia):
        return self.seqs.pop(id_sequencia, None) is not None

    async def uso_da_biblioteca(self, _):
        return sum(len(b) for b, _m in _ARQUIVOS.values())

    async def midias(self, _, tipo=None):
        itens = [m for m in self.biblioteca if not tipo or m["tipo"] == tipo]
        return {"itens": itens, "usado_bytes": sum(m["tamanho_bytes"] for m in self.biblioteca)}

    async def modelos(self, _):
        return [{"id": "p1", "nome": "Boas-vindas", "texto": "Olá! Seja bem-vindo(a) ao escritório.", "midia_tipo": None, "midia_url": None, "midia_nome": None},
                {"id": "p2", "nome": "Lista de documentos", "texto": "Estes são os documentos que precisamos:\n- RG\n- CPF\n- Comprovante de residência",
                 "midia_tipo": None, "midia_url": None, "midia_nome": None}]

    async def gravar(self, itens, execucao=None):
        id_exec = None
        if execucao:
            id_exec = uuid.uuid4().hex[:8]
            self.execs[id_exec] = {**execucao, "id": id_exec, "situacao": "ativa", "etiqueta_posta": False, "iniciada_em": regras.agora_utc(),
                                   "id_escritorio": "demo"}
        ids = []
        for item in itens:
            i = uuid.uuid4().hex[:8]
            self.fila[i] = {**item, "id": i, "id_execucao": id_exec, "situacao": "pendente", "tentativas": 0,
                            "nome_sequencia": (execucao or {}).get("nome_sequencia")}
            ids.append(i)
        return {"id_execucao": id_exec, "ids": ids}

    async def marcar_etiqueta_posta(self, id_exec, posta=True, id_contato=None):
        self.execs[id_exec]["etiqueta_posta"] = posta

    async def execucoes_ativas_do_contato(self, _, telefone, id_contato, com_pausadas=False):
        saida = []
        for e in self.execs.values():
            if (e["situacao"] == "ativa" or (com_pausadas and e["situacao"] == "pausada")) and e["telefone"] == telefone:
                base = max(x for x in (e["iniciada_em"], e.get("retomada_em")) if x)
                sairam = [i["enviada_em"] for i in self.fila.values() if i.get("id_execucao") == e["id"] and i.get("enviada_em") and i["enviada_em"] >= base]
                saida.append({**e, "marco_resposta": min(sairam) if sairam else None})
        return saida

    async def execucoes(self, _, situacao=None, telefone=None, **__):
        saida = []
        for e in self.execs.values():
            if (situacao and e["situacao"] != situacao) or (telefone and e["telefone"] != telefone):
                continue
            meus = [i for i in self.fila.values() if i["id_execucao"] == e["id"]]
            abertos = sorted(i["agendada_para"] for i in meus if i["situacao"] in ("pendente", "aguardando"))
            saida.append({**e, "total": len(meus), "enviadas": sum(i["situacao"] in regras.SAIRAM for i in meus),
                          "faltam": sum(i["situacao"] == "pausado" for i in meus), "proxima": abertos[0] if abertos else None})
        return saida

    async def execucao(self, _, id_exec):
        return self.execs.get(id_exec)

    async def encerrar_execucao(self, _, id_exec, situacao, motivo=None, quem=None):
        e = self.execs.get(id_exec)
        if not e or e["situacao"] not in ("ativa", "pausada"):
            return None, 0
        e["situacao"] = situacao
        n = 0
        for i in self.fila.values():
            if i["id_execucao"] == id_exec and (i["situacao"] in regras.ABERTAS or i["situacao"] == "pausado"):
                i["situacao"], n = "cancelada", n + 1
        return dict(e), n

    async def pausar_execucao(self, _, id_exec, motivo, quem=None, respondeu_em=None):
        e = self.execs.get(id_exec)
        if not e or e["situacao"] != "ativa":
            return None, 0
        e.update(situacao="pausada", motivo=motivo)
        n = 0
        for i in self.fila.values():
            if i["id_execucao"] == id_exec and i["situacao"] in regras.ABERTAS:
                i["situacao"], n = "pausado", n + 1
        return dict(e), n

    async def continuar_execucao(self, _, id_exec, agora, reagendar):
        e = self.execs.get(id_exec)
        if not e or e["situacao"] != "pausada":
            return None, []
        guardados = sorted((i for i in self.fila.values() if i["id_execucao"] == id_exec and i["situacao"] == "pausado"),
                           key=lambda i: i["agendada_para"])
        sairam = [i["agendada_para"] for i in self.fila.values() if i["id_execucao"] == id_exec and i["situacao"] in regras.SAIRAM]
        base = max(sairam) if sairam else e["iniciada_em"]
        for i in guardados:
            i.update(situacao="pendente", agendada_para=reagendar(agora + (i["agendada_para"] - base), {}, None))
        e.update(situacao="ativa", motivo=None)
        return dict(e), guardados

    async def etiqueta_em_uso(self, *_):
        return False

    async def itens(self, _, telefone=None, **__):
        lista = [dict(i) for i in self.fila.values() if not telefone or i["telefone"] == telefone]
        lista.sort(key=lambda i: i["agendada_para"])
        return lista, len(lista)

    async def item(self, _, id_item):
        return self.fila.get(id_item)

    async def cancelar_item(self, _, id_item, quem):
        i = self.fila.get(id_item)
        if not i or i["situacao"] not in regras.ABERTAS:
            return None
        i.update(situacao="cancelada", cancelada_por=quem)
        return dict(i)

    async def resolver_conferir(self, _, id_item, saiu, quem):
        i = self.fila.get(id_item)
        if not i or i["situacao"] != "conferir":
            return False
        i.update(situacao="enviada" if saiu else "falhou", motivo=None if saiu else "conferido pela equipe: não saiu")
        return True


class _AgendadorDemo(Agendador):
    async def guardar_arquivo(self, id_escritorio, nome, mime, bruto):
        chave = uuid.uuid4().hex[:10]
        _ARQUIVOS[chave] = (bruto, mime or "application/octet-stream")
        from app.agendador.servico import tipo_do_arquivo
        tipo = tipo_do_arquivo(mime, nome)
        url = f"http://localhost:8033/demo-arquivo/{chave}"
        self.repo.biblioteca.insert(0, {"id": chave, "nome": nome.rsplit(".", 1)[0], "tipo": tipo, "url": url, "tamanho_bytes": len(bruto),
                                        "pasta": "Mensagens agendadas", "criado_em": regras.agora_utc()})
        return {"midia_url": url, "midia_nome": nome, "tipo": tipo, "tamanho": len(bruto), "id_midia": chave}


_helena = _HelenaDemo()
app = criar_app(agendador=_AgendadorDemo(_RepoDemo(), helena_por_token=lambda t, u: _helena), motor=False)


@app.get("/demo-arquivo/{chave}")
async def _arquivo(chave: str) -> Response:
    bruto, mime = _ARQUIVOS.get(chave, (b"", "text/plain"))
    return Response(bruto, media_type=mime)
