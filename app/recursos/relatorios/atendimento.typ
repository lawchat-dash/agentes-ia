// Relatório de atendimento, no desenho da auditoria da LawChat. Só desenha o que vem em `dados`
// (app/gestao/atendimento_pdf.py, visao): nenhuma conta é feita aqui, e o que as pessoas escreveram chega como dado, nunca como marcação.
#let d = json(bytes(sys.inputs.dados))

#let tinta = rgb("#13263a")
#let texto = rgb("#44566a")
#let apagado = rgb("#6b7a88")
#let linha-cor = rgb("#e2ebe5")
#let verde = rgb("#2bb868")
#let verde-esc = rgb("#16804a")
#let verde-noite = rgb("#0b4a28")
#let menta = rgb("#e8f8ef")
#let azul = rgb("#1f5f80")
#let tons = (verde: (cor: verde-esc, barra: verde, claro: menta, borda: rgb("#bfe6cf")),
             amarelo: (cor: rgb("#8f6409"), barra: rgb("#e0a637"), claro: rgb("#fdf3dc"), borda: rgb("#f0dcae")),
             vermelho: (cor: rgb("#b8434c"), barra: rgb("#d9626a"), claro: rgb("#fdecee"), borda: rgb("#f3c9cd")))
#let cores-funil = (sdr: rgb("#c4eed7"), closer: rgb("#8bdcb0"), contratos: rgb("#4ecb8a"), assinatura: rgb("#1fae66"), assinado: rgb("#0c7d45"), outra: rgb("#cbd3da"), perda: rgb("#f3b9bc"))
// Degradês da marca: do claro para o cheio, sempre no mesmo sentido.
#let degrade(cor, angulo: 0deg) = gradient.linear(cor.lighten(38%), cor, angle: angulo)
#let verde-barra = gradient.linear(rgb("#8ce6b5"), rgb("#2fc078"), rgb("#0f9552"))
#let emoji = "Noto Color Emoji"
#let titulos = ("Poppins", "Inter", emoji)
#let lateral = 48pt

#set document(title: d.titulo_pdf, author: "LawChat", date: none)
#set text(font: ("Inter", emoji), size: 9.6pt, fill: texto, lang: "pt", region: "br", hyphenate: false)
#set par(leading: 0.62em, spacing: 0.62em, justify: false)
// Os que a letra também tem, em preto: sem isto o coração e o sinal de atenção saem sem cor.
#show regex("[\u{203C}\u{2049}\u{2600}\u{2665}\u{26A0}\u{2764}\u{2B06}\u{25B6}\u{25C0}\u{24C2}]"): set text(font: emoji)

// ------------------------------------------------------------------------------------------------ peças
#let destaque(t) = text(font: "Lora", style: "italic", weight: "regular", fill: verde, size: 1.06em, t)
#let titulo(t, tam: 13pt, peso: "regular", cor: tinta) = text(font: titulos, tam, weight: peso, fill: cor, t)
#let miudo(t, tam: 8.2pt, cor: apagado) = text(tam, fill: cor, t)
#let caixa-alta(t, cor: verde-esc, tam: 7pt) = text(tam, weight: "medium", fill: cor, tracking: 1.6pt, upper(t))
#let selo(t, tom, tam: 7.8pt) = box(fill: tons.at(tom).claro, radius: 20pt, inset: (x: 7.5pt, y: 3.4pt), baseline: -0.6pt, text(font: titulos, tam, weight: "medium", fill: tons.at(tom).cor, t))
#let cartao(corpo, borda: linha-cor, ..mais) = block(width: 100%, breakable: false, fill: white, stroke: 0.75pt + borda, radius: 14pt, inset: (x: 17pt, y: 16pt), above: 11pt, below: 11pt, ..mais, corpo)
#let abrir(l, nome: "Abrir conversa") = if l != "" { link(l, text(font: titulos, 8pt, weight: "medium", fill: verde-esc, [#nome~↗])) }
#let traco(cor: linha-cor) = pdf.artifact(line(length: 100%, stroke: 0.75pt + cor))
#let ponto(cor, lado: 6pt) = pdf.artifact(box(circle(radius: lado / 2, fill: cor), baseline: -1pt))
#let barra(largura, cor, sobre: rgb("#ebf0ee"), alto: 4pt) = pdf.artifact(box(width: 100%, height: alto, radius: alto / 2, fill: sobre, clip: true,
  if largura > 0 { place(left, rect(width: calc.max(largura, 0.015) * 100%, height: 100%, fill: cor, radius: alto / 2)) }))

