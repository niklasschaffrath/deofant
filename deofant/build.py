"""Build data/deofant.sqlite from the cached Wikidata download."""
import datetime
import html
import math
import os
import re
import sqlite3
from collections import Counter

from .dates import Year, axis, lifetime
from .fetch import DATA, country_boosts, fetch, overrides
from .wikidata import COMMONS, chunks

FIRST_YEAR = -3500  # nobody known by name is older
DB = DATA / "deofant.sqlite"
VITAL_BOOST = 1.3  # for people on Wikipedia's shorter list of vital articles
THUMB_WIDTH = 330  # one of Wikimedia's standard sizes

HUMAN = re.compile(r"^human$|human biblical figure|existence is disputed|possibly fictional|legendary|semi-legendary", re.I)
LEGENDARY = re.compile(r"biblical figure|disputed|legendary|mythical|mythological|possibly|conceptual|fictional", re.I)
POP = re.compile(r"\b(singer|rapper|film actor|film actress|actor|television|film director|film producer|guitarist|record producer"
                 r"|model|footballer|athlete|player|dancer|youtuber|screenwriter|comedian|boxer|influencer)\b", re.I)
RULER_JOB = re.compile(r"\b(monarch|sovereign|ruler|emperor|empress|king|queen|sultan|pharaoh|khan|tsar)\b", re.I)
RULER_OFFICE = re.compile(
    r"^(king|queen|emperor|empress|pharaoh|sultan|shah|shahanshah|tsar|czar|khan|khagan|caliph|doge|prince|duke|grand prince|grand duke"
    r"|monarch|sovereign|roman emperor|byzantine emperor|president|prime minister|chancellor|dictator|f(ü|u)hrer|premier|head of state"
    r"|head of government|first consul|roman dictator|consul|roman consul|chairman|general secretary|lord protector|supreme leader"
    r"|regent|tenn(ō|o)|sh(ō|o)gun|maharaja|sapa inca|tlatoani|archon|strategos|satrap|stadtholder)\b"
    r"(?! consort| of (the )?(royal|academ|universit|society|senate|chamber|parliament|court|board|bundestag|national assembly|exchequer))"
    r"|\b(emperor|sultan|king|queen|monarch|caliph)$", re.I)
POP_MUSIC = re.compile(r"\b(singer|rapper|guitarist|songwriter|singer-songwriter|record producer|jazz musician|rock musician|bandleader|drummer)\b", re.I)
JOBS = {
    "religion": re.compile(r"theolog|priest|preacher|missionar|religio|prophet|\bsaint|monk|\bnun\b|bishop|\bpope\b|rabbi|imam|clergy|apostle"
                           r"|reformer|mystic|friar|deacon|abbot|abbess|evangelist|guru|bhikkhu|bible|biblical|patriarch|ulama|muhaddith|faqih", re.I),
    "philosophy": re.compile(r"philosoph|ethicist|logician|sociolog|political theorist", re.I),
    "arts": re.compile(r"writer|poet|playwright|novelist|composer|paint|sculpt|architect|artist|dramatis|essayist|pianist|organist|violinist"
                       r"|conductor|engrav|draw|author|lyricist|musician|tragedy|comedy|graphic|librettist|printmaker|fabulist|storyteller", re.I),
    "science": re.compile(r"scientist|physic|mathemat|chemi|biolog|astronom|inventor|naturalist|botan|geograph|geolog|zoolog|engineer"
                          r"|psych|econom|physiolog|surgeon|anatom|historian|cartograph|polymath|statistic|virolog|bacteri|astrolog", re.I),
}
REGIONS = {"Europe": "europe", "Asia": "asia", "Africa": "africa", "North America": "america", "South America": "america",
           "Americas": "america", "Oceania": "oceania", "Insular Oceania": "oceania", "Australian continent": "oceania"}


def values(p, prop):
    return [r["v"] for r in p.get(prop, [])]


def categorize(p, labels, vital=None):
    """(primary category, is this a pop-culture person)"""
    jobs = [labels.get(j) or "" for j in values(p, "P106")]
    offices = [labels.get(o) or "" for o in values(p, "P39")]
    pop = any(POP.search(j) for j in jobs)
    score = Counter()
    for n, job in enumerate(jobs):
        for cat, rx in JOBS.items():
            if rx.search(job):
                score[cat] += 1 + 0.5 * (n == 0)
    if any(o.lower() == "pope" for o in offices) or any("biblical" in (labels.get(i) or "") for i in values(p, "P31")):
        score["religion"] += 20
    elif any(RULER_JOB.search(j) for j in jobs) or any(RULER_OFFICE.search(o) for o in offices):
        score["ruler"] += 4
    if vital:
        pop = vital["music"] and any(POP_MUSIC.search(j) for j in jobs)
        return vital["category"], bool(pop)
    cat = max(score, key=score.get) if score else None
    return cat, pop and cat != "ruler"


def region(p, labels, continents):
    for c in values(p, "P27"):
        for cont in continents.get(c) or []:
            if r := REGIONS.get(CONTINENT_IDS.get(cont, "")):
                return r
    return None


CONTINENT_IDS = {"Q46": "Europe", "Q48": "Asia", "Q15": "Africa", "Q49": "North America", "Q18": "South America",
                 "Q828": "Americas", "Q55643": "Oceania", "Q538": "Insular Oceania", "Q3960": "Australian continent"}


def country_factor(p, place_country, boosts):
    """Boost of the country someone is a citizen of and was born in; emigrants are not affected."""
    citizen = values(p, "P27")
    born = {c for place in values(p, "P19") for c in place_country.get(place) or []}
    for country, factor in boosts.items():
        if country in citizen and (country in born or not born and set(citizen) == {country}):
            return factor
    return 1


