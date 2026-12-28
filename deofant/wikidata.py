"""Throttled Wikimedia API client with a persistent response cache."""
import json
import os
import sqlite3
import time
from pathlib import Path

import httpx

WIKIDATA = "https://www.wikidata.org/w/api.php"
ENWIKI = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
MIN_INTERVAL = 1.5  # seconds between requests
SLOW_PAUSE = 5  # pause after a request that took over a second (Wikimedia robot policy)


def user_agent():
    """Wikimedia requires contact details (URL, email or wiki user) in the User-Agent."""
    contact = os.environ.get("DEOFANT_CONTACT", "").strip()
    if not contact:
        raise SystemExit("Set DEOFANT_CONTACT to a URL, email or wiki user; Wikimedia blocks anonymous clients.")
    return f"deofant/0.1 ({contact}) httpx/{httpx.__version__}"


def chunks(seq, n):
    seq = list(seq)
    return [seq[i:i + n] for i in range(0, len(seq), n)]


class Client:
    def __init__(self, cache_path: Path, max_age_days: float = 30):
        self.db = sqlite3.connect(cache_path)
        self.db.execute("CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, fetched REAL, body TEXT)")
        self.max_age = max_age_days * 86400
        self.http = httpx.Client(headers={"User-Agent": user_agent()}, timeout=60)
        self.ready = 0.0  # earliest time for the next request

    def cached(self, keys):
        """Fresh cache entries for the given keys."""
        out, limit = {}, time.time() - self.max_age
        for part in chunks(keys, 500):
            marks = ",".join("?" * len(part))
            for k, body in self.db.execute(
                    f"SELECT key, body FROM cache WHERE fetched > ? AND key IN ({marks})", [limit, *part]):
                out[k] = json.loads(body)
        return out

    def store(self, items: dict):
        now = time.time()
        self.db.executemany("INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                            [(k, now, json.dumps(v, ensure_ascii=False)) for k, v in items.items()])
        self.db.commit()

    def get(self, url, **params):
        params |= {"format": "json", "formatversion": 2, "maxlag": 5}
        for attempt in range(8):
            time.sleep(max(0, self.ready - time.time()))
            wait = min(300, 10 * 2 ** attempt)
            try:
                started = time.time()
                r = self.http.get(url, params=params)
                slow = time.time() - started > 1
                self.ready = time.time() + (SLOW_PAUSE if slow else MIN_INTERVAL)
                if r.status_code == 200:
                    data = r.json()
                    if "error" not in data:
                        return data
                    reason = data["error"].get("code")
                    if reason not in ("maxlag", "ratelimited", "cirrussearch-too-busy-error"):
                        raise RuntimeError(f"API error: {data['error']}")
                elif r.status_code == 429 or r.status_code >= 500:
                    reason = f"HTTP {r.status_code}"
                else:
                    r.raise_for_status()
                    raise RuntimeError(f"unexpected HTTP {r.status_code}")
                retry = r.headers.get("retry-after", "")
                if retry.isdigit():
                    wait = max(wait, int(retry))
            except httpx.TransportError as e:
                reason = repr(e)
            print(f"  waiting {wait}s ({reason})", flush=True)
            time.sleep(wait)
        raise RuntimeError(f"giving up on {url} after repeated errors")

    def search(self, query, limit):
        """QIDs matching a CirrusSearch query, most relevant first."""
        key = f"search:{limit}:{query}"
        hit = self.cached([key])
        if hit:
            return hit[key]
        ids, offset = [], 0
        while len(ids) < limit:
            d = self.get(WIKIDATA, action="query", list="search", srsearch=query, srnamespace=0,
                         srlimit=min(500, limit - len(ids)), sroffset=offset, srprop="")
            ids += [x["title"] for x in d["query"]["search"]]
            if "continue" not in d:
                break
            offset = d["continue"]["sroffset"]
        self.store({key: ids})
        return ids

    def entities(self, ids, kind, props, reduce, languages="en"):
        """{qid: reduce(entity)}; only the reduced form is cached."""
        ids = list(dict.fromkeys(ids))
        have = self.cached([f"{kind}:{i}" for i in ids])
        todo = [i for i in ids if f"{kind}:{i}" not in have]
        for n, part in enumerate(chunks(todo, 50)):
            if n % 20 == 0:
                print(f"  {kind}: {n * 50}/{len(todo)}", flush=True)
            d = self.get(WIKIDATA, action="wbgetentities", ids="|".join(part), props=props, languages=languages)
            # Redirected entities come back under their new id; key them by the requested one.
            fresh = {}
            for k, e in d["entities"].items():
                asked = e.get("redirects", {}).get("from", k)
                fresh[f"{kind}:{asked}"] = None if "missing" in e else reduce(e)
            self.store(fresh)
            have |= fresh
        return {i: have.get(f"{kind}:{i}") for i in ids}

    def linked_items(self, title):
        """QIDs of all articles linked from an English Wikipedia page."""
        key = f"links:{title}"
        hit = self.cached([key])
        if hit:
            return hit[key]
        ids, more = {}, {}
        while True:
            d = self.get(ENWIKI, action="query", titles=title, generator="links", gplnamespace=0, gpllimit=500,
                         redirects=1, prop="pageprops", ppprop="wikibase_item", **more)
            for p in d.get("query", {}).get("pages", []):
                if qid := p.get("pageprops", {}).get("wikibase_item"):
                    ids[qid] = True
            if "continue" not in d:
                break
            more = d["continue"]
        self.store({key: list(ids)})
        return list(ids)

    def ids_by_title(self, titles):
        """{enwiki title: qid}; titles without an item are absent."""
        key = "titles:" + "|".join(titles)
        hit = self.cached([key])
        if hit:
            return hit[key]
        out = {}
        for part in chunks(titles, 50):
            d = self.get(WIKIDATA, action="wbgetentities", sites="enwiki", titles="|".join(part),
                         props="sitelinks", sitefilter="enwiki")
            for e in d["entities"].values():
                if "missing" not in e:
                    out[e["sitelinks"]["enwiki"]["title"]] = e["id"]
        self.store({key: out})
        return out
