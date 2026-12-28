"""A análise do relatório de tráfego pago feita pelo Claude Code, na conta interna (dono, 27/12): sem gasto de API.

O servidor calcula os números, desenha o PDF e deixa o relatório em "Aguardando o Claude", com textos automáticos. Aqui o Claude
recebe o material (números, imagens, quadros dos vídeos, conversas sem nome e telefone), escreve a análise e devolve. Quem
manda no jeito de analisar é a skill .claude/skills/relatorio-trafego. Nada é enviado a lead nem a cliente.

  python scripts/relatorio_trafego.py listar                 os que esperam o Claude
  python scripts/relatorio_trafego.py esperar [<id>]         espera o servidor terminar de gerar (até 9 min) e lista
  python scripts/relatorio_trafego.py preparar <id>          monta dados/relatorios/<id>/
  python scripts/relatorio_trafego.py conferir <id>          confere analise.json: tamanho, números e regras da OAB e do Meta
  python scripts/relatorio_trafego.py previa <id>            gera previa.pdf aqui, para olhar página por página
  python scripts/relatorio_trafego.py gravar <id>            mostra o que faria
  python scripts/relatorio_trafego.py gravar <id> --sim      grava, apaga as conversas da pasta e o servidor imprime o PDF

Banco: AGENTESIA_BANCO_URL (ambiente ou .env.producao). Uma conexão só; tudo é leitura, menos o "gravar --sim".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.relatorio_pdf import banco, navegador  # noqa: E402
from app.relatorio_pdf.tipos import TIPOS  # noqa: E402
from app.relatorio_pdf.trafego import calculo, criativos  # noqa: E402

PASTA = RAIZ / "dados" / "relatorios"                 # fora do git (.gitignore)
CONVERSAS_POR_CRIATIVO = (10, 8, 6, 6, 5, 5, 4, 4)    # do que mais trouxe lead para baixo; depois, 3
MAX_VIDEO = 60 * 1024 * 1024
LEITURA = ("abertura", "promessa", "quem_aparece", "cena", "letra_na_tela", "chamada", "a_quem_fala", "frases_de_risco", "resumo")


# ------------------------------------------------------------------ banco
def url_do_banco() -> str:
    if url := os.environ.get("AGENTESIA_BANCO_URL"):
        return url
    pastas = [RAIZ]
    try:                                              # numa cópia de trabalho (worktree), o .env.producao fica na pasta principal
        comum = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.strip()
        pastas.append(Path(comum).parent)
    except (OSError, subprocess.CalledProcessError):
        pass
    for pasta in pastas:
        arquivo = pasta / ".env.producao"
        if arquivo.exists():
            for linha in arquivo.read_text(encoding="utf-8").splitlines():
                if linha.startswith("AGENTESIA_BANCO_URL="):
                    return linha.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit("Falta AGENTESIA_BANCO_URL (ambiente ou .env.producao).")


async def conectar() -> Any:
    import asyncpg
    return await asyncpg.connect(url_do_banco(), statement_cache_size=0, command_timeout=60)


async def abrir(con: Any, id_relatorio: str) -> dict[str, Any]:
    r = await banco.abrir(con, id_relatorio)
    if not r or r["tipo"] != "trafego":
        raise SystemExit("Relatório de tráfego não encontrado.")
    if not r["dados"]:
        raise SystemExit("Este relatório ainda não tem números. Espere terminar de gerar.")
    return r


def ler(caminho: Path) -> Any:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"Falta {caminho}.") from None
    except json.JSONDecodeError as erro:
        raise SystemExit(f"{caminho.name} não é um JSON válido: linha {erro.lineno}, {erro.msg}.") from None


def escrever(caminho: Path, valor: Any) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


# ------------------------------------------------------------------ os números, em texto
def _linha(c: dict[str, Any]) -> str:
    def com_pct(n: int, campo: str) -> str:
        return f"{n} ({calculo.num(c[campo])})" if c["leads"] >= calculo.MIN_VOLUME else str(n)
    return (f"{c['leads']} | {com_pct(c['conversaram'], 'conversa_pct')} | {com_pct(c['qualificados'], 'qualificacao_pct')} | "
            f"{c['desqualificados']} | {c['gerados']} | {com_pct(c['contratos'], 'conversao')}")


CABECA = "| {} | leads | conversaram | qualificados | não qualificados | contrato gerado | assinaram |\n|---|---|---|---|---|---|---|"


def _motivos(c: dict[str, Any], n: int = 8) -> str:
    return "; ".join(f"{m['nome']} {m['n']}" for m in (c.get("motivos") or [])[:n])


def em_texto(r: dict[str, Any]) -> str:
    d = r["dados"]
    t, s = d["total"], [f"# {d['escritorio']}: {d['de']} a {d['ate']} ({d['dias']} dias)", ""]
    s += [f"Investimento informado: {'R$ ' + calculo.reais(d['investimento']) if d.get('investimento') else 'nenhum. Não existe custo neste relatório.'}",
          f"Primeira resposta (mediana): {d['resposta_s']} s. Do primeiro contato à assinatura: {d['horas_ate_assinar']} h (mediana).",
          f"Leads das últimas 48 h, que ainda podem andar: {d['recentes']}. Anúncio identificado em {d['cobertura_pct']}% dos leads.",
          f"Assinados no período: {json.dumps(d['assinados_periodo'], ensure_ascii=False)}", "",
          CABECA.format("total"), f"| Anúncios | {_linha(t)} |"]
    if d.get("anterior"):
        s.append(f"| Período anterior | {_linha(d['anterior'])} |")
    if d.get("costume"):
        s.append(f"\nSemana de costume deste cliente: {json.dumps(d['costume'], ensure_ascii=False, default=str)}")
    s += ["", "## O que mudou nesta semana", *([f"- {f}" for f in calculo.fatos(d)] or ["- Nada fora do normal."])]
    for titulo, campo in (("Criativos que estrearam", "novidade"), ("Queda de leads", "queda"), ("Feriados do período", "feriados")):
        if d.get(campo):
            s.append(f"- {titulo}: {json.dumps(d[campo], ensure_ascii=False, default=str)}")
    s += ["", "## Onde os leads estão (todos)", *[f"- {m['nome']}: {m['n']} ({calculo.num(m['pct'])}), grupo {m['grupo']}" for m in t["motivos"]]]
    s += ["", "## Criativos", "A situação é do sistema e não muda. Só os marcados com * têm cartão e precisam de texto."]
    com_cartao = {c["chave"] for g in calculo.cartoes(d["criativos"]) for c in g}
    for c in d["criativos"]:
        s += ["", f"### {'* ' if c['chave'] in com_cartao else ''}{c['nome']}", f"chave `{c['chave']}` | situação: {calculo.SITUACOES[c['situacao']]} | gancho: {c['gancho']}",
              f"leads | conversaram | qualificados | não qualificados | contrato gerado | assinaram: {_linha(c)}", f"onde os leads estão: {_motivos(c)}",
              f"plataformas: {c['plataformas']} | por dia: {list(c['por_dia'].values())} | anúncios com este criativo: {len(c['ids'])}",
              f"primeiro lead: {c['desde']} | dias no ar: {c['dias_no_ar']}{' | estreou nestes dias' if c['estreou'] and c['desde'] >= d['de'] else ''} | benefício: {c['beneficio'] or 'não identificado'}"
              + (" | ATENÇÃO: quase todos os outros falam de outro benefício, não compare direto" if c["outro_beneficio"] else ""),
              f"por plataforma: {json.dumps(c['por_plataforma'], ensure_ascii=False)}",
              f"texto do anúncio: {c['texto'][:900]}"]
        if c.get("acumulado"):
            s.append(f"últimos 28 dias: {json.dumps({k: v for k, v in c['acumulado'].items() if not isinstance(v, (list, dict))}, ensure_ascii=False)}")
    for titulo, campo in (("Por assunto", "ganchos"), ("Plataforma", "plataformas"), ("Dia", "serie"), ("Hora de chegada", "faixas"), ("Estado", "estados"), ("Benefício", "produtos")):
        s += ["", f"## {titulo}", CABECA.format(titulo.lower())]
        s += [f"| {x.get('nome') or x.get('uf') or x['rotulo'] + ' ' + x['dia']} | {_linha(x)} |" for x in d[campo][:14]]
    if quiz := d.get("inlead"):
        s += ["", "## Leads do Inlead (quiz; a página se escreve sozinha, não precisa de texto)", _linha(quiz["total"]), *(f"- {a['nome']}: {_linha(a)}" for a in quiz["anuncios"])]
    s += ["", "## Quem respondeu às perguntas da triagem"]
    for p in d["perfil"]:
        s.append(f"- {p['titulo']} ({p['respostas']} respostas): " + "; ".join(f"{i['nome']} {i['n']}, {i['contratos']} assinaram" for i in p["itens"]))
    return "\n".join(s) + "\n"


# ------------------------------------------------------------------ criativos: imagem e quadros do vídeo
def _quadros(video: Path, saida: Path, duracao: float) -> None:
    """Nove quadros numa imagem: os 3 primeiros segundos pesam mais, porque é ali que a pessoa decide ficar."""
    tempos = [0.2, 1.2, 2.6] + [duracao * x for x in (0.22, 0.36, 0.5, 0.65, 0.8, 0.94)]
    partes = []
    for i, t in enumerate(sorted(min(x, max(duracao - 0.3, 0)) for x in tempos)):
        q = saida.with_suffix(f".{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=360:640:force_original_aspect_ratio=decrease,pad=360:640:(ow-iw)/2:(oh-ih)/2",
                        str(q)], check=False, timeout=60)
        if q.exists():
            partes.append(q)
    if partes:
        entradas = [a for q in partes for a in ("-i", str(q))]
        n = len(partes)
        grade = "|".join(f"{(i % 3) * 360}_{(i // 3) * 640}" for i in range(n))
        filtro = f"{''.join(f'[{i}:v]' for i in range(n))}xstack=inputs={n}:layout={grade}:fill=white" if n > 1 else "null"
        subprocess.run(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex", filtro, "-q:v", "4", str(saida)], check=False, timeout=60)
    for q in partes:
        q.unlink(missing_ok=True)


async def _material(con: Any, r: dict[str, Any], pasta: Path) -> dict[str, Any]:
    """Imagem de cada criativo com cartão, os quadros do vídeo e a leitura já feita em relatórios passados."""
    leituras: dict[str, Any] = {}
    cartoes = [c for g in calculo.cartoes(r["dados"]["criativos"]) for c in g]
    ids = [i for c in cartoes for i in c["ids"]]
    tem = await criativos.guardados(con, r["id_escritorio"], ids)
    async with criativos.cliente_http() as http:
        for n, c in enumerate(cartoes, start=1):
            nome = f"{n:02d}_{c['chave']}"
            lida = next((tem[i]["leitura"] for i in c["ids"] if tem.get(i, {}).get("leitura")), None)
            if lida:
                leituras[c["chave"]] = lida
            for i in c["ids"]:
                linha = await con.fetchrow("select imagem from agentesia_criativos where id_escritorio = $1::uuid and id_anuncio = $2 and imagem is not null", r["id_escritorio"], i)
                if linha:
                    (pasta / "criativos").mkdir(exist_ok=True)
                    (pasta / "criativos" / f"{nome}.jpg").write_bytes(linha["imagem"])
                    break
            if lida or not any(tem.get(i, {}).get("formato") == "video" for i in c["ids"]) or not shutil.which("ffmpeg"):
                continue
            for link in c["links"][:3]:
                try:
                    _imagem, _mime, achado = await criativos.buscar(link, http)
                    if not achado.video:
                        continue
                    dados, _ = await criativos.baixar(http, achado.video, MAX_VIDEO)
                    (pasta / "criativos").mkdir(exist_ok=True)
                    video = pasta / "criativos" / f"{nome}.mp4"
                    video.write_bytes(dados)
                    await asyncio.to_thread(_quadros, video, pasta / "criativos" / f"{nome}_quadros.jpg", achado.duracao_s or 30)
                    video.unlink(missing_ok=True)
                    break
                except Exception as erro:  # noqa: BLE001 - sem os quadros, fica a imagem
                    print(f"  sem quadros de {nome}: {str(erro)[:90]}")
    return leituras


# ------------------------------------------------------------------ conversas, sem dado de pessoa
_ENDERECO = re.compile(r"\b(rua|avenida|av\.?|travessa|rodovia|estrada|alameda|bairro|quadra|condom[ií]nio)\b[^.\n]{0,80}", re.I)


def sem_pessoa(texto: str, nomes: list[str]) -> str:
    """Tira nome, telefone, documento, e-mail, link e endereço. O nome de um parente citado pode sobrar: a conversa fica só na pasta
    dados/, fora do git, e é apagada ao gravar."""
    texto = re.sub(r"https?://\S+|\S+@\S+", "[link]", texto)
    texto = _ENDERECO.sub("[endereço]", texto)
    texto = re.sub(r"\d[\d.\-/() ]{5,}\d", lambda m: "[número]" if len(re.sub(r"\D", "", m.group(0))) >= 7 and not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", m.group(0)) else m.group(0), texto)
    for n in nomes:
        texto = re.sub(rf"\b{re.escape(n)}\b", "[nome]", texto, flags=re.I)
    return re.sub(r"\s+", " ", texto).strip()


async def _conversas(con: Any, r: dict[str, Any], pasta: Path) -> int:
    ini, fim = calculo.limites(date.fromisoformat(r["dados"]["de"]), date.fromisoformat(r["dados"]["ate"]))
    total = 0
    for n, c in enumerate([c for g in calculo.cartoes(r["dados"]["criativos"]) for c in g]):
        quantas = CONVERSAS_POR_CRIATIVO[n] if n < len(CONVERSAS_POR_CRIATIVO) else 3
        linhas = await con.fetch(
            """select l.id::text as id, ct.nome, e.codigo as etapa,
                      exists (select 1 from agentesia_contratos k where k.id_lead = l.id and k.assinado_em is not null) as assinou,
                      (select count(*) from agentesia_mensagens m where m.id_lead = l.id and m.autor = 'lead') as falas
                 from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato left join agentesia_agente_etapas e on e.id = l.id_etapa
                where l.id_escritorio = $1::uuid and l.criado_em >= $2 and l.criado_em < $3 and l.origem->>'id_anuncio' = any($4::text[])""",
            r["id_escritorio"], ini, fim, c["ids"])
        # de cada tipo um pouco: quem assinou, quem não se qualificou, quem conversou e parou e quem sumiu na 1ª mensagem
        tipos: dict[str, list[Any]] = {"assinou": [], "não se qualificou": [], "conversou e parou": [], "sumiu logo": []}
        for x in sorted(linhas, key=lambda x: -x["falas"]):
            tipos["assinou" if x["assinou"] else "não se qualificou" if x["etapa"] == "desqualificado" else "conversou e parou" if x["falas"] > 1 else "sumiu logo"].append(x)
        escolhidas: list[tuple[str, Any]] = []
        while len(escolhidas) < quantas and any(tipos.values()):
            for tipo, fila in tipos.items():
                if fila and len(escolhidas) < quantas:
                    escolhidas.append((tipo, fila.pop(len(fila) // 2 if tipo == "conversou e parou" else 0)))
        partes = [f"# {c['nome']}\nchave `{c['chave']}`. {len(escolhidas)} conversas de {c['leads']} leads, uma amostra: serve para entender, não para contar.\n"]
        for k, (tipo, x) in enumerate(escolhidas, start=1):
            nomes = [p for p in re.findall(r"\w+", x["nome"] or "") if len(p) > 2]
            falas = await con.fetch("""select autor, tipo, texto, texto_extraido, enviada_em from (select autor, tipo, texto, texto_extraido, enviada_em from agentesia_mensagens
                                         where id_lead = $1::uuid and autor in ('lead', 'ia', 'humano') order by enviada_em limit 60) x order by enviada_em""", x["id"])
            partes.append(f"\n## Conversa {k}: {tipo}")
            for f in falas:
                texto = sem_pessoa(f["texto"] or f["texto_extraido"] or "", nomes) or f"({f['tipo']})"
                partes.append(f"{f['enviada_em'].astimezone(banco.BRASILIA):%d/%m %H:%M} {({'lead': 'LEAD', 'ia': 'IA', 'humano': 'EQUIPE'})[f['autor']]}: {texto[:320]}")
        escrever(pasta / "conversas" / f"{n + 1:02d}_{c['chave']}.md", "\n".join(partes) + "\n")
        total += len(escolhidas)
    return total


# ------------------------------------------------------------------ comandos
async def listar() -> None:
    con = await conectar()
    try:
        linhas = [r for r in await banco.listar(con) if r["tipo"] == "trafego" and r["situacao"] == "aguardando_analise"]
    finally:
        await con.close()
    if not linhas:
        print("Nenhum relatório esperando o Claude.")
    for r in linhas:
        x = r["resumo"] or {}
        print(f"{r['id']}  {r['escritorio']}  {r['de']} a {r['ate']}  {x.get('leads')} leads, {x.get('contratos')} contratos")


async def esperar(id_relatorio: str | None, minutos: float = 9, passo: float = 8) -> None:
    """O comando é copiado assim que se pede o relatório: o Claude pode chegar antes de os números ficarem prontos."""
    con = await conectar()
    try:
        fim = asyncio.get_running_loop().time() + minutos * 60
        while True:
            todos = [r for r in await banco.listar(con) if r["tipo"] == "trafego" and id_relatorio in (None, r["id"])]
            if id_relatorio and not todos:
                raise SystemExit("Não achei este relatório. Ele pode ter sido excluído na tela.")
            gerando = [r for r in todos if r["situacao"] in ("na_fila", "gerando")]
            if not gerando:
                break
            if asyncio.get_running_loop().time() >= fim:
                print(f"Ainda gerando: {len(gerando)}. Rode esperar de novo.")
                return
            await asyncio.sleep(passo)
    finally:
        await con.close()
    if not any(r["situacao"] == "aguardando_analise" for r in todos):
        print("Nenhum relatório esperando o Claude.")
    for r in todos:
        if r["situacao"] == "erro":
            print(f"NÃO GEROU  {r['id']}  {r['escritorio']}: {r['erro']}")
        elif r["situacao"] == "aguardando_analise" or id_relatorio:
            print(f"{r['id']}  {r['escritorio']}  {r['de']} a {r['ate']}  {banco.SITUACOES[r['situacao']]}")


async def preparar(id_relatorio: str) -> None:
    con = await conectar()
    try:
        r = await abrir(con, id_relatorio)
        if r["situacao"] not in ("aguardando_analise", "para_revisar"):
            raise SystemExit(f"Este relatório está como \"{banco.SITUACOES[r['situacao']]}\". Reabra na tela antes de analisar.")
        pasta = PASTA / r["id"]
        shutil.rmtree(pasta, ignore_errors=True)
        pasta.mkdir(parents=True)
        t, anterior = TIPOS["trafego"], await banco.anterior(con, r)
        escrever(pasta / "relatorio.json", {k: r[k] for k in ("id", "escritorio", "de", "ate", "versao", "situacao", "analise_por")})
        escrever(pasta / "dados.json", r["dados"])
        escrever(pasta / "numeros.md", em_texto(r))
        escrever(pasta / "analise.json", r["analise"])
        escrever(pasta / "tela.json", t.tela(r["dados"]))
        escrever(pasta / "combinado.json", anterior or {})
        leituras = await _material(con, r, pasta)
        escrever(pasta / "leituras.json", leituras)
        conversas = await _conversas(con, r, pasta)
        await criativos_embutidos(con, r, pasta)
    finally:
        await con.close()
    print(f"Pronto em {pasta}\n  {len(list((pasta / 'criativos').glob('*'))) if (pasta / 'criativos').exists() else 0} arquivos de criativos, {len(leituras)} já lidos antes, "
          f"{conversas} conversas, {len((anterior or {}).get('ajustes', []))} ajustes combinados no relatório anterior")


async def criativos_embutidos(con: Any, r: dict[str, Any], pasta: Path) -> None:
    """As imagens como o desenho usa, para a prévia sair sem voltar ao banco."""
    escrever(pasta / "imagens.json", await criativos.imagens(con, r["id_escritorio"], [i for c in r["dados"]["criativos"] for i in c["ids"]]))


def _conferir(pasta: Path) -> tuple[dict[str, Any], dict[str, list[str]]]:
    a = ler(pasta / "analise.json")
    if isinstance(a, dict):
        a.pop("confirmado", None)                     # número só a equipe confirma, na tela
    return a, TIPOS["trafego"].conferir(ler(pasta / "dados.json"), a)


def conferir(id_relatorio: str) -> bool:
    _a, c = _conferir(PASTA / id_relatorio)
    for p in c["problemas"]:
        print("CORRIGIR ", p)
    for p in c["avisos"]:
        print("olhar    ", p)
    print("Tudo certo." if not c["problemas"] else f"{len(c['problemas'])} para corrigir.")
    return not c["problemas"]


async def previa(id_relatorio: str) -> None:
    from app.relatorio_pdf.trafego import desenho
    pasta = PASTA / id_relatorio
    a, _c = _conferir(pasta)
    html = desenho.desenhar(ler(pasta / "dados.json"), a, ler(pasta / "imagens.json"))
    (pasta / "previa.pdf").write_bytes(await navegador.html_para_pdf(html))
    pronto = await navegador.html_pronto(html)
    passou = re.findall(r'data-passou="([^"]+)"', pronto)
    print(f"{pasta / 'previa.pdf'}" + (f"\nATENÇÃO: texto não coube em {', '.join(passou)}" if passou else ""))


def _leituras(pasta: Path, dados: dict[str, Any]) -> dict[str, dict[str, Any]]:
    arquivo = pasta / "leituras.json"
    lidas = ler(arquivo) if arquivo.exists() else {}
    chaves = {c["chave"] for c in dados["criativos"]}
    boas = {}
    for chave, x in lidas.items():
        if chave not in chaves or not isinstance(x, dict) or not str(x.get("resumo") or "").strip():
            raise SystemExit(f"leituras.json: {chave} precisa existir nos dados e ter \"resumo\".")
        boas[chave] = {k: x[k] for k in LEITURA if x.get(k)}
    return boas


async def gravar(id_relatorio: str, sim: bool) -> None:
    pasta = PASTA / id_relatorio
    if not conferir(id_relatorio):
        raise SystemExit("Nada foi gravado.")
    a, _c = _conferir(pasta)
    marca, dados = ler(pasta / "relatorio.json"), ler(pasta / "dados.json")
    leituras = _leituras(pasta, dados)
    if not sim:
        print(f"Gravaria a análise de {marca['escritorio']} ({marca['de']} a {marca['ate']}) e {len(leituras)} leituras de criativo. Rode de novo com --sim.")
        return
    con = await conectar()
    try:
        versao = await banco.gravar_analise(con, marca["id"], marca["versao"], a, "claude")
        if versao is None:
            raise SystemExit("O relatório mudou na tela depois do preparar (ou foi fechado). Rode preparar de novo; a análise está em analise.json, guarde uma cópia.")
        por_chave = {c["chave"]: c for c in dados["criativos"]}
        r = await banco.abrir(con, marca["id"], com_dados=False)
        for chave, x in leituras.items():
            await con.execute("update agentesia_criativos set leitura = $3::jsonb, lido_em = now() where id_escritorio = $1::uuid and id_anuncio = any($2::text[])",
                              r["id_escritorio"], por_chave[chave]["ids"], json.dumps(x, ensure_ascii=False))
    finally:
        await con.close()
    escrever(pasta / "relatorio.json", marca | {"versao": versao, "gravado_em": datetime.now().isoformat(timespec="minutes")})
    shutil.rmtree(pasta / "conversas", ignore_errors=True)
    print(f"Gravado (versão {versao}). Está em \"Para revisar\" na aba; o servidor imprime o PDF em instantes. As conversas saíram da pasta.")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("comando", choices=("listar", "esperar", "preparar", "conferir", "previa", "gravar"))
    p.add_argument("id", nargs="?")
    p.add_argument("--sim", action="store_true")
    x = p.parse_args()
    if (x.comando not in ("listar", "esperar") or x.id) and not re.fullmatch(r"[0-9a-f-]{36}", x.id or ""):
        p.error("diga o id do relatório")
    if x.comando == "conferir":
        sys.exit(0 if conferir(x.id) else 1)
    asyncio.run({"listar": listar, "esperar": lambda: esperar(x.id), "preparar": lambda: preparar(x.id), "previa": lambda: previa(x.id), "gravar": lambda: gravar(x.id, x.sim)}[x.comando]())


if __name__ == "__main__":
    main()
