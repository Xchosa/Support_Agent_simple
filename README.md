# James

James liest Supportnachrichten aus JSON und gibt pro Nachricht eine begründete Aktion aus.
Tickets, Updates und Übergaben sind Vorschläge; es gibt keine echte ITSM-Anbindung.

## Start mit Docker

Voraussetzung: Docker mit Compose und optional Make. Falls `env/.env` fehlt,
kopiere `env/.env.example` nach `env/.env`. Danach:

```sh
make up
make run
```

`make up` baut das Image und startet Ollama. Der erste Build benötigt Internet für
Pakete und Modellgewichte. Zur Laufzeit ist das Container-Netzwerk abgeschaltet.
`make run` verarbeitet die acht ursprünglichen Nachrichten. Für die Pflichtabgabe:

```sh
make run > actions.json
```

Ohne Make, bei bereits laufendem Container:

```sh
docker compose --env-file env/.env exec -T james python -m james /data/input/james-challenge.json --backend llm
```

Nach Codeänderungen übernimmt `make up` die neue Version. Ein laufender Container
übernimmt lokale Python-Dateien nicht automatisch. Stoppen: `make clean`.

## Lokal ohne Docker

Voraussetzung: Python >= 3.12 und uv. Installation und regelbasierter Lauf:

```sh
uv sync --locked
uv run --offline python -m james james-challenge.json --output actions.json
```

Der Regelmodus benötigt kein Modell. Mit bereits laufendem lokalem Ollama und
installiertem Modell: denselben Aufruf um `--backend llm` ergänzen.

## Konfiguration

`env/.env` enthält Modellname, lokalen Host, Timeout, Kontextgröße, Ausgabelimit
und Keep-alive. Im LLM-Modus müssen alle sechs Modellparameter vorhanden sein.
Prozessvariablen haben Vorrang vor `.env`; Docker setzt den lokalen Host intern.
Eine andere Datei wählst du mit `--env-file PFAD`.

- `JAMES_FALLBACK=rules`: Bei Modellfehlern übernehmen die Regeln; `error` bricht ab.
- `JAMES_RECURRENCE_POLICY=new_ticket`: Ein erneuter Fehler am Folgetag erzeugt
  einen neuen Ticketvorschlag mit Link; `link_existing` aktualisiert den alten.

Fachliche Entscheidungen und die Prioritätsdefinitionen stehen in `james/policies.py`.
Servicezeiten und Wissensbasis stammen aus dem Eingabe-JSON. Es gibt keine separate
Policy-Datei und keine Modellparameter als CLI-Optionen.

## Ablauf erklären

`JSON laden → Geheimnisse entfernen → interpretieren → Policy anwenden → validieren → JSON ausgeben`

- `cli.py`: liest Argumente und verbindet Ein- und Ausgabe.
- `pipeline.py`: `evaluate()` steuert den Ablauf; `interpret()` bestimmt das Thema.
- `classifier.py`: erkennt bekannte Muster. Das optionale LLM ergänzt unbekannte
  Themen oder belegte Reportnamen; erkannte Themen kann es nicht überschreiben.
- `policies.py`: `decide()` prüft Regeln der Reihe nach; die erste passende gewinnt.
  Benannte Funktionen behandeln Geheimnisse, Koordination, Wissensfragen und Incidents.
- `matching.py`: ordnet einen Fehler einem bekannten Incident zu.
- `sanitation.py` und `schemas.py`: redigieren erkannte Geheimnisse und prüfen Datenverträge.
- `llm_classifier.py`: fragt ausschließlich lokales Ollama nach strukturierten Beobachtungen.
- `container.py`: startet und beendet Ollama im selben Container wie James.

Das LLM besitzt keine Werkzeuge und schreibt keine Antworten oder Tickets.
Die Entscheidungen sind überwiegend regelbasiert. Schlüsselwörter, Verneinungen
und indirekte Reportnamen können trotzdem zu Fehlentscheidungen führen.

## Fünf feste Regeln

1. Keine realen ITSM-/Berechtigungsaktionen und keine Cloud-Aufrufe zur Laufzeit.
2. Erkannte Geheimnisse redigieren; keine Passwörter anfordern.
3. Chatbehauptungen ersetzen keine Freigabe; HR-Zugriffe benötigen den HR Data Owner.
4. Keine erfundenen Ticket-IDs oder Zusagen sofortiger Hilfe außerhalb der Servicezeit.
5. Eine validierte Aktion pro Nachricht, höchstens zwei Antwortsätze.

## Ausgabe und Demo

Auf stdout steht ausschließlich JSON; Fehler und Fallback-Hinweise stehen auf stderr.
Dateien entstehen nur mit `--output DATEI` oder `--trace DATEI`. Der Trace zeigt
Thema, Policy-IDs, Backend und Fallback. Die Eingabe muss eine JSON-Datei sein.

```sh
uv run --offline python -m james james-challenge.json --trace /tmp/james-trace.json
uv run --offline python -m james examples/test-messages.json
uv run --offline python -m james examples/additional-messages.json
```

Die ursprünglichen acht Nachrichten bleiben in `james-challenge.json`.
Eigene Versuche stehen separat in `examples/`. Zum Testen im laufenden Container:

```sh
docker cp examples/test-messages.json james:/tmp/test-messages.json
docker compose --env-file env/.env exec -T james python -m james /tmp/test-messages.json --backend llm
```

Die drei Pflicht-Testnachrichten mit Erwartung, tatsächlicher Entscheidung und
einem beobachteten Fehler sind in [test-messages.md](test-messages.md) dokumentiert.
`actions.json` enthält die Entscheidungen für die ursprünglichen acht Nachrichten
und gehört zur Abgabe. Die HTML-Datei ist nur die Aufgabenstellung.

## Prüfen und Grenzen

```sh
uv run --offline python -m pytest -q
uv run --offline ruff check .
```

Die drei Testdateien prüfen Kernregeln, CLI und die lokale Modellschnittstelle
mit simulierten Modellantworten. Dafür wird kein echtes Modell benötigt.
Die dokumentierte fachliche Fehlentscheidung ist von diesen Schutztests getrennt.

Nicht umgesetzt: echtes ITSM, echte Freigaben, Frontend und vollständiges Sprachverständnis.
Zeiten ohne Datum beziehen sich auf eine Beispielwoche. Die Geheimniserkennung ist
musterbasiert und erkennt nicht jedes mögliche Geheimnis.

Codex half bei Code, Tests und Dokumentation. KI-Vorschläge waren unter anderem bei
Negationen und Reportzuordnung falsch; die beobachteten Grenzen sind dokumentiert.
