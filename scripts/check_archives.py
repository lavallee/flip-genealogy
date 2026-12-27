#!/usr/bin/env python3
"""Check the archive guide's records against its rules. No network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flipgen import guide  # noqa: E402

recs = guide.load()
only = set(sys.argv[1:])
bad = [p for p in guide.problems(recs) if not only or p.split(":")[0].split()[0] in only]
print("\n".join(bad))
print(f"{len(recs)} records, {len(bad)} problem(s)")
sys.exit(bool(bad))
