"""Simulação (nada é enviado, nada é gravado no banco): pega leads importados do n8n no meio da conversa, monta a
o agente de verdade + o histórico real no repositório em memória e manda uma mensagem nova do lead para ver se a IA
continua de onde parou. Uso (SUPABASE_ACCESS_TOKEN no ambiente, só leitura):
  python scripts/simular_memoria_importada.py <pasta do repo> <id do escritório> <nome do agente> [quantos]
Opcionais: SIM_TEXTO="trecho" escolhe o lead por um texto da conversa; SIM_TUDO=1 mostra a saída inteira do turno."""
import asyncio, json, os, sys, urllib.request
from datetime import datetime, timezone

REPO = sys.argv[1]
E, AGENTE = sys.argv[2], sys.argv[3]
QUANTOS = int(sys.argv[4]) if len(sys.argv) > 4 else 3
sys.path.insert(0, REPO); os.chdir(REPO)
os.environ.pop("AGENTESIA_BANCO_URL", None)


def q(sql):
    r = urllib.request.Request("https://api.supabase.com/v1/projects/berkrzciqjrrlhdvtyin/database/query",
                               data=json.dumps({"query": sql, "read_only": True}).encode(),
                               headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"], "Content-Type": "application/json",
                                        "User-Agent": "cli"}, method="POST")
    return json.load(urllib.request.urlopen(r, timeout=120))


from app import config as configuracao
from app.banco.memoria import RepositorioMemoria
from app.gestao.laboratorio import Laboratorios
from app.main import _modelo
from app.pipeline import Atendimento

esc = q(f"select nome, config from agentesia_escritorios where id='{E}'")[0]
# Nome ou id do agente (Paloma, 12/12: duas "Camila" no mesmo escritório, uma por número).
_filtro = f"id='{AGENTE}'" if len(AGENTE) == 36 and AGENTE.count("-") == 4 else f"nome='{AGENTE}'"
ag = q(f"select id, nome, produto, config from agentesia_agentes where id_escritorio='{E}' and {_filtro} and situacao='ativo'")[0]
ag["etapas"] = q(f"select id, codigo, principal, instrucao, modelo from agentesia_agente_etapas where id_agente='{ag['id']}' order by ordem")
for c in ("config",):
    if isinstance(esc.get(c), str): esc[c] = json.loads(esc[c])
    if isinstance(ag.get(c), str): ag[c] = json.loads(ag[c])

leads = q(f"""select l.id, e.codigo etapa, l.estado from agentesia_leads l join agentesia_agente_etapas e on e.id=l.id_etapa
  where l.id_escritorio='{E}' and l.id_agente='{ag["id"]}' and coalesce(l.origem->>'importado_de','')<>'' and l.estado='ativo' and e.codigo in ('sdr','closer','contratos','periododegraca')
    and (select count(*) from agentesia_mensagens m where m.id_lead=l.id) between 10 and 60
    and (select m.autor from agentesia_mensagens m where m.id_lead=l.id order by m.enviada_em desc limit 1) in ('ia','automacao')
    and l.ultima_resposta_ia_em > now() - interval '40 days'
  order by e.codigo desc, random() limit {QUANTOS}""")
if os.environ.get("SIM_TEXTO"):
    leads = q(f"""select l.id, e.codigo etapa, l.estado from agentesia_leads l join agentesia_agente_etapas e on e.id=l.id_etapa
      where l.id_escritorio='{E}' and l.id_agente='{ag["id"]}' and l.id in (select m.id_lead from agentesia_mensagens m where m.id_escritorio='{E}'
      and m.texto ilike '%{os.environ['SIM_TEXTO']}%' limit 1)""")

NOVA = "Oi, desculpa a demora. Podemos continuar?"


async def main():
    cfg = configuracao.carregar()
    modelo = _modelo(cfg)
    for i, l in enumerate(leads, 1):
        msgs = q(f"select autor, tipo, texto, texto_extraido, enviada_em from agentesia_mensagens where id_lead='{l['id']}' order by enviada_em")
        repo = RepositorioMemoria()
        Laboratorios._montar(repo, esc, ag)
        lead = await repo.achar_ou_criar_lead(escritorio=repo.escritorios["lab-escritorio"], canal=repo.canais["lab-canal"],
                                              agente=repo.agentes["lab-canal"], telefone=f"sim-{i}", id_sessao=None)
        etapa = next(e for e in repo.agentes["lab-canal"].etapas if e.codigo == l["etapa"])
        repo.leads[lead.id].id_etapa = etapa.id
        for m in msgs:
            quando = datetime.fromisoformat(str(m["enviada_em"]).replace(" ", "T").replace("+00", "+00:00"))
            await repo.gravar_mensagem(lead=lead, autor=m["autor"] if m["autor"] != "automacao" else "ia", tipo=m["tipo"] or "texto",
                                       texto=m["texto"], texto_extraido=m["texto_extraido"], url_midia=None,
                                       enviada_em=quando, id_externo=None, id_turno="importado")
        await repo.gravar_mensagem(lead=lead, autor="lead", tipo="texto", texto=NOVA, texto_extraido=None, url_midia=None,
                                   enviada_em=datetime.now(timezone.utc), id_externo=None)
        atend = Atendimento(repo, modelo, cfg, helena=None, digitar=False)
        saida = await atend.processar(lead.id, modo="laboratorio")
        print(f"\n================ LEAD {i} (etapa {l['etapa']}, {len(msgs)} mensagens) ================")
        print("--- fim da conversa antiga ---")
        for m in msgs[-10:]:
            t = (m["texto"] or m["texto_extraido"] or f"[{m['tipo']}]").replace("\n", " ")
            print(f"  {m['autor']:9} {t[:170]}")
        print(f"--- lead (simulado): {NOVA}")
        d = saida.como_dict() if saida else {}
        for p in (d.get("mensagens") or d.get("partes") or []):
            print(f"  {ag['nome'].upper()} (nova):", (p.get("texto") if isinstance(p, dict) else str(p))[:400].replace("\n", " "))
        if os.environ.get("SIM_TUDO") or not (d.get("mensagens") or d.get("partes")):
            print("  saída:", json.dumps(d, ensure_ascii=False, default=str)[:1500])
        print("  fatos:", json.dumps(await repo.fatos_vigentes(lead.id), ensure_ascii=False, default=str)[:600])


asyncio.run(main())
