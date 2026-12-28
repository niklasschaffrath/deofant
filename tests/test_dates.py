import pytest

from deofant.dates import lifetime, pick, span


def row(time, prec, rank="normal", **kw):
    return {"rank": rank, "v": [f"{time}T00:00:00Z", prec], "circa": False} | kw


@pytest.mark.parametrize("time,prec,expected", [
    ("+1553-04-09", 11, (1553, 1553)),
    ("-0044-03-15", 11, (-43, -43)),     # 44 BC
    ("-0001-00-00", 9, (0, 0)),          # 1 BC, directly before AD 1
    ("+1490-00-00", 8, (1490, 1499)),
    ("+1500-00-00", 7, (1401, 1500)),    # 15th century
    ("-0900-00-00", 7, (-899, -800)),    # 9th century BC: 900-801 BC
    ("-0500-00-00", 6, None),            # millennium: too vague
])
def test_span(time, prec, expected):
    assert span(time, prec) == expected


def test_exact_year_beats_vague_preferred_century():  # François Rabelais
    y = pick([row("+1494-01-01", 9), row("+1500-00-00", 7, "preferred")])
    assert (y.value, y.approx) == (1494, True)


def test_contradictory_years_do_not_override_preferred():  # Laozi
    y = pick([row("-0604-01-01", 9), row("-0579-00-00", 7, "preferred"), row("-0571-00-00", 9)])
    assert (y.lo, y.hi) == (-599, -500)


def test_two_vague_centuries_give_plausible_life():  # Homer
    b, d = lifetime({"P569": [row("-0900-00-00", 7)], "P570": [row("-0800-00-00", 7)]}, 2026)
    assert 0 < d.value - b.value <= 80
    assert b.approx and d.approx


def test_living_people_are_excluded():
    assert lifetime({"P569": [row("+1981-12-02", 11)]}, 2026) is None


def test_missing_birth_is_estimated_before_reign():
    b, d = lifetime({"P570": [row("+0950-00-00", 9)], "P39": [{"start": ["+0900-00-00T00:00:00Z", 9]}]}, 2026)
    assert b.value <= 880 and b.approx and d.value == 950 and not d.approx


def test_undatable():
    assert lifetime({}, 2026) is None
