"""Keep dated readings separate from recorded notebook events."""
import re

YEAR = re.compile(r"(?<![\w#-])([12]\d{3})(?!\d)")
DATE = r"(?:(?:ca?\.?|~|abt\.?)\s*)?(?:\d{1,2}\s+)?(?:(?:Jan[a-z]*|Feb[a-z]*|Mar[a-z]*|Apr[a-z]*|May|Jun[a-z]*|Jul[a-z]*|Aug[a-z]*|Sep[a-z]*|Oct[a-z]*|Nov[a-z]*|Dec[a-z]*)\.?\s+)?[12]\d{3}(?:/\d{2})?"
SPAN = re.compile(rf"^({DATE}(?:, [^–;]+)?)\s*[–-]\s*({DATE}.*)$", re.I)
LABELS = {"b": "Birth", "d": "Death", "m": "Marriage", "bapt": "Baptism",
          "bur": "Burial", "born": "Birth", "died": "Death", "married": "Marriage"}


def chronology(events, bio, note, narratives=()):
    rows = []
    for i, event in enumerate(events):
        year = re.search(r"\d{4}", event["date"])
        rows.append(dict(year=year[0] if year else "", event=i,
                         label=event["type"].replace("-", " ").capitalize()))
    seen = set()
    for source, text in (("Family tree", bio), ("Notebook note", note)):
        for clause in text.split(";"):
            clause = clause.strip()
            span = SPAN.match(clause)
            if span and not re.search(r"\d\s*[–-]\s*(?:ca\.?\s*)?\d", span[2]) and (
                    int(re.search(r"[12]\d{3}", span[2])[0]) - int(re.search(r"[12]\d{3}", span[1])[0]) >= 5):
                readings = zip(("Birth", "Death"), span.groups())
            else:
                marker = re.match(r"^(bapt|bur|b|d|m)\.\s+|^(born|died|married)\s+", clause, re.I)
                label = LABELS[marker[0].strip(" .").lower()] if marker else "Dated mention"
                readings = [(label, clause)]
            for label, reading in readings:
                year = YEAR.search(reading.lstrip("~"))
                if not year or (label, reading) in seen:
                    continue
                if any(r["label"] == label and "event" in r and
                       reading == events[r["event"]]["date_human"] for r in rows):
                    continue
                seen.add((label, reading))
                rows.append(dict(year=year[0], label=label, text=reading, source=source))
    for essay in narratives:
        for sentence in re.split(r"(?<!\b[A-Z]\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bSt\.)(?<=[.!?])\s+(?=[A-Z])", essay["text"]):
            years = YEAR.findall(sentence)
            if not years or sentence in seen:
                continue
            seen.add(sentence)
            rows.append(dict(year=years[0], label="Biography excerpt", text=sentence,
                             source=essay["notebook"], references=essay["sources"]))
    return sorted(rows, key=lambda r: r["year"] or "9999")


def standalone(person, packets):
    """Render a readable timeline even when scripts or the archive fetch fail."""
    from html import escape
    from urllib.parse import quote

    name = escape(person["name"])
    profile = "../index.html?view=timeline#/person/" + quote(person["id"], safe="")
    rows = []
    for row in person["timeline"]:
        event = person["events"][row["event"]] if "event" in row else {}
        text = event.get("phrase") or row.get("text", "")
        source = row.get("source") or ", ".join(event.get("sources", [])) or "Unsourced event"
        citations = ""
        if row.get("references"):
            refs = escape(", ".join(row["references"]))
            citations = f"<details><summary>Essay sources</summary>{refs}</details>"
        for key in event.get("packets", []):
            packet = packets[key]
            citations += (f'<a href="../index.html?view=timeline#/packet/{quote(key, safe="")}">'
                          f'{escape(packet["title"])}</a>')
            for artifact in packet["artifacts"]:
                citations += (f'<div><a href="../{quote(artifact["path"])}">'
                              f'{escape(artifact["name"])}</a></div>')
        rows.append(f'<li><time>{escape(row["year"] or "Undated")}</time>'
                    f'<div><strong>{escape(row["label"])}</strong><p>{escape(text)}</p>'
                    f'<small>{escape(source)}</small>{citations}</div></li>')
    body = "<ol>" + "".join(rows) + "</ol>" if rows else "<p>No dated material yet.</p>"
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} · Life timeline</title>
<style>
body{{background:#faf8f4;color:#28231f;font:16px/1.5 system-ui;margin:2rem auto;
max-width:44rem;padding:0 1rem;overflow-wrap:anywhere}}
h1,h2,time{{font-family:Georgia,serif;color:#1e3a5f}}
h1{{margin:1rem 0 0;font-size:2rem}}h2{{font-weight:normal;margin:0 0 1.5rem}}
ol{{padding:0}}li{{display:grid;grid-template-columns:5rem minmax(0,1fr)}}
time{{font-size:1.2rem;color:#864623}}li>div{{border-left:1px solid #beac94;
position:relative;padding:0 0 1.5rem 1rem}}
li>div:before{{content:"";position:absolute;left:-5px;top:.55rem;background:#864623;
width:9px;height:9px;border-radius:50%}}
p{{margin:.2rem 0}}small,details{{display:block;color:#61584f;font-size:.85rem}}
summary{{cursor:pointer}}a{{color:#1e3a5f}}
</style><main><a href="{profile}">Full profile and artifacts →</a>
<h1>{name}</h1><h2>Life timeline</h2>{body}</main></html>"""
