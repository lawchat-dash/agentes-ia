// Relatório de atendimento. Só desenha o que vem em dados.json (app/gestao/atendimento_pdf.py, visao): nenhum texto e nenhuma
// conta são feitos aqui, e o que as pessoas escreveram chega como dado, nunca como marcação.
#let d = json("dados.json")

#let verde = rgb("#00A63A")
#let verde-esc = rgb("#0B5E27")
#let menta = rgb("#E6F5EB")
#let azul = rgb("#0064E0")
#let azul-claro = rgb("#E8F1FD")
#let noite = rgb("#06130C")
#let tinta = rgb("#0C1811")
#let tinta2 = rgb("#3D4B43")
#let tinta3 = rgb("#5F6E65")
#let linha-cor = rgb("#E2E9E4")
#let fundo = rgb("#F3F6F4")
#let alerta = rgb("#A85B06")
#let alerta-claro = rgb("#FBF1E3")
#let papel = rgb("#EFEAE2")
#let emoji = "Noto Color Emoji"
#let lateral = 40.5pt

#set document(title: d.titulo_pdf, author: "LawChat", date: none)
#set text(font: ("Inter", emoji), size: 10.5pt, fill: tinta2, lang: "pt", region: "br", hyphenate: false)
#set par(leading: 0.62em, spacing: 0.62em, justify: false)
// Os que a letra também tem, em preto: sem isto o coração e o sinal de atenção saem sem cor.
#show regex("[\u{203C}\u{2049}\u{2600}\u{2665}\u{26A0}\u{2764}\u{2B06}\u{25B6}\u{25C0}\u{24C2}]"): set text(font: emoji)

// ------------------------------------------------------------------------------------------------ peças
#let marca(cor) = pdf.artifact(box(baseline: 4.5pt, grid(columns: 2, column-gutter: 6pt, align: horizon,
  image("icone.svg", height: 17pt), text(12pt, weight: "bold", fill: cor, "LawChat"))))
#let cartao(corpo, ..mais) = block(width: 100%, breakable: false, fill: white, stroke: 0.75pt + linha-cor, radius: 13pt,
  inset: (x: 16pt, y: 14pt), above: 9pt, below: 9pt, ..mais, corpo)
#let forte(t, tam: 11pt) = text(tam, weight: "semibold", fill: tinta, t)
#let pequeno(t, cor: tinta3) = text(9pt, fill: cor, t)
#let pilula(t, cor: tinta2, sobre: rgb("#EDF1EE")) = box(fill: sobre, radius: 20pt, inset: (x: 7.5pt, y: 3.6pt), baseline: -0.7pt, text(8.2pt, weight: "semibold", fill: cor, t))
#let abrir(l, nome: "Abrir conversa") = if l != "" { link(l, text(8.6pt, weight: "medium", fill: azul, [#nome~↗])) }
#let traco(caminho, cor, lado: 11pt) = pdf.artifact(image(bytes("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='"
  + cor + "' stroke-width='2.6' stroke-linecap='round' stroke-linejoin='round'>" + caminho + "</svg>"), format: "svg", width: lado))
#let certo = box(width: 21pt, height: 21pt, radius: 50%, fill: menta, align(center + horizon, traco("<path d='m5 12.5 4.5 4.5L19 7.5'/>", "#00A63A")))
#let seta = traco("<path d='M5 12h14M13 6l6 6-6 6'/>", "#0B5E27", lado: 10pt)

#let secao(t, sub) = {
  heading(level: 1, t)
  if sub != "" { block(sticky: true, above: 0pt, below: 14pt, width: 94%, text(11.4pt, fill: tinta2, sub)) }
}
#show heading.where(level: 1): it => block(sticky: true, above: 27pt, below: 11pt, text(22pt, weight: "bold", fill: tinta, tracking: -0.35pt, it.body))
#show heading.where(level: 2): it => block(sticky: true, above: 21pt, below: 9pt, text(13pt, weight: "bold", fill: tinta, tracking: -0.1pt, it.body))

