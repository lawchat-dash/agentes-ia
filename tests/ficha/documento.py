"""Monta docs/ficha_cadastral/FICHAS.md: um exemplo pronto por produto e os 5 modelos novos.

    python -m tests.ficha.documento          # grava o arquivo de novo (rodar quando mudar a ficha, um modelo ou uma demonstração)
    python -m tests.ficha.documento --casos  # regrava as fichas esperadas de tests/ficha/casos (ler a diferença antes de aceitar)

O teste test_documento_das_fichas_em_dia (tests/test_ficha_contrato.py) falha se o arquivo ficar para trás."""

import sys
from datetime import datetime, timezone

from app.contrato import ficha
from app.contrato import resumo as cresumo
from scripts.cadastrar_fichas import NOVAS, RAIZ, texto
from tests.ficha import AQUI, NOMES, ficha_do_caso, modelo, resposta
from tests.ficha import CASOS as CONVERSAS_DIFICEIS
from tests.ficha.demos import DEMOS, mensagens

ARQUIVO = RAIZ / "docs" / "ficha_cadastral" / "FICHAS.md"
ASSINADO_EM = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc)
CASOS = {
    "auxilio-acidente-v2": "Moto em 2019. Assinou por ele mesmo.",
    "bpc-loas-autismo-v2": "Filho de 7 anos. A mãe assinou.",
    "bpc-loas-geral-v2": "Mãe com esquizofrenia. A filha assinou e mandou uma senha na conversa.",
    "bpc-loas-idoso-v2": "Idoso que assinou por ele mesmo e já tem pedido em análise.",
    "salario-maternidade-v2": "Bebê já nascido, mãe desempregada.",
    "pedido-em-analise-v2": "Auxílio-doença parado, com uma negativa antiga.",
    "acidente-de-trabalho-v2": "Prensa sem proteção, contra a empresa.",
    "auxilio-acidente-burnout-v2": "Burnout em call center, com processo trabalhista de outro advogado.",
    "bpc-suspenso-v2": "BPC de idosa cortado por CadÚnico vencido.",
}
RESUMO_DO_EXEMPLO = """📄 Resumo do caso:
Acidente: Moto, fratura no tornozelo direito | Ano: 2019 | Auxílio-doença: Sim, 5 meses | Limitação: não agacha direito nem sobe escada com peso

📊 Qualidade do contrato:
Alta — cirurgia com placa e limitação até hoje

💰 Potencial retorno:
Alto"""


def pronta(slug: str) -> str:
    d = DEMOS[slug]
    material = ficha.Material(d["contrato"], mensagens(slug), whatsapp=d["whatsapp"], assinado_em=ASSINADO_EM)
    return ficha.preencher(modelo(slug), resposta(slug), material, atendente=d["agente"]).texto


def montar() -> str:
    linhas = [
        "# Fichas cadastrais do contrato assinado",
        "",
        "Quando o contrato é assinado (ZapSign ou TramitaSign), a anotação \"📄 Contrato Assinado!\" sai com o resumo de hoje e, "
        "embaixo dele, a ficha cadastral do cliente já preenchida.",
        "",
        "- **O modelo é o do app de resumo de conversas** (aba Modelos), lido na hora. Editou lá, muda na próxima assinatura.",
        "- **Dado pessoal vem do contrato.** Os dados do caso vêm da conversa. Se os dois não batem, a ficha avisa.",
        "- **Nada é inventado.** O que ninguém disse sai como NÃO INFORMADO. Quando a IA não tem certeza, entra a fala do cliente entre aspas.",
        "- **Senha nunca é copiada.** A ficha só avisa que ela foi mandada.",
        "- **Se a ficha falhar,** a anotação de hoje sai igual e a ficha é tentada de novo depois.",
        "",
        "## Qual ficha sai em cada produto",
        "",
        "| Produto | Ficha no app de resumos | |",
        "|---|---|---|",
        *[f"| {DEMOS[s]['nome']} | {NOMES[ficha.familia(s)]} | {'nova' if ficha.familia(s) in NOVAS else 'já existia'} |" for s in DEMOS],
        "",
        "Período de Graça é uma etapa do Auxílio-Acidente e usa a ficha dele. As versões só texto usam a mesma ficha do produto.",
        "",
        "Produto novo: basta cadastrar no app uma ficha com o nome dele, como \"Ficha Cadastral (Pensão por Morte)\".",
        "",
        "## Exemplos prontos",
        "",
        "Conversas de demonstração: pessoas, CPFs e números são inventados.",
        "",
    ]
    for i, slug in enumerate(DEMOS):
        nota = pronta(slug)
        if i == 0:                                                  # o primeiro mostra a anotação inteira, como a equipe vê
            nota = f"{cresumo.nota(RESUMO_DO_EXEMPLO, 'Auxílio-Acidente')}\n\n{ficha.SEPARADOR}\n\n{nota}"
        linhas += [f"### {DEMOS[slug]['nome']}", "", CASOS[slug] + (" Aqui, a anotação inteira." if i == 0 else ""), "", "```text", nota, "```", ""]
    linhas += ["## Os 5 modelos novos", "",
               "Feitos a partir da ficha do Auxílio-Acidente: mesma estrutura, mesma ordem e mesmas regras, mudando só o que é de cada benefício. "
               "Depois de cadastrados, vale o texto que estiver no app.", ""]
    for familia, nome in NOVAS.items():
        linhas += [f"### {nome}", "", "```text", texto(familia), "```", ""]
    return "\n".join(linhas).rstrip() + "\n"


if __name__ == "__main__":
    if "--casos" in sys.argv:
        for caso in CONVERSAS_DIFICEIS:
            (AQUI / "casos" / f"{caso}.txt").write_text(ficha_do_caso(caso).texto + "\n", encoding="utf-8", newline="\n")
        print(len(CONVERSAS_DIFICEIS), "fichas esperadas gravadas")
    else:
        ARQUIVO.write_text(montar(), encoding="utf-8", newline="\n")
        print(ARQUIVO, len(montar()))
