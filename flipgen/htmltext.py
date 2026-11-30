"""Strip markup from a saved HTML page into readable text (stdlib only).

Used as a flip extractor lane so pinned passages on index pages (PRDH,
Ancestry search results, compiled genealogies) quote what a reader sees:

    [extractors.html]
    markup-strip = "python3 -I /path/to/flip-genealogy/flipgen/htmltext.py {src} {out}"

Script and style content is dropped; block elements and table cells become
line and field breaks; entities are decoded. Nothing is fetched.
"""

import html
import re
import sys
from html.parser import HTMLParser

BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table",
         "section", "article", "header", "footer", "dt", "dd", "ul", "ol", "pre", "blockquote"}
CELL = {"td", "th"}
SKIP = {"script", "style", "noscript", "template", "svg"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in BLOCK:
            self.parts.append("\n")
        elif tag in CELL:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag in BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def to_text(markup: str) -> str:
    parser = _Text()
    parser.feed(markup)
    text = html.unescape("".join(parser.parts))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    out = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", out) + "\n"


def main(argv):
    if len(argv) != 2:
        print("usage: htmltext.py SRC OUT", file=sys.stderr)
        return 2
    with open(argv[0], "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            markup = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    with open(argv[1], "w", encoding="utf-8") as fh:
        fh.write(to_text(markup))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
