"""Regenerate examples/fixtures/expected/* from examples/fixture-notebook.

Run after scripts/build_fixture.sh, review the diff, then commit. The tests
compare against these files, so an unexpected change shows up as a failure.
"""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from flipgen import checks, exports, frontier, model  # noqa: E402

FIXED_DAY = dt.date(2026, 11, 30)
OUT = REPO / "examples" / "fixtures" / "expected"


def hook(mode: str, payload: str) -> dict:
    envelope = {"protocol": "flip-filter/1", "hook": f"{mode}", "handler": "fixture",
                "input": json.loads((REPO / "examples" / "fixtures" / payload).read_text())}
    done = subprocess.run([sys.executable, "-m", "flipgen.hooks", mode], cwd=REPO,
                          input=json.dumps(envelope), capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    nb = model.load(REPO / "examples" / "fixture-notebook")
    (OUT / "tree.txt").write_text(exports.tree(nb), encoding="utf-8")
    (OUT / "tree-with-living.txt").write_text(exports.tree(nb, include_living=True), encoding="utf-8")
    (OUT / "gedcom.ged").write_text(exports.gedcom(nb, today=FIXED_DAY), encoding="utf-8")
    (OUT / "canvas-slots.json").write_text(
        json.dumps(exports.canvas_slots(nb), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (OUT / "check-output.json").write_text(
        json.dumps(hook("check", "check-input.json"), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (OUT / "frontier-output.json").write_text(
        json.dumps(hook("frontier", "frontier-input.json"), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
