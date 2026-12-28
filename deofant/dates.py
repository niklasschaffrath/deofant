"""Turn Wikidata times into years on a continuous axis.

Axis years are astronomical: 1 = AD 1, 0 = 1 BC, -1 = 2 BC.
"""
from dataclasses import dataclass
from statistics import median

TYPICAL_LIFE = 60
MAX_GUESSED_LIFE = 80


@dataclass(frozen=True)
class Year:
    value: int
    lo: int
    hi: int
    approx: bool = False


def axis(year):
    """Historical year (negative = BC, no year 0) to axis year."""
    return year + 1 if year < 0 else year


def span(time, precision):
    """(first, last) axis year covered by a Wikidata time; None if coarser than a century."""
    y = int(time[0] + time[1:].split("-")[0])
    if y == 0 or precision < 7:
        return None
    n, sign = abs(y), 1 if y > 0 else -1
    if precision >= 9:
        a = b = n
    elif precision == 8:
        a = n // 10 * 10
        a, b = max(a, 1), a + 9
    else:
        b = -(-n // 100) * 100
        a = b - 99
    lo, hi = sorted((axis(sign * a), axis(sign * b)))
    return lo, hi


def _read(row):
    s = span(*row["v"])
    # Explicit earliest/latest qualifiers narrow down a vague date.
    limits = [span(*row[k]) if k in row else None for k in ("min", "max")]
    if s is None or s[0] != s[1]:
        if all(limits) and limits[0][0] <= limits[1][1]:
            s = limits[0][0], limits[1][1]
    if s is None:
        return None
    return Year((s[0] + s[1]) // 2, *s, row.get("circa", False) or s[0] != s[1])


def pick(rows):
    """Best single year out of possibly contradictory statements."""
    read = [(r["rank"] == "preferred", y) for r in rows or [] if (y := _read(r))]
    if not read:
        return None
    best = [y for pref, y in read if pref] or [y for _, y in read]
    exact = {y.value: y for _, y in read if y.lo == y.hi}
    if all(y.lo != y.hi for y in best) and len(exact) == 1:
        y = next(iter(exact.values()))
        return Year(y.value, y.lo, y.hi, True)
    width = min(y.hi - y.lo for y in best)
    best = [y for y in best if y.hi - y.lo == width]
    lo, hi = min(y.lo for y in best), max(y.hi for y in best)
    return Year(int(median(y.value for y in best)), lo, hi, hi > lo or any(y.approx for y in best))


def _guess(value):
    return Year(value, value - 15, value + 15, True)


def lifetime(p, today):
    """(birth, death) as Years, or None if living or undatable."""
    birth, death = pick(p.get("P569")), pick(p.get("P570"))
    if birth and death:
        excess = death.value - birth.value - MAX_GUESSED_LIFE
        if excess > 0 and birth.hi > birth.lo and death.hi > death.lo:
            # Two vague centuries would otherwise add up to an implausibly long life.
            b = min(birth.value + excess // 2, birth.hi)
            birth = Year(b, birth.lo, birth.hi, True)
            death = Year(max(b + MAX_GUESSED_LIFE, death.lo), death.lo, death.hi, True)
        if death.value <= birth.value and (birth.approx or death.approx):
            mid = (birth.value + death.value) // 2
            birth, death = _guess(mid - TYPICAL_LIFE // 2), _guess(mid + TYPICAL_LIFE // 2)
        return (birth, death) if death.value > birth.value else None
    if birth:
        return (birth, _guess(birth.value + TYPICAL_LIFE)) if birth.hi < today - 120 else None

    offices = p.get("P39", [])
    start = pick([{"rank": "normal", "v": o["start"]} for o in offices if "start" in o])
    end = pick([{"rank": "normal", "v": o["end"]} for o in offices if "end" in o])
    if death:
        b = death.value - TYPICAL_LIFE
        if start and start.value < death.value:
            b = max(min(b, start.value - 20), death.value - 90)
        return _guess(b), death
    active = [y for y in (pick(p.get(k)) for k in ("P2031", "P1317", "P2032")) if y] or [y for y in (start, end) if y]
    if not active or max(y.hi for y in active) > today - 120:
        return None
    first, last = min(y.value for y in active), max(y.value for y in active)
    if last - first >= 20:
        return _guess(first - 25), _guess(last)
    mid = (first + last) // 2
    return _guess(mid - TYPICAL_LIFE // 2), _guess(mid + TYPICAL_LIFE // 2)