#let dois(n) = if n < 10 { "0" + str(n) } else { str(n) }
#let numero-secao = counter("secao")
#let secao(nome, tit, sub: "") = {
  pagebreak(weak: true)
  numero-secao.step()
  [#metadata(nome)<secao>]
  block(above: 0pt, below: 9pt, context caixa-alta([#dois(numero-secao.get().first()) · #nome], cor: verde-esc, tam: 7.4pt))
  heading(level: 1, tit)
  if sub != "" { block(above: 0pt, below: 15pt, width: 96%, text(10.8pt, weight: "light", fill: apagado, sub)) }
}
#show heading.where(level: 1): it => block(sticky: true, above: 0pt, below: 17pt, text(font: titulos, 25pt, weight: "medium", fill: tinta, tracking: -0.3pt, it.body))
#show heading.where(level: 2): it => block(sticky: true, above: 0pt, below: 10pt, text(font: titulos, 13pt, weight: "regular", fill: tinta, it.body))

// ------------------------------------------------------------------------------------------------ capa
#let c = d.capa
#page(paper: "a4", margin: (x: 50pt, top: 46pt, bottom: 40pt), background: pdf.artifact(image("/capa.jpg", width: 100%, height: 100%, fit: "cover")))[
  #set text(fill: white)
  #grid(columns: (1fr, auto), align: (left + top, right + top), image("/logo-dark.png", height: 19pt, alt: "LawChat"),
    { set par(leading: 0.9em); text(7.2pt, fill: rgb("#8fa89a"), tracking: 1.9pt, [RELATÓRIO CONFIDENCIAL\ #upper(c.mes)]) })
  #v(82pt)
  #box(stroke: 0.75pt + rgb("#2f7d52"), radius: 20pt, inset: (x: 15pt, y: 6.5pt), text(7.4pt, fill: rgb("#a7e3bf"), tracking: 1.9pt)[AUDITORIA])
  #v(18pt)
  #text(font: titulos, 45pt, tracking: -0.8pt, par(leading: 0.34em)[Auditoria de\ #text(font: "Lora", style: "italic", fill: rgb("#6fe09a"))[atendimento]\ com IA])
  #v(16pt)
  #block(width: 285pt, text(12pt, weight: "light", fill: rgb("#c3d2c9"), par(leading: 0.78em)[Diagnóstico do funil comercial e das conversas conduzidas pela equipe com a IA, com o plano para destravar os próximos contratos.]))
  #place(top + right, dy: 232pt, dx: 8pt, pdf.artifact(image(bytes("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 260 260' fill='none'><g stroke='#3f7d5a' stroke-opacity='.7'><circle cx='130' cy='130' r='126'/><circle cx='130' cy='130' r='97'/><circle cx='130' cy='130' r='68'/></g><g stroke='#4cc783' stroke-width='1.6'><path d='M130 130 202 58M130 130 66 86M130 130V228'/></g><circle cx='130' cy='130' r='12' fill='#06130c' stroke='#6fe09a' stroke-width='2.4'/><circle cx='202' cy='58' r='8' fill='#6fe09a'/><circle cx='66' cy='86' r='6' fill='#a7e3bf'/><circle cx='130' cy='228' r='8' fill='#2bb868'/></svg>"), format: "svg", width: 178pt)))
  #v(1fr)
  #grid(columns: (1fr, 1fr, 1.25fr), column-gutter: 14pt, ..c.kpis.enumerate().map(((i, k)) => {
    text(font: titulos, 29pt, weight: "light", fill: if i == 2 { rgb("#6fe09a") } else { white }, k.valor)
    v(9pt, weak: true)
    text(9.2pt, weight: "light", fill: rgb("#a9bcb1"), k.nome)
  }))
  #v(16pt)
  #pdf.artifact(line(length: 100%, stroke: 0.75pt + rgb("#ffffff2e")))
  #v(12pt)
  #grid(columns: (1.15fr, 1.15fr, 1fr, 0.9fr), column-gutter: 14pt, ..c.ficha.map(f => {
    text(6.8pt, fill: rgb("#6fc493"), tracking: 1.6pt, upper(f.nome))
    v(8pt, weak: true)
    text(10pt, f.valor)
  }))
]

