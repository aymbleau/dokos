// @dokos: facsimile of a French tax form. It draws the values of data.json over the pages of
// the official PDF (form.pdf). The positions come from the box catalogue; see vat_cerfa.py.

#let data = json("data.json")

#set page(width: data.page_width * 1pt, height: data.page_height * 1pt, margin: 0pt)
// a font bundled with Typst: the result does not depend on the fonts of the server
#set text(font: "DejaVu Sans Mono", size: 8pt, lang: "fr")
#set par(leading: 0.4em)

// how far the anchor point of a value is from its top left corner, as a share of its size
#let anchors = (right: (1, 1), left: (0, 1), center: (0.5, 0.5))

#let put(item) = {
  let body = text(size: item.size * 1pt, item.text)
  if item.align == "block" {
    place(
      top + left,
      dx: item.x * 1pt,
      dy: item.y * 1pt,
      block(width: item.width * 1pt, height: item.height * 1pt, clip: true, body),
    )
  } else {
    // a white ground hides the dotted line the form prints where a value goes
    let ground = if item.ground { white } else { none }
    context {
      let size = measure(body)
      let (across, down) = anchors.at(item.align)
      place(
        top + left,
        dx: item.x * 1pt - size.width * across,
        dy: item.y * 1pt - size.height * down,
        box(fill: ground, outset: (x: 1pt, y: 1pt), body),
      )
    }
  }
}

#let mention = place(
  center + horizon,
  rotate(-55deg, reflow: false, text(size: 24pt, weight: "bold", fill: rgb(200, 30, 30, 50), data.mention)),
)

#for n in range(1, data.pages + 1) {
  page(background: image("form.pdf", page: n, width: 100%, height: 100%), foreground: mention)[
    #for item in data.items.filter(item => item.page == n) { put(item) }
  ]
}
