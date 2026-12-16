"""Etiqueta de etapa e de agente nos leads que já existem (antigos, migrados do n8n), 1 a 1 na Helena.

Dono, 16/12: depois da migração os leads antigos ficaram sem as etiquetas que o motor põe nos novos, e as métricas por
etiqueta não fechavam. Para cada lead:
  - põe a etiqueta da etapa atual (a mesma regra do CRM do agente: automacoes.config_efetiva; sem regra, a do tipo);
  - põe a etiqueta do agente ("🦺 Iza · Auxílio-Acidente"), salvo se o escritório desligou (etiqueta_por_agente=false);
  - mantém TODAS as etiquetas que o contato já tem (só InsertIfNotExists; nada é removido).

Cuidado com a pausa: a Helena avisa a troca de etiqueta (CONTACT_TAG_UPDATE) e o webhook liga/desliga a IA pela
etiqueta "IA Desativada" (app/ia_controle.receber_evento_de_etiqueta). Por isso, antes de etiquetar, lê as etiquetas do
contato e:
  - lead PAUSADO por uma pausa que a etiqueta desfaz (equipe, suspeito, pausa da LawChat) e contato SEM etiqueta de
    pausa: põe junto a etiqueta de pausa certa ("🤖 IA Desativada" ou "🙋 Análise Humana"), senão o evento religaria a IA;
  - lead ATIVO com etiqueta de pausa no contato: NÃO mexe (o evento desligaria a IA) e lista no fim para o dono decidir.

Lê pela API do Supabase (SUPABASE_ACCESS_TOKEN) e usa o token da Helena guardado no cofre. Retoma de onde parou
(arquivo etiquetas_<escritorio>.feitos na pasta atual).

  python scripts/etiquetar_leads.py --escritorio <uuid> [--teste N] [--gravar]
  python scripts/etiquetar_leads.py --todos [--gravar]          # todos os escritórios com Helena e leads, um por vez
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import automacoes  # noqa: E402
from app.ia_controle import ETIQUETA, ETIQUETA_ANALISE, MOTIVO, MOTIVO_SUSPEITO, _tem_etiqueta, pausa_da_lawchat  # noqa: E402

PROJETO = os.environ.get("SUPABASE_PROJETO", "berkrzciqjrrlhdvtyin")
HELENA = "https://api.helena.run/"
# Limite da Helena (dono, 16/12): 1.000 pedidos a cada 4 minutos por conta. Vai em blocos: várias chamadas juntas até
# 900 pedidos, espera 5 minutos desde o começo do bloco e segue.
LIMITE_PEDIDOS = 900
JANELA_S = 300
PARALELO = 8


def q(sql: str, *, so_leitura: bool = True) -> list[dict[str, Any]]:
    """Só leitura sempre, menos a leitura do token no cofre (o modo só leitura não decifra o cofre)."""
    corpo = json.dumps({"query": sql, "read_only": so_leitura}).encode()
    pedido = urllib.request.Request(f"https://api.supabase.com/v1/projects/{PROJETO}/database/query", data=corpo,
                                    method="POST", headers={"Authorization": "Bearer " + os.environ["SUPABASE_ACCESS_TOKEN"],
                                                            "Content-Type": "application/json", "User-Agent": "cli"})
    for tentativa in range(3):
        try:
            return json.load(urllib.request.urlopen(pedido, timeout=180))
        except urllib.error.HTTPError as erro:
            if erro.code >= 500 and tentativa < 2:
                time.sleep(5)
                continue
            raise SystemExit(erro.read().decode()[:400])
    return []


class Helena:
    def __init__(self, token: str) -> None:
        self.token = token
        self.trava = threading.Lock()
        self.inicio_bloco = time.monotonic()
        self.no_bloco = 0

    def _esperar_vez(self) -> None:
        """Bloco de LIMITE_PEDIDOS pedidos; cheio, todas as chamadas esperam JANELA_S desde o começo do bloco."""
        with self.trava:
            if self.no_bloco >= LIMITE_PEDIDOS:
                espera = JANELA_S - (time.monotonic() - self.inicio_bloco)
                if espera > 0:
                    print(f"  {LIMITE_PEDIDOS} pedidos no bloco: esperando {espera:.0f} s", flush=True)
                    time.sleep(espera)
                self.inicio_bloco, self.no_bloco = time.monotonic(), 0
            self.no_bloco += 1

    def pedir(self, metodo: str, caminho: str, corpo: dict[str, Any] | None = None) -> Any:
        for tentativa in range(5):
            self._esperar_vez()
            try:
                pedido = urllib.request.Request(HELENA + caminho, method=metodo,
                                                data=json.dumps(corpo).encode() if corpo is not None else None,
                                                headers={"Authorization": "Bearer " + self.token, "accept": "application/json",
                                                         "Content-Type": "application/json"})
                bruto = urllib.request.urlopen(pedido, timeout=60).read()
                return json.loads(bruto) if bruto else None
            except urllib.error.HTTPError as erro:
                if erro.code == 429 or erro.code >= 500:
                    time.sleep(3 * (tentativa + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError):
                time.sleep(3 * (tentativa + 1))
        raise RuntimeError(f"Helena não respondeu: {metodo} {caminho.split('?')[0]}")


def chave(nome: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(nome or "").casefold())
    return "".join(c for c in texto if c.isalnum() and not unicodedata.combining(c))


def _json(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        valor = json.loads(valor or "{}")
    return valor or {}


def etiqueta_da_etapa(config_agente: dict[str, Any], config_crm: dict[str, Any] | None, codigo: str | None,
                      principal: bool) -> str | None:
    """A etiqueta que o motor põe quando o lead entra nesta etapa (regra do CRM do agente); sem regra, a do tipo."""
    regras = automacoes.config_efetiva(config_agente, config_crm).get("automacoes") or {}
    regra = regras.get(f"etapa:{codigo}") or (regras.get("lead_novo") if principal else None) or {}
    if regra.get("adicionar_etiquetas"):
        return str(regra["adicionar_etiquetas"][0])
    tipo = automacoes._tipo_do_papel(codigo or "")
    return automacoes.ETIQUETA_DO_TIPO.get(tipo) if tipo else None


def pausa_que_a_etiqueta_desfaz(motivo: str | None) -> str | None:
    """Etiqueta de pausa que segura este lead pausado (a que o evento de etiqueta leria). None: a etiqueta não religa."""
    if motivo in (MOTIVO, MOTIVO_SUSPEITO):
        return ETIQUETA
    if pausa_da_lawchat(motivo):
        return ETIQUETA_ANALISE
    return None


def etiquetar_escritorio(id_escritorio: str, *, gravar: bool, teste: int | None, etapas: set[str] | None = None) -> Counter:
    linha = q(f"""select e.nome, e.config, (select s.decrypted_secret from agentesia_integracoes i
                    join vault.decrypted_secrets s on s.id = i.id_segredo_vault
                    where i.id_escritorio = e.id and i.tipo = 'helena' limit 1) t,
                  (select config from agentesia_integracoes where id_escritorio = e.id and tipo = 'crm' and situacao = 'ok') crm
                  from agentesia_escritorios e where e.id = '{id_escritorio}'""", so_leitura=False)
    if not linha or not linha[0].get("t"):
        print(id_escritorio, "sem Helena", flush=True)
        return Counter()
    nome_esc = linha[0]["nome"]
    helena = Helena(linha[0]["t"])
    config_esc = _json(linha[0]["config"])
    config_crm = _json(linha[0]["crm"]) if linha[0]["crm"] is not None else None
    por_agente = config_esc.get("etiqueta_por_agente") is not False

    lista = helena.pedir("GET", "core/v1/tag?PageSize=200")
    ids_tag: dict[str, str] = {}
    exatos: dict[str, str] = {}
    for t in (lista.get("items", lista) if isinstance(lista, dict) else lista) or []:
        if t.get("id") and t.get("name"):
            ids_tag[chave(t["name"])] = t["id"]        # a última com o mesmo nome, como o HelenaConta
            exatos[t["name"]] = t["id"]
    # Nome exato primeiro (16/12, Gasparotto): "Desqualificado" do n8n e "❌ Desqualificado" têm a mesma chave, e a
    # última da lista era a antiga.
    for nome_exato, id_tag in exatos.items():
        ids_tag["=" + nome_exato] = id_tag

    def id_da(nome: str) -> str | None:
        return ids_tag.get("=" + nome) or ids_tag.get(chave(nome))

    agentes = {a["id"]: {"nome": a["nome"], "config": _json(a["config"])}
               for a in q(f"select id::text id, nome, config from agentesia_agentes where id_escritorio = '{id_escritorio}'")}
    leads = q(f"""select l.id::text id, l.id_sessao_helena s, c.id_contato_helena cid, l.id_agente::text ag, l.estado,
                    l.motivo_estado mot, e.codigo etapa, e.principal
                  from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
                  left join agentesia_agente_etapas e on e.id = l.id_etapa
                  where l.id_escritorio = '{id_escritorio}' and l.id_sessao_helena is not null and l.id_agente is not null
                  order by l.criado_em""")
    arquivo = Path(f"etiquetas_{id_escritorio[:8]}.feitos")
    feitos = set(arquivo.read_text().split()) if arquivo.exists() else set()
    pendentes = [l for l in leads if l["id"] not in feitos or (etapas and l["etapa"] in etapas)]
    if etapas:
        pendentes = [l for l in pendentes if l["etapa"] in etapas]
    if teste:
        pendentes = pendentes[:teste]
    print(f"\n== {nome_esc}: {len(leads)} leads, {len(pendentes)} pendentes, {'GRAVANDO' if gravar else 'simulação'}", flush=True)

    conta: Counter = Counter()
    ativos_com_pausa: list[str] = []
    trava = threading.Lock()
    contador = [0]

    def um_lead(lead: dict[str, Any]) -> None:
        agente = agentes.get(lead["ag"])
        if not agente:
            with trava:
                conta["sem_agente"] += 1
            return
        nomes = []
        if etapa := etiqueta_da_etapa(agente["config"], config_crm, lead["etapa"], bool(lead["principal"])):
            nomes.append(etapa)
        if por_agente:
            nomes.append(automacoes.etiqueta_do_agente(agente["nome"], agente["config"]))
        with trava:
            conta[nomes[0] if nomes else "sem_etiqueta"] += 1
        if not gravar:
            return
        resultado = "ok"
        try:
            cid = lead["cid"] or (helena.pedir("GET", f"chat/v1/session/{lead['s']}") or {}).get("contactId")
            if not cid:
                resultado = "sem_contato"
            else:
                contato = helena.pedir("GET", f"core/v1/contact/{cid}?IncludeDetails=Tags") or {}
                tags = contato.get("tagNames") or [t.get("name") for t in contato.get("tags") or [] if isinstance(t, dict)]
                tem_pausa = _tem_etiqueta(tags)
                if lead["estado"] == "ativo" and tem_pausa:
                    resultado = "ativo_com_etiqueta_de_pausa"
                else:
                    if lead["estado"] == "pausado" and not tem_pausa and (pausa := pausa_que_a_etiqueta_desfaz(lead["mot"])):
                        nomes.append(pausa)
                        with trava:
                            conta["pausa_reposta"] += 1
                    ids = [i for x in nomes if (i := id_da(x))]
                    faltam = [x for x in nomes if not id_da(x)]
                    if ids:
                        helena.pedir("POST", f"core/v1/contact/{cid}/tags", {"tagIds": ids, "operation": "InsertIfNotExists"})
                    if faltam:
                        helena.pedir("POST", f"core/v1/contact/{cid}/tags", {"tagNames": faltam, "operation": "InsertIfNotExists"})
        except Exception as erro:  # noqa: BLE001 — um lead com problema não para os outros
            resultado = "erro"
            print("  erro", lead["id"][:8], str(erro)[:150], flush=True)
        with trava:
            conta[resultado] += 1
            if resultado == "ativo_com_etiqueta_de_pausa":
                ativos_com_pausa.append(lead["id"])
            if resultado == "ok":
                with arquivo.open("a") as f:
                    f.write(lead["id"] + "\n")
            contador[0] += 1
            if contador[0] % 100 == 0:
                print(f"  {contador[0]}/{len(pendentes)}", dict(conta), flush=True)

    from concurrent.futures import ThreadPoolExecutor
    if not gravar:
        for lead in pendentes[:3]:
            print("  ", lead["id"][:8], lead["estado"], lead["etapa"], flush=True)
    with ThreadPoolExecutor(max_workers=PARALELO if gravar else 1) as pool:
        list(pool.map(um_lead, pendentes))
    print(f"fim {nome_esc}:", dict(conta), flush=True)
    if ativos_com_pausa:
        Path(f"etiquetas_{id_escritorio[:8]}.ativos_com_pausa").write_text("\n".join(ativos_com_pausa))
    return conta


def principal() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--escritorio")
    ap.add_argument("--todos", action="store_true")
    ap.add_argument("--gravar", action="store_true")
    ap.add_argument("--teste", type=int)
    ap.add_argument("--etapas", help="refaz só estas etapas (códigos separados por vírgula), mesmo as já feitas")
    ap.add_argument("--limite", type=int, help="pedidos por bloco de 5 min (padrão 900)")
    ap.add_argument("--paralelo", type=int, help="chamadas ao mesmo tempo (padrão 8)")
    args = ap.parse_args()
    global LIMITE_PEDIDOS, PARALELO
    LIMITE_PEDIDOS = args.limite or LIMITE_PEDIDOS
    PARALELO = args.paralelo or PARALELO
    if args.todos:
        ids = [r["id"] for r in q("""select e.id::text id from agentesia_escritorios e where e.situacao = 'ativo'
              and exists (select 1 from agentesia_integracoes i where i.id_escritorio = e.id and i.tipo = 'helena')
              and exists (select 1 from agentesia_leads l where l.id_escritorio = e.id and l.id_agente is not null)
              order by (select count(*) from agentesia_leads l where l.id_escritorio = e.id)""")]
    elif args.escritorio:
        ids = [args.escritorio]
    else:
        ap.error("--escritorio ou --todos")
    for id_escritorio in ids:
        try:
            etiquetar_escritorio(id_escritorio, gravar=args.gravar, teste=args.teste,
                                 etapas=set(args.etapas.split(",")) if args.etapas else None)
        except Exception as erro:  # noqa: BLE001 — conta com token inválido etc. não para as outras
            print(f"\n!! {id_escritorio}: {str(erro)[:200]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
