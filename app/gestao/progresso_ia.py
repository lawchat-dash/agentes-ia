"""Progresso da IA por lead (dono, 17/12): a "fofoca da IA" da tela Ao vivo.

Para cada lead: em que etapa ele está, quanto da etapa a IA já cumpriu (%) e o que ainda falta, em português simples
("falta: e-mail, CEP"). Só leitura e só métrica: nada disto entra no prompt nem muda a IA. Nasce no superadmin (regra
do Placar: métrica nova é validada pela equipe LawChat antes de ir ao cliente).

Cada etapa tem uma lista de itens; cada item é cumprido por um fato vigente do lead (agentesia_lead_fatos):
- Qualificação (SDR / Período de graça): as perguntas-chave do roteiro de cada família de produto.
- Closer: o aceite dos honorários (a metodologia do fechamento do dono vai trocar esta lista).
- Contrato: os campos obrigatórios do modelo de contrato do agente (a mesma conferência que gera o contrato).
- Assinatura: contrato enviado e assinatura.
"""

from __future__ import annotations

import json
from typing import Any

from app.cerebro import catalogo
from app.contrato import dados as cdados
from app.contrato import escolha

# Fase canônica do código da etapa (o mesmo agrupamento de rotas_relatorios._CODIGOS_FASE).
_FASE = {
    "sdr": "sdr", "periododegraca": "sdr", "periodograca": "sdr", "triagem": "sdr", "primeiroatendimento": "sdr",
    "closer": "closer", "comercial": "closer", "qualificado": "closer", "proposta": "closer",
    "analisemanual": "analise", "analise": "analise",
    "contratos": "contratos", "contrato": "contratos", "coletadados": "contratos", "coletadedados": "contratos",
    "dadosdocontrato": "contratos",
    "assinatura": "assinatura", "acompanhamentoassinatura": "assinatura", "aguardandoassinatura": "assinatura",
    "contratoassinado": "assinado", "assinado": "assinado",
    "desqualificado": "desqualificado", "foradoperfil": "desqualificado", "encerramento": "desqualificado",
}
NOME_FASE = {"sdr": "Qualificação", "closer": "Proposta (Closer)", "analise": "Análise da equipe",
             "contratos": "Dados do contrato", "assinatura": "Assinatura", "assinado": "Assinado",
             "desqualificado": "Desqualificado"}
# Ordem do funil (para ordenar e para a barra de etapas da tela).
ORDEM_FASE = {"sdr": 1, "closer": 2, "analise": 2, "contratos": 3, "assinatura": 4, "assinado": 5, "desqualificado": 0}

# Item = (rótulo do que falta, fatos que o cumprem). "a|b" = qualquer um; "fato=valor" = só esse valor.
_ADVOGADO = ("se já tem advogado", "tem_advogado_no_caso")
_BPC = (("quem é o beneficiário", "beneficiario_relacao"), ("idade do beneficiário", "beneficiario_idade"),
        ("condição de saúde", "condicao_saude"), ("se já recebe benefício", "recebe_beneficio"),
        ("quantas pessoas moram na casa", "pessoas_na_casa"), ("renda da casa", "renda_casa|renda_total_reais"),
        _ADVOGADO)
QUALIFICACAO: dict[str, tuple[tuple[str, str], ...]] = {
    "auxilio_acidente": (("quando foi o acidente", "acidente_ano|acidente_quando_incerto"),
                         ("como foi o acidente", "acidente_descricao"),
                         ("vínculo de trabalho na época", "vinculo_na_data"),
                         ("se ficou com sequela", "sequela"), _ADVOGADO),
    "bpc_infantil": _BPC, "bpc_idoso": _BPC, "bpc_geral": _BPC,
    "salario_maternidade": (("gestante ou pós-parto", "situacao"), ("mês do parto ou previsão", "evento_mes_ano"),
                            ("tipo de trabalho", "categoria"), ("se já recebeu por esse filho", "ja_recebeu_por_esse_filho"),
                            _ADVOGADO),
    "reativacao_bpc": (("situação do BPC", "situacao_bpc"), ("motivo do corte", "motivo_corte"),
                       ("quando foi cortado", "corte_quando"), _ADVOGADO),
    "pedido_em_analise": (_ADVOGADO,),
    "previdenciario": (("se já é aposentado", "aposentado"), ("se ficou com sequela", "sequela"), _ADVOGADO),
}
CLOSER = (("aceite dos honorários", "aceite_honorarios=sim"),)

