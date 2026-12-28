import pytest
from fastapi.testclient import TestClient

from deofant import app as app_module
from deofant import build
from deofant.build import categorize, write
from deofant.selection import select


def person(n, birth, death, score=4.0, category="ruler", region="europe", **kw):
    return {"qid": f"Q{n}", "name_de": f"P{n}", "name_en": f"P{n}", "birth": birth, "death": death, "score": score,
            "category": category, "region": region, "image": None} | kw


def test_overview_is_spread_over_time():
    crowd = [person(i, 1800 + i, 1860 + i, 5.5) for i in range(50)]
    ancient = [person(100 + i, -3000 + 400 * i, -2940 + 400 * i, 4.0) for i in range(10)]
    chosen = select(crowd + ancient, -3500, 2026)
    assert len(chosen) == 12
    assert sum(p["birth"] < 1000 for p in chosen) >= 9


def test_window_limits_and_importance():
    people = [person(1, 100, 160, 5), person(2, 110, 170, 3), person(3, 500, 560, 6)]
    assert [p["qid"] for p in select(people, 90, 200, 1)] == ["Q1"]
    assert select(people, 1000, 1100) == []


def test_mix_of_categories():
    people = [person(i, 1500, 1570, 5) for i in range(12)] + [person(20, 1500, 1570, 4.5, "arts", "asia")]
    assert "Q20" in {p["qid"] for p in select(people, 1480, 1600)}


def test_categorize():
    labels = {"a": "poet", "b": "singer", "c": "king of Israel", "d": "philosopher", "e": "President of the Royal Society",
              "f": "physicist"}
    item = lambda *ids: [{"v": i} for i in ids]
    assert categorize({"P106": item("a", "b")}, labels) == ("arts", True)
    assert categorize({"P106": item("d"), "P39": item("c")}, labels)[0] == "ruler"
    assert categorize({"P106": item("f"), "P39": item("e")}, labels)[0] == "science"
    vital = {"level": 4, "category": "arts", "music": True}
    assert categorize({"P106": item("a", "b")}, labels, vital) == ("arts", True)
    assert categorize({"P106": item("a", "b")}, labels, vital | {"music": False}) == ("arts", False)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "DB", tmp_path / "t.sqlite")
    monkeypatch.setattr(app_module, "DB", tmp_path / "t.sqlite")
    monkeypatch.setattr(app_module, "store", app_module.Store())
    monkeypatch.delenv("DEOFANT_CONTACT", raising=False)
    with TestClient(app_module.app) as c:
        yield c


def test_api(client):
    assert client.get("/api/meta").status_code == 503
    write([person(1, 100, 160), person(2, 120, 180, category="arts", image="x.jpg")], {"x.jpg": {"thumb": "https://example.org/x"}})
    assert client.get("/api/meta").json()["count"] == 2
    q = {"from": 90, "to": 200}
    got = client.get("/api/people", params=q).json()
    assert [(p["qid"], p["image"]) for p in got] == [("Q1", False), ("Q2", True)]
    assert "score" not in got[0]
    assert [p["qid"] for p in client.get("/api/people", params=q | {"category": "arts"}).json()] == ["Q2"]
    assert client.get("/api/people", params={"from": 5, "to": 5}).status_code == 422
    assert client.get("/api/people", params={"from": "nan", "to": 5}).status_code == 422
    assert client.get("/api/image/Q1").status_code == 404
    assert client.get("/api/image/..%2f..%2fetc").status_code == 404
    assert client.get("/api/image/Q2").status_code == 503  # no contact configured, so nothing is downloaded