#let balao(b) = {
  let direita = b.autor != "lead"
  let cor = (lead: white, ia: rgb("#D9FDD3"), lembrete: rgb("#D9FDD3"), equipe: rgb("#CFE3FF"), automatica: rgb("#F1F1F1")).at(b.autor)
  block(width: 100%, above: 5.5pt, below: 0pt, breakable: false, pad(left: if direita { 17% } else { 0% }, right: if direita { 0% } else { 17% },
    align(if direita { right } else { left }, block(fill: cor, radius: 8pt, inset: (x: 9pt, y: 7pt), {
      set align(left)
      text(8.3pt, weight: "medium", fill: tinta3, b.quem)
      v(6.5pt, weak: true)
      if b.arquivo { text(9.4pt, style: "italic", fill: tinta2, b.texto) } else { text(9.6pt, fill: tinta, b.texto) }
    }))))
}
#let conversa(baloes) = block(width: 100%, breakable: false, fill: papel, radius: 10pt, inset: (x: 10pt, top: 4.5pt, bottom: 9pt), above: 10pt, below: 0pt,
  for b in baloes { balao(b) })
// Dois cartões por linha, da mesma altura.
#let aos-pares(itens, desenho, margem: (x: 13pt, y: 12pt)) = for par in itens.chunks(2) {
  layout(tam => {
    let largura = (tam.width - 9pt) / 2
    let corpos = par.map(desenho)
    let alto = calc.max(..corpos.map(c => measure(block(width: largura, inset: margem, c)).height))
    block(breakable: false, above: 4.5pt, below: 4.5pt, grid(columns: (largura,) * 2, column-gutter: 9pt, ..corpos.map(c =>
      block(width: 100%, height: alto, fill: white, stroke: 0.75pt + linha-cor, radius: 13pt, inset: margem, c))))
  })
}
// A linha entre um caso e outro. Some quando o cartão muda de página e o caso fica no alto.
#let divisa(recuo) = context if here().position().y > 92pt { place(top, dy: -recuo, line(length: 100%, stroke: 0.75pt + linha-cor)) }
// Quando o cartão muda de página, o nome do grupo volta no alto dele.
#let com-titulo(titulo, corpo) = {
  let inicio = state("inicio-do-grupo", 0)
  context inicio.update(here().page())
  grid(columns: 1fr, grid.header(repeat: true, context if here().page() != inicio.get() {
    block(above: 0pt, below: 0pt, inset: (top: 8pt, bottom: 2pt), pequeno([Continuação: #titulo]))
  }), corpo)
}
#let cabeca(x) = grid(columns: (1fr, auto), column-gutter: 10pt, align: (left + horizon, right + horizon),
  { forte(x.nome, tam: 10.3pt); pequeno([ #h(2pt) #x.quando]); if x.at("corrigido", default: false) { h(6pt); pilula("Já corrigido", cor: verde-esc, sobre: menta) } },
  abrir(x.link))
#let barra(largura, cor, sobre, alto: 11pt) = box(width: 100%, height: alto, radius: 3pt, fill: sobre, clip: true,
  place(left, rect(width: calc.max(largura, 0.012) * 100%, height: 100%, fill: cor, radius: 3pt)))

// ------------------------------------------------------------------------------------------------ capa
#let c = d.capa
#page(paper: "a4", margin: (x: lateral, top: 36pt, bottom: 34pt), fill: noite, header: none, background: pdf.artifact({
  place(top + right, rect(width: 100%, height: 46%, fill: gradient.radial(rgb("#0B4AA0"), rgb("#082C5C"), noite, center: (100%, 0%), radius: 62%, focal-radius: 0%)))
  place(bottom + left, rect(width: 100%, height: 54%, fill: gradient.radial(rgb("#0A5A28"), rgb("#083519"), noite, center: (0%, 42%), radius: 46%, focal-radius: 0%)))
}), footer: none)[
  #set text(fill: white)
  #marca(white)
  #v(26pt)
  #text(14.5pt, weight: "semibold", fill: rgb("#A7E3B4"), c.conta)
  #v(4pt)
  #text(43pt, weight: "bold", tracking: -1.2pt, par(leading: 0.3em)[Relatório de\ atendimento])
  #v(6pt)
  #text(13.5pt, fill: rgb("#D3DED7"), c.periodo)
  #v(16pt)
  #grid(columns: (1fr,) * c.kpis.len(), column-gutter: 8pt, ..c.kpis.map(k =>
    block(width: 100%, height: 80pt, radius: 12pt, fill: rgb("#FFFFFF17"), stroke: 0.75pt + rgb("#FFFFFF29"), inset: (x: 11pt, y: 13pt), {
      text(9pt, fill: rgb("#D3DED7"), k.nome)
      v(11pt, weak: true)
      text(if k.valor.len() > 5 { 23pt } else { 27pt }, weight: "bold", tracking: -0.6pt, k.valor)
      v(10.5pt, weak: true)
      text(8.6pt, fill: rgb("#B4C4BA"), k.pe)
    })))
  #v(5pt)
  #block(width: 100%, fill: white, radius: 16pt, inset: (x: 18pt, y: 19pt), for (i, r) in c.resumo.enumerate() {
    if i > 0 { v(15pt, weak: true) }
    grid(columns: (92pt, 1fr), column-gutter: 10pt, text(10.4pt, weight: "semibold", fill: tinta, r.nome), text(11pt, fill: tinta2, r.texto))
  })
  #if c.mesa.len() > 0 {
    v(15pt)
    text(12pt, weight: "semibold", "Para resolver primeiro")
    v(11pt, weak: true)
    grid(columns: (1fr,) * c.mesa.len(), column-gutter: 8pt, ..c.mesa.map(m =>
      block(width: 100%, height: 72pt, radius: 12pt, fill: rgb("#0E2A18"), stroke: 0.75pt + rgb("#1E4A2E"), inset: (x: 12pt, y: 13pt), {
        text(24pt, weight: "bold", fill: rgb("#7BE495"), tracking: -0.5pt, m.valor)
        v(10pt, weak: true)
        text(9.6pt, fill: rgb("#E6EFE9"), m.texto)
      })))
  }
  #v(15pt)
  #text(12pt, weight: "semibold", "Neste relatório")
  #v(11pt, weak: true)
  #context grid(columns: (1fr, 1fr), column-gutter: 26pt, row-gutter: 0pt, ..query(heading.where(level: 1)).map(h => link(h.location(),
    block(width: 100%, inset: (y: 5.6pt), stroke: (bottom: 0.5pt + rgb("#FFFFFF24")), grid(columns: (1fr, auto), column-gutter: 8pt,
      text(9.8pt, fill: rgb("#E6EFE9"), h.body), text(9.8pt, fill: rgb("#8FA396"), str(counter(page).at(h.location()).first())))))))
  #place(bottom, text(8pt, fill: rgb("#8FA396"), [Documento com dados de clientes do escritório. Uso interno.]))
]

