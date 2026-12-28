// A página do PDF da conversa. Só desenha o que vem em dados.json (app/exportar_conversa/pdf.py): o que as pessoas
// escreveram chega como dado, nunca como marcação.
#let d = json("dados.json")

#let verde = rgb("#00852A")
#let menta = rgb("#E6F5EB")
#let cinza = rgb("#F1F4F2")
#let papel = rgb("#F8FAF9")
#let linha-cor = rgb("#DCE5DF")
#let tinta = rgb("#0C1811")
#let tinta2 = rgb("#3D4B43")
#let tinta3 = rgb("#5F6E65")
#let azul = rgb("#2457C5")
#let ruim = rgb("#BF3520")
#let emoji = "Noto Color Emoji"
// O que a Inter não desenha sai nestas, que vêm no Typst. Escritas aqui: sozinho ele nem sempre acha a certa.
#let reservas = ("DejaVu Sans Mono", "New Computer Modern", "New Computer Modern Math", "Libertinus Serif")

// ------------------------------------------------------------------------------------------------ texto
#let trecho(r) = {
  let x = if "e" in r { text(font: (emoji, "Inter", ..reservas), r.t) } else if "m" in r {
    text(font: ("DejaVu Sans Mono", "Inter", emoji, ..reservas), size: 0.88em, r.t) } else { text(r.t) }
  if "b" in r { x = text(weight: "bold", x) }
  if "i" in r { x = text(style: "italic", x) }
  if "s" in r { x = strike(x) }
  if "l" in r { x = link(r.l, text(fill: azul, x)) }
  x
}
#let trechos(rs) = for r in rs { trecho(r) }

#set document(title: d.titulo, author: d.escritorio, date: datetime(..d.data))
#set page(
  paper: "a4",
  margin: (x: 12mm, top: 15mm, bottom: 17mm),
  // Página que começa no meio de um dia repete o dia no alto.
  header-ascent: 3mm,
  // Sem .filter() aqui: o Typst guarda o resultado de cada chamada, por página, e a memória dobrava numa conversa longa.
  header: context {
    let antes = query(selector(heading.where(level: 2)).before(here()))
    if antes.len() > 0 {
      let depois = query(selector(heading.where(level: 2)).after(here()))
      let lugar = if depois.len() > 0 { depois.first().location() }
      if lugar == none or lugar.page() != here().page() or lugar.position().y > 25mm {
        align(center, text(8.5pt, fill: tinta3, antes.last().body + " (continuação)"))
      }
    }
  },
  footer-descent: 6mm,
  footer: context {
    set text(8pt, fill: tinta3)
    line(length: 100%, stroke: 0.5pt + linha-cor)
    v(6pt, weak: true)
    grid(columns: (1fr, auto), column-gutter: 12pt, trechos(d.rodape),
      [Página #(here().page() + d.primeira - 1) de #if d.paginas > 0 { d.paginas } else { counter(page).final().first() }])
  },
)
#set text(font: ("Inter", emoji, ..reservas), size: 11pt, fill: tinta, lang: "pt", region: "br", hyphenate: false)
#set par(leading: 0.58em, spacing: 0.58em, justify: false)
#show link: set text(fill: azul)

// ------------------------------------------------------------------------------------------------ ícones
#let desenho(caminho, cor: "#00852A", lado: 12pt) = pdf.artifact(box(baseline: 2pt, image(bytes(
  "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='" + cor
    + "' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>" + caminho + "</svg>"), format: "svg", width: lado)))
#let icones = (
  audio: "<rect x='9' y='2' width='6' height='12' rx='3'/><path d='M5 11a7 7 0 0 0 14 0M12 18v4'/>",
  video: "<rect x='2' y='5' width='14' height='14' rx='2.5'/><path d='m16 10 6-3.5v11L16 14'/>",
  documento: "<path d='M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z'/><path d='M14 3v6h6M8 13h8M8 17h5'/>",
  imagem: "<rect x='3' y='4' width='18' height='16' rx='2.5'/><circle cx='8.5' cy='9.5' r='1.5'/><path d='m21 16-5-5L5 20'/>",
  figurinha: "<path d='M20 13V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h7z'/><path d='M13 20v-5a2 2 0 0 1 2-2h5M9 9h.01M15 9h.01'/>",
  localizacao: "<path d='M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 0 1 16 0z'/><circle cx='12' cy='10' r='3'/>",
  contato: "<circle cx='12' cy='8' r='4'/><path d='M4 21c0-4 3.6-7 8-7s8 3 8 7'/>",
  apagada: "<circle cx='12' cy='12' r='9'/><path d='m5.6 5.6 12.8 12.8'/>",
  outro: "<circle cx='12' cy='12' r='9'/><path d='M12 8v4M12 16h.01'/>",
)
#let verdes = icones.pairs().map(((nome, caminho)) => (nome, desenho(caminho))).to-dict()
#let cinzas = icones.pairs().map(((nome, caminho)) => (nome, desenho(caminho, cor: "#5F6E65"))).to-dict()

