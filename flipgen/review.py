"""Interactive localhost Document Reviewer for paleography & human-in-the-loop
handwriting verification.

Stdlib-only HTTP server bound strictly to 127.0.0.1 with:
- 16-byte random bearer token (``/#t=...`` and ``X-Token`` header)
- ``Host`` header validation (blocks DNS rebinding)
- Strict image allowlist (serves only files referenced in the review queue)
- Real-time client-side LUT image enhancement (black/white levels, gamma,
  contrast, channel isolation, invert, hold-for-original) + magnifying loupe
- Bidirectional agent<->human protocol: ``view`` (inspect human viewport),
  ``show`` (SSE push highlight/zoom/callout), ``wait`` (block until answered)
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import mimetypes
import os
import queue
import secrets
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import model


def queue_path(root: Path) -> Path:
    return root / model.GEN_DIR / "review-queue.jsonl"


def answers_path(root: Path) -> Path:
    return root / model.GEN_DIR / "review-answers.jsonl"


def session_file(root: Path) -> Path:
    h = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"flipgen-review-{h}.json"


def load_queue(root: Path) -> list[dict]:
    p = queue_path(root)
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def save_queue(root: Path, items: list[dict]) -> None:
    p = queue_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in items) + ("\n" if items else ""),
                   encoding="utf-8")
    tmp.replace(p)


def add_item(
    root: Path,
    *,
    rid: str,
    image: Path,
    question: str,
    source: str | None = None,
    box: list[float] | None = None,
    lines: list[dict] | None = None,
    verbatim: str | None = None,
) -> dict:
    if not image.is_file():
        raise SystemExit(f"review image not found: {image}")
    if box is not None and not model.valid_box(box):
        raise SystemExit(f"invalid normalized box: {box!r}")
    items = [x for x in load_queue(root) if x.get("id") != rid]
    rec = {
        "id": rid,
        "source": source or "",
        "image": str(image.resolve()),
        "box": box,
        "question": question,
        "verbatim": verbatim or "",
        "lines": lines or [],
        "status": "open",
        "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    items.append(rec)
    save_queue(root, items)
    return rec


def record_answer(root: Path, rid: str, answer: str, transcription: str = "", verdict: str = "confirmed") -> dict:
    ans = {
        "id": rid,
        "verdict": verdict,
        "answer": answer,
        "transcription": transcription,
        "answered_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    ap = answers_path(root)
    ap.parent.mkdir(parents=True, exist_ok=True)
    with ap.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(ans, ensure_ascii=False) + "\n")
    items = load_queue(root)
    for it in items:
        if it.get("id") == rid:
            it["status"] = "answered"
            it["answer"] = ans
    save_queue(root, items)
    return ans


def _is_localhost_host(host: str | None) -> bool:
    if not host:
        return False
    h = host.split(":", 1)[0].strip().lower()
    return h in ("127.0.0.1", "localhost", "[::1]")


class ReviewServer:
    def __init__(self, root: Path, port: int = 0):
        self.root = root.resolve()
        self.token = secrets.token_urlsafe(16)
        self.view_state: dict = {"item_id": None, "line": None, "box": None, "updated": None}
        self.subscribers: list[queue.Queue] = []
        self.lock = threading.Lock()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), self._make_handler())
        self.port = self.httpd.server_address[1]

    def allowed_images(self) -> dict[str, Path]:
        allowed: dict[str, Path] = {}
        for it in load_queue(self.root):
            p = Path(it.get("image", ""))
            if p.is_file():
                allowed[it["id"]] = p.resolve()
        return allowed

    def broadcast(self, event: dict) -> None:
        with self.lock:
            for q in list(self.subscribers):
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/#t={self.token}"

    def write_session(self) -> Path:
        sf = session_file(self.root)
        sf.write_text(json.dumps({
            "root": str(self.root),
            "port": self.port,
            "token": self.token,
            "pid": os.getpid(),
            "url": self.url(),
        }), encoding="utf-8")
        return sf

    def _make_handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _check_host(self) -> bool:
                if not _is_localhost_host(self.headers.get("Host")):
                    self.send_error(403, "Forbidden Host header")
                    return False
                return True

            def _check_token(self, qs: dict) -> bool:
                tok = self.headers.get("X-Token") or (qs.get("t") or [""])[0]
                if not secrets.compare_digest(tok, srv.token):
                    self.send_error(401, "Invalid token")
                    return False
                return True

            def _send_json(self, obj, code: int = 200) -> None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self._check_host():
                    return
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path == "/":
                    body = _REVIEW_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if not self._check_token(qs):
                    return
                if parsed.path == "/api/queue":
                    self._send_json({"items": load_queue(srv.root)})
                elif parsed.path == "/api/view":
                    self._send_json(srv.view_state)
                elif parsed.path.startswith("/api/image/"):
                    rid = urllib.parse.unquote(parsed.path[len("/api/image/"):])
                    img = srv.allowed_images().get(rid)
                    if not img:
                        self.send_error(404, "Not found")
                        return
                    ctype = mimetypes.guess_type(img.name)[0] or "application/octet-stream"
                    data = img.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                elif parsed.path == "/api/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q: queue.Queue = queue.Queue(maxsize=32)
                    with srv.lock:
                        srv.subscribers.append(q)
                    try:
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while True:
                            try:
                                ev = q.get(timeout=15)
                                msg = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                                self.wfile.write(msg)
                                self.wfile.flush()
                            except queue.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    finally:
                        with srv.lock:
                            if q in srv.subscribers:
                                srv.subscribers.remove(q)
                else:
                    self.send_error(404, "Not found")

            def do_POST(self):
                if not self._check_host():
                    return
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if not self._check_token(qs):
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 1 << 20))
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                except json.JSONDecodeError:
                    self.send_error(400, "Invalid JSON")
                    return
                if parsed.path == "/api/view":
                    srv.view_state = {**body, "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
                    self._send_json({"ok": True})
                elif parsed.path == "/api/show":
                    srv.broadcast(body)
                    self._send_json({"ok": True, "subscribers": len(srv.subscribers)})
                elif parsed.path == "/api/answer":
                    rid = str(body.get("id") or "")
                    if not rid:
                        self.send_error(400, "Missing id")
                        return
                    ans = record_answer(
                        srv.root, rid,
                        answer=str(body.get("answer") or ""),
                        transcription=str(body.get("transcription") or ""),
                        verdict=str(body.get("verdict") or "confirmed"),
                    )
                    srv.broadcast({"type": "answered", "answer": ans})
                    self._send_json({"ok": True, "answer": ans})
                else:
                    self.send_error(404, "Not found")

        return Handler

    def serve_forever(self) -> None:
        self.write_session()
        try:
            self.httpd.serve_forever()
        finally:
            self.close()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        sf = session_file(self.root)
        if sf.exists():
            try:
                sf.unlink()
            except OSError:
                pass


def _load_session(root: Path) -> dict:
    sf = session_file(root)
    if not sf.is_file():
        raise SystemExit("no active review server for this notebook (start one with `flipgen review serve`)")
    return json.loads(sf.read_text(encoding="utf-8"))


def client_view(root: Path) -> dict:
    sess = _load_session(root)
    req = urllib.request.Request(
        f"http://127.0.0.1:{sess['port']}/api/view",
        headers={"X-Token": sess["token"]},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def client_show(root: Path, item_id: str | None = None, box: list[float] | None = None,
                say: str | None = None, lines: list[int] | None = None) -> dict:
    sess = _load_session(root)
    payload = {k: v for k, v in (("id", item_id), ("box", box), ("say", say), ("lines", lines)) if v is not None}
    req = urllib.request.Request(
        f"http://127.0.0.1:{sess['port']}/api/show",
        data=json.dumps(payload).encode("utf-8"),
        headers={"X-Token": sess["token"], "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_for_answer(root: Path, item_id: str | None = None, timeout: float = 600.0) -> dict:
    ap = answers_path(root)
    seen = len(ap.read_text(encoding="utf-8").splitlines()) if ap.is_file() else 0
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ap.is_file():
            rows = ap.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(rows) > seen:
                for line in rows[seen:]:
                    try:
                        ans = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if item_id is None or ans.get("id") == item_id:
                        return ans
                seen = len(rows)
        time.sleep(0.5)
    raise SystemExit("timed out waiting for review answer")


_REVIEW_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>flipgen Document Reviewer</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0b0e14;color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;height:100vh;display:flex;flex-direction:column;overflow:hidden;font-size:13px}
header{background:#111827;border-bottom:1px solid #1f2937;padding:8px 14px;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header h1{margin:0;font-size:14px;font-weight:700;color:#f8fafc}
.controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;font-size:12px}
.controls label{display:flex;align-items:center;gap:4px;color:#94a3b8}
.controls input[type=range]{width:74px}
.btn{background:#1e293b;color:#e2e8f0;border:1px solid #334155;border-radius:5px;padding:4px 9px;cursor:pointer;font-size:12px}
.btn:hover{background:#334155}
.btn.primary{background:#2563eb;border-color:#2563eb;color:#fff}
.main{flex:1;display:flex;min-height:0}
.stage{flex:1;position:relative;overflow:auto;display:flex;align-items:flex-start;justify-content:center;padding:16px;background:#070a0f}
canvas{max-width:100%;box-shadow:0 8px 32px rgba(0,0,0,.6);cursor:crosshair}
.callout{position:absolute;top:14px;left:50%;transform:translateX(-50%);background:#1d4ed8;color:#fff;padding:8px 14px;border-radius:8px;font-weight:600;box-shadow:0 4px 16px rgba(0,0,0,.4);display:none;z-index:20}
.side{width:360px;background:#111827;border-left:1px solid #1f2937;padding:14px;overflow:auto;display:flex;flex-direction:column;gap:12px}
.qitem{padding:8px;border:1px solid #1f2937;border-radius:6px;cursor:pointer;background:#0f172a}
.qitem.active{border-color:#3b82f6;background:#172554}
textarea,select,input[type=text]{width:100%;background:#0f172a;color:#f8fafc;border:1px solid #334155;border-radius:6px;padding:7px;font-family:inherit;font-size:13px}
.muted{color:#94a3b8}
</style>
</head>
<body>
<header>
  <h1>flipgen Document Reviewer</h1>
  <div class="controls">
    <label>Black <input id="black" type="range" min="0" max="180" value="0"></label>
    <label>White <input id="white" type="range" min="75" max="255" value="255"></label>
    <label>Gamma <input id="gamma" type="range" min="30" max="250" value="100"></label>
    <label>Channel <select id="chan"><option value="rgb">RGB</option><option value="gray">Gray</option><option value="r">Red</option><option value="g">Green</option><option value="b">Blue</option></select></label>
    <label><input id="inv" type="checkbox"> Invert</label>
    <button class="btn" id="btn-orig">Hold Original</button>
    <button class="btn" id="btn-reset">Reset</button>
  </div>
</header>
<div class="main">
  <div class="stage">
    <div id="callout" class="callout"></div>
    <canvas id="cv"></canvas>
  </div>
  <aside class="side">
    <div><div class="muted" style="font-size:11px;text-transform:uppercase;margin-bottom:6px">Queue</div><div id="qlist" style="display:flex;flex-direction:column;gap:6px"></div></div>
    <div id="detail"></div>
  </aside>
</div>
<script>
const TOKEN = new URLSearchParams(location.hash.replace(/^#/, "")).get("t") || "";
let items = [], current = null, rawImg = null, showOrig = false, highlightBox = null;
const cv = document.getElementById("cv"), ctx = cv.getContext("2d");

async function api(path, opts={}) {
  const res = await fetch(path, {...opts, headers: {"X-Token": TOKEN, "Content-Type": "application/json", ...(opts.headers||{})}});
  return res.json();
}

function draw() {
  if (!rawImg) return;
  cv.width = rawImg.naturalWidth; cv.height = rawImg.naturalHeight;
  ctx.drawImage(rawImg, 0, 0);
  if (!showOrig) {
    const bp = +document.getElementById("black").value, wp = Math.max(bp + 1, +document.getElementById("white").value);
    const gam = +document.getElementById("gamma").value / 100;
    const ch = document.getElementById("chan").value, inv = document.getElementById("inv").checked;
    const lut = new Uint8ClampedArray(256);
    for (let i = 0; i < 256; i++) {
      let v = Math.min(1, Math.max(0, (i - bp) / (wp - bp)));
      v = Math.pow(v, 1 / gam);
      if (inv) v = 1 - v;
      lut[i] = Math.round(v * 255);
    }
    const imgData = ctx.getImageData(0, 0, cv.width, cv.height);
    const d = imgData.data;
    for (let i = 0; i < d.length; i += 4) {
      let r = d[i], g = d[i+1], b = d[i+2];
      if (ch === "gray") { const m = Math.round(0.299*r + 0.587*g + 0.114*b); r = g = b = m; }
      else if (ch === "r") { g = b = r; } else if (ch === "g") { r = b = g; } else if (ch === "b") { r = g = b; }
      d[i] = lut[r]; d[i+1] = lut[g]; d[i+2] = lut[b];
    }
    ctx.putImageData(imgData, 0, 0);
  }
  const boxes = [];
  if (current?.box) boxes.push([current.box, "#f59e0b"]);
  if (highlightBox) boxes.push([highlightBox, "#38bdf8"]);
  for (const [b, col] of boxes) {
    ctx.strokeStyle = col; ctx.lineWidth = Math.max(2, cv.width / 400);
    ctx.strokeRect(b[0]*cv.width, b[1]*cv.height, (b[2]-b[0])*cv.width, (b[3]-b[1])*cv.height);
  }
}

function selectItem(it) {
  current = it; highlightBox = null;
  renderQueue();
  rawImg = new Image();
  rawImg.onload = draw;
  rawImg.src = `/api/image/${encodeURIComponent(it.id)}?t=${encodeURIComponent(TOKEN)}`;
  api("/api/view", {method: "POST", body: JSON.stringify({item_id: it.id, box: it.box})});
  document.getElementById("detail").innerHTML = `
    <div style="font-weight:700;margin-bottom:4px">${it.id} ${it.source ? "· " + it.source : ""}</div>
    <div style="margin-bottom:8px">${it.question}</div>
    ${it.verbatim ? `<div class="muted" style="margin-bottom:8px;font-style:italic">Current reading: ${it.verbatim}</div>` : ""}
    <label class="muted">Verdict</label>
    <select id="verdict"><option value="confirmed">Confirmed</option><option value="uncertain">Uncertain</option><option value="rejected">Rejected</option></select>
    <label class="muted" style="display:block;margin-top:8px">Transcription</label>
    <textarea id="trans" rows="3">${it.verbatim || ""}</textarea>
    <label class="muted" style="display:block;margin-top:8px">Answer / notes</label>
    <textarea id="ans" rows="3"></textarea>
    <button class="btn primary" id="btn-submit" style="margin-top:10px;width:100%">Submit answer</button>
  `;
  document.getElementById("btn-submit").onclick = async () => {
    await api("/api/answer", {method: "POST", body: JSON.stringify({
      id: it.id, verdict: document.getElementById("verdict").value,
      transcription: document.getElementById("trans").value, answer: document.getElementById("ans").value
    })});
    await load();
  };
}

function renderQueue() {
  document.getElementById("qlist").innerHTML = items.map(it =>
    `<div class="qitem ${current?.id===it.id?"active":""}" data-id="${it.id}"><b>${it.id}</b> <span class="muted">(${it.status})</span><div class="muted" style="font-size:11px">${it.question.slice(0,80)}</div></div>`
  ).join("") || "<div class='muted'>Queue is empty.</div>";
  document.querySelectorAll(".qitem").forEach(el => el.onclick = () => selectItem(items.find(x => x.id === el.dataset.id)));
}

async function load() {
  const data = await api("/api/queue");
  items = data.items || [];
  renderQueue();
  if (!current && items.length) selectItem(items.find(x => x.status === "open") || items[0]);
}

["black","white","gamma","chan","inv"].forEach(id => document.getElementById(id).addEventListener("input", draw));
const bo = document.getElementById("btn-orig");
bo.onmousedown = () => { showOrig = true; draw(); };
bo.onmouseup = bo.onmouseleave = () => { showOrig = false; draw(); };
document.getElementById("btn-reset").onclick = () => {
  document.getElementById("black").value = 0; document.getElementById("white").value = 255;
  document.getElementById("gamma").value = 100; document.getElementById("chan").value = "rgb";
  document.getElementById("inv").checked = false; draw();
};

const es = new EventSource(`/api/events?t=${encodeURIComponent(TOKEN)}`);
es.onmessage = e => {
  const ev = JSON.parse(e.data);
  if (ev.id) { const found = items.find(x => x.id === ev.id); if (found) selectItem(found); }
  if (ev.box) { highlightBox = ev.box; draw(); }
  if (ev.say) { const c = document.getElementById("callout"); c.textContent = ev.say; c.style.display = "block"; }
};

load();
</script>
</body>
</html>
"""
