"""Relatório de tráfego: as páginas. Recebe os números (calculo.montar), a análise (regras.analisar ou a do Claude, já
conferida) e as imagens dos criativos; aqui não se calcula nada novo. A mesma página serve para a prévia, com animação de
entrada, e para o PDF.

Ordem (dono, 27/12): capa com o resumo, o combinado da vez anterior, o caminho até o contrato, os criativos com a imagem
grande, a tabela, por que o lead não virou contrato, quem chega e quem assina, pontos fortes e como lemos, próximos criativos e,
por último, os ajustes necessários: as duas últimas páginas são o que gravar e o que fazer.
Página sem dado não entra: conta pequena sai com menos páginas, nunca com página vazia.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from html import escape as e
from typing import Any

from app.relatorio_pdf import visual
from app.relatorio_pdf.trafego import calculo
from app.relatorio_pdf.trafego.calculo import MIN_CONDENAR, SITUACOES, cartoes, curto, num, pc, pct, plural, reais
from app.relatorio_pdf.trafego.conferencia import SITUACOES_RETRO
from app.relatorio_pdf.trafego.motivos import GRUPOS

TITULO = "Relatório de tráfego pago"
COR_SELO = {"resultado": "bom", "trouxe": "bom", "promissor": "azul", "sem_retorno": "ruim", "observar": ""}
NA_TABELA = 12
_VIDEO = '<svg viewBox="0 0 10 12" width="9" height="11" aria-hidden="true"><path d="M0 0l10 6-10 6z" fill="currentColor"/></svg>'

CSS = """
.capa .kp .alvo { background:rgba(0,166,58,.30); border-color:rgba(127,224,155,.45) } /* página do Inlead: clara como as outras, com a marca e os números grandes (o dono testou a preta e preferiu a branca, 28/12) */
.quizcab { display:flex; gap:20px; align-items:center; margin-bottom:24px } .quizcab .inmarca { width:84px; height:84px; flex:none } .quizcab h2 { font-size:40px } .quizcab .lead { margin:6px 0 0 }
.capa .inmarca rect { stroke:rgba(255,255,255,.55); stroke-width:2 }
.qk { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:14px } .qk div { background:#fff; border:1px solid var(--linha); border-radius:18px; padding:17px 18px 16px } .qk small { display:block; font-size:14px; font-weight:600; color:var(--tinta2) } .qk b { display:block; font-size:52px; line-height:1.1; letter-spacing:-.045em; font-weight:740 } .qk em { font-style:normal; font-size:13px; color:var(--tinta3) }
.qk i, .lado i { display:block; height:6px; border-radius:3px; background:var(--azul-claro) } .qk i { margin-top:12px } .qk u, .lado u { display:block; height:100%; border-radius:3px; background:var(--azul); min-width:3px } .qk .alvo { background:var(--verde-esc); border-color:var(--verde-esc); color:#fff } .qk .alvo small, .qk .alvo em { color:#D5EBDB } .qk .alvo i { background:rgba(255,255,255,.22) } .qk .alvo u { background:#7FE09B }
.quizpg .miolo > .cx { padding:17px 22px 15px; margin-bottom:13px } .quizpg td { padding-top:6.5px; padding-bottom:6.5px } .quizpg .cx .sub { margin-bottom:11px }
.lado { display:grid; grid-template-columns:1fr 1fr; gap:32px } .lado h4 { font-size:14px; font-weight:650; margin-bottom:8px } .lado p { display:grid; grid-template-columns:52px 1fr 54px; gap:10px; align-items:center; font-size:14px; color:var(--tinta3) } .lado p + p { margin-top:6px } .lado i { height:14px; background:#EDF1EE } .lado p:not(.q) u { background:#A9B8AF } .lado b { font-size:17px; text-align:right } .lado .q { color:var(--tinta); font-weight:650 }
.capa .inl { display:flex; align-items:center; justify-content:space-between; gap:18px; margin:-8px 0 20px; padding:12px 16px; border-radius:16px; background:rgba(8,102,255,.24); border:1px solid rgba(130,175,255,.42); font-size:13.5px; color:#D3DED7 } .capa .inl b { font-size:16px; color:#fff; display:flex; align-items:center; gap:9px } .capa .inl .inmarca { width:30px; height:30px } .capa .inl strong { font-size:21px; color:#fff; letter-spacing:-.02em; margin-right:3px }
.capa .ponte { font-size:13.5px; color:#C4D2C9; margin:-6px 0 18px }
.capa .miolo { flex:1 1 0; min-height:0; display:flex; flex-direction:column } .capa .miolo > * { flex:none } .capa .per { margin-bottom:auto } .capa .kp b.men { font-size:31px; line-height:1.5; white-space:nowrap }
.capa .miolo .vit { flex:1 1 216px; min-height:216px; max-height:330px } .vit { display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin-top:20px } .vit.n2 { grid-template-columns:repeat(2,1fr) } .vit figure { border-radius:16px; background:#101A14 center 14%/cover no-repeat; display:flex; align-items:flex-end; overflow:hidden; border:1px solid rgba(255,255,255,.18) }
.so1 ~ .cli { padding-right:290px } .so1 { position:absolute; right:54px; top:118px; width:262px; height:398px; border-radius:20px; background:#101A14 center top/cover no-repeat; border:1px solid rgba(255,255,255,.22); box-shadow:0 30px 60px -22px rgba(0,0,0,.75); display:flex; align-items:flex-end; overflow:hidden }
.vit figcaption, .so1 figcaption { width:100%; padding:34px 14px 12px; font-size:13.5px; font-weight:600; line-height:1.25; background:linear-gradient(transparent,rgba(3,12,7,.92) 45%) } .vit figcaption b, .so1 figcaption b { display:block; font-size:17px; color:#A7E3B4 }
.fun { display:grid; gap:11px } .fun .l { display:grid; grid-template-columns:128px 1fr 96px; align-items:center; gap:14px } .fun .l > span { font-weight:600; font-size:15px }
.fun .t { height:24px; background:var(--azul-claro); border-radius:0 4px 4px 0 } .fun .b { height:24px; background:var(--azul); border-radius:0 4px 4px 0; min-width:3px } .fun .fim .b { background:var(--verde) } .fun .fim .t { background:var(--menta) }
.fun strong { font-size:21px; letter-spacing:-.03em; text-align:right; white-space:nowrap } .fun strong small { font-size:13px; font-weight:500; color:var(--tinta3); margin-left:6px; letter-spacing:0 }
.col { display:grid; grid-auto-flow:column; grid-auto-columns:1fr; gap:10px; align-items:end } .col .c { text-align:center }
.col .h { height:112px; display:flex; flex-direction:column; justify-content:flex-end; align-items:center; border-bottom:1px solid var(--linha2) } .col .h i { width:24px; background:var(--azul); border-radius:4px 4px 0 0; display:block; min-height:2px }
.col b { font-size:14px; margin-bottom:4px } .col small { display:block; font-size:13px; color:var(--tinta3); margin-top:6px; line-height:1.3 } .col .k { font-size:13px; font-weight:600; margin-top:5px } .col .h i.ant { background:#A9C4EC }
.pl { display:flex; gap:14px; align-items:center } .pl .ic { width:34px; height:34px; flex:none } .pl.facebook .ic { color:#0866FF } .pl.instagram .ic { color:#D6249F } .pl.quiz { margin-top:16px } .pl.quiz .inmarca { width:44px; height:44px; flex:none } .pl b { font-size:27px; letter-spacing:-.03em; line-height:1.15; display:block } .pl p { font-size:13.5px; color:var(--tinta3) }
/* criativos */
.im { position:relative; border-radius:12px; background:#101A14 center top/cover no-repeat; border:1px solid var(--linha); overflow:hidden }
.im .dur { position:absolute; left:8px; bottom:8px; display:inline-flex; align-items:center; gap:6px; background:rgba(3,12,7,.78); color:#fff; font-size:12px; font-weight:600; padding:4px 9px; border-radius:99px }
.im.vazia { background:radial-gradient(180px 160px at 100% 0, #0a4fb4 0, transparent 70%), radial-gradient(180px 200px at 0 100%, #0b7a34 0, transparent 70%), var(--noite); color:#fff; display:flex; flex-direction:column; justify-content:space-between; padding:16px 14px }
.im.vazia b { font-size:15px; line-height:1.25; letter-spacing:-.01em } .im.vazia small { font-size:11.5px; color:#C4D2C9; line-height:1.3 }
.cri { display:grid; grid-template-columns:176px 1fr; gap:22px; background:#fff; border:1px solid var(--linha); border-radius:20px; padding:16px; margin-bottom:14px; break-inside:avoid } .cri .im { height:234px }
.cri h3 { font-size:19px; letter-spacing:-.025em; line-height:1.2; margin:8px 0 2px } .cri .sub, .hero .sub { font-size:13px; color:var(--tinta3); line-height:1.35 }
.dn { display:grid; grid-template-columns:repeat(4,auto); justify-content:space-between; column-gap:16px; margin:11px 0 10px; padding:10px 0; border:solid var(--linha); border-width:1px 0 } .dn b i { font-style:normal; font-size:13px; font-weight:600; letter-spacing:0; color:var(--tinta3); margin-left:5px } .dn b { font-size:23px; letter-spacing:-.035em; display:block; line-height:1.1 } .dn small { font-size:12.5px; color:var(--tinta3); display:block; line-height:1.3; max-width:112px } .dn.solto { border:0; margin:0; padding:0 }
.diz { font-size:14px; color:var(--tinta2); line-height:1.42 } .diz + .diz { margin-top:6px } .diz b { color:var(--tinta); font-weight:650 }
.hero { display:grid; grid-template-columns:248px 1fr; gap:26px; background:#fff; border:1px solid var(--linha); border-radius:22px; padding:18px; margin-bottom:16px } .hero .im { height:440px } .hero.largo { grid-template-columns:290px 1fr }
.hero h3 { font-size:25px; letter-spacing:-.035em; line-height:1.14; font-weight:720; margin:10px 0 5px } .hero .dn b { font-size:28px }
.vs { display:grid; gap:12px; margin-top:14px } .vs .q { display:grid; grid-template-columns:92px 1fr; gap:3px 12px; align-items:center; font-size:13.5px } .vs .q > span { grid-row:span 2; font-weight:600 }
.vs .r { display:flex; align-items:center; gap:8px; font-size:13px; font-weight:650; white-space:nowrap } .vs .r i { height:13px; border-radius:0 4px 4px 0; background:var(--verde); display:block; min-width:2px } .vs .o { font-weight:500; color:var(--tinta3) } .vs .o i { background:#B4C2B9 }
.leg { display:flex; gap:16px; font-size:12.5px; color:var(--tinta3); margin-top:12px } .leg i { display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:6px; vertical-align:-1px }
.tres { display:grid; grid-auto-flow:column; grid-auto-columns:1fr; gap:14px } .tres .cx { padding:16px 18px } .tres h4 { font-size:14.5px; letter-spacing:-.01em; margin-bottom:5px } .tres p { font-size:14px; color:var(--tinta2); line-height:1.45 }
.cita { background:#fff; border:1px solid var(--linha); border-radius:16px; padding:15px 20px; margin-top:14px; font-size:14px; color:var(--tinta2); line-height:1.5 } .cita b { color:var(--tinta) }
.mini { width:36px; height:48px; border-radius:7px; background:#101A14 center top/cover no-repeat; display:block; border:1px solid var(--linha) } .mini.vazia { background:linear-gradient(200deg,#0a4fb4,#06130C 60%) }
.lin { display:grid; grid-template-columns:36px 1fr; gap:12px; align-items:center } .lin small { font-weight:400; color:var(--tinta3); font-size:12.5px; display:block } .todos td { padding-top:6px; padding-bottom:6px } .tabela { padding:18px 22px 10px } .so { margin-bottom:10px!important } .con .marca { color:#fff; margin-bottom:12px }
/* motivos e perfil */
.atx { border-color:#F0B9B0 } .atx .selo { margin-left:6px; vertical-align:2px } .atn { margin:10px 0 0!important }
.pilha { display:flex; gap:2px; height:28px } .pilha i { display:block; min-width:3px } .pilha i:first-child { border-radius:4px 0 0 4px } .pilha i:last-child { border-radius:0 4px 4px 0 }
.chips { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-top:14px } .chips div { font-size:13.5px; color:var(--tinta2) } .chips b { display:block; font-size:24px; letter-spacing:-.03em; color:var(--tinta); line-height:1.15 } .chips i { display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:7px }
.mot { display:grid; gap:9px } .mot div { display:grid; grid-template-columns:262px 1fr 78px; gap:12px; align-items:center; font-size:14px } .mot .t i { display:block; height:14px; border-radius:0 4px 4px 0; min-width:3px } .mot strong { text-align:right; font-size:14.5px } .mot strong small { font-weight:500; color:var(--tinta3); font-size:12.5px; margin-left:5px }
.ach { list-style:none; display:grid; gap:9px } .ach li { position:relative; padding-left:18px; font-size:14.5px; color:var(--tinta2); line-height:1.45 } .ach li::before { content:""; position:absolute; left:0; top:.52em; width:7px; height:7px; border-radius:2px; background:var(--verde) }
.per2 { columns:2; column-gap:14px } .per2 .cx { padding:14px 18px 13px; break-inside:avoid; margin-bottom:13px } .per2 h3 { font-size:15.5px }
.pq { width:100%; font-size:13.5px } .pq th { font-size:12px; padding:0 0 5px 8px } .pq th:first-child { font-weight:500 } .pq td { border:0; padding:2px 0 2px 8px } .pq td:first-child { font-weight:500; padding:2px 0 } .pq td:last-child, .pq th:last-child { width:66px } .pq td:nth-child(2) { width:42px }
.pq .f { position:relative; display:block; padding:3px 8px; min-height:24px } .pq .f i { position:absolute; left:0; top:0; bottom:0; background:#DCE8FA; border-radius:0 4px 4px 0; min-width:3px } .pq .f span { position:relative } .pq .sim { font-weight:700; color:var(--verde-esc) } .pq .nao { color:#93A29A }
/* proximos criativos */
/* o combinado */
.re li { display:grid; grid-template-columns:122px 1fr; gap:14px; align-items:start; padding:12px 0; border-top:1px solid var(--linha); list-style:none } .re li:first-child { border-top:0; padding-top:0 } .re b { font-size:15.5px; display:block } .re p { font-size:14px; color:var(--tinta2) }
"""


def _selo(c: dict[str, Any]) -> str:
    return f'<span class="selo {COR_SELO[c["situacao"]]}">{SITUACOES[c["situacao"]]}</span>'


def _foto(c: dict[str, Any], imagens: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    return next((imagens[i] for i in c["ids"] if i in imagens), None)


def _im(c: dict[str, Any], imagens: dict[str, dict[str, Any]], estilo: str = "") -> str:
    f = _foto(c, imagens)
    if not f:
        return f'<div class="im vazia" style="{estilo}"><b>{e(curto(c["nome"], 70))}</b><small>O post deste anúncio não está público para mostrar a imagem.</small></div>'
    dur = f'<span class="dur num">{_VIDEO}{f["duracao_s"]:.0f} s</span>' if f.get("duracao_s") else '<span class="dur">Vídeo</span>' if f.get("formato") == "video" else ""
    return f'<div class="im" style="background-image:url({f["uri"]});{estilo}">{dur}</div>'


def _onde(c: dict[str, Any]) -> str:
    nomes = [{"facebook": "Facebook", "instagram": "Instagram"}[p] for p in c["plataformas"] if p in ("facebook", "instagram")]
    partes = [c["gancho"], " e ".join(nomes), f'{c["anuncios"]} anúncios com este texto' if c["anuncios"] > 1 else ""]
    return " · ".join(p for p in partes if p)


def _entre(c: dict[str, Any], campo: str) -> str:
    """" (24%)", só a partir de 30 leads: antes disso, uma pessoa a mais mudaria demais a porcentagem."""
    return f" ({pc(c[campo])})" if c["leads"] >= MIN_CONDENAR else ""


def _selos(x: _Ctx, c: dict[str, Any]) -> str:
    return _selo(c) + (' <span class="selo ruim">Ponto de atenção</span>' if any(a["chave"] == c["chave"] for a in calculo.pontos_de_atencao(x.d)) else "")


def _numeros(c: dict[str, Any], com_pct: bool = True) -> str:
    itens = [(c["leads"], "lead" if c["leads"] == 1 else "leads", ""), (c["conversaram"], "conversaram", "conversa_pct"),
             (c["qualificados"], "qualificado" if c["qualificados"] == 1 else "qualificados", "qualificacao_pct"), (c["contratos"], "contrato" if c["contratos"] == 1 else "contratos", "conversao")]
    ao_lado = {campo: f"<i>{pc(c[campo])}</i>" if campo and com_pct and c["leads"] >= MIN_CONDENAR else "" for _, _, campo in itens}
    return '<div class="dn num">' + "".join(f"<div><b>{n}{ao_lado[campo]}</b><small>{nome}</small></div>" for n, nome, campo in itens) + "</div>"


def _diz(a: dict[str, str]) -> str:
    linhas = [("O que ele mostra", a.get("leitura")), ("Por quê", a.get("por_que")), ("O que fazer", a.get("fazer"))]
    return "".join(f'<p class="diz"><b>{t}:</b> {e(v)}</p>' for t, v in linhas if v)


def _cartao(x: "_Ctx", c: dict[str, Any]) -> str:
    return f'<article class="cri">{_im(c, x.imagens)}<div>{_selos(x, c)}<h3>{e(curto(c["nome"], 84))}</h3><p class="sub">{e(_onde(c))}</p>{_numeros(c)}{_diz(x.analise(c))}</div></article>'


def _heroi(x: "_Ctx", c: dict[str, Any]) -> str:
    a, f, o = x.analise(c), _foto(c, x.imagens), c["outros"]
    largo = bool(f and f.get("proporcao") and f["proporcao"] < 1.5)
    estilo = f"height:{min(440, max(250, round(290 * f['proporcao'])))}px" if largo and f else ""
    barras = ""
    if o and c["leads"] >= 10:
        for rotulo, campo, taxa in (("Conversaram", "conversaram", "conversa_pct"), ("Qualificados", "qualificados", "qualificacao_pct"), ("Assinaram", "contratos", "conversao")):
            este, outros = c[taxa] or 0, o[taxa] or 0
            topo = max(este, outros) or 1
            valor = pc(este) if c["leads"] >= MIN_CONDENAR else f'{c[campo]} de {c["leads"]}'
            barras += (f'<div class="q"><span>{rotulo}</span><div class="r"><i class="cresce" style="width:{62 * este / topo:.0f}%"></i>{valor}</div>'
                       f'<div class="r o"><i class="cresce" style="width:{62 * outros / topo:.0f}%"></i>{pc(outros)}</div></div>')
        barras = f'<div class="vs num">{barras}</div><p class="leg"><span><i style="background:var(--verde)"></i>este criativo</span><span><i style="background:#B4C2B9"></i>os outros anúncios</span></p>'
    selo = _selo(c) + (' <span class="selo azul">Confirmado em 4 semanas</span>' if c["confirmado"] else "")
    caixas = "".join(f'<div class="cx"><h4>{t}</h4><p>{e(v)}</p></div>' for t, v in (("O que ele mostra", a.get("leitura")), ("Por que deve ser", a.get("por_que")), ("O que fazer", a.get("fazer"))) if v)
    texto = _texto_do_anuncio(c)
    return (f'<article class="hero{" largo" if largo else ""}">{_im(c, x.imagens, estilo)}<div>{selo}<h3>{e(curto(c["nome"], 96))}</h3><p class="sub">{e(_onde(c))}</p>{_numeros(c, not barras)}{barras}</div></article>'
            f'<div class="tres">{caixas}</div>' + (f'<p class="cita"><b>Texto do anúncio:</b> {e(texto)}</p>' if texto else ""))


def _sem_versao(c: dict[str, Any]) -> str:
    return re.sub(r" \(versão \d+\)$", "", c["nome"])


def _texto_do_anuncio(c: dict[str, Any]) -> str:
    texto, nome = c["texto"], _sem_versao(c)
    if nome.endswith("…"):                           # o nome é o começo do texto, cortado: aqui o texto sai inteiro
        return curto(texto, 330)
    texto = re.sub(r"^[\s.,;:!?]+", "", texto[len(nome):] if texto.startswith(nome) else texto)
    return curto(texto, 330) if len(texto) > 60 else ""


def _lista(achados: list[str]) -> str:
    return '<ul class="ach">' + "".join(f"<li>{e(x)}</li>" for x in achados) + "</ul>"


def _juntar(partes: list[str]) -> str:
    partes = [p for p in partes if p]
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1] if partes else ""


class _Ctx:
    """O que toda página usa: os números, a análise, as imagens e como chamar o período."""

    def __init__(self, d: dict[str, Any], a: dict[str, Any], imagens: dict[str, dict[str, Any]]) -> None:
        self.d, self.a, self.imagens, self.t, self.lista = d, a, imagens, d["total"], d["criativos"]
        self.de, self.ate, self.gerado = date.fromisoformat(d["de"]), date.fromisoformat(d["ate"]), datetime.fromisoformat(d["gerado_em"])
        self.semana = d["dias"] == 7
        self.quando, self.nesta = ("da semana", "nesta semana") if self.semana else ("do período", "neste período")
        self.periodo = (f"{self.de:%d/%m/%Y}" if self.de == self.ate else f"{self.de:%d/%m} a {self.ate:%d/%m/%Y}" if self.de.year == self.ate.year
                        else f"{self.de:%d/%m/%Y} a {self.ate:%d/%m/%Y}")

    def analise(self, c: dict[str, Any]) -> dict[str, str]:
        return self.a["criativos"].get(c["chave"]) or {}


# ------------------------------------------------------------------ as páginas, na ordem
def _capa(x: _Ctx) -> str:
    d, t, ant, costume, ass = x.d, x.t, x.d["anterior"], x.d["costume"], x.d["assinados_periodo"]
    if costume:
        nota_k = f"normal para o escritório: de {costume['normal'][0]} a {costume['normal'][1]}"
    elif ant:
        nota_k = f"{ant['contratos']} na mesma altura {'da semana' if x.semana else 'do período'} anterior"
    else:
        nota_k = "já assinados por esses leads"
    ponte, depois = "", t["contratos"] - ass["do_periodo"]
    if ass["total"] and (ass["total"] != t["contratos"] or depois):
        partes = _juntar([f"{ass['do_periodo']} desses leads" if ass["do_periodo"] else "", f"{ass['de_antes']} de leads de anúncio que chegaram antes" if ass["de_antes"] else "",
                          f"{ass['outras_origens']} de outras origens" if ass["outras_origens"] else ""])
        ponte = (f'<p class="ponte">De {x.de:%d/%m} a {x.ate:%d/%m} o escritório assinou {plural(ass["total"], "contrato", "contratos")} ao todo: {partes}.'
                 + (f" Depois do dia {x.ate:%d}, mais {plural(depois, 'desses leads assinou', 'desses leads assinaram')}." if depois > 0 else "") + "</p>")
    vitrine: list[dict[str, Any]] = []
    for c in sorted((c for c in x.lista if _foto(c, x.imagens) and (c["leads"] >= 3 or c["contratos"])), key=lambda c: (-c["contratos"], -c["qualificados"], -c["leads"])):
        # a mesma arte em duas versões aparece uma vez só
        if len(vitrine) < 3 and not any(_sem_versao(c) == _sem_versao(v) or _foto(c, x.imagens)["uri"] == _foto(v, x.imagens)["uri"] for v in vitrine):
            vitrine.append(c)
    fotos = "".join(f'<figure{" class=so1" if len(vitrine) == 1 else ""} style="background-image:url({(_foto(c, x.imagens) or {})["uri"]})"><figcaption><b>'
                    f'{plural(c["contratos"], "contrato", "contratos") if c["contratos"] else plural(c["qualificados"], "qualificado", "qualificados") if c["qualificados"] else plural(c["leads"], "lead", "leads")}</b>'
                    f'{e(curto(c["nome"], 44))}</figcaption></figure>' for c in vitrine)
    conv = num(t["conversao"]) if t["leads"] >= MIN_CONDENAR else f"{t['contratos']} em {t['leads']}"
    leads_antes = f"{ant['leads']} {'na semana' if x.semana else 'no período'} anterior" if ant else "em " + plural(d["n_anuncios"], "anúncio", "anúncios")
    quadros = "".join(f'<div{" class=alvo" if nome == "Contratos" else ""}><small>{nome}</small><b{" class=men" if len(str(v)) > 6 else ""}>{v}</b><em>{nota}</em></div>' for nome, v, nota in (
        ("Leads de anúncio", t["leads"], leads_antes), ("Qualificados", t["qualificados"], f"{pc(t['qualificacao_pct'])} dos leads"),
        ("Contratos", t["contratos"], nota_k), ("Viraram contrato", conv, "dos leads de anúncio")))
    faixa = ""
    if q := (d.get("inlead") or {}).get("total"):          # quem usa o Inlead vê os números dele já na capa (dono, 28/12)
        faixa = ('<div class="inl num"><b>' + visual.inlead() + 'Inlead</b>' + "".join(f"<span><strong>{v}</strong> {nome}</span>" for v, nome in (
            (q["leads"], "lead" if q["leads"] == 1 else "leads"), (q["qualificados"], "qualificado" if q["qualificados"] == 1 else "qualificados"),
            (q["contratos"], "contrato" if q["contratos"] == 1 else "contratos"), *([(pc(q["conversao"]), "viraram contrato")] if q["contratos"] else []))) + "</div>")
    fatos = "".join(f'<p class="ponte">{e(f)}</p>' for f in calculo.fatos(d)[:2])
    res = x.a["resumo"]
    resumo = "".join(f"<div><dt>{nome}</dt><dd>{e(res[campo])}</dd></div>" for nome, campo in (("O que funcionou", "funcionou"), ("O que travou", "travou"), ("Próximo passo", "proximo")))
    return ((fotos if len(vitrine) == 1 else "") + f'<p class="cli">{e(d["escritorio"])}</p><h1>Relatório de<br>tráfego pago</h1><p class="per">{"Semana de " if x.semana else "" if x.de == x.ate else "De "}{x.periodo}</p>'
            f'<div class="kp num">{quadros}</div>{faixa}{ponte}{fatos}<dl class="res">{resumo}</dl>' + (f'<div class="vit n{len(vitrine)}">{fotos}</div>' if len(vitrine) > 1 else ""))


def _combinado(x: _Ctx) -> list[str]:
    """O que foi feito dos ajustes do último relatório. Só existe a partir do segundo."""
    retro, ant, t = x.a.get("retrospectiva"), x.d["anterior"], x.t
    if not retro:
        return []
    cor = {"feito": "bom", "em_parte": "azul", "nao_feito": "ruim", "sem_dado": ""}
    itens = "".join(f'<li><span><span class="selo {cor[r["situacao"]]}">{SITUACOES_RETRO[r["situacao"]]}</span></span><div><b>{e(r["ajuste"])}</b><p>{e(r["texto"])}</p></div></li>' for r in retro)
    blocos = [visual.cab("O que foi combinado e o que mudou", "Os ajustes do último relatório, um a um."), f'<div class="cx"><ul class="re">{itens}</ul></div>']
    if ant:
        linhas = "".join(f'<tr><td>{nome}</td><td>{ant[k]}{f" ({pc(ant[p])})" if p else ""}</td><td>{t[k]}{f" ({pc(t[p])})" if p else ""}</td></tr>' for nome, k, p in
                         (("Leads de anúncio", "leads", ""), ("Conversaram", "conversaram", "conversa_pct"), ("Qualificados", "qualificados", "qualificacao_pct"), ("Contratos", "contratos", "conversao")))
        mais = f'<p class="nota" style="margin-top:12px">Contratos do período anterior contados na mesma altura. Hoje ele já soma {ant["contratos_hoje"]}.</p>' if ant["contratos_hoje"] > ant["contratos"] else ""
        blocos.append(f'<div class="cx"><h3>Antes e agora</h3><p class="sub">Só leads de anúncio</p><table><tr><th></th><th>Período anterior</th><th>Este período</th></tr>{linhas}</table>{mais}</div>')
    return blocos


def _caminho(x: _Ctx) -> list[str]:
    d, t, n, k = x.d, x.t, x.t["leads"], x.t["contratos"]
    if not k:
        titulo = f"Os leads {x.quando} ainda não viraram contrato"
    elif n < MIN_CONDENAR:
        titulo = f"{plural(k, 'contrato', 'contratos')} em {n} leads de anúncio"
    elif de_cem := round(100 * k / n):
        titulo = f"De cada 100 leads, {de_cem} {'virou' if de_cem == 1 else 'viraram'} contrato"
    else:
        titulo = "Menos de 1 em cada 100 leads virou contrato"
    recentes = f" {plural(d['recentes'], 'lead chegou', 'leads chegaram')} há menos de 48 h e ainda {'pode' if d['recentes'] == 1 else 'podem'} fechar." if d["recentes"] else ""
    funil = "".join(f'<div class="l{" fim" if nome == "Assinaram" else ""}"><span>{nome}</span><div class="t"><div class="b cresce" style="width:{100 * v / n:.1f}%"></div></div>'
                    f'<strong class="num">{v}<small>{pc(pct(v, n))}</small></strong></div>'
                    for nome, v in (("Chegaram", n), ("Conversaram", t["conversaram"]), ("Qualificados", t["qualificados"]), ("Assinaram", k)))
    blocos = [visual.cab(titulo, f"O caminho dos leads {x.quando}, com o atendimento da equipe e da IA juntos.{recentes}"),
              f'<div class="cx"><h3>Do anúncio ao contrato</h3><p class="sub">Quantos leads {x.quando} chegaram a cada etapa</p><div class="fun">{funil}</div></div>']
    if inv := d.get("investimento"):
        q = t["qualificados"]
        celulas = (("Investimento", reais(inv)), ("Custo por lead", reais(inv / n)), ("Custo por lead qualificado", reais(inv / q) if q else "sem lead"), ("Custo por contrato", reais(inv / k) if k else "sem contrato"))
        blocos.append('<div class="cx"><h3>Quanto custou</h3><p class="sub">Investimento informado para o período, dividido pelos leads de anúncio</p><div class="dn num solto">'
                      + "".join(f"<div><b>{v}</b><small>{nome}</small></div>" for nome, v in celulas) + "</div></div>")
    maior = max([s["leads"] for s in d["serie"]] + [1])
    colunas = "".join(f'<div class="c"><div class="h"><b class="num">{s["leads"]}</b><i class="sobe" style="height:{86 * s["leads"] / maior:.0f}px"></i></div>'
                      f'<small>{s["rotulo"]}<br>{s["dia"]}</small><div class="k num">{s["contratos"]}</div></div>' for s in d["serie"])
    vazios = next((i for i, s in enumerate(d["serie"]) if s["leads"]), 0)
    comeco = f" O primeiro lead de anúncio chegou em {d['serie'][vazios]['dia']}." if vazios >= 2 and d["dias"] <= 14 else ""
    if len(d["serie"]) > 1:
        blocos.append(f'<div class="cx"><h3>Leads de anúncio por {"dia" if d["dias"] <= 14 else "semana"}</h3><p class="sub">Embaixo, quantos desses leads já assinaram contrato.{comeco}</p><div class="col">{colunas}</div></div>')
    if costume := d["costume"]:
        blocos.append(_semanas(x, costume))
    blocos.append('<div class="g2">' + "".join(
        f'<div class="cx pl {p["codigo"]}">{visual.svg(p["codigo"])}<div><b class="num">{plural(p["contratos"], "contrato", "contratos")}</b>'
        f'<p>{p["nome"]}: {plural(p["leads"], "lead", "leads")}, {plural(p["qualificados"], "qualificado", "qualificados")}{_entre(p, "qualificacao_pct")}.</p></div></div>'
        for p in d["plataformas"] if p["codigo"] in ("facebook", "instagram")) + "</div>")
    if q := (d.get("inlead") or {}).get("total"):
        blocos.append(f'<div class="cx pl quiz">{visual.inlead()}<div><b class="num">{plural(q["contratos"], "contrato", "contratos")}</b>'
                      f'<p>Inlead, à parte dos números acima: {plural(q["leads"], "lead", "leads")}, {plural(q["qualificados"], "qualificado", "qualificados")} ({pc(q["qualificacao_pct"])}). Os detalhes estão na página seguinte.</p></div></div>')
    return blocos


def _semanas(x: _Ctx, costume: dict[str, Any]) -> str:
    """Os contratos deste período ao lado dos anteriores, com a faixa que é normal para o escritório."""
    blocos = costume["blocos"] + [{"de": x.d["de"], "contratos": x.t["contratos"], "atual": True}]
    menor, maior = costume["normal"]
    topo = max([b["contratos"] for b in blocos] + [maior, 1])
    colunas = "".join(f'<div class="c"><div class="h"><b class="num">{b["contratos"]}</b><i class="sobe{"" if b.get("atual") else " ant"}" style="height:{86 * b["contratos"] / topo:.0f}px"></i></div>'
                      f'<small>{"este período" if b.get("atual") else date.fromisoformat(b["de"]).strftime("desde %d/%m")}</small></div>' for b in blocos)
    k = x.t["contratos"]
    frase = "Dentro do normal" if menor <= k <= maior else "Acima do costume" if k > maior else "Abaixo do costume"
    return (f'<div class="cx"><h3>Contratos por período</h3><p class="sub">{frase}: com a média do escritório, de {menor} a {maior} é oscilação comum. Cada período contado na mesma altura</p>'
            f'<div class="col">{colunas}</div></div>')


def _criativos(x: _Ctx) -> list[list[str]]:
    """O destaque numa página só dele; os outros em cartões, com o que não está convertendo no fim."""
    paginas: list[list[str]] = []
    avancaram, parados, poucos = cartoes(x.lista)
    nao_converte = ("O que não está convertendo", "Muito lead e quase nenhum contrato. É aqui que uma ideia nova rende mais.")
    if avancaram:
        c = avancaram[0]
        titulo, texto = {
            "resultado": ("O criativo campeão" if c["confirmado"] else "O criativo que mais se destacou", "Traz mais contrato ou mais gente com o caso do que os outros anúncios."),
            "trouxe": ("O criativo que mais avançou", "Já trouxe contrato. Com mais leads dá para saber se é o melhor." if c["outros"] else "É o único criativo com bastante gente no período: falta outro ao lado para comparar."),
            "promissor": ("O criativo com o melhor sinal", "Ainda sem contrato, mas traz mais gente com o caso do que os outros.")}[c["situacao"]]
        paginas.append([visual.cab(titulo, texto), _heroi(x, c)])
    elif len(parados) == 1 and not poucos:
        return [[visual.cab(*nao_converte), _heroi(x, parados[0])]]
    blocos = [_cartao(x, c) for c in avancaram[1:]]
    if blocos:
        blocos.insert(0, visual.cab("Outros criativos que avançaram", f"Trouxeram contrato ou gente com o caso {x.nesta}."))
    if parados:
        blocos += [visual.cab(*nao_converte), *(_cartao(x, c) for c in parados)]
    if poucos and (avancaram or parados):
        blocos += [visual.cab("Muita gente, para acompanhar de perto", "Trouxeram boa parte dos leads. Vale analisar no Gerenciador antes de decidir."), *(_cartao(x, c) for c in poucos)]
    elif poucos:
        blocos = [visual.cab(f"Os criativos {x.quando}", "Ainda há poucos leads em cada um para dizer qual é melhor. Estes são os que mais trouxeram gente."),
                  *(_cartao(x, c) for c in poucos)]
    return paginas + ([blocos] if blocos else [])


def _todos(x: _Ctx) -> list[str]:
    if len(x.lista) < 3:
        return []
    minimo = 2 if len(x.lista) > NA_TABELA else 1
    na_tabela = [c for c in sorted(x.lista, key=lambda c: (-c["leads"], -c["contratos"])) if c["leads"] >= minimo][:NA_TABELA]
    fora = [c for c in x.lista if c not in na_tabela]

    def linha(c: dict[str, Any]) -> str:
        f = _foto(c, x.imagens)
        mini = f'<span class="mini" style="background-image:url({f["uri"]})"></span>' if f else '<span class="mini vazia"></span>'
        copias = f" · {c['anuncios']} anúncios" if c["anuncios"] > 1 else ""
        return (f'<tr><td><div class="lin">{mini}<span>{e(curto(c["nome"], 56))}<small>{e(c["gancho"])}{copias}</small></span></div></td>'
                f'<td>{c["leads"]}</td><td>{c["conversaram"]}</td><td>{c["qualificados"]}</td><td>{c["contratos"]}</td><td>{_selo(c)}</td></tr>')
    campos = ("leads", "conversaram", "qualificados", "contratos")
    linhas = "".join(map(linha, na_tabela))
    if fora:
        linhas += f'<tr><td>Outros {plural(len(fora), "criativo", "criativos")}</td>' + "".join(f"<td>{sum(c[k] for c in fora)}</td>" for k in campos) + "<td></td></tr>"
    linhas += '<tr class="tot"><td>Total</td>' + "".join(f"<td>{x.t[k]}</td>" for k in campos) + "<td></td></tr>"
    return [visual.cab(f"Todos os criativos {x.quando}", f"{plural(x.d['n_anuncios'], 'anúncio', 'anúncios')} em {len(x.lista)} criativos. Anúncios com o mesmo título e texto contam juntos."),
            f'<div class="cx tabela"><table class="todos"><tr><th>Criativo</th><th>Leads</th><th>Conver&shy;saram</th><th>Qualifi&shy;cados</th><th>Contratos</th><th>Situação</th></tr>{linhas}</table></div>']


def _motivos(x: _Ctx) -> list[str]:
    t, g, bloco = x.t, x.t["grupos"], x.a["leads"]
    pilha = "".join(f'<i class="cresce" style="width:{100 * g[k] / t["leads"]:.2f}%;background:var(--g-{k})"></i>' for k in GRUPOS if g[k])
    chips = "".join(f'<div><b class="num">{g[k]}</b><i style="background:var(--g-{k})"></i>{nome} ({pc(pct(g[k], t["leads"]))})</div>' for k, nome in GRUPOS.items())
    todos = [m for m in t["motivos"] if m["grupo"] != "assinou"]
    mostra, resto = (todos, []) if len(todos) <= 9 else (todos[:8], todos[8:])
    if resto:
        n, grupos = sum(m["n"] for m in resto), {m["grupo"] for m in resto}
        mostra = [*mostra, {"nome": "Outros motivos", "n": n, "pct": pct(n, t["leads"]), "grupo": grupos.pop() if len(grupos) == 1 else "outros"}]
    topo = max([m["n"] for m in mostra] + [1])
    barras = "".join(f'<div><span>{e(m["nome"])}</span><span class="t"><i class="cresce" style="width:{100 * m["n"] / topo:.0f}%;background:var(--g-{m["grupo"]},#9FAFA5)"></i></span>'
                     f'<strong class="num">{m["n"]}<small>{pc(m["pct"])}</small></strong></div>' for m in mostra)
    return [visual.cab("Por que o lead não virou contrato", bloco["texto"]),
            f'<div class="cx"><h3>{"Onde está o lead" if t["leads"] == 1 else f"Onde estão os {t['leads']} leads"}</h3><p class="sub">Cada lead conta uma vez, na situação em que está hoje</p><div class="pilha">{pilha}</div><div class="chips num">{chips}</div></div>',
            f'<div class="cx"><h3>O motivo de cada um</h3><p class="sub">Do mais comum ao menos comum, na cor do grupo</p><div class="mot">{barras}</div></div>',
            _atencao(x), f'<div class="cx"><h3 class="so">O que isso quer dizer</h3>{_lista(bloco["achados"])}</div>']


def _atencao(x: _Ctx) -> str:
    """Quantos leads pararam na triagem e em quais criativos isso é pior."""
    k, n, ruins = calculo.na_triagem(x.t), x.t["leads"], calculo.pontos_de_atencao(x.d)
    if n < calculo.MIN_VOLUME or not k:
        return ""
    linhas = "".join(f'<tr><td>{e(curto(c["nome"], 46))}</td><td>{c["leads"]}</td><td>{c["parados"]} <small>({pc(c["pct"])})</small></td><td>{c["qualificados"]}</td></tr>' for c in ruins[:4])
    corpo = (f'<table class="at"><tr><th>Criativo</th><th>Leads</th><th>Pararam na triagem</th><th>Qualificados</th></tr>{linhas}</table>'
             f'<p class="sub atn">{"Este anúncio chama" if len(ruins) == 1 else "Estes anúncios chamam"} a atenção, mas {"traz" if len(ruins) == 1 else "trazem"} pouca gente com o caso. O problema está mais no anúncio ou no público do que no atendimento{"." if ruins[0]["pct_outros"] is None else ": nos outros criativos a mesma triagem segura mais gente."}</p>'
             if ruins else '<p class="sub atn">Nenhum criativo perde bem mais gente que os outros nesta etapa.</p>')
    return (f'<div class="cx atx"><h3>Leads parados na triagem (SDR){" <span class='selo ruim'>Ponto de atenção</span>" if ruins else ""}</h3>'
            f'<p class="sub">{k} dos {n} leads ({pc(pct(k, n))}) mandaram só a primeira mensagem ou pararam no meio das perguntas</p>{corpo}</div>')


def _publico(x: _Ctx) -> list[str]:
    """O que os leads contaram, a que horas chegaram e de onde são, cada um com quantos assinaram."""
    d, bloco = x.d, x.a["publico"]
    quadros = [(p["titulo"], f"{p['respostas']} leads contaram", p["itens"]) for p in d["perfil"][:6]]
    if x.t["leads"] >= 10:
        quadros.append(("Quando mandou mensagem", "Horário da primeira mensagem", [{"nome": f"{f['nome']} ({f['horas']})", "n": f["leads"], "contratos": f["contratos"]} for f in d["faixas"]]))
        if d["estados"]:
            quadros.append(("De onde é", "Estado, pelo DDD do telefone", [{"nome": u["uf"], "n": u["leads"], "contratos": u["contratos"]} for u in d["estados"]]))
    if not quadros:
        return []

    def quadro(titulo: str, sub: str, itens: list[dict[str, Any]]) -> str:
        if len(itens) > 5:
            itens = itens[:4] + [{"nome": "Outros", "n": sum(i["n"] for i in itens[4:]), "contratos": sum(i["contratos"] for i in itens[4:])}]
        topo = max([i["n"] for i in itens] + [1])
        linhas = "".join(f'<tr><td><div class="f"><i class="cresce" style="width:{100 * i["n"] / topo:.0f}%"></i><span>{e(i["nome"])}</span></div></td><td>{i["n"]}</td>'
                         f'<td class="{"sim" if i["contratos"] else "nao"}">{i["contratos"]}</td></tr>' for i in itens)
        return f'<div class="cx"><h3>{e(titulo)}</h3><table class="pq num"><tr><th>{e(sub)}</th><th>Leads</th><th>Contratos</th></tr>{linhas}</table></div>'
    return [visual.cab("Quem chega e quem assina", bloco.get("texto") or "A que horas os leads chegaram, de onde são e quantos assinaram."),
            f'<div class="cx"><h3 class="so">O que chama a atenção</h3>{_lista(bloco["achados"])}</div>' if bloco.get("achados") else "",
            '<div class="per2">' + "".join(quadro(*q) for q in quadros) + "</div>", _assuntos(x)]


def _assuntos(x: _Ctx) -> str:
    assuntos = sorted((g for g in x.d["ganchos"] if g["leads"] >= 10), key=lambda g: -(g["qualificacao_pct"] or 0))[:7]
    if len(assuntos) < 3:
        return ""
    topo = max([g["qualificacao_pct"] or 0 for g in assuntos] + [1])
    linhas = "".join(f'<tr><td>{e(g["nome"])}</td><td>{g["leads"]}</td><td>{g["contratos"]}</td><td><span class="bar"><i class="cresce" style="width:{100 * (g["qualificacao_pct"] or 0) / topo:.0f}%"></i></span>'
                     f'<span class="v">{pc(g["qualificacao_pct"])}</span></td></tr>' for g in assuntos)
    return ('<div class="cx"><h3>Que assunto traz gente com o caso</h3><p class="sub">Assuntos com 10 leads ou mais, do que mais traz lead qualificado ao que menos traz</p>'
            f'<table><tr><th>Assunto do anúncio</th><th>Leads</th><th>Contratos</th><th>Qualificados</th></tr>{linhas}</table></div>')


def _fortes(x: _Ctx) -> list[str]:
    itens = x.a["pontos_fortes"] or [{"titulo": "Ainda é cedo para apontar um destaque", "texto": "Com mais leads, a comparação fica segura."}]
    return [visual.cab(f"Pontos fortes {x.quando}", "O que já funciona e vale manter."),
            f'<div class="pf{" dois" if len(itens) > 1 else ""}">' + "".join(f'<div>{visual.OK}<span><b>{e(p["titulo"])}</b><p>{e(p["texto"])}</p></span></div>' for p in itens) + "</div>"]


def _inlead(x: _Ctx) -> list[str]:
    """Página só de quem usa o quiz da Inlead: o caminho desses leads, os anúncios que os trouxeram e o que fazer."""
    q = x.d.get("inlead")
    if not q:
        return []
    t, n, d = q["total"], q["total"]["leads"], x.t
    quadros = "".join(f'<div{" class=alvo" if nome == "Contratos" else ""}><small>{nome}</small><b>{v}</b><em>{nota}</em><i><u class="cresce" style="width:{100 * v / n:.1f}%"></u></i></div>'
                      for nome, v, nota in (("Responderam", n, "o quiz"), ("Conversaram", t["conversaram"], f"{pc(pct(t['conversaram'], n))} no WhatsApp"),
                                            ("Qualificados", t["qualificados"], f"{pc(pct(t['qualificados'], n))} dos leads"), ("Contratos", t["contratos"], f"{pc(pct(t['contratos'], n))} dos leads")))
    lado = ""
    if n >= calculo.MIN_VOLUME and d["leads"] >= MIN_CONDENAR:          # com pouco lead de um dos lados a comparação engana
        pares = [("Viram qualificado", pct(t["qualificados"], n) or 0, pct(d["qualificados"], d["leads"]) or 0), ("Viram contrato", pct(t["contratos"], n) or 0, pct(d["contratos"], d["leads"]) or 0)]
        topo = max([v for _, a, b in pares for v in (a, b)] + [1])
        lado = (f'<div class="cx"><h3>Inlead e anúncio direto no WhatsApp</h3><p class="sub">De cada 100 leads. São {n} do Inlead e {d["leads"]} do anúncio direto</p><div class="lado num">' + "".join(
            f'<div><h4>{nome}</h4>' + "".join(f'<p{" class=q" if quem == "Inlead" else ""}><span>{quem}</span><i><u class="cresce" style="width:{100 * v / topo:.1f}%"></u></i><b>{pc(v)}</b></p>'
                                              for quem, v in (("Inlead", a), ("Direto", b))) + "</div>" for nome, a, b in pares) + "</div></div>")

    def tabela(titulo: str, sub: str, coluna: str, itens: list[dict[str, Any]], cabem: int) -> str:
        if len(itens) > cabem:
            resto = itens[cabem - 1:]
            itens = itens[:cabem - 1] + [{"nome": f"Outros {len(resto)}", **{k: sum(i[k] for i in resto) for k in ("leads", "conversaram", "qualificados", "contratos")}}]
        linhas = "".join(f'<tr><td>{e(curto(i["nome"], 52))}</td><td>{i["leads"]}</td><td>{i["conversaram"]}</td><td>{i["qualificados"]}</td><td>{i["contratos"]}</td></tr>' for i in itens)
        return (f'<div class="cx tabela"><h3>{titulo}</h3>{f'<p class="sub">{sub}</p>' if sub else ""}<table><tr><th>{coluna}</th><th>Leads</th><th>Conversaram</th><th>Qualificados</th><th>Contratos</th></tr>{linhas}</table></div>')
    tem_posicao = sum(p["leads"] for p in q["posicoes"]) >= n / 2
    fazer = []
    if parados := n - t["conversaram"]:
        fazer.append(f"{plural(parados, 'pessoa respondeu', 'pessoas responderam')} o quiz e não {'conversou' if parados == 1 else 'conversaram'} no WhatsApp. {'Ela já disse' if parados == 1 else 'Elas já disseram'} que "
                     f"{'tem' if parados == 1 else 'têm'} interesse: vale uma ligação da equipe.")
    if n >= calculo.MIN_VOLUME and d["leads"] >= MIN_CONDENAR and abs((t["qualificacao_pct"] or 0) - (d["qualificacao_pct"] or 0)) >= 5:
        melhor = (t["qualificacao_pct"] or 0) > (d["qualificacao_pct"] or 0)
        fazer.append(f"O quiz traz {'mais' if melhor else 'menos'} lead qualificado que o anúncio direto. "        # os números estão no quadro da comparação
                     + ("Comparar o custo por lead dos dois; se compensar, passar mais verba para o quiz." if melhor else "Verificar as perguntas do quiz e o público da campanha dele."))
    nomeados = [a for a in q["anuncios"] if a["qualificados"] and a["nome"] != "Sem identificação"]
    if len(q["anuncios"]) > 1 and nomeados:
        b = max(nomeados, key=lambda a: (a["contratos"], a["qualificados"], -a["leads"]))
        fazer.append(f"Analisar primeiro “{curto(b['nome'], 44)}”: {plural(b['qualificados'], 'qualificado', 'qualificados')}" + (f" e {plural(b['contratos'], 'contrato', 'contratos')}" if b["contratos"] else "") + f" em {plural(b['leads'], 'lead', 'leads')}.")
    if q["so_numero"] >= 3:
        fazer.append(f"{q['so_numero']} leads chegaram só com o número do anúncio. No link do quiz, trocar {{{{ad.id}}}} por {{{{ad.name}}}} e {{{{campaign.id}}}} por {{{{campaign.name}}}} para o relatório mostrar o nome.")
    return [f'<div class="cab quizcab">{visual.inlead()}<div><h2>Leads do Inlead</h2><p class="lead">Quem respondeu o quiz {x.nesta} antes de ir para o WhatsApp. Conta à parte dos leads de anúncio das outras páginas.</p></div></div>',
            f'<div class="qk num">{quadros}</div>', lado,
            f'<div class="cx"><h3 class="so">O que fazer no Inlead</h3>{_lista(fazer)}</div>' if fazer else "",
            tabela("Quais anúncios trouxeram", "" if tem_posicao else "Pelo nome que vem no link do quiz", "Anúncio", q["anuncios"], 4 if tem_posicao else 9),
            tabela("Onde a pessoa viu", "", "Posição", q["posicoes"], 3) if tem_posicao else ""]


def _como_lemos(x: _Ctx) -> list[str]:
    todos = x.d["todos"]
    de_fora = _juntar([f"{todos['quiz']} do Inlead" if todos["quiz"] else "", f"{todos['sem_anuncio']} sem anúncio identificado" if todos["sem_anuncio"] else ""])
    defs = (("Leads de anúncio", f"Quem chegou nestes dias com o anúncio identificado. Ao todo chegaram {plural(todos['leads'], 'lead', 'leads')}" + (f": os outros são {de_fora}." if de_fora else ".")),
            ("Conversaram", "Quem voltou a escrever depois da primeira resposta."),
            ("Qualificados", "Quem passou pelas perguntas do caso e se qualificou para o benefício."),
            ("Contratos", f"Leads destes dias que já assinaram até {x.gerado:%d/%m às %Hh}. O número ainda pode subir."),
            ("Deu resultado", "Criativo que traz mais contrato ou lead qualificado do que os outros anúncios do escritório, olhando até 4 semanas."),
            *([("Texto e imagem", "Estes textos saíram do que está escrito no anúncio. O que aparece só na imagem ou é falado no vídeo ainda não foi lido.")] if x.a.get("por") == "regras" else []),
            ("Resultado", "Trabalho da equipe do escritório com a IA, sem separar um do outro."))
    blocos = [visual.cab("Como lemos estes números", "Tudo aqui sai das conversas e dos contratos reais do escritório. Nada foi estimado."),
              '<div class="cx"><dl class="def">' + "".join(f"<div><dt>{nome}</dt><dd>{texto}</dd></div>" for nome, texto in defs) + "</dl></div>"]
    if not x.d.get("investimento"):
        blocos.append(f'<div class="cx con">{visual.meta("O que falta para ficar completo")}<p class="sub">O investimento ainda não entra na conta. Com um acesso de leitura à conta de anúncios, ou com a '
                      "planilha da semana, o próximo relatório mostra também o custo por contrato e por lead qualificado, o alcance, os cliques, o nome das campanhas e o público.</p></div>")
    return blocos


def _ajustes(x: _Ctx) -> list[str]:
    return [visual.cab("Ajustes necessários", "Em ordem de importância. Cada um vem de um número deste relatório."),
            *(visual.ajuste(i, j) for i, j in enumerate(x.a["ajustes"], 1))]


def desenhar(d: dict[str, Any], a: dict[str, Any], imagens: dict[str, dict[str, Any]] | None = None, animar: bool = False) -> str:
    """`imagens`: id do anúncio -> o que criativos.imagens devolve. HTML inteiro, sem nada de fora."""
    if not d["total"]["leads"]:
        raise ValueError("Nenhum lead com anúncio identificado neste período.")
    x = _Ctx(d, a, imagens or {})
    folhas = visual.Folhas(d["escritorio"], x.periodo, TITULO, marca_direita=visual.meta(), rodape_capa="Meta, Facebook e Instagram são marcas da Meta Platforms, Inc.")
    folhas.capa(_capa(x))
    folhas.pagina(*_combinado(x))
    folhas.pagina(*_caminho(x), aperta=0.86)
    folhas.pagina(*_inlead(x), aperta=0.8, sozinha=True, classe="quizpg")
    for blocos in (*_criativos(x), _todos(x), _motivos(x)):
        folhas.pagina(*blocos)
    folhas.pagina(*_publico(x), aperta=0.86)
    folhas.pagina(*_fortes(x), aperta=0.86)
    folhas.pagina(*_como_lemos(x), aperta=0.86)
    folhas.pagina(*_ajustes(x), aperta=0.86, sozinha=True)
    return folhas.html(CSS, animar)
