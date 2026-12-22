"""Rebuild a private explorer from a local notebook and a companion Git remote."""
import argparse
import fcntl
import gzip
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path

from . import companion, model, site


def extract(repo, target):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

    git("fetch", "--no-tags", "origin", "main")
    revision = git("rev-parse", "FETCH_HEAD")
    with tempfile.TemporaryFile() as stream:
        subprocess.run(["git", "-C", repo, "archive", revision], stdout=stream, check=True)
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            for item in archive:
                if not (item.isfile() or item.isdir()) or any(
                        part.startswith(".") for part in Path(item.name).parts):
                    raise ValueError(f"Unsupported archive entry: {item.name}")
                archive.extract(item, target, filter="data")
    return revision


def refresh(state):
    config = tomllib.loads((state / "config.toml").read_text())
    root = Path(config["root"]).resolve()
    notebook = root / "notebooks" / config["notebook"]
    with tempfile.TemporaryDirectory(dir=state) as temp:
        output = Path(temp) / "site"
        archive = output / "companion"
        revision = extract(state / "archive", archive)
        nb = model.load(notebook)
        if not nb.people or not (root / "sources").is_dir():
            raise ValueError("Missing people or sources")
        bios = sorted(Path(config["bios"]).glob("*/bios"))
        if not bios:
            raise ValueError("No supplemental biography notebooks")
        site.export_site(nb, output, archive_root=root, bio_notebooks=[b.parent for b in bios],
                         title=config["title"], tree_names=config.get("tree_names"))
        if config.get("books"):
            (output / "books").symlink_to(Path(config["books"]).resolve(strict=True))
        datafile = output / "data.json"
        data = json.loads(datafile.read_text())
        extra = companion.catalog(archive, revision, data["people"])
        if not extra["stories"] or not extra["files"]:
            raise ValueError("Empty companion archive")
        for pid, names in config.get("visuals", {}).items():
            if pid in data["people"] and not data["people"][pid]["hidden"]:
                data["people"][pid]["visuals"] = [
                    "visuals/" + name for name in names if "visuals/" + name in extra["files"]]
        data["companion"] = extra
        datafile.write_text(json.dumps(data, ensure_ascii=False))
        (output / "data.json.gz").write_bytes(gzip.compress(datafile.read_bytes(), compresslevel=5))
        current = state / "current"
        previous = current.resolve() if current.is_symlink() else None
        release = state / ("release-" + Path(temp).name)
        output.rename(release)
        link = Path(temp) / "link"
        link.symlink_to(release)
        link.replace(current)
        for old in state.glob("release-tmp*"):
            if old not in (release, previous) and old.is_dir() and not old.is_symlink():
                shutil.rmtree(old)
        print(revision, len(data["people"]), "people,", len(extra["files"]), "files,",
              len(extra["stories"]), "stories")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    state = parser.parse_args().state.resolve()
    os.umask(0o077)
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        refresh(state)
