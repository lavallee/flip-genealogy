"""Polite, rate-limited HTTP client for genealogy archive expediters.

Design rules:
- Generic, non-PII User-Agent (never emails, names, or phone numbers).
- Per-site PID lockfile and persistent 30-minute HTTP 429 cooldown under
  ``~/.flipgen/`` (override via ``FLIPGEN_STATE_DIR``).
- Atomic ``.part`` -> rename downloads with SHA-256 verification.
- Stops immediately on CAPTCHA / anti-bot / auth-wall responses and reports
  them to the user rather than attempting any bypass.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

USER_AGENT = f"flipgen/{__version__} (family history research tool)"
COOLDOWN_SECONDS = 30 * 60
_BOT_MARKERS = (
    "captcha", "cf-turnstile", "verify you are human", "challenge-platform",
    "g-recaptcha", "hcaptcha", "access denied", "bot protection",
)


class ArchiveBlocked(RuntimeError):
    """Raised when an archive returns a rate-limit, auth wall, or anti-bot gate."""


def state_dir() -> Path:
    base = os.environ.get("FLIPGEN_STATE_DIR")
    p = Path(base).expanduser() if base else (Path.home() / ".flipgen")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def check_cooldown(site: str) -> None:
    cd = state_dir() / f"{site}.429"
    if not cd.is_file():
        return
    try:
        until = float(cd.read_text(encoding="utf-8").strip())
    except ValueError:
        return
    rem = int(until - time.time())
    if rem > 0:
        raise ArchiveBlocked(f"{site}: in 429 cooldown for {rem}s more; wait before retrying")
    try:
        cd.unlink()
    except OSError:
        pass


def record_cooldown(site: str, seconds: int = COOLDOWN_SECONDS) -> None:
    cd = state_dir() / f"{site}.429"
    cd.write_text(str(time.time() + seconds), encoding="utf-8")


def _acquire_lock(site: str, timeout: float = 30.0) -> Path:
    lock = state_dir() / f"{site}.lock"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if lock.exists():
            try:
                pid = int(lock.read_text(encoding="utf-8").strip())
                if not _pid_alive(pid):
                    lock.unlink(missing_ok=True)
            except (ValueError, OSError):
                lock.unlink(missing_ok=True)
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return lock
        except FileExistsError:
            time.sleep(0.25)
    raise ArchiveBlocked(f"{site}: another flipgen process holds {lock}")


def _check_not_bot_wall(body: bytes, content_type: str) -> None:
    if "html" not in (content_type or "").lower():
        return
    sample = body[:8192].decode("utf-8", errors="ignore").lower()
    for marker in _BOT_MARKERS:
        if marker in sample:
            raise ArchiveBlocked(
                f"archive returned a bot/CAPTCHA challenge ({marker!r}); "
                "stop automated access and view/download the record manually in your browser"
            )


def fetch_bytes(site: str, url: str, *, delay: float = 1.0, timeout: float = 20.0,
                accept: str = "*/*", expect_json: bool = False) -> tuple[bytes, str]:
    """Fetch `url` politely under a per-site lock and cooldown check."""
    check_cooldown(site)
    lock = _acquire_lock(site)
    try:
        if delay > 0:
            last_file = state_dir() / f"{site}.last"
            if last_file.is_file():
                try:
                    elapsed = time.time() - float(last_file.read_text(encoding="utf-8").strip())
                    if elapsed < delay:
                        time.sleep(delay - elapsed)
                except ValueError:
                    pass
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = resp.headers.get("Content-Type", "")
                data = resp.read()
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 429:
                record_cooldown(site)
                raise ArchiveBlocked(f"{site}: HTTP 429 Too Many Requests (30-min cooldown set)") from None
            if exc.code in (401, 403):
                raise ArchiveBlocked(
                    f"{site}: HTTP {exc.code} (sign-in or archive access required; do not bypass)"
                ) from None
            raise RuntimeError(f"{site}: HTTP {exc.code} for {url}") from None
        finally:
            (state_dir() / f"{site}.last").write_text(str(time.time()), encoding="utf-8")

        _check_not_bot_wall(data, ctype)
        if expect_json and "html" in ctype.lower():
            raise ArchiveBlocked(f"{site}: expected JSON but received HTML (likely login or rate-limit page)")
        return data, ctype
    finally:
        lock.unlink(missing_ok=True)


def fetch_json(site: str, url: str, *, delay: float = 1.0, timeout: float = 20.0):
    data, _ = fetch_bytes(site, url, delay=delay, timeout=timeout,
                          accept="application/json", expect_json=True)
    return json.loads(data.decode("utf-8"))


def download_file(site: str, url: str, dest: Path, *, delay: float = 1.5, timeout: float = 30.0,
                  image: bool = False) -> dict:
    """Atomically download `url` to `dest`, returning custody metadata (sha256, url, bytes).

    With ``image``, refuses anything that is not a picture: some archives answer
    an expired link with a page of text and a success code."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    data, ctype = fetch_bytes(site, url, delay=delay, timeout=timeout)
    if image and not data.startswith((b"\xff\xd8", b"\x89PNG", b"II*\0", b"MM\0*", b"GIF8", b"\0\0\0\x0cjP  ", b"RIFF")):
        raise RuntimeError(f"{site}: {url} sent {ctype or 'something'} that is not an image; nothing was saved")
    part = dest.with_suffix(dest.suffix + ".part")
    part.write_bytes(data)
    part.replace(dest)
    digest = hashlib.sha256(data).hexdigest()
    return {
        "file": dest.name,
        "path": str(dest),
        "url": url,
        "content_type": ctype,
        "bytes": len(data),
        "content_hash": digest,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def write_packet_custody(folder: Path, receipts: list[dict], receipt_name: str = "held-archive.json") -> None:
    """Write ``SHA256SUMS`` and a ``held-*.json`` receipt file so
    ``flipgen import-files`` automatically verifies hashes and origin URLs."""
    sums_path = folder / "SHA256SUMS"
    existing_lines = sums_path.read_text(encoding="utf-8").splitlines() if sums_path.is_file() else []
    by_name: dict[str, str] = {}
    for line in existing_lines:
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            by_name[parts[1].lstrip("*").strip()] = parts[0]
    for r in receipts:
        by_name[r["file"]] = r["content_hash"]
    sums_path.write_text(
        "\n".join(f"{h}  {name}" for name, h in sorted(by_name.items())) + "\n",
        encoding="utf-8",
    )
    rpath = folder / receipt_name
    prev = json.loads(rpath.read_text(encoding="utf-8")) if rpath.is_file() else []
    by_file = {row["file"]: row for row in prev if isinstance(row, dict) and "file" in row}
    for r in receipts:
        by_file[r["file"]] = r
    rpath.write_text(json.dumps(list(by_file.values()), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
