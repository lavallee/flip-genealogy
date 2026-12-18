"""Pure-Pillow paleography and film-mapping tools (optional ``[images]`` extra).

No OpenCV or NumPy required. All crop coordinates use normalized ``[x0, y0, x1, y1]``
fractions in ``[0, 1]`` relative to the source scan so readings stay anchored to
the exact entry on the original image.
"""

from __future__ import annotations

from pathlib import Path

from . import model


def _require_pillow():
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError:
        raise SystemExit(
            "Pillow is required for `flipgen img` tools. "
            "Install it with: pip install pillow (or `uv tool install 'flipgen[images]'`)."
        ) from None
    return Image, ImageDraw, ImageOps


def parse_box(spec: str) -> list[float]:
    parts = [p.strip() for p in spec.split(",")]
    if len(parts) != 4:
        raise SystemExit(f"box must be x0,y0,x1,y1 (got {spec!r})")
    try:
        box = [round(float(p), 5) for p in parts]
    except ValueError:
        raise SystemExit(f"box values must be numbers (got {spec!r})") from None
    if not model.valid_box(box):
        raise SystemExit(f"box must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1 (got {box!r})")
    return box


def _resize_gray(img, max_dim: int, grayscale: bool, autocontrast: bool = True):
    Image, _, ImageOps = _require_pillow()
    out = img.convert("L") if grayscale else img.convert("RGB")
    if autocontrast:
        out = ImageOps.autocontrast(out, cutoff=1)
    w, h = out.size
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        out = out.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    return out


