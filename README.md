# deofant

Geschichte im Überblick: eine zoombare Zeitleiste, die zu jedem Zeitraum die bis zu 12 wichtigsten Personen zeigt.

## Einrichten

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
export PATH="$PWD/.venv/bin:$PATH"          # enthält auch node und npm
(cd web && npm install && npm run build)    # web/src/app.ts -> web/public/app.js
```

Wikimedia verlangt eine Kontaktangabe (URL, E-Mail oder Wiki-Benutzer) in jeder Anfrage:

```sh
export DEOFANT_CONTACT=https://github.com/niklasschaffrath/deofant
```

## Daten importieren

```sh
python -m deofant.build
```

- Der erste Lauf dauert wegen der Drosselung etwa eine Stunde. Nach einem Abbruch macht ein neuer Aufruf dort weiter.
- Antworten liegen 30 Tage in `data/cache.sqlite`. Ein monatlicher Cronjob genügt.
- Die Website liest nur `data/deofant.sqlite`. Der Import ersetzt diese Datei am Ende in einem Schritt; der Server lädt sie selbst neu.

## Starten

```sh
uvicorn deofant.app:app --port 8000
```

Vorschaubilder lädt der Server beim ersten Anzeigen von Wikimedia Commons und speichert sie in `data/images/`.
Ohne `DEOFANT_CONTACT` erscheinen nur bereits gespeicherte Bilder.

## Auswahl

- Kandidaten: die relevantesten Treffer der Wikidata-Suche je Berufsgruppe und Amt (`deofant/fetch.py`), ergänzt um Wikipedias kuratierte „Vital articles“, ab 40 Wikipedia-Sprachversionen.
- Wichtigkeit: Anzahl der Sprachversionen. Abzüge sorgen für eine Mischung aus Zeiten, Kategorien und Weltregionen (`deofant/selection.py`).
- Ausgeschlossen: Lebende, reine Gottheiten und Popkultur ab Geburtsjahr 1850.
- Korrekturen von Hand: `data/overrides.toml`.

## Tests

```sh
pytest
```
