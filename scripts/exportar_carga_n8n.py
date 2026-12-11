"""Gera a carga em bloco (JSON por lead) dos leads do n8n que ainda não estão no sistema novo. Uso: exportar_carga_n8n.py <pasta com decisoes_gasp.json e extras_gasp.json> (SUPABASE_ACCESS_TOKEN, só leitura)."""
import asyncio, json, os, sys, urllib.request
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import migrar_n8n as m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.gestao.leads_de_teste import NUMEROS_LAWCHAT
S = sys.argv[1]; E = "af041f5c-ea00-48a5-9bf4-048217d35da5"
m.DECISOES.update(json.load(open(f"{S}/decisoes_gasp.json", encoding="utf-8")))
m.EXTRAS.extend(json.load(open(f"{S}/extras_gasp.json", encoding="utf-8")))

def iso(d): return d.isoformat() if d else None

async def principal():
    cfg = m.CLIENTES[17]
    origem = await m.Banco(None, "qgkllziifgiydrcpdgyl").abrir(); memoria = await m.Banco(None, "bwiyxxysirnsqvubnklv").abrir()
    destino = m.Banco(None, "berkrzciqjrrlhdvtyin")
    ja = {r["t"] for r in await destino.ler(
        "select c.telefone_normalizado t from agentesia_leads l join agentesia_contatos c on c.id=l.id_contato "
        "where l.id_escritorio=$1::uuid and l.origem->>'importado_de'='n8n'", E)}
    leads = await m.ler_origem(cfg, origem, memoria)
    agora = datetime.now(timezone.utc); n = 0; msgs = 0
    with open(f"{S}/carga_gasp.jsonl", "w", encoding="utf-8") as f:
        for lead in leads:
            if lead.telefone in ja: continue
            if (lead.telefone[2:4] + lead.telefone[-8:]) in NUMEROS_LAWCHAT: continue   # suporte e testes da LawChat
            d = lead.linha
            codigo, estado, motivo = m._etapa_e_estado(d)
            dec = m.DECISOES.get(str(d.get("user_number") or ""))
            if dec: codigo, estado, motivo = dec[0], dec[1], dec[2]
            etapas = [[etapa, iso(m._em_brasilia(d.get(col)))] for col, etapa in m.DATAS_DAS_ETAPAS if m._em_brasilia(d.get(col))]
            if codigo == "contrato_assinado" and not m._em_brasilia(d.get("contrato_assinado_at")):
                q = (m._em_brasilia(dec[6]) if dec and len(dec) > 6 else None) or m._em_brasilia(d.get("data_contrato_assinado")) \
                    or max((p.enviada_em for p in lead.pecas if p.enviada_em), default=None) or m._em_brasilia(d.get("created_at"))
                if q: etapas.append(["contrato_assinado", iso(q)])
            fim = max((p.enviada_em for p in lead.pecas if p.enviada_em), default=None)
            reg = {"tel": lead.telefone, "chave": m.chave_telefone(lead.telefone), "nome": (d.get("user_name") or "").strip() or None,
                   "codigo": codigo, "estado": estado, "motivo": motivo,
                   "origem": json.loads(json.dumps(m._origem(d, 17, agora), default=str)),
                   "id_sessao": d.get("id_chat") or None, "card": d.get("id_cardcrm") or None,
                   "criado_em": iso(m._em_brasilia(d.get("created_at"))),
                   "ultima_lead": iso(max((p.enviada_em for p in lead.pecas if p.autor == "lead" and p.enviada_em), default=None)),
                   "ultima_ia": iso(max((p.enviada_em for p in lead.pecas if p.autor == "ia" and p.enviada_em), default=None)),
                   "fim": iso(fim), "etapas": etapas,
                   "msgs": [[p.id_externo, p.autor, p.tipo, p.texto, p.texto_extraido, p.url_midia, iso(p.enviada_em)] for p in lead.pecas]}
            f.write(json.dumps(reg, ensure_ascii=False) + "\n"); n += 1; msgs += len(lead.pecas)
    print("já no sistema:", len(ja), "| na carga:", n, "leads,", msgs, "mensagens")

asyncio.run(principal())
