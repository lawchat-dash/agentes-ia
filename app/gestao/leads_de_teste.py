"""Leads que não contam nos números: Painel inicial, Relatórios e Placar da IA (leads, contratos, custo de token).

Pedido do dono (09/12): os números contam só os leads que a IA ATENDEU de fato. Ficam de fora:
  - o lead que a IA nunca respondeu em produção: chegou com a IA desligada, com o agente pausado ou com o filtro de
    número ligado (o agente "responde só a um número", modo teste). Quando o filtro sai e a IA responde, passa a contar;
  - os números da LawChat (NUMEROS_LAWCHAT): o suporte (31) 4003-5627 e os de teste da equipe, (31) 9258-3701 e
    (31) 98693-6492. Vale para o lead que escreve desses números e para o que chega no canal (número da IA) deles.
    Comparados por DDD + 8 últimos dígitos (com ou sem o nono dígito).
  - os números do PRÓPRIO escritório (os canais dele): 12/12, migração da Karina, o número interno da equipe e o
    número da IA vieram do Weaver como "leads", e um contrato de cliente feito com o telefone do escritório contava;
  Exceção (11/12, dono): o lead trazido de um fluxo antigo (origem.importado_de, ver scripts/migrar_n8n.py) conta mesmo
  sem resposta da IA nova: o fluxo antigo é que o atendeu, e o filtro "Sistema" do Placar separa esses números.
O custo da IA conta só as chamadas de turnos em produção de leads que contam (o teste e o laboratório ficam de fora).

Nada é apagado: só deixa de ser contado. As conversas, o consumo do mês (limite e cobrança) e o histórico seguem iguais.
"""

from __future__ import annotations

NUMEROS_LAWCHAT = ("3140035627", "3192583701", "3186936492")   # DDD + 8 últimos dígitos


def e_numero_da_lawchat(numero: str | None) -> bool:
    """O telefone (55 + DDD + número, com ou sem o nono dígito) é um dos números da LawChat?"""
    import re
    d = re.sub(r"\D", "", numero or "")
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    return len(d) in (10, 11) and (d[:2] + d[-8:]) in NUMEROS_LAWCHAT


def _chave(expr: str) -> str:
    """DDD + 8 últimos dígitos de um telefone (55 + DDD + número, com ou sem o nono dígito)."""
    d = f"regexp_replace(coalesce({expr}, ''), '[^0-9]', '', 'g')"
    return (f"(case when {d} like '55%' and length({d}) in (12, 13) then substr({d}, 3, 2) || right({d}, 8) "
            f"when length({d}) in (10, 11) then left({d}, 2) || right({d}, 8) else {d} end)")


def lead_da_lawchat(l: str = "l") -> str:
    """Só os números da LawChat (suporte e testes): o lead escreve deles ou chega no canal deles. 11/12 (dono): nunca
    aparecem no consumo do cliente."""
    numeros = ", ".join(f"'{n}'" for n in NUMEROS_LAWCHAT)
    return f"""(exists (select 1 from agentesia_contatos ct_w where ct_w.id = {l}.id_contato
                  and {_chave('ct_w.telefone_normalizado')} in ({numeros}))
      or exists (select 1 from agentesia_canais ca_w where ca_w.id = {l}.id_canal
                  and {_chave('ca_w.numero_normalizado')} in ({numeros})))"""


def lead_de_teste(l: str = "l") -> str:
    """Expressão SQL (boolean) verdadeira quando o lead do alias `l` NÃO conta nos números."""
    numeros = ", ".join(f"'{n}'" for n in NUMEROS_LAWCHAT)
    # Dono, 14/12: número sem IA (lead sem agente) nunca aparece no dash, nem os importados de antes.
    return f"""({l}.id_agente is null
      or exists (select 1 from agentesia_contatos ct_t where ct_t.id = {l}.id_contato
                  and {_chave('ct_t.telefone_normalizado')} in ({numeros}))
      or exists (select 1 from agentesia_canais ca_t where ca_t.id = {l}.id_canal
                  and {_chave('ca_t.numero_normalizado')} in ({numeros}))
      or exists (select 1 from agentesia_contatos ct_p join agentesia_canais ca_p on ca_p.id_escritorio = ct_p.id_escritorio
                  where ct_p.id = {l}.id_contato
                    and {_chave('ca_p.numero_normalizado')} = {_chave('ct_p.telefone_normalizado')})
      or (coalesce({l}.origem->>'importado_de', '') = ''
          and not exists (select 1 from agentesia_turnos t_t where t_t.id_lead = {l}.id and t_t.modo = 'producao'
                            and t_t.situacao = 'respondido')))"""


def leads_de_teste_cte(onde_escritorio: str) -> str:
    """CTE `fora`: ids dos leads que não contam. `onde_escritorio`: filtro do lead l (ex.: "l.id_escritorio = $1::uuid")."""
    return f"fora as materialized (select l.id from agentesia_leads l where {onde_escritorio} and {lead_de_teste('l')})"


def chamada_fora(coluna_turno: str = "id_turno") -> str:
    """Condição: a chamada de IA conta (sem turno, ou turno em produção de um lead que conta). Usa a CTE `fora`."""
    return (f"({coluna_turno} is null or exists (select 1 from agentesia_turnos t_f where t_f.id = {coluna_turno} "
            f"and t_f.modo = 'producao' and t_f.id_lead not in (select id from fora)))")


def chamada_que_conta(coluna_turno: str = "id_turno") -> str:
    """Como chamada_fora, sem a CTE: a chamada é de um turno em produção de um lead que conta."""
    return (f"exists (select 1 from agentesia_turnos t_c join agentesia_leads l_c on l_c.id = t_c.id_lead "
            f"where t_c.id = {coluna_turno} and t_c.modo = 'producao' and not {lead_de_teste('l_c')})")
