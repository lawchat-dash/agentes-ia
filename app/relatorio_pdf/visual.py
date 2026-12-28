"""O visual comum dos relatórios em PDF (dono aprovou em 27/12): páginas A4, capa escura, cartões brancos, Inter.

O mesmo HTML serve para a prévia no painel, com animação de entrada, e para o PDF, que sai parado. Tudo vai embutido (fonte,
marcas e imagens): a página não busca nada na internet. Cada página tem 794 x 1123 px e o script do fim arruma o que passa do
rodapé: bloco que não cabe vai inteiro para a página seguinte, com o título repetido; partes curtas seguidas dividem a mesma
página; e só depois o texto encolhe um pouco (até 86%). Se ainda assim não couber, a página fica marcada com data-passou, que a
conferência lê.

Uso:  r = Folhas("Escritório", "19/12 a 25/12/2026", "Relatório de tráfego pago", marca_direita=meta())
      r.capa(miolo); r.pagina(cab("Título", "Uma linha."), bloco1, bloco2); r.html(css_extra)
"""

from __future__ import annotations

import base64
import re
from functools import lru_cache
from html import escape as e
from pathlib import Path

_PASTA = Path(__file__).resolve().parent.parent / "recursos" / "relatorio_pdf"
OK = '<svg viewBox="0 0 28 28" aria-hidden="true"><circle cx="14" cy="14" r="14" fill="#E6F5EB"/><path d="M8.5 14.4l3.7 3.7 7.4-8" fill="none" stroke="#00852A" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'

