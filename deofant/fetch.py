"""Download everything the build step needs into the cache."""
import tomllib
from pathlib import Path

from .wikidata import Client

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MIN_SITELINKS = 40


def _any(prop, *ids):
    return "haswbstatement:" + "|".join(f"{prop}={i}" for i in ids)


# (query, how many of the most relevant hits to consider)
SEARCHES = [
    (_any("P106", "Q116", "Q2304859", "Q1097498", "Q39018"), 3000),              # monarch, sovereign, ruler, emperor
    (_any("P39", "Q37110", "Q842606", "Q19546", "Q268218", "Q39018"), 1500),     # pharaoh, Roman emperor, pope, ...
    (_any("P106", "Q372436", "Q82955"), 2000),                                   # statesperson, politician
    (_any("P106", "Q4964182"), 2000),                                            # philosopher
    (_any("P106", "Q1234713", "Q15995642", "Q42857", "Q2142783", "Q432386", "Q219477"), 2000),  # theologian, prophet, ...
    (_any("P31", "Q20643955", "Q21070568"), 1000),                               # biblical / disputed existence
    (_any("P106", "Q36180", "Q49757", "Q214917", "Q6625963"), 2500),             # writer, poet, playwright, novelist
    (_any("P106", "Q36834"), 1000),                                              # composer
    (_any("P106", "Q1028181", "Q1281618", "Q42973"), 1500),                      # painter, sculptor, architect
    (_any("P106", "Q901", "Q169470", "Q170790", "Q593644", "Q864503", "Q11063", "Q39631", "Q205375"), 2500),
]

# Curated by Wikipedia editors: about 2,000 (level 4) and 15,000 (level 5) most important people.
# Entertainers, athletes, explorers, military and jurists are left out on purpose.
VITAL_PAGES = {
    "Politicians and leaders": "ruler",
    "Religious figures": "religion",
    "Philosophers, historians, political and social scientists": "philosophy",
    "Writers and journalists": "arts",
    "Artists, musicians, and composers": "arts",
    "Scientists, inventors, and mathematicians": "science",
}
MUSIC_PAGE = "Artists, musicians, and composers"

TIME_PROPS = ("P569", "P570", "P1317", "P2031", "P2032")
ITEM_PROPS = ("P31", "P106", "P39", "P27", "P19")


def _qualifier_times(st, prop):
    return [q["datavalue"]["value"] for q in st.get("qualifiers", {}).get(prop, []) if "datavalue" in q]


def _time(v):
    return [v["time"], v["precision"]]


def reduce_person(e):
    claims = e.get("claims", {})
    out = {
        "label": {k: v["value"] for k, v in e.get("labels", {}).items()},
        "desc": {k: v["value"] for k, v in e.get("descriptions", {}).items()},
        "links": {k: v["title"] for k, v in e.get("sitelinks", {}).items() if k in ("dewiki", "enwiki")},
    }
    for p in (*TIME_PROPS, *ITEM_PROPS, "P18"):
        rows = []
        for st in claims.get(p, []):
            if st["rank"] == "deprecated" or "datavalue" not in st["mainsnak"]:
                continue
            v = st["mainsnak"]["datavalue"]["value"]
            row = {"rank": st["rank"]}
            if p in TIME_PROPS:
                row["v"] = _time(v)
                row["circa"] = "P1480" in st.get("qualifiers", {})
                for name, q in (("min", "P1319"), ("max", "P1326")):
                    if t := _qualifier_times(st, q):
                        row[name] = _time(t[0])
            elif p == "P18":
                row["v"] = v
            else:
                row["v"] = v["id"]
                if p == "P39":
                    for name, q in (("start", "P580"), ("end", "P582")):
                        if t := _qualifier_times(st, q):
                            row[name] = _time(t[0])
            rows.append(row)
        if rows:
            out[p] = rows
    return out


def wikipedia_count(e):
    skip = ("commonswiki", "specieswiki", "metawiki", "sourceswiki", "wikidatawiki")
    return sum(k.endswith("wiki") and k not in skip for k in e.get("sitelinks", {}))


def _config():
    return tomllib.loads((DATA / "overrides.toml").read_text())


def overrides():
    return {k: v for k, v in _config().items() if k != "country_boost"}


def country_boosts():
    return _config().get("country_boost", {})


def vital_people(client):
    """{qid: {level, category, music}} from the level 5 topic pages; level 4 marks the most important."""
    root = "Wikipedia:Vital articles/Level"
    top = set(client.linked_items(f"{root} 4/People"))
    out = {}
    for page, category in VITAL_PAGES.items():
        found = client.linked_items(f"{root} 5/People/{page}")
        print(len(found), "vital", page, flush=True)
        if len(found) < 200:
            raise RuntimeError(f"'{page}' lists too few people; the page has probably moved")
        for q in found:
            out.setdefault(q, {"level": 4 if q in top else 5, "category": category, "music": page == MUSIC_PAGE})
    return out


def fetch(max_age_days=30):
    c = Client(DATA / "cache.sqlite", max_age_days)
    ids = {}
    for q, limit in SEARCHES:
        found = c.search(q, limit)
        print(len(found), q, flush=True)
        ids |= dict.fromkeys(found)
    vital = vital_people(c)
    ids |= dict.fromkeys(vital)
    titles = c.ids_by_title(list(overrides()))
    for t in overrides():
        if t not in titles:
            print(f"WARNING: override {t!r} not found")
    ids |= dict.fromkeys(titles.values())
    counts = c.entities(ids, "count", "sitelinks", wikipedia_count)
    keep = [i for i, n in counts.items() if (n or 0) >= MIN_SITELINKS or i in titles.values()]
    print(f"{len(ids)} candidates, {len(keep)} kept", flush=True)
    people = c.entities(keep, "person", "labels|descriptions|claims|sitelinks", reduce_person, "de|en")
    people = {k: v for k, v in people.items() if v}

    refs = {r["v"] for p in people.values() for prop in ("P31", "P106", "P39", "P27") for r in p.get(prop, [])}
    labels = c.entities(sorted(refs), "label", "labels", lambda e: e.get("labels", {}).get("en", {}).get("value", ""))
    countries = {r["v"] for p in people.values() for r in p.get("P27", [])}
    first = lambda prop: lambda e: [s["mainsnak"]["datavalue"]["value"]["id"] for s in e.get("claims", {}).get(prop, [])
                                    if "datavalue" in s["mainsnak"] and s["rank"] != "deprecated"]
    continents = c.entities(sorted(countries), "continent", "claims", first("P30"))
    boosted = country_boosts()
    birthplaces = {r["v"] for p in people.values() if any(r["v"] in boosted for r in p.get("P27", [])) for r in p.get("P19", [])}
    place_country = c.entities(sorted(birthplaces), "country", "claims", first("P17"))
    return c, people, counts, labels, continents, titles, vital, place_country


if __name__ == "__main__":
    fetch()