# Nome curto de cada campo do contrato ("falta: CPF, CEP").
_ROTULO_CAMPO = {"nome": "nome completo", "cpf": "CPF", "cep": "CEP", "endereco": "rua", "numero": "número da casa",
                 "bairro": "bairro", "cidade": "cidade", "estado": "estado", "email": "e-mail", "rg": "RG",
                 "telefone": "telefone", "estado_civil": "estado civil", "profissao": "profissão",
                 "nacionalidade": "nacionalidade", "naturalidade": "naturalidade", "filiacao": "filiação",
                 "nomecompletomenor": "nome do(a) menor", "cpfdomenor": "CPF do(a) menor",
                 "nacionalidadedomenor": "nacionalidade do(a) menor", "naturalidadedomenor": "naturalidade do(a) menor",
                 "filiacaodomenor": "filiação do(a) menor", "vinculo": "vínculo com o(a) menor"}


def fase_do_codigo(codigo: str | None) -> str:
    chave = "".join(c for c in str(codigo or "sdr").lower() if "a" <= c <= "z")
    return _FASE.get(chave, "sdr")


def familia(produto: str | None, config: dict[str, Any] | None) -> str:
    """Família do produto do agente: a do catálogo; produto em código (auxilio_acidente) pelo próprio código."""
    if (produto or "") in QUALIFICACAO:
        return str(produto)
    return catalogo.familia_do_produto(config)


def _valor(bruto: Any) -> Any:
    if isinstance(bruto, str):
        try:
            return json.loads(bruto)
        except ValueError:
            return bruto
    return bruto


def fatos_vigentes(linhas: list[Any]) -> dict[str, Any]:
    """{chave: valor} das linhas (chave, valor) de agentesia_lead_fatos já filtradas por substituido_em is null."""
    return {r["chave"]: _valor(r["valor"]) for r in linhas}


def _cumprido(fatos: dict[str, Any], regra: str) -> bool:
    for alternativa in regra.split("|"):
        chave, _, esperado = alternativa.partition("=")
        valor = fatos.get(chave)
        if valor in (None, "", [], {}):
            continue
        if not esperado or str(valor).strip().lower() == esperado:
            return True
    return False


def _por_itens(itens: tuple[tuple[str, str], ...], fatos: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"rotulo": rotulo, "feito": _cumprido(fatos, regra)} for rotulo, regra in itens]


def _contrato(fatos: dict[str, Any], telefone: str | None, obrigatorios: tuple[str, ...],
              modelos: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    _, erros = escolha.conferir(fatos, telefone, obrigatorios, modelos)
    if modelos:
        # Agente com mais de um modelo: os campos são os do caso deste lead; sem o caso decidido, o que decide vem na frente.
        obrigatorios = escolha.campos_do_caso(modelos, escolha.escolher(fatos).caso)
        if erros and erros[0].pergunta:
            erros = erros[:1] + cdados.validar_dados(cdados.dados_dos_fatos(fatos), telefone, obrigatorios)[1]
            obrigatorios = (erros[0].campo, *obrigatorios)
    com_erro = {e.campo for e in erros}
    campos = list(dict.fromkeys([*obrigatorios, *(e.campo for e in erros)]))
    return [{"rotulo": _ROTULO_CAMPO.get(c) or escolha.ROTULOS.get(c, c), "feito": c not in com_erro} for c in campos]


def progresso(*, codigo_etapa: str | None, produto: str | None, config_agente: dict[str, Any] | None,
              fatos: dict[str, Any], telefone: str | None = None,
              obrigatorios_contrato: tuple[str, ...] | None = None,
              modelos_contrato: dict[str, Any] | None = None) -> dict[str, Any]:
    """{fase, nome_fase, pct, feitos, total, faltam[], itens[{rotulo, feito}]} da etapa em que o lead está."""
    fase = fase_do_codigo(codigo_etapa)
    itens: list[dict[str, Any]] = []
    if fase == "sdr":
        itens = _por_itens(QUALIFICACAO.get(familia(produto, config_agente), QUALIFICACAO["previdenciario"]), fatos)
    elif fase == "closer":
        itens = _por_itens(CLOSER, fatos)
    elif fase == "contratos":
        itens = _contrato(fatos, telefone, tuple(obrigatorios_contrato or cdados.OBRIGATORIOS_PADRAO), modelos_contrato)
    elif fase == "assinatura":
        itens = [{"rotulo": "contrato enviado", "feito": True}, {"rotulo": "assinatura do contrato", "feito": False}]
    elif fase == "assinado":
        itens = [{"rotulo": "contrato assinado", "feito": True}]
    feitos = sum(1 for i in itens if i["feito"])
    pct = round(100 * feitos / len(itens)) if itens else None
    return {"fase": fase, "nome_fase": NOME_FASE.get(fase, fase), "pct": pct, "feitos": feitos, "total": len(itens),
            "faltam": [i["rotulo"] for i in itens if not i["feito"]], "itens": itens}


def obrigatorios_do_modelo(config_zapsign: dict[str, Any] | None, id_agente: str | None) -> tuple[str, ...]:
    """Campos obrigatórios do modelo de contrato do agente (mesma escolha de acoes.Executor._modelo_do_contrato)."""
    return escolha.obrigatorios_do_agente(config_zapsign, id_agente)