CSS = """
@page { size: 794px 1123px; margin: 0 }
* { box-sizing: border-box; margin: 0; padding: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact }
:root { --verde:#00A63A; --verde-esc:#0B5E27; --menta:#E6F5EB; --azul:#0064E0; --azul-claro:#E8F1FD; --azul-esc:#0A4BA3; --noite:#06130C;
  --tinta:#0C1811; --tinta2:#3D4B43; --tinta3:#5F6E65; --linha:#E2E9E4; --linha2:#CBD8CF; --fundo:#F3F6F4; --alerta:#A85B06; --alerta-claro:#FBF1E3;
  --g-assinou:#0A9A3C; --g-andamento:#0064E0; --g-sumiu:#D9780F; --g-fora:#8A5CC9 }
html { background:#DDE4DF }
body { font-family:Inter,"Segoe UI",sans-serif; color:var(--tinta); font-size:15px; line-height:1.45; -webkit-font-smoothing:antialiased }
.pg { width:794px; height:1123px; background:var(--fundo); position:relative; overflow:hidden; padding:52px 54px 60px; break-after:page; display:flex; flex-direction:column }
.pg:last-of-type { break-after:auto }
.topo { display:flex; justify-content:space-between; align-items:center; font-size:13px; color:var(--tinta3); margin-bottom:26px; flex:none }
.corpo { flex:1 1 0; min-height:0; display:flex; flex-direction:column } .miolo { flex:none }
.marca { display:inline-flex; align-items:center; gap:8px; font-weight:700; font-size:16px; letter-spacing:-.02em; color:var(--tinta) }
.marca img { height:24px } .marca .ic { width:26px; height:26px } .meta .ic { color:#0081FB }
.pe { position:absolute; left:54px; right:54px; bottom:26px; display:flex; justify-content:space-between; font-size:12px; color:var(--tinta3) }
h2 { font-size:32px; line-height:1.12; letter-spacing:-.035em; font-weight:750; text-wrap:balance }
.cont .lead { display:none } .cont { margin-bottom:22px } .miolo > * ~ .cab { margin-top:32px } .lead { font-size:16.5px; color:var(--tinta2); margin:10px 0 24px; max-width:640px; text-wrap:pretty }
.miolo > .cx { margin-bottom:16px } .cx { background:#fff; border:1px solid var(--linha); border-radius:18px; padding:22px 24px }
.cx h3 { font-size:17px; letter-spacing:-.02em; margin-bottom:2px } .cx .sub { font-size:13.5px; color:var(--tinta3); margin-bottom:16px }
.g2 { display:grid; grid-template-columns:1fr 1fr; gap:16px } .g3 { display:grid; grid-template-columns:repeat(3,1fr); gap:14px } .mb { margin-bottom:16px }
.num { font-variant-numeric:tabular-nums } .nota { font-size:14px; color:var(--tinta2) }
/* capa */
.capa { background:radial-gradient(760px 520px at 105% -8%, #0a4fb4 0, transparent 62%), radial-gradient(700px 620px at -18% 62%, #0b7a34 0, transparent 60%), var(--noite); color:#fff; padding-top:46px }
.capa .marca { color:#fff; font-size:19px } .capa .marca img { height:30px } .capa .marca .ic { width:32px; height:32px; color:#4DA3FF }
.capa .topo { margin-bottom:44px } .capa .pe { color:#A9BBB0 }
.capa .cli { font-size:19px; font-weight:600; color:#A7E3B4 }
.capa h1 { font-size:58px; line-height:1.0; letter-spacing:-.05em; font-weight:780; margin:12px 0 14px }
.capa .per { font-size:18px; color:#D3DED7 }
.capa .kp { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:32px 0 20px }
.capa .kp div { background:rgba(255,255,255,.09); border:1px solid rgba(255,255,255,.16); border-radius:16px; padding:16px 16px 15px }
.capa .kp small { font-size:13.5px; color:#D3DED7; display:block } .capa .kp b { font-size:40px; letter-spacing:-.04em; line-height:1.15; display:block; font-weight:720 }
.capa .kp em { font-style:normal; font-size:12.5px; color:#A9BBB0; display:block; line-height:1.3 }
.res { background:#fff; color:var(--tinta); border-radius:22px; padding:26px 28px; display:grid; gap:17px }
.res div { display:grid; grid-template-columns:132px 1fr; gap:16px; align-items:baseline } .res dt { font-weight:700; font-size:15px } .res dd { font-size:16px; color:var(--tinta2); line-height:1.42 }
.res dd b { color:var(--tinta) }
/* selos e tabelas */
.selo { display:inline-flex; align-items:center; gap:6px; font-size:13px; font-weight:650; padding:3px 10px; border-radius:99px; background:#EDF1EE; color:var(--tinta2); white-space:nowrap }
.selo.bom { background:var(--menta); color:var(--verde-esc) } .selo.ruim { background:var(--alerta-claro); color:var(--alerta) } .selo.azul { background:var(--azul-claro); color:var(--azul-esc) }
table { width:100%; border-collapse:collapse; font-size:14px } th { font-size:12.5px; font-weight:600; color:var(--tinta3); text-align:right; padding:0 0 9px 10px; vertical-align:bottom }
td { padding:7.5px 0 7.5px 10px; border-top:1px solid var(--linha); text-align:right; font-variant-numeric:tabular-nums } th:first-child, td:first-child { text-align:left; padding-left:0 } td:first-child { font-weight:550; line-height:1.3; font-variant-numeric:normal }
td .selo { font-size:12px; padding:2px 8px } .bar { display:inline-block; vertical-align:middle; width:120px; height:12px; text-align:left; margin-right:10px } .bar i { display:block; height:12px; background:var(--verde); border-radius:0 4px 4px 0 } .v { display:inline-block; width:44px }
.tot td { font-weight:700; border-top:2px solid var(--linha2) }
/* pontos fortes e ajustes */
.pf { display:grid; gap:11px; margin-bottom:16px } .pf > div { display:grid; grid-template-columns:30px 1fr; gap:14px; background:#fff; border:1px solid var(--linha); border-radius:16px; padding:15px 20px }
.pf.dois { grid-template-columns:1fr 1fr } .pf.dois > div:last-child:nth-child(odd) { grid-column:1/-1 }
.pf svg { width:28px; height:28px; margin-top:1px } .pf b { font-size:16.5px; letter-spacing:-.02em; display:block; line-height:1.3 } .pf p { font-size:14.5px; color:var(--tinta2) }
.aj { display:grid; grid-template-columns:36px 1fr 176px; gap:14px; background:#fff; border:1px solid var(--linha); border-radius:16px; padding:15px 18px 14px 16px; margin-bottom:12px } .aj:last-child { margin-bottom:0 }
.aj .n { width:34px; height:34px; border-radius:11px; background:var(--noite); color:#fff; display:grid; place-items:center; font-weight:700; font-size:16px } .aj .t { font-size:17.5px; font-weight:700; letter-spacing:-.02em; line-height:1.25; display:block; margin:1px 0 5px }
.aj p { font-size:14px; color:var(--tinta2); line-height:1.42 } .aj p + p { color:var(--tinta); margin-top:4px }
.aj aside { border-left:1px solid var(--linha); padding-left:15px; font-size:13px; line-height:1.4; color:var(--tinta3) } .aj aside b { display:block; font-size:13.5px; font-weight:650; color:var(--tinta) } .aj aside b + span { display:block } .aj aside b.m { margin-top:8px }
.aj.um { background:var(--noite) radial-gradient(420px 260px at 100% 0,#0b7a34,transparent 70%); border:0; color:#fff; padding-top:19px; padding-bottom:18px } .aj.um .n { background:#fff; color:var(--noite) } .aj.um .t { font-size:20px } .aj.um p { color:#D3DED7; font-size:14.5px } .aj.um p + p { color:#fff }
.aj.um aside { border-color:rgba(255,255,255,.22); color:#D3DED7 } .aj.um aside b { color:#fff }
.def { display:grid; gap:11px } .def div { display:grid; grid-template-columns:142px 1fr; gap:14px; font-size:14.5px } .def dt { font-weight:650 } .def dd { color:var(--tinta2) }
.con { background:var(--noite); color:#fff; border:0; background-image:radial-gradient(420px 260px at 100% 0, #0a4fb4, transparent 70%) } .con .sub { color:#C4D2C9 }
@media screen { .pg { margin:24px auto; border-radius:14px; box-shadow:0 18px 50px -20px rgba(6,19,12,.35) } }
@media screen and (prefers-reduced-motion:no-preference) {
  .espera .miolo > * { opacity:0 } .anima .miolo > * { animation:entra .6s cubic-bezier(.2,.8,.2,1) both } .anima .cresce { animation:cresce .9s .25s cubic-bezier(.2,.8,.2,1) both; transform-origin:left } .anima .sobe { animation:sobe .8s .25s cubic-bezier(.2,.8,.2,1) both; transform-origin:bottom }
  .anima .capa { background-size:130% 130%; animation:luz 14s ease-in-out infinite alternate }
  @keyframes entra { from { opacity:0; transform:translateY(14px) } } @keyframes cresce { from { transform:scaleX(0) } } @keyframes sobe { from { transform:scaleY(0) } } @keyframes luz { to { background-position:100% 60% } }
}
"""

