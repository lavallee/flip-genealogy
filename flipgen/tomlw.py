"""A small, deterministic TOML writer for flipgen's own records.

Reading uses the standard library's ``tomllib``. Writing supports exactly the
shapes flipgen records use: scalar keys, lists of scalars, nested tables and
arrays of tables. Key order is preserved so a record round-trips cleanly.
"""

from __future__ import annotations

import re

_BARE = re.compile(r"^[A-Za-z0-9_-]+$")


def _key(key: str) -> str:
    return key if _BARE.match(key) else _str(key)


def _str(value: str) -> str:
    out = value.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    return f'"{out}"'


def _scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return _str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_scalar(v) for v in value) + "]"
    raise TypeError(f"unsupported TOML value {value!r}")


def _is_table(value) -> bool:
    return isinstance(value, dict)


def _is_table_array(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def dumps(data: dict) -> str:
    lines: list[str] = []
    _emit(data, [], lines)
    text = "\n".join(lines).strip("\n") + "\n"
    return re.sub(r"\n{3,}", "\n\n", text)


def _emit(table: dict, path: list[str], lines: list[str]) -> None:
    for key, value in table.items():
        if value is None or _is_table(value) or _is_table_array(value):
            continue
        lines.append(f"{_key(key)} = {_scalar(value)}")
    for key, value in table.items():
        if _is_table(value):
            sub = path + [key]
            lines.append("")
            lines.append("[" + ".".join(_key(k) for k in sub) + "]")
            _emit(value, sub, lines)
    for key, value in table.items():
        if _is_table_array(value):
            sub = path + [key]
            for item in value:
                lines.append("")
                lines.append("[[" + ".".join(_key(k) for k in sub) + "]]")
                _emit(item, sub, lines)