// ----------------------------------------------------------------------------------------------- balões
#let relogio(quando) = box(text(8.5pt, fill: tinta3, quando))

// Os blocos do texto; a hora vai no fim da última linha.
#let blocos(bs, quando) = for (n, b) in bs.enumerate() {
  let ultimo = n == bs.len() - 1
  if n > 0 { v(if b.v == 1 { 13pt } else { 5.8pt }, weak: true) }
  if b.k == "p" {
    par({
      for (i, l) in b.ls.enumerate() { if i > 0 { linebreak() }; trechos(l) }
      if ultimo and quando != "" { h(7pt); relogio(quando) }
    })
  } else if b.k == "li" {
    grid(columns: (auto, auto), column-gutter: 5pt, text(fill: tinta2, number-width: "tabular", b.m), {
      trechos(b.r)
      if ultimo and quando != "" { h(7pt); relogio(quando) }
    })
  } else {
    block(stroke: (left: 1.5pt + rgb("#B4C4BA")), inset: (left: 6pt, y: 1pt), text(fill: tinta2, {
      for (i, l) in b.ls.enumerate() { if i > 0 { linebreak() }; trechos(l) }
    }))
    if ultimo and quando != "" { relogio(quando) }
  }
}

#let cartao(c, direita) = block(breakable: false, below: 0pt, fill: if c.fundo { white } else { none },
  radius: 5pt, stroke: if c.fundo { 0.5pt + linha-cor } else { none }, inset: if c.fundo { (x: 7pt, y: 6pt) } else { 0pt },
  grid(columns: (auto, auto), column-gutter: 6pt, align: (top, top),
    if direita { verdes.at(c.ic) } else { cinzas.at(c.ic) },
    {
      text(weight: "medium", trechos(c.t))
      if c.s != "" { if c.fundo { linebreak() } else { text(fill: tinta3, " · ") }; text(9pt, fill: tinta3, c.s) }
      if c.l != "" { linebreak(); link(c.l, text(9.5pt, c.lt)) }
    }))

#let foto(f) = {
  let quadro = box(clip: true, radius: 5pt, image(f.img + ".svg", width: f.w * 1pt, height: f.h * 1pt, alt: f.alt))
  if f.l != "" { link(f.l, quadro) } else { quadro }           // tocar na foto abre a original
}

#let balao(m, direita) = {
  let fim = if m.aviso == "" { m.h } else { "" }          // com aviso, a hora vai na linha dele
  let dentro = block(width: auto, breakable: m.l == 1, fill: if direita { menta } else { cinza }, radius: 7pt,
    stroke: if direita { none } else { 0.5pt + rgb("#B4C4BA") },     // na folha em preto e branco os dois fundos ficam iguais
    inset: (x: 9pt, y: 7pt), {
      set align(left)
      let partes = ()
      if "cita" in m {
        partes.push(block(breakable: false, fill: if direita { rgb("#D3ECDB") } else { rgb("#E3E9E5") }, radius: 4pt,
          stroke: (left: 2pt + verde), inset: (left: 7pt, right: 7pt, y: 4.5pt), {
            text(8.5pt, weight: "semibold", fill: verde, trechos(m.cita.q)); linebreak(); text(9pt, fill: tinta2, trechos(m.cita.t))
          }))
      }
      if m.fotos.len() > 0 {
        partes.push(grid(columns: calc.min(m.fotos.len(), 2), gutter: 4pt, ..m.fotos.map(foto)))
      }
      for c in m.cartoes { partes.push(cartao(c, direita)) }
      let no-texto = m.p.len() > 0
      if m.fala.len() > 0 { partes.push(blocos(m.fala, if no-texto { "" } else { fim })) }
      if no-texto { partes.push(if m.g == 1 { text(22pt, blocos(m.p, "")) } else { blocos(m.p, fim) }) }
      if m.pe.len() > 0 { partes.push(text(9pt, fill: tinta3, blocos(m.pe, ""))) }
      if m.r.len() > 0 { partes.push(box(fill: white, radius: 8pt, stroke: 0.5pt + linha-cor, inset: (x: 5pt, y: 3pt), text(9.5pt, trechos(m.r)))) }
      if m.h != "" and (m.aviso != "" or m.g == 1 or (not no-texto and m.fala.len() == 0)) {
        partes.push({
          if m.aviso != "" { text(8.5pt, weight: "medium", fill: ruim, m.aviso); h(6pt) }
          relogio(m.h)
        })
      }
      for (n, p) in partes.enumerate() { if n > 0 { v(6.5pt, weak: true) }; p }
    })
  block(width: 100%, breakable: m.l == 1,
    pad(left: if direita { 14% } else { 0% }, right: if direita { 0% } else { 14% }, align(if direita { right } else { left }, dentro)))
}

