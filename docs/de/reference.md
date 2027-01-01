# Referenz zu hih-kit

Deutsche Übersetzung, maßgeblich ist der englische Text: [reference.md](../reference.md). Einstieg: [README](../../README.de.md), [Leitfaden](guide.md).

Methode, Formate und Regeln stehen in [hih-spec](https://github.com/ocenox/hih-spec), eingebunden als Submodul `spec/`. Das Kit setzt sie nur um: Schemas und Regeln (`spec/schema`, `spec/rules`) werden zur Laufzeit gelesen.

## Stand

**hih-kit 0.13 erfüllt hih-spec 0.7.12**, alle 159 Konformitätsfälle (schema, transition, message, work_item, annotation, lint). Pro Projekt arbeitet das Kit im **lokalen Modus** (Dateien im Repository) oder im **Server-Modus** gegen hih-server (REST-API `/api/v1`). Dazu kommen der lokale MCP-Server `hih-mcp`, eine GitLab-CI-Vorlage und der Schutz des ADL (hih-spec 0.6, „ADL as guardrail“): Lint-Regel HIH011 im Merge Request und Hooks, durch die Agenten ADRs nur vorschlagen, aber nie annehmen können (strenger Modus pro Projekt mit `adl_protection`, siehe „ADRs und Agenten“). Tree-sitter-Index, das Status-Gate (keine Umsetzung ohne `verified`) und OIDC folgen später.

## Installation

Python 3.12 oder neuer. Zur Verwendung in einem Projekt:

```
python3 -m venv .venv
.venv/bin/pip install "hih-kit[mcp] @ git+https://github.com/ocenox/hih-kit.git"
.venv/bin/hih --version
```

Die Pakete liegen nicht auf PyPI, ein einfaches `pip install hih-kit` funktioniert also nicht. Zur Entwicklung am Kit selbst:

```
git clone --recurse-submodules https://github.com/ocenox/hih-kit.git    # oder: git submodule update --init
cd hih-kit
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,mcp]'      # ohne den MCP-Server: '.[dev]'
.venv/bin/hih --version
```

Laufzeitabhängigkeiten: `jsonschema`, `pyyaml`, `markdown-it-py`, `tree-sitter` mit den Grammatiken der Sprachen; der REST-Client verwendet nur die Standardbibliothek (`urllib`). Das Extra `[mcp]` bringt das offizielle MCP SDK (`mcp` 2.x) für `hih-mcp` mit. Im Wheel liegen Schemas und Regeln unter `hih_core/_spec/`; die Konformitätsfälle gibt es nur im Repository.

## CLI

Alle Befehle arbeiten im nächstgelegenen Verzeichnis mit `.hih/` (vom aktuellen Verzeichnis aufwärts), lokal oder mit Server, je nach `store` in `.hih/config.yml`. Im lokalen Modus werden Akteure als `<kind>:<name>` angegeben (`human:petra.po`, `requirements_agent:hih-requirements`, `coding_agent:hih-coding`) oder über `HIH_ACTOR`. Im Server-Modus bestimmt der Server den Akteur anhand des API-Schlüssels; `--actor` und `--role` haben dort keine Wirkung.

| Befehl | Zweck |
|---|---|
| `hih init [--name] [--level 0-3] [--languages php,python] [--include 'src/**'] [--claude-md] [--ci] [--adl-protection propose\|locked] [--server URL [--server-project SLUG]]` | `.hih/` (ADL, Lessons, `config.yml`, `knowledge/config.yml`) und `hih/` anlegen; mit `--server` Server-Modus (kein `hih/`); mit `--ci` `.gitlab-ci.yml` (Include von `ci/hih.gitlab-ci.yml`) und `.gitlab/CODEOWNERS` (`/.hih/adl/`, aus `ci/CODEOWNERS.example`), vorhandene Dateien bleiben unverändert |
| `hih new --title … --what … --why … [--file sections.yaml] [--work-item gitlab:#12] --actor …` | neue HIH (`draft`) mit zufälliger ID, `base_commit` = aktueller HEAD; im Server-Modus ist `--work-item <key>` Pflicht |
| `hih show <ID> [--thread] [--format yaml\|json]` | eine HIH und ihre Nachrichten anzeigen |
| `hih update <ID> --file sections.yaml --actor …` | Abschnitte in `draft`/`in_review` ändern (Version +1, `null` löscht) |
| `hih validate [<ID> …]` | HIHs, Threads, ADRs, Lessons und Konfiguration gegen die Schemas prüfen |
| `hih transition <ID> <name> --actor … [--role …] [--reason …]` | Übergang nach `rules/status-machine.yaml`; Freigabeentscheidungen (`verify`, `reject`, `accept`, `falsify`, `rework`) werden als Nachricht `verification_result` aufgezeichnet; `--reason` ist Pflicht bei `reject`, `falsify` und `rework`, optional bei `verify` und `accept` |
| `hih message <ID> --file message.yaml [--actor …] [--revised hih.yaml]` | typisierte Nachricht nach `rules/messages.yaml` (`question`, `answer`, `deviation`, `hih_revision`, `implementation_report`, `verification_result`, `comment`); die CLI ergänzt `id`, `hih`, `hih_version`, `created_at` |
| `hih lint [--files …] [--diff <base>] [--hih <ID>] [--format text\|json\|codeclimate]` | Regeln HIH001–HIH011 (HIH007 und HIH011 nur mit `--diff`) |
| `hih lint --hook pre-tool\|post-edit\|stop` | Hook-Modus für Claude Code (liest das Hook-JSON von stdin) |
| `hih status [--format json]` | Board nach Phasen, Lessons, ADL |
| `hih inbox [--all <directory>] [--format json]` | was auf die Entscheidung eines Menschen wartet: vorgeschlagene ADRs (zuerst die, auf die sich eine HIH bezieht), offene Fragen, Rückfragen aus der Umsetzung, Freigaben und Abnahmen, jeweils mit dem nächsten Befehl; `--all` für alle Projekte unter einem Verzeichnis |
| `hih gui […]` | dieselbe Liste als Oberfläche im Browser, zum Ansehen, Bearbeiten und Entscheiden; separates Paket [hih-gui](https://github.com/ocenox/hih-gui) |
| `hih adr new --title … [--scope …] [--supersedes ADR-0003] [--origin LL-…]` | ADR mit der nächsten Nummer (`proposed`) |
| `hih adr accept <ADR-ID> …` | einen oder mehrere ADRs annehmen (`proposed` → `accepted`), alle oder keinen; nur für Menschen, der Hook verweigert Agenten den Befehl |
| `hih adr revise <ADR-ID>` | angenommenen ADR überarbeiten: legt eine Kopie in `.hih/adr-revisions/` an; die angenommene Fassung gilt weiter, bis ein Mensch die neue annimmt |
| `hih adr reject <ADR-ID>` | Überarbeitung verwerfen, die angenommene Fassung bleibt; nur für Menschen |
| `hih adr checked <ADR-ID> …` | angenommene ADRs wurden gegen bestehenden Code und HIHs geprüft |
| `hih lesson new --file lesson.yaml` | eine Lesson mit zufälliger ID anlegen |
| `hih login [--server URL] [--key-stdin]` | einen API-Schlüssel einfügen, über `GET /me` prüfen und speichern |
| `hih logout [--server URL]`, `hih whoami [--format json]` | den Schlüssel entfernen; Akteur, Projekt und Scopes anzeigen (Schlüssel nur maskiert) |
| `hih export --json [--base <commit>] [--no-adl] [-o file]` | Annotationsexport mit ADL nach `annotation-export.schema.json`; mit `--base` ein Delta (`base_commit`, `files`) |
| `hih guide [--lang de]` | den Leitfaden ausgeben: woraus die Spezifikation besteht, inline oder Markdown, gute Annotationen, Einrichtung |
| `hih docs [-o <directory>]` | die Spezifikation, die im Code steht, als Markdown nach `docs_folder` (`.hih/config.yml`, Standard `hihSpec`) schreiben, für das Repository (siehe „Lesbare Spezifikation“) |
| `hih docs --check` | nichts schreiben; Exit-Code `1`, wenn die Dateien nicht zum Code passen; mit `--if-used` geschieht in Projekten, die sie nicht führen, nichts |
| `hih docs --open`, `hih docs --html <file>` | dasselbe als eine HTML-Seite zum Lesen, mit ADRs, HIHs, Lücken und Suche |
| `hih index [--push] [--base <commit>]` | den Export erzeugen; mit `--push` an den Server senden, zusammen mit der lesbaren Spezifikation |
| `hih search <text> [--mode fts\|semantic\|hybrid] [--key intent] [--limit n] [--format json]` | Projektwissen durchsuchen: Server-Index plus lokal geänderte Dateien, lokal Volltext |
| `hih conformance [path]` | die Konformitätsfälle der Spec ausführen |

Exit-Codes: `0` ok, `1` durch die Regeln abgelehnt (auch `state_not_editable`, `invalid_document` und im Server-Modus 403/409/422) oder Lint-Fehler oder ungültige Dateien, `2` Hook-Modus mit Lint-Fehlern, `3` Aufruf-, Konfigurations-, Anmelde- oder Verbindungsfehler.

Ein Durchlauf:

```
hih init --name shop --level 2 --languages python --include 'src/**'
ID=$(hih new --title "Tiered discount" --what "…" --why "…" --actor requirements_agent:hih-requirements)
# der Requirements Agent vervollständigt hih/$ID/hih.yaml (Akzeptanz- und Falsifikationskriterien, ADRs, erwartete Annotationen)
hih transition $ID submit --actor requirements_agent:hih-requirements
hih transition $ID verify --actor human:petra.po --role stakeholder
hih message $ID --file report.yaml --actor coding_agent:hih-coding     # Typ: implementation_report
hih transition $ID accept --actor human:arch.anton --role architect
```

### Lesbare Spezifikation

**Wie man sie schreibt und einrichtet: [guide.md](guide.md)**, in jedem Projekt mit `hih guide --lang de`.

Die dauerhafte Spezifikation ist der Code mit seinen Annotationen plus das ADL. `hih docs` macht sie lesbar, in zwei Formen:

- **Markdown** gehört ins Repository, in den Ordner `docs_folder` aus `.hih/config.yml` (Standard `hihSpec`), damit `git diff` zeigt, wie sich die Spezifikation ändert. `README.md` beginnt mit `overview.hih.md` (allgemeine Beschreibung, Platzhalter aus dem Code gefüllt) und listet alle Teile auf, `rules.md` enthält alle Invarianten und Grenzen, `decisions.md` zeigt, wo der Code auf die einzelnen ADRs und HIHs verweist, und `code/` hat eine Datei pro Quelldatei. Derselbe Code ergibt immer denselben Text: keine Zeitangabe, kein Commit, keine Zeilennummer, kein Status. Dateien gelöschter Quellen verschwinden beim nächsten Lauf; Dateien, die `hih docs` nicht erzeugt hat, werden weder geändert noch gelöscht, der Ordner kann also auch eigene Texte enthalten. `hih docs --check` ist für CI und Prüfskripte gedacht.
- **HTML** (`--open`, `--html`) ist eine einzelne Datei ohne Server und Netzwerkzugriff, zum Lesen und Suchen. Sie enthält zusätzlich den Text der ADRs und HIHs, Links zu den Zeilen in GitLab oder GitHub und Lücken: angenommene ADRs ohne Stelle im Code, fehlende erwartete Annotationen, unbekannte IDs. `--open` schreibt sie nach `.hih/build/`, das Git ignoriert.

Beide enthalten die annotierten Symbole mit dem Kommentartext um die `@hih`-Zeilen herum. Aus Sidecar-Dateien (`<file>.hih.md`) wird der ganze Text übernommen. Code ohne Annotationen erscheint nicht.

**API:** Jedes Projekt mit einer API muss ein OpenAPI-Dokument haben (hih-spec 0.7.6). Dokumente (3.0 oder 3.1, JSON oder YAML), die unter `openapi` in `.hih/config.yml` eingetragen sind, werden zum Abschnitt „API“. Das Projekt erzeugt sie aus seinem Code; `hih docs` liest sie nur. Das Markdown verlinkt sie, die HTML-Seite zeigt Operationen, Parameter, Eingaben, Antworten und Typen.

### Lint

- Eingaben: `.hih/knowledge/config.yml` (Level, Sprachen, Pfade, `required`), ADL aus `.hih/adl/`, bekannte HIHs aus `hih/`.
- **Aktive HIH** für HIH006/HIH007: `--hih` > Umgebungsvariable `HIH_ACTIVE` > `active_hih` in `.hih/config.yml` > die einzige HIH im Status `verified`.
- Parser: alle Sprachen über Tree-sitter, fehlertolerant, ohne Regex und ohne fremde Laufzeitumgebung. Mit Symbolnamen nach hih-spec: PHP, TypeScript/JavaScript (auch TSX/JSX), Python, Java, C# (`///` mit `<hih key>` oder einer kanonischen Zeile), C, C++, Go, Rust, Bash, SQL (auch Dialekte, über die Tokenfolge `CREATE … <name>`), HCL/Terraform (Adressen wie `aws_s3_bucket.logs`). Nur auf Dateiebene: HTML, CSS, Markdown, YAML.
- Sidecar-Datei `<file>.hih.md` (Markdown, `@hih`-Zeilen, Abschnitte `## <kind>: <symbol>`): für Dateien ohne Anbindung (Prolog, COBOL, JSON …) und für Dateien unter `sidecar.include` in `.hih/knowledge/config.yml` (Altcode, generierter Code, Code von Dritten). Bei Sprachen mit Grammatik prüft Lint die Symbole gegen die Quelldatei; HIH010 meldet Wissen an der falschen Stelle.
- HIH011 (seit hih-spec 0.6): Ändert der Diff (`--diff <base>`, auch gelöschte Dateien) gleichzeitig `.hih/adl/` und andere Dateien, gibt es pro geänderter ADL-Datei einen Fehler in Zeile 1. Ein Diff nur unter `.hih/adl/` (separater ADR-MR) ist erlaubt.
- Regeln, denen eine benötigte Eingabe (`needs`) fehlt, werden übersprungen und im Bericht unter `skipped_rules` genannt.
- CI (GitLab Code Quality): `hih lint --diff origin/main --format codeclimate > gl-code-quality-report.json`, fertig als Vorlage in `ci/hih.gitlab-ci.yml` (siehe unten).
- Im Server-Modus kommt die HIH-Liste vom Server. Ist der Server nicht erreichbar, meldet `hih lint` das auf stderr und überspringt HIH004, HIH006 und HIH007 (`skipped_rules`).

## Server-Modus

Ein Projekt arbeitet entweder lokal oder mit hih-server, nie gemischt (hih-spec 0.3, `schema/project-config.schema.json`):

```yaml
# .hih/config.yml
spec: '0.7'
project: greenfield-todo
store: server
server:
  url: https://hih.example.com     # without /api/v1
  project: greenfield-todo           # optional, default: project
```

Einrichten und anmelden:

```
hih init --name greenfield-todo --level 2 --languages python --include 'src/**' --server https://hih.example.com
hih login            # den API-Schlüssel vom Server einfügen (dort anlegen), verdeckte Eingabe
hih whoami           # Akteur (z. B. coding_agent:…), Projekt, Scopes
hih new --title … --what … --why … --work-item 23
```

- HIHs, Nachrichten und Lessons liegen nur auf dem Server; ADL (`.hih/adl/`) und Wissenskonfiguration bleiben in Git, `hih adr new` schreibt lokal.
- Keine lokale Kopie, kein Schreib-Cache: Ohne Verbindung schlägt jeder Schreibvorgang mit „Server … not reachable“ fehl.
- **Zugang:** `HIH_API_KEY` aus der Umgebung hat Vorrang, sonst `~/.config/hih/credentials.yaml` (oder `$XDG_CONFIG_HOME/hih/`), Modus 0600, pro Server-URL. Der Schlüssel steht nie in `.hih/config.yml` und wird nie ausgegeben (`whoami` zeigt nur die ersten sechs Zeichen).
- Der Server bestimmt den Akteur anhand des Schlüssels und setzt die Gewaltenteilung durch: Ein Schlüssel für einen Coding Agent kann keine HIH ändern und nichts freigeben.

### API-Vertrag, den das Kit erwartet

Basis `<server.url>/api/v1`, `Authorization: Bearer <key>`, JSON. Antworten dürfen in `{"data": …}` verpackt sein; eine HIH darf als Dokument oder als `{"document": …}` kommen.

| Aufruf | Befehl im Kit | Erwartung |
|---|---|---|
| `GET /me` | `login`, `whoami`, Standardautor | `{actor: {kind, name, role?}, project: {slug}?, scopes: [...], key?: {name, expires_at}}` |
| `GET /projects/{slug}/hihs?status=` | `status`, `lint`, `hih_list` | Liste von HIH-Dokumenten |
| `POST /projects/{slug}/work-items/{key}/hih` | `new` | Body `{title, requirement: {what, why}, base_commit?, …sections}`; Antwort HIH, `ETag` |
| `GET /hihs/{id}` | `show`, vor jedem Schreibvorgang | HIH-Dokument, `ETag: "v<version>"` |
| `PATCH /hihs/{id}` | `update`, `hih_update_section` | Body `{sections: {…}}` (`null` entfernt), `If-Match: "v<version>"` |
| `POST /hihs/{id}/transitions/{name}` | `transition` | Body `{reason?, note?}`, `If-Match`; Antwort `{transition, from, to, version, message?}` oder HIH. Der Server legt Freigabeentscheidungen (`verify`, `reject`, `accept`, `falsify`, `rework`) als `verification_result` an; `reason` entfällt, wenn keine Begründung angegeben wurde |
| `GET\|POST /hihs/{id}/messages` | `show --thread`, `message` | Nachricht ohne `id`/`created_at`, mit `hih_version`; `hih_revision` mit `revision.content`; `If-Match`. Antwort `{accepted, transition, status_after, blocked_after, version_after, message: {id}}` oder HIH |
| `GET\|POST /projects/{slug}/lessons` | `status`, `lesson new` | Lesson ohne `id`; Antwort Lesson mit `id` |
| `GET /projects/{slug}/adrs` | `adl_query` ohne lokales ADL | Liste von `{frontmatter, body?, path?}` oder ADR-Frontmatter |
| `POST /projects/{slug}/ingest` | `index --push` | Body = Annotationsexport |
| `PUT /projects/{slug}/docs` | `index --push` | `{repository, branch, commit, html}`: die Seite aus `hih docs --html`; bei `store: server` ohne HIHs, ihre IDs führen zum Server |
| `POST /projects/{slug}/adrs/{key}/checked` | `adr checked` | auf dem Server angenommener ADR wurde geprüft |
| `GET /projects/{slug}/search?q=&mode=&key=&limit=` | `search`, `knowledge_search` | Liste von Treffern mit `key, value, note?, file, line, symbol?, target_kind, score` (oder `target`) |

Fehler: `{error, guard?, conflicting_hih?, message, details?}`. 422 (Regelverletzung), 409 (`stale_version`) und 403 (Policy oder Scope, ohne Code als `forbidden`) werden zu „rejected: …“ mit Exit-Code 1; 401 (ungültiger Schlüssel), 404, 412 ohne Code (`If-Match` fehlt oder ist falsch) und Verbindungsfehler werden zu Exit-Code 3.

## MCP-Server `hih-mcp`

Lokaler MCP-Server über stdio (Extra `[mcp]`), derselbe Store wie bei der CLI: lokal die Dateien, im Server-Modus ein Proxy zu hih-server mit dem Schlüssel des Benutzers. Projektverzeichnis: `HIH_PROJECT_DIR`, sonst `CLAUDE_PROJECT_DIR`, sonst das Arbeitsverzeichnis.

| Tool | Zweck |
|---|---|
| `hih_get(id, thread?)`, `hih_list(status?)` | HIHs lesen, auflisten |
| `hih_update_section(id, sections, actor?)` | Abschnitte in `draft`/`in_review` ersetzen |
| `hih_transition(id, name, reason?, note?, actor?, role?)` | Statusübergang; `reason` ist Pflicht bei `reject`, `falsify` und `rework` |
| `hih_message(id, message, actor?, role?)` | typisierte Nachricht, `hih_revision` mit `revision.content` |
| `adl_query(text?, status?, id?)` | ADRs durchsuchen oder einen ADR mit seinem Text lesen |
| `lesson_create(lesson)` | eine Lesson anlegen |
| `knowledge_search(query, mode?, key?, limit?)` | Projektwissen durchsuchen; im Server-Modus mit den Dateien, die lokal gegenüber dem Default-Branch geändert sind |

Nur der lokale Modus braucht `actor` (oder `HIH_ACTOR`). Manueller Start: `.venv/bin/hih-mcp`.

## CI-Vorlage (GitLab)

`ci/hih.gitlab-ci.yml` einbinden:

```yaml
include:
  - remote: https://raw.githubusercontent.com/ocenox/hih-kit/main/ci/hih.gitlab-ci.yml
```

- `hih-lint`: in Merge Requests `hih lint --diff origin/<target branch>`, sonst das ganze Projekt; Bericht `gl-code-quality-report.json` als Code-Quality-Artefakt.
- `hih-docs`: `hih docs --check --if-used`, also nur in Projekten, die die erzeugte Spezifikation führen.
- `hih-index`: nur auf dem Default-Branch, `hih index --push` mit der CI-Variable `HIH_API_KEY` (Schlüssel mit Scope `ingest`, maskiert und geschützt). Server und Projekt kommen aus `.hih/config.yml` (`server.url`), auch bei `store: local`.
- Variablen: `HIH_KIT_PIP` (pip-Quelle, Standard: `git+https://github.com/ocenox/hih-kit.git@main`), `HIH_PROJECT_DIR`, `HIH_LINT_ARGS`, `HIH_INDEX_ARGS` (z. B. `--base $CI_COMMIT_BEFORE_SHA` für ein Delta). Runner-Tags kommen aus `default: tags:` der eigenen Datei.

**GitHub Actions:** Eine Vorlage gibt es noch nicht. Diese Schritte genügen (`fetch-depth: 0` für den Diff):

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 }
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install "hih-kit @ git+https://github.com/ocenox/hih-kit.git"
- run: hih lint
- run: hih docs --check --if-used
```

## Claude-Code-Plugin

```
/plugin marketplace add ocenox/hih-kit
/plugin install hih@hih-kit
```

Inhalt (`plugin/`):

- Skills, aufgerufen mit dem Namen des Plugins davor (`/hih:hih-require`): `/hih-init`, `/hih-require`, `/hih-verify`, `/hih-implement`, `/hih-accept`, `/hih-learn`, `/hih-decide`, `/hih-status`. Sie verwenden die MCP-Tools, wenn der MCP-Server `hih` verbunden ist, sonst die CLI; Freigaben in Phase 2 und 4 nur nach ausdrücklicher Bestätigung durch einen Menschen.
- MCP-Server `hih` (`.mcp.json` → `bin/hih-mcp`). Der Wrapper sucht `hih-mcp` wie `bin/hih-hook` (`$HIH_VENV`, `.venv` im Projekt, `PATH`). Fehlt das Programm oder das Extra `[mcp]`, gibt er einen Hinweis auf stderr aus und endet mit Exit-Code 3; die Skills arbeiten dann mit der CLI.
- Subagenten `hih-requirements` (Read, Grep, Glob, Write, Edit; schreibt nur `hih/**`, liest ADRs nur) und `hih-coding` (ändert die HIH nie, kommuniziert über Nachrichten). Für `.hih/adl/` erzwingt der PreToolUse-Hook das beim Coding Agent; die übrigen Schreibgrenzen (z. B. `hih/**/hih.yaml` für den Coding Agent) stehen nur im Prompt.
- Hooks: PreToolUse (`Edit|Write|MultiEdit|NotebookEdit|Bash`) schützt das ADL, siehe „ADRs und Agenten“. PostToolUse (`Edit|Write|MultiEdit`) prüft die geänderte Datei mit Lint oder validiert geänderte HIH-Dateien und setzt geänderte ADRs auf `proposed`; Stop prüft den Diff gegen `HEAD` mit Lint (ohne Git das ganze Projekt). Bei Fehlern blockiert der Hook mit `{"decision": "block", "reason": …}`.
- `bin/hih-hook` sucht die CLI in `$HIH_VENV/bin/hih`, dann `.venv/bin/hih` im Projekt, dann im `PATH`. Fehlt sie, gibt es nur einen Hinweis und der Agent wird nicht blockiert (der ADL-Schutz fehlt dann ebenfalls; HIH011 greift weiterhin). Für Projekte ohne eigene Installation: `export HIH_VENV=/path/to/.venv`.

### ADRs und Agenten

Agenten dürfen jederzeit neue ADRs und Überarbeitungen angenommener ADRs vorschlagen; annehmen kann sie nur ein Mensch (hih-spec `docs/annotations.md` §8.7). Ein angenommener ADR wird nicht direkt bearbeitet: `hih adr revise <ADR-ID>` legt eine Kopie in `.hih/adr-revisions/` an, und **die angenommene Fassung gilt weiter, bis ein Mensch die Überarbeitung annimmt.** Wird sie verworfen, ändert sich nichts.

Wie streng das Projekt ist, wird in `.hih/config.yml` festgelegt:

```yaml
adl_protection: locked   # propose (default if the field is missing) | locked
```

| Zugriff durch den Agenten | `propose` | `locked` |
|---|---|---|
| einen vorgeschlagenen ADR mit Edit/Write anlegen oder ändern | erlaubt | verweigert |
| einen angenommenen ADR direkt bearbeiten | verweigert, stattdessen `hih adr revise` | verweigert, stattdessen `hih adr revise` |
| `hih adr new`, `hih adr revise` | erlaubt | erlaubt |
| `accepted` setzen, `hih adr accept`, `hih adr reject` | verweigert | verweigert |
| Bash-Befehl, der `.hih/adl` nennt | nur einzelne Lesebefehle, `git add`, `git commit` | nur einzelne Lesebefehle |
| `locked` wieder ausschalten | – | verweigert |

- **HIHs und ADRs blockieren sich nicht gegenseitig.** Beide lassen sich jederzeit anlegen. `applied_decisions` listet die relevanten ADRs auf, sofern die Analyse welche ergeben hat; die Liste ist eine Information, keine Bedingung. Ob ein ADR angenommen ist, wird nur am ADR entschieden (`hih adr accept`, hih-gui), nie als offene Frage in einer HIH.
- **Nach der Annahme eines ADR** prüft ein Agent, ob bestehender Code oder HIHs dagegen verstoßen (`/hih-decide check <ADR-ID>`). `hih adr accept` und `hih inbox` nennen die noch zu prüfenden ADRs, und der Stop-Hook fordert den Agenten einmal dazu auf. Code, der dagegen verstößt, wird gemeldet; betroffene HIHs gehen an den Menschen zurück. `hih adr checked <ADR-ID>` schließt die Prüfung ab. Der Merker ist lokal (`.hih/build/`, von Git ignoriert).
- **Bei der Freigabe einer HIH** prüft `/hih-verify`, ob etwas gegen die Umsetzung spricht, und `/hih-implement` prüft es vor dem Start noch einmal. Ist das so, geht die HIH mit einer Frage an den Menschen zurück.
- **Die Freigabe einer HIH umfasst die Dokumente, auf die sie verweist** (`knowledge_context`, Pfade in `implementation`), auch wenn in einem Dokument selbst noch „draft“ steht. `/hih-verify` listet sie vor der Entscheidung auf. Eine offene Frage ist nur bei Inhalten richtig, die wirklich noch nicht entschieden sind.
- **Eine nicht lesbare Konfiguration oder ein unbekannter Wert** gilt als `locked`.
- **Grenzen:** Der Hook erkennt keine Befehle, die das ADL erreichen, ohne den Pfad zu nennen (`cd .hih && …`). Im Merge Request meldet HIH011 Änderungen an ADRs neben anderem Code.

## Beispiel

`examples/greenfield-todo/`: kleiner Todo-Dienst in Python mit einem ADL (drei ADRs, einer davon ersetzt), einer falsifizierten HIH mit der Lesson, die zu ADR-0002 führte, und der Nachfolge-HIH, die ihn anwendet und bestätigt wurde.

```
cd examples/greenfield-todo
../../.venv/bin/hih status
../../.venv/bin/hih lint --hih HIH-119ha0
```

## Tests

```
.venv/bin/pytest -q              # Konformitätsfälle der Spec, CLI, Store, Lint, Hooks, Server-Modus (Stub-Server), MCP
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/hih conformance        # nur die Spec-Fälle, mit Zusammenfassung
```