// ------------------------------------------------------------------------------------------------ miolo
#set page(paper: "a4", margin: (x: lateral, top: 72pt, bottom: 52pt), header-ascent: 0pt, footer-descent: 0pt,
  background: pdf.artifact(image("/fundo.png", width: 100%, height: 100%)),
  header: context {
    let aqui = here().page()
    let nomes = query(<secao>).filter(m => m.location().page() <= aqui)
    let nome = if nomes.len() > 0 { nomes.last().value } else { "" }
    place(top, dy: 25pt, block(width: 100%, stroke: (bottom: 0.75pt + linha-cor), inset: (bottom: 9pt), grid(columns: (1fr, auto, auto), column-gutter: 11pt, align: horizon,
      image("/logo-light.png", height: 13.5pt, alt: "LawChat"), caixa-alta(nome, cor: apagado, tam: 6.8pt),
      box(stroke: 0.75pt + rgb("#9fdcb9"), radius: 20pt, inset: (x: 9pt, y: 4pt), text(font: titulos, 7.8pt, weight: "medium", fill: verde-esc, dois(aqui))))))
  },
  footer: place(bottom, dy: -20pt, block(width: 100%, grid(columns: (1fr, auto), miudo([Auditoria de Atendimento com IA · #d.conta], tam: 7.4pt), miudo("Confidencial · Pessoas + IA, resultados reais", tam: 7.4pt)))))

// ------------------------------------------------------------------------------------------------ 01 sumário
#let s = d.sumario
#secao("Sumário executivo", [O que a #destaque[auditoria] encontrou])
#if s.receita != none {
  let r = s.receita
  block(width: 100%, radius: 14pt, fill: gradient.linear(rgb("#f1fcf6"), rgb("#d3f5e2"), rgb("#9fe6c0"), angle: 24deg), stroke: 0.75pt + rgb("#a5dfbf"), inset: (x: 20pt, y: 17pt), above: 0pt, below: 13pt, {
    grid(columns: (1.05fr, 1fr), column-gutter: 0pt,
      block(inset: (right: 14pt), {
        caixa-alta("Receita projetada")
        v(8pt, weak: true)
        text(font: titulos, fill: verde-noite, { text(13pt, weight: "light")[R\$~]; text(40pt, weight: "light", tracking: -1pt, r.cifra); if r.unidade != "" { text(17pt, weight: "light", [~#r.unidade]) } })
        v(11pt, weak: true)
        text(9.4pt, fill: tinta, [#text(weight: "semibold", r.contratos)#r.vezes])
        v(9pt, weak: true)
        box(stroke: 0.75pt + rgb("#7fcba0"), fill: rgb("#f3fbf6"), radius: 20pt, inset: (x: 9pt, y: 4pt), text(font: titulos, 7.8pt, weight: "medium", fill: verde-esc, r.selo))
      }),
      block(stroke: (left: 0.75pt + rgb("#86cfa6")), inset: (left: 18pt, y: 3pt), stack(spacing: 11pt, ..r.lados.map(x =>
        grid(columns: (auto, 1fr), column-gutter: 12pt, align: horizon, text(font: titulos, 13.5pt, weight: "regular", fill: verde-noite, x.valor), text(8.6pt, x.texto))).intersperse(traco(cor: rgb("#86cfa6"))))))
    v(13pt, weak: true)
    traco(cor: rgb("#86cfa6"))
    v(9pt, weak: true)
    miudo("Métrica em cima dos contratos fechados. Falta de documentação ou indeferimento na perícia podem alterar o resultado, por isso o aproveitamento real estimado de 40% a 60% ao final do processo.", cor: texto)
  })
}
#let termo = s.termometro
#let bloco-notas = {
  [== Nota por pilar]
  v(4pt)
  grid(columns: (auto, 1fr), column-gutter: 9pt, align: bottom, text(font: titulos, 34pt, weight: "light", fill: tinta, s.geral), block(inset: (bottom: 2pt), miudo("nota geral de 10 · avaliação LawChat")))
  v(11pt, weak: true)
  miudo("Crítico até 3,9 · Atenção de 4 a 6,9 · Saudável 7 ou mais", tam: 7pt)
  for p in s.pilares {
    let t = tons.at(p.tom)
    let cheio = (verde: gradient.linear(rgb("#8ce6b5"), rgb("#2fc078"), rgb("#0f9552")), amarelo: gradient.linear(rgb("#f7d58c"), rgb("#e39a1f")), vermelho: gradient.linear(rgb("#f5a9ae"), rgb("#d2515b"))).at(p.tom)
    block(above: 19pt, below: 0pt, {
      grid(columns: (1fr, auto), align: horizon, { text(9.2pt, weight: "medium", fill: tinta, p.nome); h(6pt); selo(upper(p.nivel), p.tom, tam: 5.8pt) }, text(font: titulos, 12.5pt, fill: t.cor, p.nota))
      v(8pt, weak: true)
      // Fundo com as três faixas (até 4, até 7, até 10) e, por cima, uma barra só até a nota.
      pdf.artifact(block(width: 100%, height: 7pt, {
        place(top + left, box(width: 100%, height: 7pt, radius: 3.5pt, clip: true, grid(columns: (4fr, 3fr, 3fr), column-gutter: 1.5pt, ..(tons.vermelho, tons.amarelo, tons.verde).map(f => rect(width: 100%, height: 7pt, fill: f.borda.lighten(45%))))))
        place(top + left, rect(width: calc.max(p.n / 10, 0.025) * 100%, height: 7pt, radius: 3.5pt, fill: cheio))
      }))
      v(4.5pt, weak: true)
      pdf.artifact(grid(columns: (4fr, 3fr, 3fr), miudo("0", tam: 6pt), miudo("4", tam: 6pt), grid(columns: (1fr, auto), miudo("7", tam: 6pt), miudo("10", tam: 6pt))))
      v(7pt, weak: true)
      miudo(p.base, tam: 7.6pt)
      if p.falta != "" { v(6pt, weak: true); text(7.6pt, weight: "medium", fill: t.cor, p.falta) }
    })
  }
}
#let bloco-termometro(altura) = {
  [== Termômetro de resultados]
  miudo("Cada métrica comparada às faixas de referência LawChat", tam: 7.6pt)
  v(15pt, weak: true)
  { caixa-alta("Leitura geral", cor: apagado, tam: 6.8pt); h(7pt); selo(termo.geral, termo.tom) }
  v(17pt, weak: true)
  let cores = (rgb("#6fcf97"), rgb("#bfe9cf"), rgb("#f3d58a"), rgb("#f0aeb3"))
  let cada = 52pt
  let itens = termo.itens.map(i => block(width: 100%, height: 74pt, radius: 9pt, fill: gradient.linear(rgb("#f5fafd"), rgb("#e3f0f8"), angle: 35deg), stroke: 0.75pt + rgb("#cfe3ef"), inset: (x: 11pt, y: 13pt), {
    place(top + right, selo(i.faixa, i.tom, tam: 6.8pt))
    text(font: titulos, 17pt, weight: "light", fill: tons.at(i.tom).cor, i.valor)
    v(6.5pt, weak: true)
    text(font: titulos, 8pt, weight: "medium", fill: azul, i.nome)
    v(6.8pt, weak: true)
    miudo(i.base, tam: 7.6pt)
  }))
  let alto = itens.len() * 74pt + (itens.len() - 1) * 11pt
  let passo = alto / 4
  grid(columns: (64pt, 1fr), column-gutter: 6pt, block(width: 100%, height: alto, {
    for (i, nome) in ("Ótimo", "Bom", "Pode\u{a0}melhorar", "Ruim").enumerate() {
      place(top + left, dy: i * passo, dx: 3pt, pdf.artifact(rect(width: 2.4pt, height: passo - 3pt, radius: 1pt, fill: cores.at(i))))
      place(top + left, dy: i * passo + passo / 2 - 5pt, dx: 12pt, text(7.2pt, weight: if i == termo.posicao { "semibold" } else { "regular" }, fill: if i == termo.posicao { tinta } else { apagado }, nome))
    }
    place(top + left, dy: termo.posicao * passo + passo / 2 - 6pt, dx: -0.8pt, pdf.artifact(circle(radius: 5pt, fill: white, stroke: 1.3pt + tinta)))
  }), stack(spacing: 11pt, ..itens))
}
#if s.pilares.len() > 0 and termo != none {
  layout(tam => {
    let largura = (tam.width - 13pt) / 2
    let margem = (x: 16pt, y: 16pt)
    let alto = calc.max(measure(block(width: largura, inset: margem, bloco-notas)).height, measure(block(width: largura, inset: margem, bloco-termometro(0pt))).height)
    grid(columns: (largura,) * 2, column-gutter: 13pt, ..(bloco-notas, bloco-termometro(0pt)).map(x => block(width: 100%, height: alto, fill: white, stroke: 0.75pt + linha-cor, radius: 14pt, inset: margem, x)))
  })
} else if termo != none { cartao(bloco-termometro(0pt)) }

#if d.numeros.cartoes.len() > 0 {
  block(breakable: false, width: 100%, above: 13pt, grid(columns: (1fr,) * d.numeros.cartoes.len(), column-gutter: 10pt, ..d.numeros.cartoes.map(x => block(width: 100%, height: 82pt, fill: white, stroke: 0.75pt + linha-cor, radius: 14pt, inset: (x: 13pt, y: 12pt), {
    text(font: titulos, 19pt, weight: "light", fill: verde-esc, x.valor); v(6pt, weak: true); text(8.2pt, weight: "medium", fill: tinta, x.nome); v(6.8pt, weak: true); miudo(x.texto, tam: 7.4pt)
  }))))
}

// ------------------------------------------------------------------------------------------------ 02 funil
#let n = d.numeros
#secao("Funil do CRM", [Onde cada #destaque[lead] está hoje], sub: n.sub)
#cartao(above: 0pt, {
  grid(columns: (1fr, auto), align: (left, right + horizon), [== Funil de avanço], miudo("Percentual sobre a seta: quanto avança da etapa anterior", tam: 7.6pt))
  v(5pt)
  let colunas = ()
  let pecas = ()
  for (i, f) in n.funil.enumerate() {
    if i > 0 {
      colunas.push(30pt)
      pecas.push(align(center, { v(3pt); text(7.6pt, weight: "semibold", fill: tons.at(f.tom).cor, f.avanco); v(3pt, weak: true); pdf.artifact(text(10pt, fill: rgb("#a3b0ba"), "→")) }))
    }
    colunas.push(1fr)
    pecas.push({
      text(font: titulos, 18pt, weight: "light", fill: tinta, f.n)
      v(7pt, weak: true)
      text(8pt, weight: "medium", fill: tinta, f.nome)
      v(6pt, weak: true)
      miudo(f.pct, tam: 7pt)
      v(6pt, weak: true)
      barra(f.largura, verde-barra, alto: 3.5pt)
    })
  }
  grid(columns: colunas, ..pecas)
  v(12pt, weak: true)
  miudo(n.funil_sub, tam: 7.8pt)
  if d.quadro != none {
    let q = d.quadro
    v(13pt, weak: true)
    traco()
    v(14pt, weak: true)
    grid(columns: (1fr, auto), align: (left, right + horizon), [== Distribuição por etapa], miudo([Contagem de cada etapa em #q.em], tam: 7.6pt))
    v(5pt)
    let com = q.colunas.filter(x => x.q > 0)
    pdf.artifact(grid(columns: com.map(x => calc.max(x.q, 1) * 1fr), column-gutter: 1.5pt, ..com.map(x => block(width: 100%, height: 25pt, radius: 3.5pt, fill: degrade(cores-funil.at(x.cor)), align(center + horizon, text(8pt, weight: "semibold", fill: if x.cor in ("assinado", "assinatura") { white } else { tinta }, x.inteiro))))))
    v(6.8pt, weak: true)
    grid(columns: (1fr, auto), miudo("0%", tam: 7.2pt), miudo([100% · #q.total], tam: 7.2pt))
    v(6.8pt, weak: true)
    let metade = calc.ceil(q.colunas.len() / 2)
    grid(columns: (1fr, 1fr), column-gutter: 22pt, ..(q.colunas.slice(0, metade), q.colunas.slice(metade)).map(parte => stack(..parte.map(x =>
      block(width: 100%, stroke: (bottom: 0.75pt + linha-cor), inset: (y: 7.5pt), grid(columns: (auto, 1fr, auto, 42pt), column-gutter: 6pt, align: (horizon, horizon, right + horizon, right + horizon),
        ponto(cores-funil.at(x.cor)), text(9pt, fill: tinta, x.nome), text(font: titulos, 9pt, fill: tinta, x.n), miudo(x.pct)))))))
  }
})
#if d.quadro != none {
  let q = d.quadro
  let com = q.colunas.filter(x => x.cor != "outra" or x.q > 0).slice(0, calc.min(q.colunas.len(), 7))
  cartao(inset: 11pt, {
    block(width: 100%, radius: 9pt, stroke: 0.75pt + linha-cor, clip: true, {
      block(width: 100%, inset: (x: 11pt, y: 8pt), below: 0pt, stroke: (bottom: 0.75pt + linha-cor), grid(columns: (auto, 1fr), column-gutter: 12pt, align: horizon,
        image("/logo-light.png", height: 11pt, alt: "LawChat"), text(7.6pt, weight: "semibold", fill: tinta, [CRM do atendimento com IA])))
      block(width: 100%, above: 0pt, fill: rgb("#f5f8f7"), inset: 7pt, grid(columns: (1fr,) * com.len(), column-gutter: 5pt, ..com.map(x =>
        block(width: 100%, height: 127pt, radius: 5pt, fill: rgb("#e6ecef"), inset: 5pt, clip: true, {
          grid(columns: (1fr, auto), align: horizon, text(6.6pt, weight: "semibold", fill: tinta, x.nome), miudo(x.n, tam: 6.6pt))
          for k in x.cartoes { block(width: 100%, above: 4pt, below: 0pt, height: 23pt, clip: true, radius: 3.5pt, fill: white, inset: 4.5pt, {
            box(width: 100%, height: 7pt, clip: true, text(6.4pt, weight: "medium", fill: tinta, k.nome))
            v(3.5pt, weak: true)
            miudo(k.chegou, tam: 5.8pt)
          }) }
        }))))
    })
    v(8pt, weak: true)
    miudo([Os últimos leads de cada etapa em #q.em.], tam: 7.8pt)
  })
}

#cartao({
  let teto = 44pt
  let b = n.dias
  grid(columns: (1fr, auto), align: (left, right + horizon), [== Leads por #b.por], { ponto(rgb("#4ecb8a"), lado: 5pt); h(3pt); miudo("Leads", tam: 7.2pt); h(8pt); ponto(verde-esc, lado: 5pt); h(3pt); miudo("Contratos assinados", tam: 7.2pt) })
  v(6pt)
  grid(columns: (1fr,) * b.colunas.len(), column-gutter: 7pt, align: center + bottom, ..b.colunas.map(x => {
    titulo(x.leads, tam: 9pt, peso: "medium")
    v(4pt, weak: true)
    pdf.artifact(rect(width: 100%, height: calc.max(x.altura * teto, 2pt), radius: (top: 4pt), fill: gradient.linear(rgb("#22b36b"), rgb("#8ce6b5"), rgb("#cdf5de"), angle: 90deg)))
    v(6.8pt, weak: true)
    miudo([#x.cima #x.baixo], tam: 7.2pt)
    v(4pt, weak: true)
    text(7.6pt, weight: "semibold", fill: if x.contratos == "0" { rgb("#8b98a4") } else { verde-esc }, if x.contratos == "1" { "1 contrato" } else { x.contratos + " contratos" })
  }))
})

// ------------------------------------------------------------------------------------------------ 03 análise
#secao("Análise dos atendimentos", [Análise dos #destaque[atendimentos]])
#let cor-situacao = (fechamento: (rgb("#5fd699"), rgb("#0c8a4a")), andamento: (rgb("#c4f2d9"), rgb("#5fd097")), parado: (rgb("#dfe5ea"), rgb("#b9c4cd")), perda: (rgb("#f6c6c9"), rgb("#e58a90")))
#if d.situacao != none {
  cartao(above: 0pt, {
    grid(columns: (1fr, auto), align: (left, right + horizon), [== Situação das conversas], {
      for (k, nome) in (("fechamento", "Fechamento"), ("andamento", "Em andamento"), ("parado", "Sem avanço"), ("perda", "Perda")) { ponto(cor-situacao.at(k).at(1), lado: 5pt); h(3pt); miudo(nome, tam: 7.2pt); h(8pt) }
    })
    miudo(d.situacao.sub, tam: 7.8pt)
    v(5pt)
    for (i, x) in d.situacao.linhas.enumerate() {
      block(width: 100%, above: 0pt, below: 0pt, breakable: false, stroke: if i > 0 { (top: 0.75pt + linha-cor) }, inset: (y: 8.5pt), grid(columns: (1.05fr, 1.1fr, 26pt, 36pt), column-gutter: 12pt, align: (left + horizon, horizon, right + horizon, right + horizon),
        { titulo(x.nome, tam: 9pt, peso: "medium"); if x.atend != "" { v(6pt, weak: true); miudo(x.atend, tam: 7.2pt) } },
        barra(x.largura, gradient.linear(..cor-situacao.at(x.tipo))), titulo(x.n, tam: 10pt, peso: "medium"), miudo(x.pct)))
    }
  })
}
#if d.motivos != none {
  cartao({
    [== Por que os qualificados ainda não assinaram]
    miudo(d.motivos.sub, tam: 7.8pt)
    v(5pt)
    for x in d.motivos.lista { block(above: 8pt, below: 0pt, grid(columns: (1.05fr, 1.1fr, 26pt), column-gutter: 12pt, align: (left + horizon, horizon, right + horizon), text(8.8pt, fill: tinta, x.nome), barra(x.largura, degrade(rgb("#e0a637"))), titulo(x.n, tam: 9.4pt, peso: "medium"))) }
  })
}
#if n.antes != none {
  cartao(inset: (x: 17pt, y: 13pt), grid(columns: (1.3fr,) + (1fr,) * n.antes.itens.len(), column-gutter: 10pt, align: horizon, titulo(n.antes.titulo, tam: 9.4pt), ..n.antes.itens.map(x => {
    miudo(x.nome, tam: 7.4pt); v(4pt, weak: true); titulo(x.agora, tam: 12pt)
    h(4pt); pdf.artifact(text(9pt, weight: "bold", fill: (sobe: verde-esc, desce: tons.vermelho.cor, igual: apagado).at(x.seta), (sobe: "↑", desce: "↓", igual: "=").at(x.seta))); v(4pt, weak: true); miudo(x.antes, tam: 7.2pt)
  })))
}

// ------------------------------------------------------------------------------------------------ 04 conclusão
#secao("Conclusão e sugestões", [O que #destaque[funciona] e o que ajustar])
#cartao(above: 0pt, breakable: true, inset: (x: 17pt, y: 14pt), {
  [== Conclusão]
  for x in d.conclusao { block(above: 10pt, below: 0pt, breakable: false, { titulo(x.nome, tam: 9pt, peso: "medium", cor: verde-esc); v(6.8pt, weak: true); text(9.8pt, x.texto) }) }
})
#if d.bons.len() > 0 {
  cartao(breakable: true, {
    [== O que está funcionando bem]
    v(3pt)
    grid(columns: (1fr, 1fr), column-gutter: 16pt, row-gutter: 13pt, ..d.bons.map(x => grid(columns: (15pt, 1fr), column-gutter: 8pt, pdf.artifact(box(width: 15pt, height: 15pt, radius: 50%, fill: menta, align(center + horizon, text(8pt, weight: "bold", fill: verde-esc, "✓")))),
      { titulo(x.titulo, tam: 9pt, peso: "medium"); v(6.8pt, weak: true); text(8.9pt, x.texto) })))
  })
}
#if d.plano.len() > 0 {
  cartao(breakable: true, {
    [== Sugestões de melhoria]
    for (i, x) in d.plano.enumerate(start: 1) {
      block(above: 0pt, below: 0pt, breakable: false, width: 100%, inset: (y: 6.6pt), stroke: if i > 1 { (top: 0.75pt + linha-cor) }, grid(columns: (24pt, 1fr, auto), column-gutter: 8pt, align: (left, left, right),
        text(font: titulos, 14pt, weight: "light", fill: verde, dois(i)), { titulo(x.titulo, tam: 9.2pt, peso: "medium"); v(6.8pt, weak: true); text(9.2pt, x.texto) },
        box(fill: if x.ia { rgb("#eef6fb") } else { menta }, radius: 20pt, inset: (x: 8pt, y: 3.6pt), text(font: titulos, 7.2pt, weight: "medium", fill: if x.ia { azul } else { verde-esc }, x.quem))))
    }
  })
}

// ------------------------------------------------------------------------------------------------ 05 retorno
// Dois cartões por linha, da mesma altura.
#let aos-pares(itens, desenho, margem: (x: 13pt, y: 12pt)) = for par in itens.chunks(2) {
  layout(tam => {
    let largura = (tam.width - 10pt) / 2
    let corpos = par.map(desenho)
    let alto = calc.max(..corpos.map(c => measure(block(width: largura, inset: margem, c)).height))
    block(breakable: false, above: 5pt, below: 5pt, grid(columns: (largura,) * 2, column-gutter: 10pt, ..corpos.map(c =>
      block(width: 100%, height: alto, fill: white, stroke: 0.75pt + linha-cor, radius: 12pt, inset: margem, c))))
  })
}
#if d.chamar != none {
  let q = d.chamar
  secao("Leads para retorno", [Leads para #destaque[retorno]], sub: q.sub)
  let blocos = q.kpis + if q.valor != none { (q.valor + (dinheiro: true),) } else { () }
  block(width: 100%, above: 0pt, below: 10pt, fill: white, stroke: 0.75pt + linha-cor, radius: 14pt, inset: (x: 16pt, y: 12pt), grid(columns: (1fr,) * q.kpis.len() + if q.valor != none { (1.45fr,) } else { () }, column-gutter: 10pt, ..blocos.map(k => {
    text(font: titulos, 18pt, weight: "light", fill: if k.at("dinheiro", default: false) { verde-esc } else { tinta }, k.valor); v(6pt, weak: true); miudo(k.nome, tam: 7.4pt)
  })))
  aos-pares(q.itens, x => {
    grid(columns: (1fr, auto), column-gutter: 6pt, { ponto(if x.alta { tons.vermelho.barra } else { tons.amarelo.barra }); h(5pt); titulo(x.nome, tam: 9.4pt, peso: "medium") }, abrir(x.link, nome: "Abrir"))
    v(6.8pt, weak: true)
    miudo((if x.alta { "Prioridade alta" } else { "" }, x.etapa).filter(t => t != "").join(" · "), tam: 7.4pt, cor: if x.alta { tons.vermelho.cor } else { apagado })
    v(7pt, weak: true)
    text(8.7pt, x.motivo)
    if x.ultima != "" { v(6.8pt, weak: true); miudo(x.ultima, tam: 7.4pt) }
    if x.mensagem != "" { v(8pt, weak: true); block(width: 100%, radius: 8pt, fill: rgb("#f6fbf8"), stroke: (paint: rgb("#9fdcb9"), thickness: 0.75pt, dash: "dashed"), inset: 9pt, { caixa-alta("Retorno sugerido", tam: 5.8pt); v(7pt, weak: true); text(8.6pt, fill: tinta, x.mensagem) }) }
  })
}

// ------------------------------------------------------------------------------------------------ 06 atendimentos
#let onda = pdf.artifact(grid(columns: (auto, 62pt, auto), column-gutter: 5pt, align: horizon, box(width: 0pt), box(width: 100%, height: 2pt, radius: 1pt, fill: rgb("#b9cbc2"), place(left, rect(width: 35%, height: 100%, radius: 1pt, fill: verde))), box(width: 0pt)))
#let balao(b) = {
  let direita = b.autor != "lead"
  let cor = (lead: rgb("#eef0f3"), ia: rgb("#e6f7ed"), lembrete: rgb("#e6f7ed"), equipe: rgb("#e3eefb"), automatica: rgb("#f3f3f3")).at(b.autor)
  if b.dia != "" { block(width: 100%, above: 7pt, below: 0pt, align(center, miudo(b.dia, tam: 6.4pt))) }
  block(width: 100%, above: 5.5pt, below: 0pt, breakable: false, pad(left: if direita { 13% } else { 0% }, right: if direita { 0% } else { 13% },
    align(if direita { right } else { left }, block(fill: cor, radius: 6pt, stroke: if b.prova { 1.1pt + rgb("#e0a637") }, inset: (x: 8pt, y: 6.5pt), {
      set align(left)
      if b.quem != "" { text(6.8pt, weight: "semibold", fill: if b.autor == "equipe" { azul } else { verde-esc }, b.quem); v(6pt, weak: true) }
      if b.audio and not b.arquivo { grid(columns: (auto, auto), column-gutter: 5pt, align: horizon, pdf.artifact(box(width: 11pt, height: 11pt, radius: 50%, fill: verde-esc, align(center + horizon, polygon(fill: white, (0pt, 0pt), (0pt, 4.4pt), (3.8pt, 2.2pt))))), miudo("Áudio transcrito", tam: 6.8pt)); v(6pt, weak: true) }
      if b.arquivo { text(8.3pt, style: "italic", b.texto) } else { text(8.4pt, fill: tinta, b.texto) }
      h(6pt)
      box(miudo(b.hora + if direita { " ✓✓" } else { "" }, tam: 6.2pt))
    }))))
}
#let janela(x) = block(width: 100%, breakable: false, radius: 9pt, stroke: 0.75pt + linha-cor, fill: white, clip: true, {
  block(width: 100%, inset: (x: 9pt, y: 7pt), below: 0pt, stroke: (bottom: 0.75pt + linha-cor), grid(columns: (auto, 1fr, auto), column-gutter: 7pt, align: horizon,
    pdf.artifact(box(width: 17pt, height: 17pt, radius: 50%, fill: rgb("#d6f2e2"), align(center + horizon, text(font: titulos, 7.6pt, weight: "medium", fill: verde-esc, x.inicial)))),
    text(8.2pt, weight: "semibold", fill: tinta, x.nome),
    if x.link != "" { link(x.link, box(stroke: 0.75pt + linha-cor, radius: 20pt, inset: (x: 7pt, y: 3.4pt), text(6.6pt, weight: "medium", fill: tinta, "Abrir atendimento ↗"))) }))
  block(width: 100%, above: 0pt, below: 0pt, inset: (x: 9pt, top: 2pt, bottom: 10pt), for b in x.baloes { balao(b) })
})
#if d.atendimentos.len() > 0 {
  secao("Atendimentos analisados", [Cada #destaque[atendimento] em detalhe], sub: "As conversas que melhor mostram o que funcionou e o que precisa de atenção. A mensagem com borda amarela é a que mostra o ponto.")
  for x in d.atendimentos {
    let t = tons.at(x.tom)
    cartao(inset: 11pt, borda: t.borda, {
      grid(columns: (1fr, 186pt), column-gutter: 14pt, {
        janela(x)
        if x.fazer != "" { v(10pt, weak: true); block(inset: (x: 3pt), { titulo("O que fazer", tam: 8.4pt, peso: "medium", cor: verde-esc); v(7pt, weak: true); text(8.6pt, x.fazer) }) }
      }, block(inset: (y: 3pt, right: 3pt), {
        grid(columns: (1fr, auto), column-gutter: 4pt, align: horizon, titulo([Atendimento #x.n], tam: 10.4pt, peso: "medium"), selo(x.selo, x.tom, tam: 7pt))
        v(8pt, weak: true)
        caixa-alta((if x.etapa != "" { "Etapa " + x.etapa } else { "" }, x.lado).filter(k => k != "").join(" · "), tam: 5.6pt)
        v(8pt, weak: true)
        traco()
        v(9pt, weak: true)
        block(width: 100%, radius: 8pt, fill: t.claro, inset: 10pt, {
          caixa-alta(if x.bom { "Ponto positivo" } else { "Ponto de atenção" }, cor: t.cor, tam: 5.8pt)
          v(7pt, weak: true)
          titulo(x.titulo, tam: 9pt, peso: "medium")
          v(7pt, weak: true)
          text(8.6pt, fill: tinta, x.texto)
          if x.espera != "" { v(8pt, weak: true); text(7.8pt, weight: "medium", fill: t.cor, x.espera) }
        })
        if x.corrigido { v(8pt, weak: true); selo("Já corrigido pela LawChat", "verde", tam: 7pt) }
        v(9pt, weak: true)
        grid(columns: (1fr, auto), miudo(x.quando, tam: 7.4pt), if x.retorno { text(font: titulos, 7.4pt, weight: "medium", fill: verde-esc, "Na lista de retorno") })
      }))
      if x.tambem.len() > 0 { v(10pt, weak: true); traco(); v(8pt, weak: true); block(inset: (x: 3pt), { set text(7.8pt, fill: apagado); [Também aconteceu com: ]; x.tambem.map(k => if k.link != "" { link(k.link, text(fill: verde-esc, k.nome)) } else { k.nome }).join(", "); if x.mais != "" { [ #x.mais] }; [.] }) }
    })
  }
  if d.outros.len() > 0 {
    cartao(breakable: true, {
      [== Outros pontos do período]
      for x in d.outros { block(above: 9pt, below: 0pt, breakable: false, { titulo(x.titulo, tam: 9pt, peso: "medium"); h(5pt); miudo(x.quantos); v(6.8pt, weak: true); text(8.7pt, x.fazer); v(6.8pt, weak: true)
        { set text(7.6pt, fill: apagado); x.nomes.map(k => if k.link != "" { link(k.link, text(fill: verde-esc, k.nome)) } else { k.nome }).join(", "); if x.mais != "" { [ #x.mais] } } }) }
    })
  }
}
#cartao(breakable: false, {
  [== Como lemos os números]
  v(3pt)
  grid(columns: (96pt, 1fr), column-gutter: 10pt, row-gutter: 7pt, ..d.como.map(x => (text(7.8pt, weight: "semibold", fill: tinta, x.nome), miudo(x.texto, tam: 7.8pt))).flatten())
})

// ------------------------------------------------------------------------------------------------ encerramento
#page(margin: (x: 50pt, bottom: 78pt), header: none, footer: none, background: pdf.artifact(image("/encerramento.jpg", width: 100%, height: 100%, fit: "cover")))[
  #v(1fr)
  #text(font: titulos, 29pt, weight: "regular", fill: white, par(leading: 0.4em)[Pessoas + IA,\ #text(font: "Lora", style: "italic", fill: rgb("#6fe09a"))[resultados reais.]])
]