// As falas seguidas de uma pessoa. O nome é o cabeçalho da grade: quando a página vira no meio, ele aparece de novo.
#let grupo(g) = {
  let direita = g.d == 1
  block(above: 6pt, below: 0pt, grid(columns: 1fr, row-gutter: 3pt,
    grid.header(repeat: true, block(width: 100%, inset: (x: 2pt, top: 3pt, bottom: 1.5pt), align(if direita { right } else { left }, {
      text(9.5pt, weight: "semibold", fill: if direita { verde } else { tinta2 }, trechos(g.q))
      if g.ia == 1 { h(4pt); box(baseline: 1.2pt, fill: verde, radius: 2.5pt, inset: (x: 3.5pt, y: 2pt), text(7.5pt, weight: "bold", fill: white, "IA")) }
    }))),
    ..g.ms.map(m => balao(m, direita))))
}

// Cada dia é um título: vira o índice lateral do PDF numa conversa longa.
#show heading.where(level: 2): it => block(width: 100%, above: 14pt, below: 5pt, sticky: true, align(center,
  box(fill: papel, stroke: 0.5pt + linha-cor, radius: 20pt, inset: (x: 9pt, y: 4pt), text(9pt, weight: "medium", fill: tinta3, it.body))))
#show heading.where(level: 1): it => block(above: 0pt, below: 0pt, text(19pt, weight: "bold", fill: tinta, it.body))

// ------------------------------------------------------------------------------------------- cabeçalho
#if d.capa == 1 [
#grid(columns: (1fr, auto), align: (left + horizon, right + horizon), column-gutter: 14pt,
  if "logo" in d { grid(columns: (auto, 1fr), column-gutter: 9pt, align: horizon,
      image(d.logo.img + ".svg", width: d.logo.w * 1pt, height: d.logo.h * 1pt, alt: d.escritorio),
      text(10.5pt, weight: "semibold", fill: tinta2, trechos(d.escritorio_r))) }
  else { text(11pt, weight: "semibold", fill: verde, trechos(d.escritorio_r)) },
  text(9pt, fill: tinta3, d.canal))
#v(8pt, weak: true)
#line(length: 100%, stroke: 0.6pt + linha-cor)
#v(14pt, weak: true)
#heading(level: 1, trechos(d.titulo_r))
#if d.fone != "" { v(9pt, weak: true); text(10pt, fill: tinta3, d.fone) }
#v(13pt, weak: true)
#block(width: 100%, fill: papel, stroke: 0.5pt + linha-cor, radius: 7pt, inset: (x: 11pt, y: 9pt),
  grid(columns: d.ficha.map(c => c.at(2) * 1fr), column-gutter: 12pt,
    ..d.ficha.map(c => { text(8.5pt, fill: tinta3, c.at(0)); linebreak(); text(9.5pt, weight: "semibold", c.at(1)) })))
#v(8pt, weak: true)
#text(8.5pt, fill: tinta3, d.notas)
#for a in d.avisos { v(6pt, weak: true); text(10pt, weight: "semibold", fill: ruim, a) }
]

#for m in d.itens { if m.k == "dia" { heading(level: 2, m.t) } else { grupo(m) } }
#if d.itens.len() == 0 { v(20pt); align(center, text(fill: tinta3, "Nenhuma mensagem no período.")) }
// Onde uma parte acaba antes do fim da folha, o branco não pode parecer o fim da conversa.
#if d.continua == 1 { context if here().position().y < 262mm {
  v(18pt); align(center, text(9pt, fill: tinta3, "A conversa continua na próxima página.")) } }
