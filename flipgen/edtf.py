"""The EDTF subset flipgen accepts for genealogical dates.

Accepted forms (ISO 8601-2 / EDTF level 1):

* ``1674``, ``1674-02``, ``1674-02-14``           calendar precision year/month/day
* a qualifier suffix ``?`` (uncertain), ``~`` (approximate), ``%`` (both)
* intervals ``1669-12-31/1670-12-30``, open ends ``../1696`` (before) and
  ``1700/..`` (after)
* the one-of range ``[1669..1676]``, read like an interval

Every date becomes a closed range of days ``lo..hi`` (either end may be None
for an open interval). Approximate dates widen by ``APPROX_YEARS`` on each
side, so plausibility checks never fire on an "about" date unless the whole
widened range is impossible.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass

APPROX_YEARS = 2
_POINT = re.compile(r"^(?P<y>\d{4})(?:-(?P<m>\d{2})(?:-(?P<d>\d{2}))?)?(?P<q>[?~%])?$")
PRECISIONS = ("day", "month", "year", "range", "before", "after")


class EDTFError(ValueError):
    pass


@dataclass(frozen=True)
class EDate:
    text: str
    lo: dt.date | None
    hi: dt.date | None
    precision: str
    approximate: bool = False
    uncertain: bool = False

    @property
    def exact_day(self) -> bool:
        return self.precision == "day" and not (self.approximate or self.uncertain)

    def year(self) -> int | None:
        if self.lo and self.hi and self.lo.year == self.hi.year:
            return self.lo.year
        return None


def _shift_years(d: dt.date, years: int) -> dt.date:
    year = d.year + years
    if year < 1:
        return dt.date(1, 1, 1)
    day = min(d.day, calendar.monthrange(year, d.month)[1])
    return dt.date(year, d.month, day)


def _point(text: str) -> EDate:
    m = _POINT.match(text)
    if not m:
        raise EDTFError(f"not an EDTF date: {text!r}")
    y = int(m["y"])
    q = m["q"] or ""
    try:
        if m["d"]:
            lo = hi = dt.date(y, int(m["m"]), int(m["d"]))
            precision = "day"
        elif m["m"]:
            month = int(m["m"])
            lo = dt.date(y, month, 1)
            hi = dt.date(y, month, calendar.monthrange(y, month)[1])
            precision = "month"
        else:
            lo, hi = dt.date(y, 1, 1), dt.date(y, 12, 31)
            precision = "year"
    except ValueError as exc:
        raise EDTFError(f"impossible calendar date {text!r}: {exc}") from None
    approximate = q in ("~", "%")
    uncertain = q in ("?", "%")
    if approximate:
        lo, hi = _shift_years(lo, -APPROX_YEARS), _shift_years(hi, APPROX_YEARS)
    return EDate(text, lo, hi, precision, approximate, uncertain)


def parse(text: str) -> EDate:
    raw = str(text).strip()
    if not raw:
        raise EDTFError("empty date")
    if raw.startswith("[") and raw.endswith("]") and ".." in raw:
        a, b = raw[1:-1].split("..", 1)
        return _interval(raw, a, b)
    if "/" in raw:
        a, b = raw.split("/", 1)
        return _interval(raw, a, b)
    return _point(raw)


def _interval(raw: str, a: str, b: str) -> EDate:
    a, b = a.strip(), b.strip()
    start = None if a in ("", "..") else _point(a)
    end = None if b in ("", "..") else _point(b)
    if start is None and end is None:
        raise EDTFError(f"interval with two open ends: {raw!r}")
    if start and end and start.lo > end.hi:
        raise EDTFError(f"interval ends before it starts: {raw!r}")
    precision = "range" if start and end else ("before" if end else "after")
    return EDate(
        raw, start.lo if start else None, end.hi if end else None, precision,
        bool((start and start.approximate) or (end and end.approximate)),
        bool((start and start.uncertain) or (end and end.uncertain)),
    )


def birth_range_from_age(event: EDate, age: int) -> tuple[dt.date | None, dt.date | None]:
    """A stated age in completed years at an event dated ``event`` puts birth
    in (event - (age+1) years, event - age years]. Uses the event's own range."""
    lo = hi = None
    if event.lo is not None:
        lo = _shift_years(event.lo, -(age + 1)) + dt.timedelta(days=1)
    if event.hi is not None:
        hi = _shift_years(event.hi, -age)
    return lo, hi


def years_between(earlier: dt.date, later: dt.date) -> float:
    return (later - earlier).days / 365.2425


def fmt_range(lo: dt.date | None, hi: dt.date | None) -> str:
    left = lo.isoformat() if lo else ".."
    right = hi.isoformat() if hi else ".."
    return f"{left}/{right}"


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def human(text: str) -> str:
    """Archive style: '14 Feb 1674', 'Feb 1674', '1674', 'about 1652',
    'probably 1896', 'between 1669 and 1676', 'before 1696'."""
    try:
        d = parse(text)
    except EDTFError:
        return str(text)
    raw = d.text
    if d.precision in ("range", "before", "after"):
        parts = raw.strip("[]").replace("..", "/" if raw.startswith("[") else "..").split("/")
        a = human(parts[0]) if parts[0] not in ("", "..") else ""
        b = human(parts[1]) if len(parts) > 1 and parts[1] not in ("", "..") else ""
        if d.precision == "before":
            return f"before {b}"
        if d.precision == "after":
            return f"after {a}"
        return f"between {a} and {b}"
    m = _POINT.match(raw)
    y, mo, dd, q = m["y"], m["m"], m["d"], m["q"] or ""
    if dd:
        base = f"{int(dd)} {MONTHS[int(mo) - 1]} {y}"
    elif mo:
        base = f"{MONTHS[int(mo) - 1]} {y}"
    else:
        base = y
    if q == "~":
        return f"about {base}"
    if q == "?":
        return f"probably {base}"
    if q == "%":
        return f"probably about {base}"
    return base