// ------------------------------------------------------------------------------------------------ páginas de dentro
#set page(paper: "a4", fill: fundo, margin: (x: lateral, top: 74pt, bottom: 52pt), header-ascent: 21pt, footer-descent: 20pt,
  header: grid(columns: (auto, 1fr), align: (left + horizon, right + horizon), marca(tinta), text(8.8pt, fill: tinta3, [#d.conta · #d.periodo])),
  footer: context grid(columns: (1fr, auto), text(8.2pt, fill: tinta3, d.nome), text(8.2pt, fill: tinta3, counter(page).display())))
#counter(page).update(2)

// ------------------------------------------------------------------------------------------------ números
#let n = d.numeros
#secao(n.titulo, n.sub)
#cartao({
  forte("Do primeiro contato ao contrato")
  v(8pt, weak: true)
  pequeno(n.funil_sub)
  v(13pt, weak: true)
  grid(columns: (98pt, 1fr, 62pt), column-gutter: 10pt, row-gutter: 10pt, align: horizon,
    ..n.funil.map(f => (text(10pt, weight: "medium", fill: tinta, f.nome),
      barra(f.largura, if f.fim { verde } else { azul }, if f.fim { menta } else { azul-claro }),
      align(right, { text(11.5pt, weight: "bold", fill: tinta, f.n); h(4pt); pequeno(f.pct) }))).flatten())
})
#let colunas = n.dias.colunas
#cartao({
  forte("Leads por " + n.dias.por)
  v(8pt, weak: true)
  pequeno("Embaixo de cada " + n.dias.por + ", os contratos assinados")
  v(12pt, weak: true)
  let miudo = colunas.len() > 10
  grid(columns: (1fr,) * colunas.len(), column-gutter: if miudo { 3pt } else { 8pt }, align: center + bottom,
    ..colunas.map(x => { text(if miudo { 8pt } else { 9.6pt }, weight: "bold", fill: tinta, x.leads); v(4pt, weak: true)
      rect(width: if miudo { 70% } else { 26pt }, height: calc.max(x.altura * 74pt, 1.5pt), fill: azul, radius: (top: 3pt)) }))
  v(0pt, weak: true)
  line(length: 100%, stroke: 0.75pt + linha-cor)
  v(6pt, weak: true)
  grid(columns: (1fr,) * colunas.len(), column-gutter: if miudo { 3pt } else { 8pt }, row-gutter: 5pt, align: center,
    ..colunas.map(x => { set text(if miudo { 6.6pt } else { 8.6pt }, fill: tinta3); x.cima; linebreak(); x.baixo }),
    ..colunas.map(x => box(fill: if x.contratos == "0" { none } else { menta }, radius: 20pt, inset: (x: 7pt, y: 3.2pt),
      text(if miudo { 7.6pt } else { 9.4pt }, weight: "bold", fill: if x.contratos == "0" { tinta3 } else { verde-esc }, x.contratos))))
})
#if n.cartoes.len() > 0 {
  grid(columns: (1fr,) * n.cartoes.len(), column-gutter: 9pt, ..n.cartoes.map(k => cartao(above: 0pt, below: 0pt, height: 108pt, inset: (x: 14pt, y: 14pt), {
    text(20pt, weight: "bold", fill: tinta, tracking: -0.4pt, k.valor)
    v(10pt, weak: true)
    text(9.6pt, weight: "medium", fill: tinta, k.nome)
    v(8pt, weak: true)
    pequeno(k.texto)
  })))
}
#if n.antes != none {
  cartao({
    forte(n.antes.titulo)
    v(11pt, weak: true)
    grid(columns: (1fr,) * n.antes.itens.len(), column-gutter: 12pt, ..n.antes.itens.map(i => {
      pequeno(i.nome); v(5pt, weak: true)
      text(17pt, weight: "bold", fill: tinta, i.agora); h(5pt)
      if i.seta != "igual" { text(11pt, weight: "bold", fill: if i.seta == "sobe" { verde } else { alerta }, if i.seta == "sobe" { "↑" } else { "↓" }) }
      v(5pt, weak: true); pequeno(i.antes)
    }))
  })
}

