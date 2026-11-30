"""flip-filter/1 entry point: ``python3 -m flipgen.hooks check|frontier``.

Reads one JSON envelope on stdin ({protocol, hook, handler, input}), writes one
JSON object on stdout. Read-only by construction: it loads genealogy/ files and
``flip snapshot`` output, and never writes a file or calls a mutating command.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROTOCOL = "flip-filter/1"


def _root(payload: dict) -> Path:
    scope = payload.get("scope") or {}
    root = Path(str(scope.get("root") or "")).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root  # flip runs handlers with cwd = bundle root
    return root.resolve()


def main(argv: list[str]) -> int:
    from . import checks, frontier, model

    mode = argv[0] if argv else ""
    envelope = json.loads(sys.stdin.read() or "{}")
    payload = envelope.get("input", envelope)
    scope = payload.get("scope") or {}
    if scope.get("kind") not in (None, "notebook"):
        print(json.dumps({"protocol": PROTOCOL, "decline": True,
                          "reason": "genealogy checks run at notebook scope only",
                          "findings": [], "items": []}))
        return 0
    root = _root(payload)
    if not model.is_notebook_root(root):
        print(json.dumps({"protocol": PROTOCOL, "decline": True,
                          "reason": f"{root} is not a flip notebook", "findings": [], "items": []}))
        return 0
    try:
        nb = model.load(root)
    except (RuntimeError, OSError, ValueError) as exc:
        if mode == "check":
            print(json.dumps({"protocol": PROTOCOL, "findings": [{
                "level": "ERROR", "code": "notebook-unreadable", "path": "index.md",
                "message": f"genealogy check could not read the notebook: {exc}"}]}))
            return 0
        print(json.dumps({"protocol": PROTOCOL, "decline": True, "reason": str(exc)}))
        return 0
    if mode == "check":
        found, summary = checks.run(nb)
        print(json.dumps({"protocol": PROTOCOL, "findings": found, "summary": summary},
                         ensure_ascii=False))
    elif mode == "frontier":
        if not nb.people:
            print(json.dumps({"protocol": PROTOCOL, "decline": True,
                              "reason": "no genealogy records in this notebook"}))
            return 0
        print(json.dumps({"protocol": PROTOCOL, "items": frontier.items(nb)}, ensure_ascii=False))
    else:
        print(f"usage: python3 -m flipgen.hooks check|frontier", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
