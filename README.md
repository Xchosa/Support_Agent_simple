# James Support Decision Engine

James liest Supportnachrichten und exportiert genau eine begründete Entscheidung pro Nachricht.
Alle Ticket- und Handover-Aktionen sind **Vorschläge einer Offline-Simulation**. Es werden keine
ITSM-Tickets erstellt, Menschen benachrichtigt oder Berechtigungen geändert.

## Start in zwei Befehlen

Voraussetzungen: Python >= 3.12 und [uv](https://docs.astral.sh/uv/). Die Installation benötigt
einmalig Internet oder einen bereits gefüllten Paketcache; der Betrieb danach nicht.

```sh
uv sync --locked
uv run --offline python -m james james-challenge.json --output actions.json
```

Nach Installation geht auch `.venv/bin/python -m james james-challenge.json --output actions.json`;
unter Windows `.venv\Scripts\python.exe`. Dadurch wird zum Start kein Paketmanager benötigt.

## Kleines lokales Ollama-Modell

Die vorhandene `env/.env` wird für `--backend llm` geladen. Prozessvariablen haben Vorrang vor
der Datei; explizite CLI-Optionen haben Vorrang vor beiden. Relevant sind ausschließlich
`OLLAMA_HOST`, `OLLAMA_GENERATION_MODEL`, `OLLAMA_CONTEXT_LENGTH`, `OLLAMA_MAX_TOKENS`,
`OLLAMA_TIMEOUT` und `OLLAMA_KEEP_ALIVE`. `.env.example` zeigt eine lokale Konfiguration.
`LLM_PROVIDER=openrouter` und Cloud-Schlüssel aus der vorhandenen Datei werden bewusst ignoriert,
weil die Challenge Cloud-Aufrufe ausschließt. Die ursprüngliche `.env` wurde nicht verändert.

Einmalige Vorbereitung: Ollama starten und `ollama pull deepseek-r1:1.5b` ausführen. Das Modell
ist auf diesem Rechner bereits heruntergeladen. James lädt zur Laufzeit keine Modelle nach.

```sh
uv run --offline python -m james james-challenge.json --backend llm --host http://localhost:11434 --output actions.json --trace artifacts/traces-ollama.json
```

Der Host in der vorhandenen `.env` lautet `http://ollama:11434`, ein Docker-Service-Name.
Für Ausführung auf dem Host ist deshalb die explizite `--host`-Option nötig. In einem passenden
Container-Netzwerk kann sie entfallen. Mit `--env-file anderer/pfad/.env`, `--model qwen2.5:0.5b`
oder `--timeout 90` lässt sich die Konfiguration überschreiben; das jeweilige Modell muss lokal
installiert sein. `--fallback rules` ist Standard und meldet die Zahl der Rückfälle; mit
`--fallback error` bricht James beim ersten ungültigen/unverfügbaren Modellergebnis ab.

Ollamas [strukturierte Ausgaben](https://docs.ollama.com/capabilities/structured-outputs) über
[`/api/chat`](https://docs.ollama.com/api/chat) begrenzen die Ausgabe auf ein Pydantic-Schema.
James prüft anschließend Inhalt und Belege selbst. Kleine Modelle bleiben unzuverlässig:
Schema-konformes JSON beweist weder fachliche Richtigkeit noch eine korrekte Incident-Zuordnung.

## Verarbeitung und Entscheidungen

`Loader → Redaktion → Interpretation → Policies/Matching → Templates → Validierung → atomarer Export`

- JSON ist die Referenz. Der HTML-Adapter liest ausschließlich das Element `#raw-json`.
- Das LLM liefert nur Intent, Reportnamen und eine Textstelle. Es erhält keine Tools und erzeugt
  keine Antworten, Prioritäten oder Aktionen. Regelmäßig erkannte Intents behalten Vorrang;
  belegte zusätzliche Reports oder unbekannte Intents können ergänzt werden.
- Entscheidungen verwenden Inhalt und zeitlichen Kontext, niemals Message-IDs. Verarbeitung
  erfolgt innerhalb einer Fixture-Woche chronologisch, Ausgabe in Originalreihenfolge.
- Vorhandene Incidents werden nur bei passendem Report, Symptom und zeitlicher Verfügbarkeit
  verknüpft. Mehrdeutige Kandidaten führen zur Rückfrage. Neue Vorschläge bekommen keine Ticket-ID.
- Ein erneuter Nightly-Fehler am nächsten Tag wird standardmäßig als neuer Vorschlag mit Link
  auf den früheren Vorfall behandelt. `link_existing` ist eine explizite alternative Policy.
- Bei mehreren Reports entsteht höchstens eine Aktion; neue Reportprobleme erhalten einen
  separaten Vorschlag mit dem bekannten Incident als Link. Die Beschreibung bewahrt beide Anliegen.

Servicezeiten werden aus `context.service_hours` gelesen: unterstützter Vertrag ist etwa
`Mon to Fri, 07:00 to 18:00.` mit optionalem Folgetext. Beginn ist eingeschlossen, Ende ausgeschlossen;
Übernachtintervalle und nicht unterstützte Formate werden abgelehnt. Es werden keine Kalenderdaten
oder Zeitzonen erfunden.

Die natürlichsprachlichen Prioritätsdefinitionen müssen den unterstützten Definitionen entsprechen.
Für Änderungen `config/policies.example.json` kopieren, `priority_definitions` an den neuen Input
angleichen und die vier Kategorien in `priority_mapping` explizit anpassen:

```sh
uv run --offline python -m james james-challenge.json --policy-file config/policies.example.json
```

Neue Freigabeprozesse und beliebige KB-Prosa werden nicht automatisch zu ausführbaren Regeln.
Unbekannte Verfahren erfordern einen bewussten Parser-/Policy-Ausbau oder eine Rückfrage.

## Fünf verbindliche Regeln

1. Keine Cloud-Aufrufe, kein Cloud-Fallback und keine echten ITSM-/Berechtigungsaktionen.
2. Erkannte Geheimnisse werden vor Modellaufruf, Export und Trace redigiert; niemals Passwörter anfordern.
3. Chatbehauptungen erteilen keine Rechte; HR-Zugriffe benötigen den HR Data Owner.
4. Keine erfundenen Ticket-IDs oder Zusagen sofortiger menschlicher Hilfe außerhalb der Servicezeit.
5. Jeder Export ist schema-validiert, enthält genau eine Aktion pro Nachricht und höchstens zwei Antwortsätze.

Secret-Erkennung ist heuristisch: beliebige unmarkierte Geheimnisse sind nicht zuverlässig erkennbar.
Produktiv wären zusätzlich DLP, Datenminimierung und ein institutionell freigegebener Recovery-Prozess nötig.

## Verifikation und Evaluation

```sh
uv run --offline python -m pytest -q
uv run --offline ruff check .
uv run --offline ruff format --check .
uv run --offline python scripts/evaluate.py
uv run --offline python scripts/evaluate.py --backend llm --host http://localhost:11434
```

`tests/custom_messages.json` enthält drei eigene Nachrichten und vorab festgelegte Expertenlabels.
`artifacts/evaluation-rules.json` und `artifacts/evaluation-llm.json` enthalten die tatsächlich
gemessenen Ergebnisse einschließlich Pass/Fail, Priorität, Links, Fallback und Latenz.
Die Fehleranalyse steht in [tests/test_messages.md](tests/test_messages.md).
Das ist ein kleines Evaluationsset, kein statistisch belastbarer Qualitätsnachweis.

Das Regelbackend wird im Test mit verbotenen Socket-Verbindungen ausgeführt. Zusätzlich wurden
beide Backends mit `uv run --offline python scripts/offline_check.py` (für Ollama zusätzlich
`--backend llm`) real geprüft: acht Nachrichten, keine externen Netzwerkversuche, kein Fallback.
Das Skript blockiert externe DNS- und Socket-Aufrufe im James-Python-Prozess. Der Host und der
separate Ollama-Daemon sind dabei nicht durch eine Betriebssystem-Firewall isoliert.
Das LLM-Backend erlaubt ausschließlich lokale HTTP-Endpunkte und deaktiviert Proxy-Nutzung und Redirects.

Der finale reale Lauf mit `deepseek-r1:1.5b` verarbeitet alle acht Originalnachrichten ohne Fallback.
Beide Backends erzielen auf den drei eigenen fachlichen Testfällen 2/3 Erfolge. Details und Grenzen
der Nachweise stehen in [docs/verification.md](docs/verification.md).

Fehler erzeugen Exitcode 2 und keine teilweise überschriebene Aktionsdatei. Rohfehler werden nicht
ausgegeben, weil Pydantic und Provider darin Eingabetexte wiederholen können. Bei Problemen zuerst
Dateischema, `.env`-Variablennamen, lokale Erreichbarkeit, Modellinstallation und `--timeout` prüfen.
Trace und Aktionsdatei werden jeweils atomar ersetzt; beide Dateien zusammen sind keine Transaktion.

## KI-Nutzung und bekannte Grenzen

Codex hat Code, Tests und Dokumentation erstellt; ein unabhängiger KI-Review hat Fehler bei Negationen,
Incident-Matching und Kontextzuordnung aufgedeckt, die durch Regressionstests abgesichert wurden.
Das kleine Ollama-Modell wird tatsächlich lokal ausgeführt, entscheidet aber nicht autoritativ;
indirekte Reportreferenzen und ungewöhnliche Formulierungen bleiben eine dokumentierte Fehlerquelle.

Bewusst nicht umgesetzt: optionales Frontend, PydanticAI-Abhängigkeit, reales ITSM und ein frei handelnder
Agent. Für den einzigen strukturierten Modellaufruf genügt ein kleiner HTTP-Adapter. Der CLI-Kern und
die originalen Quelldateien bleiben die Grundlage einer späteren lokalen Demo.