# Passa para a página seguinte o bloco que não coube, encolhe a que ainda passou do rodapé, numera e, na prévia, liga a
# animação de cada página quando ela aparece. data-aperta: até quanto a página pode encolher antes de ser dividida.
_JS = """
(function(){
  function divide(p){
    var c=p.querySelector('.corpo'), m=p.querySelector('.miolo'); if(!c||!m||!p.dataset.aperta) return;
    var b=[].slice.call(m.children), topo=m.getBoundingClientRect().top, limite=c.clientHeight/p.dataset.aperta;
    function cab(x){ return x.classList.contains('cab') }
    var i=cab(b[0])?2:1;
    while(i<b.length && b[i].getBoundingClientRect().bottom-topo<=limite) i++;
    if(i>=b.length) return;
    if(cab(b[i-1])) i--;
    // o que sobrou é pouco: divide melhor as duas páginas, em vez de deixar a segunda quase vazia
    function fim(x){ return x.getBoundingClientRect().bottom-topo }
    var ult=fim(b[b.length-1]), alt=cab(b[0])?fim(b[0]):0;
    while(i>2 && !cab(b[i]) && !cab(b[i-1]) && !cab(b[i-2]) && alt+ult-fim(b[i-2])<=fim(b[i-2])) i--;
    var q=p.cloneNode(true), n=q.querySelector('.miolo'), t=null; n.innerHTML='';
    if(!cab(b[i])){ for(var j=0;j<i;j++) if(cab(b[j])) t=b[j];
      if(t){ t=t.cloneNode(true); t.classList.add('cont'); var h=t.querySelector('h2'); if(h.textContent.indexOf('(continua')<0) h.textContent+=' (continuação)'; n.appendChild(t) } }
    b.slice(i).forEach(function(x){ n.appendChild(x) });
    p.parentNode.insertBefore(q,p.nextSibling); divide(q);
  }
  // duas partes curtas seguidas cabem na mesma página
  function junta(){
    var ps=[].slice.call(document.querySelectorAll('.pg'));
    for(var i=1;i<ps.length-1;i++){
      var p=ps[i], q=ps[i+1], a=p.querySelector('.miolo'), b=q.querySelector('.miolo');
      if(p.dataset.sozinha||q.dataset.sozinha||!a||!b||!a.lastElementChild||!b.lastElementChild) continue;
      function alto(m){ return m.lastElementChild.getBoundingClientRect().bottom-m.getBoundingClientRect().top }
      if(alto(a)+34+alto(b)>p.querySelector('.corpo').clientHeight/Math.max(p.dataset.aperta||1,q.dataset.aperta||1)) continue;
      while(b.firstElementChild) a.appendChild(b.firstElementChild);
      q.parentNode.removeChild(q); ps.splice(i+1,1); i--;
    }
  }
  function cabe(){
    [].slice.call(document.querySelectorAll('.pg')).forEach(divide); junta();
    document.querySelectorAll('.pe span:last-child').forEach(function(x,i){ x.textContent=i+1 });
    document.querySelectorAll('.pg').forEach(function(p){
    var c=p.querySelector('.corpo'), m=p.querySelector('.miolo'); if(!c||!m) return;
    var z=1; m.style.zoom=1;
    function alto(){ var u=m.lastElementChild; return u?u.getBoundingClientRect().bottom-m.getBoundingClientRect().top:0 }
    while(alto()>c.clientHeight+1 && z>0.861){ z-=0.02; m.style.zoom=z }
    if(z<1) p.dataset.zoom=z.toFixed(2);
    var sobra=Math.round(alto()-c.clientHeight); if(sobra>1) p.dataset.passou=sobra;
    p.dataset.livre=Math.max(0,-sobra);
  });
    // quem imprime lê o aviso no título do PDF e depois tira
    var passou=[].slice.call(document.querySelectorAll('.pg')).map(function(p,i){ return p.dataset.passou?i+1:0 }).filter(Boolean);
    if(passou.length) document.title+=' [não coube: '+passou.join(', ')+']';
    document.documentElement.dataset.pronto=1 }
  var pronto=document.fonts&&document.fonts.ready?document.fonts.ready:Promise.resolve();
  pronto.then(function(){ cabe();
    // na revisão a página recarrega a cada texto salvo: volta para onde a pessoa estava (#y=) e avisa a tela quando rola
    if(document.body.dataset.animar && window.parent!==window){
      var y=+(location.hash.match(/^#y=(\\d+)$/)||[])[1]; if(y) window.scrollTo(0,y);
      window.addEventListener('scroll',function(){ window.parent.postMessage({relatorioY:Math.round(window.scrollY)},'*') },{passive:true});
      requestAnimationFrame(function(){ requestAnimationFrame(function(){ window.parent.postMessage({relatorioPronto:1},'*') }) }); }
    if(!window.IntersectionObserver||!matchMedia('screen').matches||!document.body.dataset.animar) return;
    var o=new IntersectionObserver(function(xs){ xs.forEach(function(x){ if(x.isIntersecting){ x.target.classList.replace('espera','anima'); o.unobserve(x.target) } }) },{threshold:.05});
    document.querySelectorAll('.pg').forEach(function(p){ p.classList.add('espera'); o.observe(p) });
  });
})();
"""


