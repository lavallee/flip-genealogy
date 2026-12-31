"""A local, recoverable edit for a privately held notebook on a POSIX filesystem.

Run canonical commands on a complete copy. Guard against other writers,
back up only files that will change, then publish one file at a time.
An interrupted commit leaves its journal beside the notebook. Readers
are not locked out and can see intermediate states during a commit.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import tempfile

from .importer import sha256


def fingerprint(path: Path) -> str | None:
    if path.is_symlink():
        raise ValueError(f"refusing a symbolic link at {path}")
    if path.exists() and not path.is_file():
        raise ValueError(f"expected a regular file at {path}")
    return sha256(path) if path.exists() else None


def inventory(book: Path) -> dict[str, str]:
    files = {}
    for folder, dirs, names in os.walk(book, onerror=_raise):
        base = Path(folder)
        if base == book and ".git" in dirs:
            dirs.remove(".git")
        if base != book and (".git" in names or ".git" in dirs):
            raise ValueError(f"cannot stage a nested repository at {base}")
        if any((base / d).is_symlink() for d in dirs):
            raise ValueError(f"cannot stage a symbolic link under {base}")
        for name in names:
            path = base / name
            if path == book / ".git":
                continue
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"expected a regular file at {path}")
            files[path.relative_to(book).as_posix()] = sha256(path)
    return files


def _raise(exc):
    raise exc


@contextmanager
def locked(book: Path):
    if os.name != "posix":
        raise ValueError("staged edits require a POSIX filesystem and directory locks")
    import fcntl

    fd = os.open(book, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another edit is in progress") from None
        yield
    finally:
        os.close(fd)


def _file(root: Path, name: str) -> Path:
    part = Path(name)
    if (not part.parts or part.is_absolute() or ".git" in part.parts or ".." in part.parts
            or str(part) != name or (root / part).resolve() != root / part):
        raise ValueError(f"invalid notebook location {name!r}")
    return root / name


def _put(dest: Path, source: Path | None, before: str | None, after: str | None):
    if source is None:
        if fingerprint(dest) != before:
            raise ValueError(f"concurrent change at {dest}")
        dest.unlink()
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        shutil.copy2(source, tmp)
        if sha256(tmp) != after or fingerprint(dest) != before:
            raise ValueError(f"concurrent change at {dest}")
        if before is None:
            os.link(tmp, dest)
        else:
            tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def _journal(book: Path) -> Path:
    return book.with_name(f".{book.name}.pending-edit")


def pending(book: Path) -> bool:
    path = _journal(book.resolve())
    return path.exists() or path.is_symlink()


def _restore(book: Path, journal: Path):
    if journal.is_symlink() or not journal.is_dir():
        raise ValueError("no pending edit to restore")
    data = json.loads(_file(journal, "changes.json").read_text(encoding="utf-8"))
    if data.get("root") != str(book):
        raise ValueError("this is not the journal for this notebook")
    todo = []
    for name, (before, after) in data["changes"].items():
        dest = _file(book, name)
        current = fingerprint(dest)
        if before == current:
            continue
        previous = _file(journal, "before/" + name) if before else None
        if current != after or (previous and fingerprint(previous) != before):
            raise ValueError(f"preserve the concurrent change at {dest}. Review {journal}")
        todo.append((dest, previous, after, before))
    for row in reversed(todo):
        _put(*row)


def _done(journal: Path, scratch: Path):
    # Move the complete journal out of the way before disposing of it.
    journal.rename(scratch / "finished")


def recover(book: Path):
    """Restore only files still identical to a pending write. Retain external changes."""
    book = book.resolve()
    journal = _journal(book)
    with locked(book), tempfile.TemporaryDirectory(dir=book.parent) as tmp:
        _restore(book, journal)
        _done(journal, Path(tmp))


def _commit(book: Path, trial: Path, before: dict, after: dict, validate):
    changes = {k: (before.get(k), after.get(k)) for k in sorted(before.keys() | after.keys())
               if before.get(k) != after.get(k)}
    scratch = trial.parent
    journal = _journal(book)
    pending = scratch / "pending"
    pending.mkdir(mode=0o700)
    for name, (old, _) in changes.items():
        if old is not None:
            backup = pending / "before" / name
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_file(book, name), backup)
            if fingerprint(backup) != old:
                raise ValueError(f"{name} changed before sync")
    (pending / "changes.json").write_text(json.dumps(dict(root=str(book), changes=changes)), encoding="utf-8")
    if inventory(book) != before:
        raise ValueError("the notebook changed during the edit. Try again on the new version")
    validate()
    if not changes:
        return
    if journal.exists() or journal.is_symlink():
        raise ValueError(f"another pending edit at {journal}")
    pending.rename(journal)
    try:
        for name, (old, new) in changes.items():
            _put(_file(book, name), _file(trial, name) if new else None, old, new)
        if inventory(book) != after:
            raise ValueError("the notebook changed during the write")
        validate()
    except BaseException:
        _restore(book, journal)
        _done(journal, scratch)
        raise
    _done(journal, scratch)


def run(book: Path, inputs: list[Path], edit, *, write: bool):
    """edit(trial, write) returns a callable that rechecks the original inputs."""
    book = book.resolve()
    with locked(book):
        journal = _journal(book)
        if journal.exists() or journal.is_symlink():
            raise ValueError(f"interrupted edit at {journal}. Review before recovery")
        fixed = {p: fingerprint(p) for p in inputs}
        if not write:
            recheck = edit(book, False)
            if any(fingerprint(p) != digest for p, digest in fixed.items()):
                raise ValueError("an input file changed during preview")
            recheck()
            return
        with tempfile.TemporaryDirectory(dir=book.parent, prefix=".prepare-") as tmp:
            trial = Path(tmp) / book.name
            before = inventory(book)
            shutil.copytree(book, trial, symlinks=True, ignore=shutil.ignore_patterns(".git"))
            if inventory(trial) != before:
                raise ValueError("the notebook changed while making the working copy")
            recheck = edit(trial, True)

            def validate():
                if any(fingerprint(p) != digest for p, digest in fixed.items()):
                    raise ValueError("an input file changed during the edit")
                recheck()

            _commit(book, trial, before, inventory(trial), validate)
