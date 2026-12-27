#let data = json("dados.json")
#set document(title: data.title)
#set text(font: "Libertinus Serif", lang: "pt", region: "br", size: 10pt)
#set par(justify: false, leading: 0.6em)
#set page(
  paper: "a4",
  margin: (x: 18mm, top: 18mm, bottom: 20mm),
  footer: context [
    #set text(size: 8pt, fill: luma(90))
    #line(length: 100%, stroke: 0.4pt + luma(180))
    #grid(columns: (1fr, auto),
      [CompatibilizaBIM #data.version · commit #data.commit],
      [Página #counter(page).display() de #counter(page).final().first()])
  ],
)
#show heading.where(level: 1): set text(size: 18pt)
#show heading.where(level: 2): it => block(above: 1.4em, below: 0.7em, sticky: true)[#set text(size: 13pt); #it.body]
#show heading.where(level: 3): it => block(above: 1em, below: 0.5em, sticky: true)[#set text(size: 10.5pt); #it.body]

= #data.title
#if data.subtitle != "" [#text(size: 12pt, fill: luma(70), data.subtitle)]

#block(width: 100%, inset: 8pt, stroke: 0.6pt + luma(120), radius: 2pt, text(size: 9.5pt, data.notice))

#grid(columns: (auto, 1fr), column-gutter: 12pt, row-gutter: 6pt,
  ..data.facts.map(((name, value)) => (text(weight: "bold", name), value)).flatten(),
  text(weight: "bold", "Calculado em"), data.when,
  text(weight: "bold", "Programa"), "CompatibilizaBIM " + data.version,
  text(weight: "bold", "Commit usado"), data.commit,
)

#for section in data.sections [
  == #section.title
  #for paragraph in section.paragraphs [#paragraph #parbreak()]
  #if section.items.len() > 0 { list(..section.items.map(item => [#item])) }
  #if section.image != none { align(center, image(section.image, width: 100%, height: 95mm, fit: "contain")) }
  #for item in section.tables [
    #if item.title != "" [=== #item.title]
    #set text(size: 8pt)
    #table(
      columns: if item.widths != none { item.widths.map(w => w * 1fr) } else { item.columns.len() },
      stroke: (x, y) => (bottom: if y == 0 { 0.8pt } else { 0.3pt + luma(190) }),
      inset: (x: 4pt, y: 3.5pt),
      table.header(..item.columns.map(name => text(weight: "bold", name))),
      ..item.rows.flatten().map(cell => [#cell]),
    )
  ]
]
