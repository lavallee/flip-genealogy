"""Copies of page images for a second reader who must not know what to expect.

A file called ``baptism-of-anna-1871.jpg`` tells the reader the answer, and so
can the caption or date stored inside it. ``prepare`` makes copies with random
names in a random order, takes the stored text out, and writes the list of
which copy is which somewhere else.

JPEG and PNG pages are copied without re-encoding, so nothing on the page
changes. Other formats, and crops, go through Pillow and are saved as PNG.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import struct
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n"
# What a PNG needs to look the same. Everything else can carry text or a date.
_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"pHYs"}


def _orientation(exif: bytes) -> int:
    """The turn a camera asked for, or 1. Dropping it would show the page sideways."""
    try:
        tiff = exif[6:]
        order = {b"II": "<", b"MM": ">"}[tiff[:2]]
        at = struct.unpack(order + "I", tiff[4:8])[0]
        for n in range(struct.unpack(order + "H", tiff[at:at + 2])[0]):
            tag, _, _, value = struct.unpack(order + "HHIH", tiff[at + 2 + 12 * n:at + 12 + 12 * n])
            if tag == 0x0112:
                return value if 1 <= value <= 8 else 1
    except (KeyError, struct.error):
        pass
    return 1


def strip_jpeg(data: bytes) -> bytes:
    """The same picture without EXIF, XMP, IPTC, comments, or anything after its end."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    head, body, turn, at = [], [], 1, 2
    while at < len(data):
        if data[at] != 0xFF:
            raise ValueError("damaged JPEG")
        while at + 1 < len(data) and data[at + 1] == 0xFF:
            at += 1
        if at + 1 >= len(data):
            break
        mark = data[at + 1]
        if mark == 0xD9:
            body.append(b"\xff\xd9")
            break
        size = struct.unpack(">H", data[at + 2:at + 4])[0]
        seg = data[at:at + 2 + size]
        at += 2 + size
        if mark == 0xE1 and seg[4:10] == b"Exif\0\0":
            turn = _orientation(seg[4:])
        # Adobe's APP14 says how colour is stored; other application segments and comments go.
        if mark == 0xEE and seg[4:9] == b"Adobe" or not (0xE0 <= mark <= 0xEF or mark == 0xFE):
            body.append(seg)
        if mark == 0xDA:
            end = at
            while end + 1 < len(data) and not (data[end] == 0xFF and data[end + 1] != 0 and not 0xD0 <= data[end + 1] <= 0xD7):
                end += 1
            body.append(data[at:end if end + 1 < len(data) else len(data)])
            at = end if end + 1 < len(data) else len(data)
    if turn != 1:
        tiff = b"MM\0*\0\0\0\x08" + struct.pack(">HHHIHHI", 1, 0x0112, 3, 1, turn, 0, 0)
        head.append(b"\xff\xe1" + struct.pack(">H", len(tiff) + 8) + b"Exif\0\0" + tiff)
    return b"\xff\xd8" + b"".join(head + body)


def strip_png(data: bytes) -> bytes:
    """The same picture without text, time or EXIF chunks."""
    if data[:8] != PNG:
        raise ValueError("not a PNG")
    out, at = [PNG], 8
    while at + 12 <= len(data):
        size = struct.unpack(">I", data[at:at + 4])[0]
        kind = data[at + 4:at + 8]
        if kind in _PNG_KEEP:
            out.append(data[at:at + 12 + size])
        at += 12 + size
        if kind == b"IEND":
            break
    return b"".join(out)


def _copy(path: Path, box: list[float] | None) -> tuple[bytes, str]:
    data = path.read_bytes()
    if box is None:
        if data[:2] == b"\xff\xd8":
            return strip_jpeg(data), ".jpg"
        if data[:8] == PNG:
            return strip_png(data), ".png"
    import io

    from . import images
    Image, _, ImageOps = images._require_pillow()
    with Image.open(path) as im:
        page = ImageOps.exif_transpose(im).convert("RGB")
    if box:
        w, h = page.size
        page = page.crop((int(box[0] * w), int(box[1] * h), max(int(box[2] * w), 1), max(int(box[3] * h), 1)))
    clean = Image.new("RGB", page.size)
    clean.paste(page)
    buf = io.BytesIO()
    clean.save(buf, "PNG")
    return buf.getvalue(), ".png"


def prepare(specs: list[str], out: Path, key: Path) -> list[dict]:
    """Write the copies to ``out`` and what they are to ``key``. Returns the key's rows."""
    from . import images

    out, key = out.expanduser().resolve(), key.expanduser().resolve()
    if key.is_relative_to(out):
        raise SystemExit("keep the key outside the folder the second reader is given")
    if key.exists():
        raise SystemExit(f"{key} exists; choose another name so an earlier key is not lost")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; the second reader should find only the copies")
    jobs = []
    for spec in specs:
        name, _, box = spec.partition("::")
        path = Path(name).expanduser()
        if not path.is_file():
            raise SystemExit(f"no image {name}")
        jobs.append((path, images.parse_box(box) if box else None))
    made = []
    for path, box in jobs:
        try:
            data, ext = _copy(path, box)
        except (ValueError, struct.error, OSError) as e:
            raise SystemExit(f"{path}: {e}") from None
        made.append((secrets.token_hex(4) + ext, data, path, box))
    secrets.SystemRandom().shuffle(made)
    out.mkdir(parents=True, exist_ok=True)
    key.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for copy, data, path, box in made:
        (out / copy).write_bytes(data)
        os.utime(out / copy, (0, 0))
        rows.append({"copy": copy, "image": str(path.resolve()), "box": box,
                     "image_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                     "copy_sha256": hashlib.sha256(data).hexdigest()})
    key.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return rows