def make_person(qid, p, count, labels, continents, override, vital, today, factor=1):
    kinds = [labels.get(k) or "" for k in values(p, "P31")]
    if not override and not any(HUMAN.search(k) for k in kinds):
        return None
    if override.get("boost") == 0:
        return None
    life = lifetime(p, today)
    if "birth" in override and "death" in override:
        b, d = axis(override["birth"]), axis(override["death"])
        life = Year(b, b - 25, b + 25, True), Year(d, d - 25, d + 25, True)
    if not life:
        return None
    birth, death = life
    legendary = override.get("legendary", any(LEGENDARY.search(k) for k in kinds))
    if birth.value < FIRST_YEAR or death.value - birth.value > (200 if legendary else 115):
        return None
    cat, pop = categorize(p, labels, vital)
    cat = override.get("category", cat)
    if birth.value < 1900 and any((labels.get(j) or "") == "composer" for j in values(p, "P106")):
        pop = False  # classical composers often count as songwriters too
    if not cat or (pop and birth.value > 1850 and not override):
        return None
    label, desc, links = p["label"], p["desc"], p["links"]
    name = label.get("en") or links.get("enwiki") or label.get("de")
    if not name:
        return None
    pics = sorted(p.get("P18", []), key=lambda r: r["rank"] != "preferred")
    return {
        "qid": qid, "name_de": label.get("de") or name, "name_en": name,
        "desc_de": desc.get("de") or desc.get("en") or "", "desc_en": desc.get("en") or "",
        "wiki_de": links.get("dewiki"), "wiki_en": links.get("enwiki"),
        "birth": birth.value, "birth_lo": birth.lo, "birth_hi": birth.hi, "birth_approx": birth.approx or bool(legendary),
        "death": death.value, "death_lo": death.lo, "death_hi": death.hi, "death_approx": death.approx or bool(legendary),
        "legendary": bool(legendary), "category": cat, "region": region(p, labels, continents),
        "sitelinks": count, "score": math.log(max(count, 1) * override.get("boost", factor) * (VITAL_BOOST if vital and vital["level"] == 4 else 1)),
        "image": pics[0]["v"] if pics and override.get("image", True) else None,
        "note_de": override.get("note_de"), "note_en": override.get("note_en"),
    }


def _text(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())[:200]


def image_info(client, files):
    """{file: thumbnail and attribution} from Commons."""
    have = client.cached([f"image:{f}" for f in files])
    todo = [f for f in files if f"image:{f}" not in have]
    for n, part in enumerate(chunks(todo, 50)):
        if n % 10 == 0:
            print(f"  images: {n * 50}/{len(todo)}", flush=True)
        d = client.get(COMMONS, action="query", titles="|".join("File:" + f for f in part), prop="imageinfo", redirects=1,
                       iiprop="url|extmetadata", iiurlwidth=THUMB_WIDTH,
                       iiextmetadatafilter="Artist|LicenseShortName|LicenseUrl|Credit|AttributionRequired")
        moved = {r["from"]: r["to"] for k in ("normalized", "redirects") for r in d["query"].get(k, [])}
        pages = {p["title"]: p for p in d["query"].get("pages", [])}
        fresh = {}
        for f in part:
            title = "File:" + f
            for _ in range(2):
                title = moved.get(title, title)
            info = (pages.get(title, {}).get("imageinfo") or [None])[0]
            meta = info.get("extmetadata") or {} if info else {}
            get = lambda k: _text((meta.get(k) or {}).get("value"))
            fresh[f"image:{f}"] = info and {
                "thumb": info.get("thumburl") or info["url"], "page": info["descriptionurl"],
                "author": get("Artist") or get("Credit"), "license": get("LicenseShortName"), "license_url": get("LicenseUrl")}
        client.store(fresh)
        have |= fresh
    return {f: have.get(f"image:{f}") for f in files}


def write(people, images):
    tmp = DB.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    cols = list(people[0]) + ["thumb", "image_page", "image_author", "image_license", "image_license_url"]
    con = sqlite3.connect(tmp)
    con.execute(f"CREATE TABLE person({', '.join(c + (' TEXT PRIMARY KEY' if c == 'qid' else '') for c in cols)})")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value)")
    for p in people:
        i = images.get(p["image"]) or {}
        row = [*p.values(), i.get("thumb"), i.get("page"), i.get("author"), i.get("license"), i.get("license_url")]
        con.execute(f"INSERT INTO person VALUES ({','.join('?' * len(cols))})", row)
    con.execute("INSERT INTO meta VALUES ('built', ?)", [datetime.date.today().isoformat()])
    con.commit()
    con.close()
    os.replace(tmp, DB)  # a running server never sees a half-written file


def main():
    client, raw, counts, labels, continents, titles, vital, place_country = fetch()
    boosts = country_boosts()
    by_id = {titles[t]: o for t, o in overrides().items() if t in titles}
    today = datetime.date.today().year
    people = [x for q, p in raw.items()
              if (x := make_person(q, p, counts.get(q) or 0, labels, continents, by_id.get(q, {}), vital.get(q), today,
                               country_factor(p, place_country, boosts)))]
    images = image_info(client, sorted({p["image"] for p in people if p["image"]}))
    write(people, images)
    print(f"{len(people)} people, {sum(bool(images.get(p['image'])) for p in people)} with image")
    for key in ("category", "region"):
        print(key, dict(Counter(p[key] for p in people)))


if __name__ == "__main__":
    main()