def _find_spine_x(gray) -> tuple[float, float]:
    """Fit a (possibly slanted) book spine x(y) = m*y + b near the middle 30% of
    the spread using 8 horizontal bands and median dark-column search."""
    w, h = gray.size
    lo_x = int(w * 0.35)
    hi_x = int(w * 0.65)
    if hi_x <= lo_x + 4:
        return 0.0, w / 2.0
    bands = 8
    pts: list[tuple[float, float]] = []
    pix = gray.load()
    step_y = max(1, h // 120)
    for b in range(bands):
        y0 = int(h * (b + 0.1) / bands)
        y1 = int(h * (b + 0.9) / bands)
        best_x, best_val = (lo_x + hi_x) // 2, 10**12
        for x in range(lo_x, hi_x, max(1, (hi_x - lo_x) // 80)):
            total = 0
            for y in range(y0, y1, step_y):
                total += pix[x, y]
            if total < best_val:
                best_val = total
                best_x = x
        pts.append(((y0 + y1) / 2.0, float(best_x)))
    # Least-squares fit x = m*y + b
    n = len(pts)
    my = sum(y for y, _ in pts) / n
    mx = sum(x for _, x in pts) / n
    denom = sum((y - my) ** 2 for y, _ in pts)
    m = sum((y - my) * (x - mx) for y, x in pts) / denom if denom else 0.0
    # Clamp slope so a noisy scan never cuts diagonally across a page
    max_slope = (0.08 * w) / max(1, h)
    m = max(-max_slope, min(max_slope, m))
    b = mx - m * my
    return m, b


def split_spread(src: Path, out_dir: Path, max_dim: int = 1400, grayscale: bool = True,
                 overlap: float = 0.015) -> dict:
    """Split a two-page register spread into left/right single pages along the
    detected spine, resize, autocontrast, and save as ``<stem>-L.jpg`` / ``-R.jpg``."""
    Image, _, _ = _require_pillow()
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        gray = im.convert("L")
        w, h = im.size
        m, b = _find_spine_x(gray)
        pad = int(w * overlap)
        x_top = b
        x_bot = m * h + b
        left_right = min(w, int(max(x_top, x_bot)) + pad)
        right_left = max(0, int(min(x_top, x_bot)) - pad)

        left_im = im.crop((0, 0, max(1, left_right), h))
        right_im = im.crop((min(w - 1, right_left), 0, w, h))

        left_out = out_dir / f"{src.stem}-L.jpg"
        right_out = out_dir / f"{src.stem}-R.jpg"
        _resize_gray(left_im, max_dim, grayscale).save(left_out, quality=88)
        _resize_gray(right_im, max_dim, grayscale).save(right_out, quality=88)
    return {
        "source": str(src),
        "spine_x_top": round(x_top / w, 4),
        "spine_x_bot": round(x_bot / w, 4),
        "left": str(left_out),
        "right": str(right_out),
    }


def crop_box(src: Path, box: list[float], out_path: Path, max_dim: int = 2000,
             grayscale: bool = True) -> dict:
    """Crop normalized ``[x0, y0, x1, y1]`` from ``src`` and save to ``out_path``."""
    Image, _, _ = _require_pillow()
    if not model.valid_box(box):
        raise SystemExit(f"invalid normalized box: {box!r}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        w, h = im.size
        px = (int(box[0] * w), int(box[1] * h), max(int(box[0] * w) + 1, int(box[2] * w)),
              max(int(box[1] * h) + 1, int(box[3] * h)))
        cropped = im.crop(px)
        _resize_gray(cropped, max_dim, grayscale).save(out_path, quality=90)
    return {"source": str(src), "box": box, "output": str(out_path)}


def segment_lines(src: Path, box: list[float] | None = None, min_height_px: int = 8) -> list[list[float]]:
    """Segment an image (or normalized entry box) into horizontal text-line boxes
    using row ink density profiles. Returns normalized ``[x0, y0, x1, y1]`` boxes
    in full-image coordinates."""
    Image, _, _ = _require_pillow()
    with Image.open(src) as im:
        gray = im.convert("L")
        w, h = gray.size
        if box:
            if not model.valid_box(box):
                raise SystemExit(f"invalid box: {box!r}")
            bx0, by0, bx1, by1 = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
        else:
            bx0, by0, bx1, by1 = 0, 0, w, h
        region = gray.crop((bx0, by0, max(bx0 + 1, bx1), max(by0 + 1, by1)))
        rw, rh = region.size
        pix = region.load()
        # Compute mean darkness per row
        dark = []
        step_x = max(1, rw // 200)
        for y in range(rh):
            s = 0
            cnt = 0
            for x in range(0, rw, step_x):
                s += 255 - pix[x, y]
                cnt += 1
            dark.append(s / max(1, cnt))
        # Smooth with a 3-row window
        smooth = [
            sum(dark[max(0, i - 1) : min(rh, i + 2)]) / len(dark[max(0, i - 1) : min(rh, i + 2)])
            for i in range(rh)
        ]
        mean_d = sum(smooth) / max(1, len(smooth))
        thresh = mean_d * 1.15 + 4.0
        lines: list[list[float]] = []
        in_run = False
        start = 0
        for y, val in enumerate(smooth):
            if val >= thresh and not in_run:
                in_run = True
                start = y
            elif val < thresh and in_run:
                in_run = False
                if (y - start) >= min_height_px:
                    y0_n = round((by0 + max(0, start - 2)) / h, 5)
                    y1_n = round((by0 + min(rh, y + 2)) / h, 5)
                    lines.append([round(bx0 / w, 5), y0_n, round(bx1 / w, 5), y1_n])
        if in_run and (rh - start) >= min_height_px:
            y0_n = round((by0 + max(0, start - 2)) / h, 5)
            y1_n = round((by0 + rh) / h, 5)
            lines.append([round(bx0 / w, 5), y0_n, round(bx1 / w, 5), y1_n])
    return lines


def compare_sheet(items: list[tuple[Path, list[float] | None, str]], out_path: Path,
                  cols: int = 2, cell_width: int = 800) -> dict:
    """Build a labelled multi-column contact sheet for side-by-side handwriting comparison."""
    Image, ImageDraw, _ = _require_pillow()
    if not items:
        raise SystemExit("compare requires at least one image spec")
    cols = max(1, cols)
    rendered = []
    label_h = 28
    pad = 12
    for img_path, box, label in items:
        with Image.open(img_path) as im:
            if box:
                w, h = im.size
                im = im.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
            im = _resize_gray(im, cell_width, grayscale=True)
            if im.width > cell_width:
                sc = cell_width / im.width
                im = im.resize((cell_width, max(1, int(im.height * sc))), Image.Resampling.LANCZOS)
            rendered.append((im.convert("RGB"), label or img_path.name))

    rows = (len(rendered) + cols - 1) // cols
    row_heights = []
    for r in range(rows):
        chunk = rendered[r * cols : (r + 1) * cols]
        row_heights.append(max(im.height for im, _ in chunk) + label_h + pad)
    sheet_w = cols * (cell_width + pad) + pad
    sheet_h = sum(row_heights) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (245, 244, 240))
    draw = ImageDraw.Draw(sheet)

    y = pad
    for r in range(rows):
        chunk = rendered[r * cols : (r + 1) * cols]
        for c, (im, label) in enumerate(chunk):
            x = pad + c * (cell_width + pad)
            draw.rectangle([x, y, x + cell_width, y + label_h - 2], fill=(30, 41, 59))
            draw.text((x + 8, y + 6), label[:90], fill=(248, 250, 252))
            sheet.paste(im, (x, y + label_h))
        y += row_heights[r]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=90)
    return {"output": str(out_path), "count": len(rendered), "size": [sheet_w, sheet_h]}


def detect_tables(paths: list[Path], min_vertical_lines: int = 3) -> list[dict]:
    """Count long vertical ruled ink runs in the middle 40% band of each page to
    distinguish printed index tables from handwritten prose registers."""
    Image, _, _ = _require_pillow()
    results = []
    for p in paths:
        with Image.open(p) as im:
            gray = im.convert("L")
            w, h = gray.size
            y0, y1 = int(h * 0.30), int(h * 0.70)
            band_h = max(1, y1 - y0)
            pix = gray.load()
            # Threshold at 70% of mean brightness
            sample_vals = [pix[x, y] for x in range(0, w, max(1, w // 40)) for y in range(y0, y1, max(1, band_h // 20))]
            thresh = (sum(sample_vals) / max(1, len(sample_vals))) * 0.72
            col_hits = []
            for x in range(w):
                dark_cnt = sum(1 for y in range(y0, y1, max(1, band_h // 60)) if pix[x, y] < thresh)
                if dark_cnt >= int(min(60, band_h) * 0.65):
                    col_hits.append(x)
            # Group adjacent columns into distinct vertical lines
            lines = 0
            prev = -10
            for x in col_hits:
                if x > prev + max(3, w // 150):
                    lines += 1
                prev = x
            results.append({
                "file": str(p),
                "vertical_lines": lines,
                "kind": "table" if lines >= min_vertical_lines else "prose",
            })
    return results


def stack_heads(paths: list[Path], out_path: Path, top_frac: float = 0.04,
                bot_frac: float = 0.24, width: int = 1200) -> dict:
    """Stack the top header strip of a sequence of pages into one labelled image
    so a single vision call can date an entire film."""
    Image, ImageDraw, _ = _require_pillow()
    if not paths:
        raise SystemExit("heads requires at least one image path")
    strips = []
    for p in paths:
        with Image.open(p) as im:
            w, h = im.size
            crop = im.crop((0, int(h * top_frac), w, max(int(h * top_frac) + 1, int(h * bot_frac))))
            crop = _resize_gray(crop, width, grayscale=True).convert("RGB")
            if crop.width > width:
                sc = width / crop.width
                crop = crop.resize((width, max(1, int(crop.height * sc))), Image.Resampling.LANCZOS)
            strips.append((crop, p.name))
    label_w = 180
    pad = 4
    total_h = sum(im.height + pad for im, _ in strips) + pad
    out = Image.new("RGB", (width + label_w, total_h), (240, 240, 236))
    draw = ImageDraw.Draw(out)
    y = pad
    for im, name in strips:
        draw.rectangle([0, y, label_w - 4, y + im.height], fill=(30, 41, 59))
        draw.text((8, y + max(4, im.height // 2 - 6)), name[:24], fill=(248, 250, 252))
        out.paste(im, (label_w, y))
        y += im.height + pad
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, quality=88)
    return {"output": str(out_path), "count": len(strips), "size": [out.width, out.height]}