@lru_cache
def _arquivo(nome: str) -> bytes:
    return (_PASTA / nome).read_bytes()


@lru_cache
def _fonte() -> str:
    dados = base64.b64encode(_arquivo("inter-latin.woff2")).decode()
    return f"@font-face{{font-family:Inter;font-style:normal;font-weight:100 900;src:url(data:font/woff2;base64,{dados}) format('woff2')}}"


@lru_cache
def svg(nome: str) -> str:
    """Ícone de uma cor (meta, facebook, instagram), que segue a cor do texto."""
    texto = re.sub(r"<title>.*?</title>", "", _arquivo(f"{nome}.svg").decode("utf-8"))
    return texto.replace("<svg ", '<svg class="ic" fill="currentColor" aria-hidden="true" ', 1)


@lru_cache
def lawchat() -> str:
    dados = base64.b64encode(_arquivo("lawchat-icone.svg")).decode()
    return f'<span class="marca"><img src="data:image/svg+xml;base64,{dados}" alt="">LawChat</span>'


@lru_cache
def inlead() -> str:
    """A marca do Inlead que o painel já usa. Vai dentro da página, para o texto sair na Inter."""
    return _arquivo("inlead.svg").decode("utf-8").strip().replace("<svg ", '<svg class="inmarca" aria-hidden="true" ', 1)


