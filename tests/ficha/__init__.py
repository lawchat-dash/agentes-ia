"""Material de teste da ficha cadastral do contrato assinado (app/contrato/ficha.py). Tudo aqui é inventado.

demos.py             uma conversa de demonstração por produto
respostas/           o que a IA devolveria em cada uma (feito pelo Claude lendo a conversa, sem gastar na OpenAI)
casos/               conversas difíceis, com erros de propósito na resposta da IA, e a ficha que tem de sair (.txt)
modelos_do_app/      cópia, só para teste, dos 2 modelos que já estavam cadastrados no app de resumo em 27/12; em produção o
                     texto é sempre o da tabela resumodeconversa_modelos, lido na hora
Os outros 5 modelos (os criados a partir do Auxílio-Acidente) estão em docs/ficha_cadastral/modelos."""

import json
import pathlib
from datetime import datetime, timezone

from app.contrato import ficha
from scripts.cadastrar_fichas import NOVAS, texto

AQUI = pathlib.Path(__file__).parent
NOMES = {"auxilio_acidente": "Ficha Cadastral (Auxílio Acidente)", "bpc": "Ficha Cadastral (Contrato BPC Loas)", **NOVAS}


def prompt(familia: str) -> str:
    return texto(familia) if familia in NOVAS else (AQUI / "modelos_do_app" / f"{familia}.txt").read_text(encoding="utf-8")


def modelo(slug: str) -> ficha.Ficha:
    qual = ficha.familia(slug)
    return ficha.ler_modelo(NOMES[qual], prompt(qual))


def resposta(slug: str) -> dict:
    return json.loads((AQUI / "respostas" / f"{slug}.json").read_text(encoding="utf-8"))


CASOS = sorted(p.stem for p in (AQUI / "casos").glob("*.json"))


def caso(nome: str) -> dict:
    """O caso com `mensagens` prontas e `dados` no formato da resposta da IA (os números são os do modelo de agora)."""
    from tests.ficha.demos import em_mensagens

    c = json.loads((AQUI / "casos" / f"{nome}.json").read_text(encoding="utf-8"))
    numeros = {(x.rotulo, x.secao): x.numero for x in modelo(c["slug"]).campos}
    itens = [{"numero": numeros[i["campo"], i["secao"]], "campo": i["campo"], "trecho": i["trecho"], "valor": i["valor"]} for i in c["itens"]]
    return {**c, "mensagens": em_mensagens("\n".join(c["conversa"])), "dados": {"itens": itens, "diferencas": c["diferencas"], "observacoes": c["observacoes"]}}


def ficha_do_caso(nome: str) -> ficha.Preenchida:
    c = caso(nome)
    material = ficha.Material(c["contrato"], c["mensagens"], whatsapp=c["whatsapp"], assinado_em=datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc))
    return ficha.preencher(modelo(c["slug"]), c["dados"], material, atendente=c["agente"])