// ------------------------------------------------------------------------------------------------ o que funcionou
#if d.bons.itens.len() + d.bons.casos.len() > 0 {
  secao("O que funcionou bem", "O que já dá resultado e vale manter.")
  aos-pares(d.bons.itens, b => grid(columns: (21pt, 1fr), column-gutter: 11pt, align: top, certo, {
    v(3pt); forte(b.titulo, tam: 10.6pt); v(7pt, weak: true); text(9.6pt, b.texto)
  }))
  if d.bons.casos.len() > 0 {
    heading(level: 2, d.bons.casos_titulo)
    for x in d.bons.casos {
      cartao(above: 7pt, below: 7pt, inset: (x: 14pt, y: 13pt), {
        pilula(x.tipo, cor: verde-esc, sobre: menta)
        v(9pt, weak: true)
        cabeca(x)
        v(7pt, weak: true)
        text(9.9pt, x.texto)
        conversa(x.baloes)
      })
    }
  }
}

// ------------------------------------------------------------------------------------------------ por que não fecharam
#if d.motivos != none {
  secao("Por que os leads qualificados ainda não fecharam", d.motivos.sub)
  cartao(grid(columns: (1.25fr, 1fr, 22pt), column-gutter: 10pt, row-gutter: 9pt, align: horizon,
    ..d.motivos.lista.map(m => (text(10pt, fill: tinta, m.nome), barra(m.largura, azul, azul-claro, alto: 9pt), align(right, text(11pt, weight: "bold", fill: tinta, m.n)))).flatten()))
}