def meta(texto: str = "Meta Ads") -> str:
    return f'<span class="marca meta">{svg("meta")}{e(texto)}</span>'


def cab(titulo: str, texto: str = "") -> str:
    """Título de uma parte. Se ela passar para outra página, o título se repete com "(continuação)"."""
    return f'<div class="cab"><h2>{e(titulo)}</h2><p class="lead">{e(texto)}</p></div>'


def ajuste(numero: int, j: dict[str, str]) -> str:
    """Um ajuste necessário: o que fazer, por quê e como; ao lado, quem faz, até quando e como saber se deu certo. O primeiro
    vem em destaque: é o que mais aproxima do contrato."""
    return (f'<article class="aj{" um" if numero == 1 else ""}"><span class="n">{numero}</span><div><b class="t">{e(j["acao"])}</b><p>{e(j["porque"])}</p><p>{e(j["como"])}</p></div>'
            f'<aside><b>{e(j["quem"])}</b><span>{e(j["prazo"])}</span><b class="m">Como medir</b><span>{e(j["medir"])}</span></aside></article>')


class Folhas:
    """As páginas de um relatório, na ordem em que são acrescentadas."""

    def __init__(self, escritorio: str, periodo: str, titulo: str, marca_direita: str = "", rodape_capa: str = "") -> None:
        self.escritorio, self.periodo, self.titulo = escritorio, periodo, titulo
        self.marca_direita, self.rodape_capa = marca_direita, rodape_capa
        self._paginas: list[str] = []

    def _por(self, topo: str, miolo: str, rodape: str, classe: str, aperta: float | None = None, sozinha: bool = False) -> None:
        self._paginas.append(f'<section class="pg {classe}"{f" data-aperta={aperta}" if aperta else ""}{" data-sozinha=1" if sozinha else ""}><header class="topo">{topo}</header><div class="corpo"><div class="miolo">{miolo}</div></div>'
                             f'<footer class="pe"><span>{rodape}</span><span>{len(self._paginas) + 1}</span></footer></section>')

    def capa(self, miolo: str) -> None:
        self._por(f"{lawchat()}{self.marca_direita}", miolo, e(self.rodape_capa), "capa")

    def pagina(self, *blocos: str, aperta: float = 0.92, sozinha: bool = False, classe: str = "") -> None:
        """Uma parte do relatório. Cada bloco fica inteiro numa página; os que não couberem vão para a seguinte. Parte curta
        divide a página com a vizinha, menos a `sozinha`. Parte sem nenhum bloco não vira página."""
        if not any(blocos):
            return
        self._por(f"{lawchat()}<span>{e(self.escritorio)} · {self.periodo}</span>", "".join(blocos), e(self.titulo), classe, aperta, sozinha)

    def __len__(self) -> int:
        return len(self._paginas)

    def html(self, css: str = "", animar: bool = False) -> str:
        return ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=842">'
                f"<title>{e(self.titulo)} · {e(self.escritorio)}</title><style>{_fonte()}{CSS}{css}</style></head>"
                f"<body{' data-animar=1' if animar else ''}>{''.join(self._paginas)}<script>{_JS}</script></body></html>")
