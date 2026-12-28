"""Triagem do BPC pela regra de um escritório só (interno, sem tela: dono, 26/12).

    config.ajustes.triagem_bpc = {"idade_idoso": 64, "renda_por_pessoa": 500, "laudo_com_cid": true}

Pedido de um escritório (27/12): idoso a partir dos 64 (o contrato é feito agora e o pedido entra aos 65), renda de até
R$ 500 por pessoa e, abaixo dos 64, laudo médico com CID. Fora disso o lead não é qualificado lá.

Sem a chave nada muda para ninguém: 65 anos (63 e 64 = fechamento futuro com a equipe), as faixas de renda do BPC e o laudo
que nunca decide (dono, 21/12). O que a equipe já confere (renda que depende do benefício de outro morador ou de pensão
alimentícia, só doença comum controlada) continua indo para a equipe também aqui.

Quem lê a regra é catalogo.triagem_bpc(config), que só responde nos produtos de BPC.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

IDADE_DA_LEI = 65
FATO = "laudo_com_cid"
VALORES = ("sim", "nao", "nao_sabe")

PERGUNTA_DO_LAUDO = "Vocês já têm o laudo médico com o CID da condição de saúde?"
ROTULO_DO_MOTIVO = "que ainda não tem nenhum laudo médico da condição de saúde"
# Negativa de propósito: "não" e "ainda não" confirmam, "tenho sim" corrige.
PERGUNTA_DO_MOTIVO = "vocês ainda não têm nenhum laudo ou relatório médico da condição de saúde, nem antigo?"
FALTA_O_LAUDO = "se já tem o laudo médico com o CID da condição de saúde"
SEM_FALAR_DO_LIMITE = ("Diga só que, com a renda de hoje da casa, o escritório não consegue seguir com esse pedido agora, e que ele "
                       "pode chamar de novo se a renda mudar.")
FALA_DA_RENDA = ("Com a renda que a família tem hoje, o escritório não consegue seguir com esse pedido agora. Se a renda da casa mudar, é "
                 "só me chamar aqui que eu olho de novo.")
TEM_O_LAUDO = ("Você perguntou se eles ainda não têm o laudo e o lead respondeu que tem. Não desqualifique: siga a qualificação com a "
               "próxima pergunta do roteiro e deixe transferir_para vazio.")
SEM_PERGUNTAR_GASTOS = ("Neste escritório os gastos não mudam a conta da renda: não pergunte gastos. Tire essa pergunta e siga o "
                        "roteiro.")


def disse_que_tem(pergunta: list[str], resposta: list[str]) -> bool:
    """"Vocês ainda não têm nenhum laudo?" e "tenho sim": o sim desmente a pergunta, não confirma. `resposta` normalizada."""
    falou = " ".join(resposta)
    return bool(re.search(r"\b(?:laudos?|relat[oó]rios?)\b[^?]*\?", " ".join(pergunta), re.I)
                and re.search(r"\b(?:tenho|temos|tem|possuo|possui)\b", falou) and not re.search(r"\b(?:nao|nem|nada|nenhum\w*)\b", falou))


SIM_AMBIGUO = ("O \"sim\" do lead não diz se ele tem ou se não tem o laudo. Não desqualifique: pergunte uma vez no positivo: \"Então vocês têm "
               "algum laudo ou relatório médico, mesmo antigo?\" e deixe transferir_para vazio.")
FALTA_A_IDADE = "quantos anos tem quem vai receber o benefício"
CORRIGIU_A_CASA = ("O lead corrigiu quem mora ou trabalha na casa. Não desqualifique: pergunte quem mora hoje na casa e quanto entra por "
                   "mês agora.")
# Beneficio de outro morador: parte dele não entra na conta, então a soma do código não vale mais que a do extrator.
BENEFICIO_DE_ALGUEM = re.compile(r"\b(?:aposent\w*|pension\w*|pens(?:ao|oes)|bpc|loas|beneficio\w*)\b")
CASA_MUDOU = re.compile(r"\b(?:saiu|perdeu|perdi|parou|mandad[oa]|demitid[oa]|desempreg\w*|casou|separ(?:ou|amos|ei|ado|ada)|mudou|mora mais|"
                        r"faleceu|morreu)\b|\b(?:fiz|fez) aniversario\b|\bcomplet\w+ \d\d\b")
DIZ_QUE_AJUDA = re.compile(r"\b(?:consegu\w+|pod\w+|vamos|da (?:para|pra)) (?:sim )?(?:te |lhe )?(?:ajud\w+|seguir)\b")
# O valor do limite, dito pela IA. Com o limite do escritório ele nunca sai, nem quando o lead pergunta.
DISSE_O_LIMITE = re.compile(r"\blimite\b|\b(?:500|quinhentos)(?: 00)?(?: reais)? (?:por|cada) (?:pessoa|cabeca|morador)\b"
                            r"|\bpor (?:pessoa|cabeca)(?: \w+){0,6} (?<!\d )(?:500|quinhentos)\b")
_SEM_DOENCA = re.compile(r"(?=.*\b(?:nao|nada|nenhum\w*|saudavel)\b|.*\bsem (?:doenca|deficiencia|condicao|problema))"
                         r"(?:nao|nada|nenhum\w*|saudavel|sem|tem|tenho)(?: (?:nao|nada|nenhum\w*|doencas?|condicao|condicoes|problemas?|"
                         r"de|saude|deficiencia|limitacao|dificuldade|saudavel|e|tem|tenho))*")


_VOLTOU = re.compile(r"\b(?:laudos?|relatorio)\b|\b(?:completei|completou|fiz|fez|ja tenho|ja tem|to com|esta com)\b.{0,12}\b6[4-9]\b"
                     r"|\b(?:fiz|fez) aniversario\b|\b(?:saiu|perdeu|perdi|mandad[oa]|demitid[oa]|desempregad[oa]|separ(?:ei|ou|amos)|"
                     r"mudou|mora sozinh[oa])\b|\b(?:minha|meu) (?:mae|pai|filh[oa]|marido|esposa|irma|irmao|avo)\b")
_SO_PROMETE = re.compile(r"\b(?:vou|vamos|quando|assim que|se eu|obrigad[oa] pel[oa])\b")


def voltou_com_novidade(novas: list[str]) -> bool:
    """O dispensado trouxe o que faltava ("saiu o laudo", "completei 64", "ele perdeu o emprego"); "vou pegar o laudo" ainda não."""
    fala = _normal(" ".join(str(t or "") for t in novas or []))
    return bool(_VOLTOU.search(fala) and not _SO_PROMETE.search(fala))


def _normal(texto: Any) -> str:
    from app.cerebro.extrator import normalizar

    return normalizar(str(texto or "")).strip()


def sem_doenca(fatos: dict[str, Any] | None) -> bool:
    """O lead disse que não há doença nem deficiência ("nenhuma"). Vazio é outra coisa: ainda não se sabe."""
    return bool(_SEM_DOENCA.fullmatch(_normal((fatos or {}).get("condicao_saude"))))


def _idade(fatos: dict[str, Any] | None) -> int | None:
    from app.contrato.dados import idade_do_titular

    if str((fatos or {}).get("beneficiario_idade") or (fatos or {}).get("beneficiario_idade") == 0 and "0").strip() == "0":
        return 0                                                # bebê: 0 é idade, não é vazio
    return idade_do_titular(fatos)


@dataclass(frozen=True)
class Triagem:
    idade_idoso: int = IDADE_DA_LEI
    renda_por_pessoa: float | None = None
    laudo_com_cid: bool = False

    @property
    def idade_propria(self) -> bool:
        """O escritório aceita o idoso antes dos 65 da lei. Sem isso, 63 e 64 anos seguem na regra de todos."""
        return self.idade_idoso < IDADE_DA_LEI

    def abaixo_da_idade(self, fatos: dict[str, Any] | None) -> bool:
        """A idade é conhecida e não chega à do idoso deste escritório."""
        idade = _idade(fatos)
        return idade is not None and idade < self.idade_idoso

    def espera_os_65(self, fatos: dict[str, Any] | None) -> bool:
        """Já é idoso para o escritório, mas o pedido só entra aos 65: contrato agora, pedido depois."""
        idade = _idade(fatos)
        return idade is not None and self.idade_idoso <= idade < IDADE_DA_LEI

    def laudo_decide(self, fatos: dict[str, Any] | None) -> bool:
        return self.laudo_com_cid and self.abaixo_da_idade(fatos)

    def falta_saber_do_laudo(self, fatos: dict[str, Any] | None) -> bool:
        """O laudo decide para esta pessoa e a ficha ainda não diz se ele existe."""
        return self.laudo_decide(fatos) and (fatos or {}).get(FATO) in (None, "")

    def pode_ficar_fora(self, fatos: dict[str, Any] | None) -> bool:
        """Ainda não tem a idade e falta a doença ou o laudo: a renda dentro do limite, sozinha, não qualifica."""
        fatos = fatos or {}
        return self.abaixo_da_idade(fatos) and (
            fatos.get("condicao_saude") in (None, "") or sem_doenca(fatos) or (self.laudo_com_cid and str(fatos.get(FATO) or "") == "nao"))

    def fora_pelo_laudo(self, fatos: dict[str, Any] | None) -> bool:
        return self.laudo_decide(fatos) and str((fatos or {}).get(FATO) or "") == "nao"

    def renda_acima(self, fatos: dict[str, Any] | None) -> bool:
        """A conta da ficha passa do limite do escritório. Renda a conferir e auxílio-doença ficam com a equipe."""
        fatos = fatos or {}
        if self.renda_por_pessoa is None or str(fatos.get("renda_a_conferir") or "") == "sim" \
                or fatos.get("recebe_beneficio") == "auxilio_doenca":
            return False
        try:
            return float(fatos["renda_total_reais"]) / int(fatos["pessoas_na_casa"]) > self.renda_por_pessoa
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return False

    def motivo_pela_ficha(self, fatos: dict[str, Any] | None) -> tuple[str, Any] | None:
        """Motivo que não é um valor fixo: a conta da renda e a falta de doença antes da idade."""
        fatos = fatos or {}
        if self.renda_acima(fatos):
            return "renda_total_reais", fatos["renda_total_reais"]
        if self.abaixo_da_idade(fatos) and sem_doenca(fatos) and str(fatos.get("sequela") or "") != "sim":
            return "condicao_saude", fatos["condicao_saude"]
        return None

    # ------------------------------------------------------------------ textos do motor
    def guia_do_extrator(self) -> str:
        return ("sim | nao | nao_sabe (se quem vai receber tem laudo, relatório ou atestado médico da condição de saúde. sim: diz que "
                "tem, mesmo sem saber se traz o CID, ou mandou a foto dele. nao: só quando diz que NÃO tem, que ainda vai pegar ou que "
                "o médico ainda não deu. nao_sabe: não sabe se a pessoa tem. Exame, receita, remédio, consulta marcada, tratamento ou "
                "o nome da doença, sozinhos, não respondem: deixe vazio)")

    def linha_da_renda(self, faixa: str) -> str:
        if faixa == "qualifica":
            return ("está dentro do limite de renda deste escritório: não pergunte gastos e siga o roteiro"
                    + (f" (quem tem menos de {self.idade_idoso} anos ainda precisa do laudo com CID)" if self.laudo_com_cid else ""))
        return ("está ACIMA do limite de renda deste escritório, e gastos não mudam a conta aqui: não pergunte gastos, não diga que dá "
                "para ajudar e não passe para o Closer. Confirme uma vez, em uma pergunta curta que comece com \"Só pra confirmar\", quem "
                "trabalha ou recebe na casa e quanto entra por mês; se for isso mesmo, desqualifique pela renda, sem dizer o limite nem a "
                "conta. Aposentadoria, pensão ou BPC de até 1 salário mínimo de morador com 65 anos ou mais ou com deficiência não conta: "
                "se a renda é essa, não desqualifique, siga o roteiro")

    def linha_de_quem_espera(self, fatos: dict[str, Any] | None, ja_disse: bool) -> str:
        """Para quem já tem a idade do escritório e ainda não fez 65 (espera_os_65)."""
        return (f"(sistema) Quem vai receber tem {_idade(fatos)} anos e neste escritório já dá para começar: o contrato e a documentação "
                f"são feitos agora e o pedido entra quando completar {IDADE_DA_LEI}. "
                + ("" if ja_disse else "Diga isso ao lead nesta resposta, em 1 frase simples. ")
                + "Pela idade não precisa de laudo nem de doença: siga o roteiro.")

    def fala_de_quem_espera(self, fatos: dict[str, Any] | None) -> str:
        return (f"Com {_idade(fatos)} anos já dá para começar: a gente deixa o contrato e a documentação prontos agora e dá entrada no "
                f"pedido assim que completar {IDADE_DA_LEI}.")

    def linha_da_idade(self, idade: int) -> str:
        return (f"(sistema) Quem vai receber tem {idade} anos e o lead falou de esperar a idade. Diga com clareza, em 1 frase: aqui o BPC "
                f"por idade começa aos {self.idade_idoso} (o contrato é feito e o pedido entra aos {IDADE_DA_LEI}); antes disso, só para quem "
                "tem deficiência ou doença de longo prazo que limita"
                + (" e já tem o laudo médico com o CID" if self.laudo_com_cid else "")
                + ". Da aposentadoria por contribuição, o escritório avalia o histórico. Se ainda não sabe, pergunte se ele tem alguma "
                "doença ou limitação.")

    @property
    def orientacao_da_idade(self) -> str:
        """No lugar do fechamento futuro com a equipe: aqui a idade já qualifica."""
        return (f"Quem vai receber já tem {self.idade_idoso} anos: neste escritório isso qualifica pela idade, sem laudo e sem doença. Não "
                "desqualifique nem mande para a equipe por causa da idade ou do laudo: deixe transferir_para e notificacao vazios, diga que o "
                f"contrato é feito agora e o pedido entra quando completar {IDADE_DA_LEI}, e siga a próxima pergunta do roteiro.")

    @property
    def orientacao_da_renda_dentro(self) -> str:
        return ("Pela conta do sistema, a renda por pessoa da casa é R$ {valor} ({renda} / {pessoas} pessoas): está dentro do limite de renda "
                "deste escritório. Não desqualifique por renda: siga o roteiro. Deixe transferir_para vazio.")

    def situacoes(self) -> dict[str, str]:
        """As regras de situação rara que diziam que o laudo não é preciso (catalogo.REGRAS_DE_SITUACAO), com a deste escritório."""
        if not self.laudo_com_cid:
            return {}
        idade = self.idade_idoso
        return {
            "situacao_laudo_bpc": (
                "BPC, laudo ou documento: não comente diagnóstico, CID, nível, remédio ou médico, nem se serve, está completo ou "
                "vencido; nunca dê validade de laudo ou CadÚnico. Laudo mandado conta como \"tem laudo\". \"Esse laudo serve?\": \"Quem "
                "confere os documentos é a nossa equipe, na hora de montar o pedido.\" \"Posso mandar o laudo?\": \"Se quiser pode, mas "
                f"agora não precisa.\" Quem tem {idade} anos ou mais não precisa de laudo: \"Pela idade, o laudo nem é exigido.\" Quem tem "
                f"menos de {idade} e ainda não tem o laudo: siga a regra do laudo do roteiro, sem dizer que dá para seguir sem ele. "
                "Documento de benefício só conta depois de perguntar de quem é."),
            "situacao_pericia_e_laudo": (
                "Perícia ou laudo: não oriente o que dizer, pedir alta, sintomas ou o processo de outro advogado: \"Na perícia, o mais "
                "importante é contar a verdade sobre as dificuldades do dia a dia. A equipe orienta como se preparar.\" Quem faz o laudo: "
                "\"Quem faz o laudo é o médico que acompanha a pessoa (pode ser pelo SUS). Ele precisa trazer o CID.\" Vai buscar o laudo "
                f"antes de seguir: com {idade} anos ou mais, \"Não precisa agora, dá pra seguir sem ele 😊\" e a próxima pergunta; com menos de "
                f"{idade}, siga a regra do laudo do roteiro. \"Vai dar certo?\": \"Não posso prometer o resultado, mas a gente cuida de tudo "
                "para o pedido ir do jeito certo.\""),
        }

    # ------------------------------------------------------------------ quem confere as trocas (supervisor e conferência)
    def para_quem_confere(self, fatos: dict[str, Any] | None = None) -> str:
        """A regra e, com a ficha, a conta pronta (quem relê errava a divisão)."""
        fatos = fatos or {}
        ditos = {"beneficiario_idade": "idade de quem vai receber", FATO: "tem laudo médico",
                 "renda_total_reais": "renda da casa por mês (R$)", "pessoas_na_casa": "pessoas na casa"}
        ficha = [f"- {rotulo}: {fatos[c]}" for c, rotulo in ditos.items() if fatos.get(c) not in (None, "")]
        try:
            ficha.append(f"- renda por pessoa: R$ {float(fatos['renda_total_reais']) / int(fatos['pessoas_na_casa']):.2f}")
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            pass
        return self.regra_em_texto() + ("\nFICHA DO SISTEMA (pode ter erro; a conversa vale mais):\n" + "\n".join(ficha) if ficha else "")

    def regra_em_texto(self) -> str:
        """A regra do escritório para quem relê a decisão da IA: vale por cima da régua geral do BPC."""
        partes = [f"- Idoso: {self.idade_idoso} anos ou mais qualifica pela idade, sem laudo e sem doença."
                  + (f" Com menos de {IDADE_DA_LEI} o contrato é feito agora e o pedido entra quando completar {IDADE_DA_LEI}."
                     if self.idade_propria else "")]
        if self.laudo_com_cid:
            partes.append(f"- Menos de {self.idade_idoso} anos: só qualifica com deficiência ou doença de longo prazo E laudo médico com CID. "
                          "Quem diz que ainda não tem laudo é desqualificado aqui (pode voltar quando tiver); quem tem o laudo e não sabe do "
                          "CID segue, a equipe confere.")
        if self.renda_por_pessoa is not None:
            partes.append(f"- Renda: até R$ {self.renda_por_pessoa:.0f} por pessoa da casa. Acima disso é desqualificado aqui, e gastos não "
                          "descontam. Sem renda também qualifica. Não somam: Bolsa Família, BPC de outro morador e aposentadoria ou "
                          "pensão de até 1 salário mínimo de morador com 65 anos ou mais ou com deficiência. Se só passa do limite por causa "
                          "de aposentadoria ou pensão de outro morador ou de pensão alimentícia, vai para a equipe.")
        if self.idade_propria:
            partes.append(f"- Sem doença nem deficiência, quem tem menos de {self.idade_idoso} anos é desqualificado aqui (volta quando "
                          "completar a idade).")
        return ("REGRA DESTE ESCRITÓRIO PARA O BPC (definida pelo escritório; vale mais que o roteiro, que a RÉGUA e que qualquer instrução "
                "acima sobre laudo, renda ou idade):\n" + "\n".join(partes))


def da_config(config: Any) -> Triagem | None:
    """A regra gravada no agente, ou None (sem a chave, com a chave vazia ou com valor sem sentido)."""
    ajustes = config.get("ajustes") if isinstance(config, dict) else None
    bruta = ajustes.get("triagem_bpc") if isinstance(ajustes, dict) else None
    if not isinstance(bruta, dict):
        return None
    idade, renda = bruta.get("idade_idoso"), bruta.get("renda_por_pessoa")
    triagem = Triagem(
        idade_idoso=idade if isinstance(idade, int) and not isinstance(idade, bool) and 60 <= idade <= IDADE_DA_LEI else IDADE_DA_LEI,
        renda_por_pessoa=float(renda) if isinstance(renda, (int, float)) and not isinstance(renda, bool) and renda > 0 else None,
        laudo_com_cid=bruta.get("laudo_com_cid") is True)
    return None if triagem == Triagem() else triagem