// ------------------------------------------------------------------------------------------------ plano
#let passo(x, cor) = grid(columns: (22pt, 1fr), column-gutter: 11pt, align: top,
  box(width: 22pt, height: 22pt, radius: 6pt, fill: cor, align(center + horizon, text(10.2pt, weight: "bold", fill: white, str(x.n)))),
  { v(3.5pt); forte(x.titulo, tam: 10.6pt); v(7pt, weak: true); text(9.6pt, x.texto) })
#if d.plano.len() > 0 {
  secao(d.plano_titulo, "Em ordem de importância. Cada passo vem de um ponto deste relatório.")
  if d.plano.len() == 2 {
    let (a, b) = d.plano
    block(sticky: true, above: 2pt, below: 5pt, grid(columns: (1fr, 1fr), column-gutter: 9pt, ..(a, b).map(p => text(12pt, weight: "bold", fill: tinta, p.titulo))))
    let vazio = (n: 0, titulo: "", texto: "")
    let linhas = range(calc.max(a.itens.len(), b.itens.len())).map(i => (a.itens.at(i, default: vazio), b.itens.at(i, default: vazio)))
    for (x, y) in linhas {
      aos-pares(((x, noite), (y, verde)), ((passo-dado, cor)) => if passo-dado.n > 0 { passo(passo-dado, cor) })
    }
  } else {
    let p = d.plano.first()
    heading(level: 2, p.titulo)
    for x in p.itens { cartao(above: 7pt, below: 7pt, inset: (x: 14pt, y: 12pt), passo(x, if p.ia { verde } else { noite })) }
  }
}

// ------------------------------------------------------------------------------------------------ quem chamar
#if d.chamar.len() > 0 {
  secao("Leads para chamar agora", d.chamar_sub)
  aos-pares(d.chamar, x => {
    grid(columns: (1fr, auto), column-gutter: 8pt, align: (left + horizon, right + horizon), forte(x.nome, tam: 10.6pt), abrir(x.link, nome: "Abrir"))
    v(7pt, weak: true)
    pilula(x.etapa)
    if x.alta { h(4pt); pilula("Prioridade alta", cor: alerta, sobre: alerta-claro) }
    if x.ultima != "" { if x.alta { linebreak() } else { h(6pt) }; pequeno(x.ultima) }
    v(8pt, weak: true)
    text(9.3pt, x.motivo)
    if x.mensagem != "" { block(width: 100%, above: 7pt, below: 0pt, fill: rgb("#EAF9E8"), radius: 8pt, inset: (x: 8pt, y: 7pt), text(9.1pt, fill: tinta, x.mensagem)) }
  }, margem: (x: 12pt, y: 10pt))
}

