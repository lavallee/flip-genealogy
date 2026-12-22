"""Read a private companion archive alongside a completed explorer export."""
import hashlib
import re
from pathlib import Path
from urllib.parse import quote


def catalog(root: Path, revision: str, people: dict) -> dict:
    files = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files[name] = dict(name=name, path="companion/" + quote(name),
                           image=path.suffix.lower() in {".png", ".jpeg", ".jpg", ".webp"},
                           sha256=digest, bytes=path.stat().st_size)

    manifest = root / "visuals/MANIFEST.md"
    sections = {}
    if manifest.is_file():
        for entry in re.split(r"(?m)^#{2,3} ", manifest.read_text(encoding="utf8")):
            heading = entry.partition("\n")[0]
            for filename in re.findall(r"`([^`]+)`", heading):
                key = "visuals/" + filename
                if key in files:
                    files[key]["credit"] = entry.strip()
                    for section in re.findall(r"(?<!§)§(\d+)\b", entry):
                        sections.setdefault(section, []).append(key)

    stories = []
    for path in sorted(root.glob("enrichment*.md")):
        for part in re.split(r"(?m)^## ", path.read_text(encoding="utf8")):
            heading, _, body = part.partition("\n")
            number = re.match(r"(\d+)\. ", heading)
            if not number:
                continue
            refs = re.search(r"(?:Family records?|Person IDs?):\s*(.*?)(?:\.\s+(?:Sources?|Image|Records?)\b|$)",
                             body, re.S | re.I)
            ids = set(re.findall(r"(?<![\w-])[a-z0-9]+(?:-[a-z0-9]+)+(?![\w-])",
                                 refs[1] if refs else ""))
            assets = set(sections.get(number[1], []))
            assets.update(key for key in files if key.startswith("visuals/") and Path(key).name in body)
            stories.append(dict(number=int(number[1]), title=heading, text=body.strip(),
                                file=path.name, people=sorted(ids & people.keys()),
                                unmatched=sorted(ids - people.keys()), assets=sorted(assets)))
    stories.sort(key=lambda story: story["number"])
    return dict(revision=revision, files=files, stories=stories)
