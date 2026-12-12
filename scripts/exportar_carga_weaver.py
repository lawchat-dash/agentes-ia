"""Exporta um cliente do Weaver (banco "Organização", AGENT WEAVER) para o arquivo da carga em bloco
(scripts/carga_bloco_n8n.py subir/aplicar). Só leitura; lê pela API do Supabase (SUPABASE_ACCESS_TOKEN).

  python scripts/exportar_carga_weaver.py <id_cliente no Weaver> <id_agente no Weaver> <pasta de saída> --escritorio <id no sistema novo> [--numero <número da IA>] [--decisoes arq.json]

Plano e decisões: docs/MIGRACAO_WEAVER_KARINA.md. A conversa do Weaver já vem inteira e com hora (`mensagens`):
origem gateway = lead, ai_agent = IA, plataforma = equipe. `lead.ia_ligada = false` = a equipe desligou a IA (fica
pausado, "IA + equipe"). Pula os números da LawChat e quem já está importado NESTE escritório do sistema novo (o
mesmo lead pode ter falado com dois escritórios: 6 mães da Karina já tinham vindo do Gasparotto e ficaram de fora, 12/12).
--decisoes: JSON {telefone: {"codigo": ..., "estado": ..., "motivo": ..., "assinado_em": ...}} conferido contra o CRM e a
ZapSign; vale mais que a etapa do Weaver.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

WEAVER = "iufswlfeceviybrbpbaq"
NOVO = "berkrzciqjrrlhdvtyin"
NUMEROS_LAWCHAT = ("40035627", "92583701", "86936492")      # mesmos de app/gestao/leads_de_teste.py (últimos 8)

ETAPA = {"sdr": "sdr", "closer": "closer", "contratos": "contratos", "assinatura": "assinatura",
         "periododegraca": "periododegraca", "desqualificado": "desqualificado", "contratoassinado": "contrato_assinado"}
TIPO = {"TEXT": "texto", "AUDIO": "audio", "IMAGE": "imagem", "VIDEO": "video", "DOCUMENT": "documento",
        "LIST": "texto", "BUTTONS": "texto", "STICKER": "imagem"}
AUTOR = {"gateway": "lead", "ai_agent": "ia"}                 # o resto (plataforma) é a equipe


def q(projeto: str, sql: str) -> list[dict]:
    pedido = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{projeto}/database/query",
        data=json.dumps({"query": sql, "read_only": True}).encode(), method="POST",
        headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"], "Content-Type": "application/json",
                 "User-Agent": "exportar-weaver"})
    with urllib.request.urlopen(pedido, timeout=600) as r:
        return json.load(r)


def normalizar(tel: str | None) -> str:
    d = re.sub(r"\D", "", tel or "")
    if d and not d.startswith("55") and len(d) in (10, 11):
        d = "55" + d
    return d


def chave(tel: str) -> str | None:
    return (tel[2:4] + tel[-8:]) if len(tel) >= 12 else None


def iso(v) -> str | None:
    return str(v).replace(" ", "T") if v else None


def principal() -> None:
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    cliente, agente, pasta = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    decisoes: dict = {}
    if "--decisoes" in sys.argv:
        decisoes = json.load(open(sys.argv[sys.argv.index("--decisoes") + 1], encoding="utf-8"))
    leads = q(WEAVER, f"""select l.ulid::text id, coalesce(l.numero_telefone, l.origin_number) tel, l.etapa_atual,
        l.ia_ligada, l.created_at, l.updated_at, c.user_name nome,
        (select k.id_card_helena from card k where k.id_lead = l.ulid order by k.updated_at desc limit 1) card,
        (select ca.session_id from conversas_agentes ca where ca.id_lead = l.ulid order by ca.updated_at desc limit 1) sessao
      from lead l left join contatos c on c.uild = l.id_contato
     where l.id_cliente = '{cliente}' and l.id_agente = {agente}""")
    hist = defaultdict(list)
    for h in q(WEAVER, f"""select h.id_lead::text id, h.etapa_para, h.created_at from lead_etapa_historico h
                            join lead l on l.ulid::text = h.id_lead::text where l.id_cliente = '{cliente}'
                            order by h.created_at"""):
        hist[h["id"]].append(h)
    msgs = defaultdict(list)
    for m in q(WEAVER, f"""select ca.id_lead::text lead, m.id, m.origem, m.tipo_mensagem, m.mensagem, m.arquivo_url, m.timestamp
                            from mensagens m join conversas_agentes ca on ca.id = m.id_conversa
                           where ca.id_agente = {agente} and ca.id_lead is not null and not coalesce(m.apagada, false)
                           order by m.timestamp, m.id"""):
        msgs[m["lead"]].append(m)
    if "--escritorio" not in sys.argv:
        sys.exit("Falta --escritorio <id do escritório no sistema novo> (o pulo de já importados é por escritório).")
    escritorio = sys.argv[sys.argv.index("--escritorio") + 1]
    if not re.fullmatch(r"[0-9a-f-]{36}", escritorio):
        sys.exit("--escritorio inválido")
    # --numero (escritório com mais de um número da IA): o lead é por número + pessoa; a mesma mãe pode estar nos dois
    # agentes (Paloma, 12/12: assinou o Auxílio e o Maternidade). Sem ele, vale o escritório inteiro (como antes).
    numero = re.sub(r"\D", "", sys.argv[sys.argv.index("--numero") + 1]) if "--numero" in sys.argv else ""
    so_canal = (f" and exists (select 1 from agentesia_canais k where k.id = l.id_canal "
                f"and right(k.numero_normalizado, 8) = '{numero[-8:]}')") if numero else ""
    ja = {r["t"] for r in q(NOVO, f"""select right(c.telefone_normalizado, 8) t from agentesia_leads l
            join agentesia_contatos c on c.id = l.id_contato
           where l.id_escritorio = '{escritorio}'::uuid and coalesce(l.origem->>'importado_de', '') <> ''{so_canal}""")}
    # Os números do próprio escritório (canais dele: o da IA e o interno da equipe) não são lead (12/12, Karina: os dois
    # vieram do Weaver como lead, e um contrato de cliente feito com o telefone do escritório contava).
    proprios = {r["t"] for r in q(NOVO, f"""select right(numero_normalizado, 8) t from agentesia_canais
           where id_escritorio = '{escritorio}'::uuid and coalesce(numero_normalizado, '') <> ''""")}
    agora = datetime.now(timezone.utc).isoformat()
    os.makedirs(pasta, exist_ok=True)
    saida = os.path.join(pasta, "carga_weaver.jsonl")
    n = n_msgs = pulados = 0
    with open(saida, "w", encoding="utf-8") as f:
        for l in leads:
            tel = normalizar(l["tel"])
            if not tel or tel[-8:] in NUMEROS_LAWCHAT or tel[-8:] in ja or tel[-8:] in proprios:
                pulados += 1
                continue
            vistos: set = set()
            conversa = []
            for m in msgs.get(l["id"], []):
                texto = (m["mensagem"] or "").strip()
                autor = AUTOR.get(m["origem"], "humano")
                tipo = TIPO.get(str(m["tipo_mensagem"] or "").upper(), "texto")
                if texto.startswith("http") and " " not in texto and "zapsign" not in texto:
                    texto = ""                                    # o Weaver guarda o link da mídia no texto
                    # (o link da ZapSign fica: é o contrato mandado ao lead; Paloma, 12/12, sumia da conversa)
                # A fala da equipe vem em dobro (envio + eco do webhook): mesmo autor, texto e minuto, só uma.
                marca = (autor, texto or m["arquivo_url"], str(m["timestamp"])[:16])
                if (not texto and not m["arquivo_url"]) or marca in vistos:
                    continue
                vistos.add(marca)
                extraido = texto if tipo != "texto" and texto else None
                if tipo != "texto" and not extraido and m["arquivo_url"]:
                    nome = m["arquivo_url"].rsplit("/", 1)[-1][:80]
                    extraido = (f"[Você enviou um {tipo} ao lead: {nome}]" if autor == "ia"
                                else f"[{'A equipe' if autor == 'humano' else 'O lead'} enviou um {tipo}: {nome}]")
                conversa.append([f"weaver:{m['id']}", autor, tipo, texto or None, extraido, m["arquivo_url"],
                                 iso(m["timestamp"])])
            etapas_antigas = [h for h in hist.get(l["id"], []) if h["etapa_para"] in ETAPA]
            etapa = l["etapa_atual"] if l["etapa_atual"] in ETAPA else (
                etapas_antigas[-1]["etapa_para"] if etapas_antigas else "sdr")
            codigo = ETAPA[etapa]
            if codigo == "contrato_assinado":
                estado, motivo = "encerrado", "contrato_assinado"
            elif codigo == "desqualificado":
                estado, motivo = "encerrado", "desqualificado:fim"
            elif l["etapa_atual"] == "iadesativada" or l["ia_ligada"] is False:
                estado, motivo = "pausado", "desativada_pela_equipe"
            else:
                estado, motivo = "ativo", None
            d = decisoes.get(tel) or {}
            codigo, estado, motivo = d.get("codigo", codigo), d.get("estado", estado), d.get("motivo", motivo)
            equipe = any(c[1] == "humano" for c in conversa)
            ultima_lead = max((c[6] for c in conversa if c[1] == "lead"), default=None)
            ultima_ia = max((c[6] for c in conversa if c[1] == "ia"), default=None)
            registro = {
                "tel": tel, "chave": chave(tel), "nome": l["nome"], "codigo": codigo, "estado": estado, "motivo": motivo,
                "origem": {"importado_de": "weaver", "importacao": {
                    "id_lead_weaver": l["id"], "etapa_weaver": l["etapa_atual"], "ia_ligada_weaver": l["ia_ligada"],
                    "ia_mais_humano": bool(equipe or l["ia_ligada"] is False), "em": agora,
                    **({"assinado_em": d["assinado_em"]} if d.get("assinado_em") else {})}},
                "id_sessao": l["sessao"], "card": l["card"], "criado_em": iso(l["created_at"]),
                "ultima_lead": ultima_lead, "ultima_ia": ultima_ia,
                "fim": max((c[6] for c in conversa), default=iso(l["updated_at"])),
                # A assinatura entra com a data real (é ela que o Placar e a tela do cliente contam).
                "etapas": ([[ETAPA[h["etapa_para"]], iso(h["created_at"])] for h in etapas_antigas]
                           or [[ETAPA[etapa], iso(l["created_at"])]])
                          + ([["contrato_assinado", d["assinado_em"]]] if d.get("assinado_em") else []),
                "msgs": conversa,
            }
            f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")
            n += 1
            n_msgs += len(conversa)
    print(f"na carga: {n} leads, {n_msgs} mensagens; pulados: {pulados} -> {saida}")


if __name__ == "__main__":
    principal()