// ------------------------------------------------------------------------------------------------ pontos
#let acao(t) = block(width: 100%, breakable: false, sticky: true, fill: menta, radius: 9pt, inset: (x: 12pt, y: 9pt), above: 9pt, below: 9pt,
  grid(columns: (10pt, 1fr), column-gutter: 8pt, align: (top, top), pad(top: 1pt, seta), text(10pt, fill: verde-esc, [*O que fazer:* #t])))
#let nomes(lista, mais) = {
  grid(columns: (1fr, 1fr), column-gutter: 14pt, row-gutter: 6.5pt, ..lista.map(x => {
    let nome = text(9.4pt, weight: "medium", fill: if x.link != "" { azul } else { tinta }, x.nome)
    if x.link != "" { link(x.link, nome) } else { nome }; pequeno([ #h(2pt) #x.quando])
  }))
  if mais != "" { v(6pt, weak: true); pequeno(mais) }
}
#for l in d.lados {
  secao(l.titulo, l.sub)
  if l.nada != "" { cartao(grid(columns: (21pt, 1fr), column-gutter: 12pt, align: horizon, certo, forte(l.nada))) }
  for g in l.grupos {
    heading(level: 2, { g.titulo; h(7pt); pilula(g.quantos) })
    block(sticky: true, above: 0pt, below: 9pt, text(10.3pt, g.explica))
    acao(g.fazer)
    cartao(above: 6pt, below: 6pt, inset: (x: 14pt, y: 13pt), {
      cabeca(g.exemplo)
      v(8pt, weak: true)
      text(9.9pt, g.exemplo.texto)
      if g.exemplo.baloes.len() > 0 { conversa(g.exemplo.baloes) }
      if g.exemplo.fazer != "" { v(8pt, weak: true); pequeno([*Neste caso:* #g.exemplo.fazer], cor: tinta2) }
    })
    if g.linhas.len() + g.curtas.len() > 0 {
      block(width: 100%, fill: white, stroke: 0.75pt + linha-cor, radius: 13pt, inset: (x: 14pt, y: 4pt), above: 6pt, below: 6pt, breakable: true, com-titulo(g.titulo, {
        for (i, x) in g.linhas.enumerate() {
          block(width: 100%, breakable: false, above: 0pt, below: 0pt, inset: (y: 8.5pt), {
            if i > 0 { divisa(8.5pt) }
            cabeca(x); v(7pt, weak: true); text(9.6pt, x.texto)
          })
        }
        if g.curtas.len() > 0 {
          block(width: 100%, breakable: g.curtas.len() > 12, above: 0pt, below: 0pt, inset: (y: 9pt), {
            if g.linhas.len() > 0 { divisa(9pt) }
            block(sticky: true, above: 0pt, below: 7pt, pequeno("Também nestas conversas"))
            nomes(g.curtas, g.mais)
          })
        }
      }))
    }
  }
  if l.outros.len() > 0 {
    if l.grupos.len() > 0 { heading(level: 2, "Também apareceu") }
    for g in l.outros {
      cartao(above: 6pt, below: 6pt, inset: (x: 14pt, y: 12pt), {
        forte(g.titulo, tam: 10.8pt); h(6pt); pilula(g.quantos)
        v(8pt, weak: true)
        text(9.6pt, g.explica)
        v(8pt, weak: true)
        text(9.6pt, fill: verde-esc, [*O que fazer:* #g.fazer])
        block(width: 100%, above: 10pt, below: 0pt, inset: (top: 9pt), stroke: (top: 0.75pt + linha-cor), {
          cabeca(g.exemplo)
          v(6.5pt, weak: true)
          text(9.4pt, g.exemplo.texto)
          if g.curtas.len() > 0 { v(9pt, weak: true); nomes(g.curtas, g.mais) }
        })
      })
    }
  }
}

// ------------------------------------------------------------------------------------------------ como lemos
#secao("Como lemos estes números", "Tudo aqui sai das conversas e dos contratos reais do escritório. Nada foi estimado.")
#cartao(inset: (x: 16pt, y: 15pt), grid(columns: (104pt, 1fr), column-gutter: 12pt, row-gutter: 10pt,
  ..d.como.map(x => (text(9.7pt, weight: "semibold", fill: tinta, x.nome), text(9.7pt, x.texto))).flatten()))
