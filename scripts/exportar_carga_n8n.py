"""Gera a carga em bloco (JSON por lead) dos leads do n8n que ainda não estão no sistema novo (SUPABASE_ACCESS_TOKEN, só leitura).

  exportar_carga_n8n.py <pasta> [--cliente 17] [--escritorio <id>] [--sufixo gasp]

Lê <pasta>/decisoes_<sufixo>.json e <pasta>/extras_<sufixo>.json (se existirem) e grava <pasta>/carga_<sufixo>.jsonl.
<pasta>/pular_<sufixo>.json (lista de user_number) fica de fora: Meire (12/12), 2.260 contatos antigos carregados de uma vez
em 21/09 com a IA desativada, sem conversa com a IA; a equipe trabalha num painel próprio.
Sem opções é o Gasparotto (cliente 17), como no piloto. Cláudio Miranda (12/12): --cliente 22 --escritorio 018a0ec9-...
--sufixo claudio.
"""
import argparse, asyncio, json, os, sys, urllib.request
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import migrar_n8n as m
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.gestao.leads_de_teste import NUMEROS_LAWCHAT
_ap = argparse.ArgumentParser()
_ap.add_argument("pasta"); _ap.add_argument("--cliente", type=int, default=17)
_ap.add_argument("--escritorio", default="af041f5c-ea00-48a5-9bf4-048217d35da5"); _ap.add_argument("--sufixo", default="gasp")
_ap.add_argument("--completar", action="store_true", help="inclui quem já foi importado (para completar a conversa)")
_args = _ap.parse_args()
S, E, CLIENTE, SUF = _args.pasta, _args.escritorio, _args.cliente, _args.sufixo
for _nome, _destino in (("decisoes", m.DECISOES), ("extras", m.EXTRAS)):
    _arq = f"{S}/{_nome}_{SUF}.json"
    if os.path.exists(_arq):
        (_destino.update if isinstance(_destino, dict) else _destino.extend)(json.load(open(_arq, encoding="utf-8")))
PULAR = set(json.load(open(f"{S}/pular_{SUF}.json", encoding="utf-8"))) if os.path.exists(f"{S}/pular_{SUF}.json") else set()

def iso(d): return d.isoformat() if d else None

async def principal():
    cfg = m.CLIENTES[CLIENTE]
    origem = await m.Banco(None, cfg.get("projeto_origem") or "qgkllziifgiydrcpdgyl").abrir(); memoria = await m.Banco(None, "bwiyxxysirnsqvubnklv").abrir()
    destino = m.Banco(None, "berkrzciqjrrlhdvtyin")
    ja = {r["t"] for r in await destino.ler(
        "select c.telefone_normalizado t from agentesia_leads l join agentesia_contatos c on c.id=l.id_contato "
        "join agentesia_canais k on k.id=l.id_canal "     # 17/12: por número (um agente com vários números, Sousa & Costa)
        "where l.id_escritorio=$1::uuid and l.origem->>'importado_de'='n8n' and k.numero_normalizado=$2", E, cfg["numero_ia"])}
    if _args.completar:
        ja = set()
    leads = await m.ler_origem(cfg, origem, memoria)
    agora = datetime.now(timezone.utc); n = 0; msgs = 0
    with open(f"{S}/carga_{SUF}.jsonl", "w", encoding="utf-8") as f:
        for lead in leads:
            if lead.telefone in ja: continue
            if str(lead.linha.get("user_number") or "") in PULAR: continue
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
                   "origem": json.loads(json.dumps(m._origem(d, CLIENTE, agora), default=str)),
                   "id_sessao": d.get("id_chat") or None, "card": d.get("id_cardcrm") or None,
                   "criado_em": iso(m._em_brasilia(d.get("created_at"))),
                   "ultima_lead": iso(max((p.enviada_em for p in lead.pecas if p.autor == "lead" and p.enviada_em), default=None)),
                   "ultima_ia": iso(max((p.enviada_em for p in lead.pecas if p.autor == "ia" and p.enviada_em), default=None)),
                   "fim": iso(fim), "etapas": etapas,
                   "msgs": [[p.id_externo, p.autor, p.tipo, p.texto, p.texto_extraido, p.url_midia, iso(p.enviada_em)] for p in lead.pecas]}
            f.write(json.dumps(reg, ensure_ascii=False) + "\n"); n += 1; msgs += len(lead.pecas)
    print("já no sistema:", len(ja), "| na carga:", n, "leads,", msgs, "mensagens")

asyncio.run(principal())
