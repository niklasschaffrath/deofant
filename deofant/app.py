"""Web server: serves the frontend, the selection API and cached thumbnails."""
import asyncio
import datetime
import os
import sqlite3
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .build import DB
from .fetch import DATA, ROOT
from .selection import select
from .wikidata import user_agent

IMAGES = DATA / "images"


class Store:
    """All people in memory; reloaded when the importer replaces the database."""
    mtime = None
    people: list[dict] = []
    built = None

    def load(self):
        try:
            mtime = DB.stat().st_mtime_ns
        except FileNotFoundError:
            raise HTTPException(503, "No database yet. Run: python -m deofant.build")
        if mtime != self.mtime:
            con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            self.people = [dict(r) for r in con.execute("SELECT * FROM person")]
            self.built = con.execute("SELECT value FROM meta WHERE key='built'").fetchone()[0]
            con.close()
            self.by_id = {p["qid"]: p for p in self.people}
            self.mtime = mtime
        return self


store = Store()
downloads = asyncio.Semaphore(2)  # Wikimedia allows two parallel media downloads
paused_until = 0.0


@asynccontextmanager
async def lifespan(app):
    app.state.http = None
    if os.environ.get("DEOFANT_CONTACT"):
        app.state.http = httpx.AsyncClient(headers={"User-Agent": user_agent()}, timeout=20, follow_redirects=True)
    yield
    if app.state.http:
        await app.state.http.aclose()


app = FastAPI(title="deofant", lifespan=lifespan)


def public(p):
    hidden = ("image", "thumb", "score", "region")
    return {k: v for k, v in p.items() if k not in hidden} | {"image": bool(p["thumb"])}


@app.get("/api/meta")
def meta():
    s = store.load()
    return {"start": min(p["birth"] for p in s.people), "end": datetime.date.today().year,
            "count": len(s.people), "built": s.built}


@app.get("/api/people")
def people(start: float = Query(alias="from", allow_inf_nan=False), end: float = Query(alias="to", allow_inf_nan=False),
           limit: int = Query(12, ge=1, le=12), category: list[str] = Query([])):
    if end <= start:
        raise HTTPException(422, "'to' must be after 'from'")
    pool = store.load().people
    if category:
        pool = [p for p in pool if p["category"] in category]
    return [public(p) for p in select(pool, start, end, limit)]


@app.get("/api/image/{qid}")
async def image(qid: str):
    """Thumbnail, downloaded from Commons on first use and then served locally."""
    global paused_until
    p = store.load().by_id.get(qid)
    if not p or not p["thumb"]:
        raise HTTPException(404)
    path = IMAGES / qid
    if not path.exists():
        async with downloads:
            if not path.exists():
                if app.state.http is None or time.time() < paused_until:
                    raise HTTPException(503, "Image not cached")
                try:
                    r = await app.state.http.get(p["thumb"])
                except httpx.HTTPError:
                    raise HTTPException(502)
                if r.status_code == 429:
                    wait = r.headers.get("retry-after", "")
                    paused_until = time.time() + (int(wait) if wait.isdigit() else 60)
                if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
                    raise HTTPException(502)
                IMAGES.mkdir(exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(r.content)
                tmp.replace(path)
    head = path.open("rb").read(12)
    kind = ("image/png" if head.startswith(b"\x89PNG") else "image/gif" if head.startswith(b"GIF")
            else "image/webp" if head[8:12] == b"WEBP" else "image/jpeg")
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "public, max-age=604800"})


app.mount("/", StaticFiles(directory=ROOT / "web" / "public", html=True))
