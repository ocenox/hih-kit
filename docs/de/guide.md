# Leitfaden: die Spezifikation eines Projekts schreiben

> Übersetzung von [guide.md](../guide.md).

Für Menschen und Agenten, die in einem Projekt mit HIH arbeiten. In jedem Projekt gibt `hih guide --lang de` ihn aus. Die genauen Regeln stehen in hih-spec (`docs/method.md`, `docs/annotations.md`); dieser Leitfaden sagt, was zu tun ist.

## 1. Woraus die Spezifikation besteht

**Der Code ist die Spezifikation.** Niemand pflegt ein separates Dokument. `hih docs` sammelt, was im Projekt geschrieben steht, und macht es lesbar:

| Teil | Steht in | Erscheint als |
|---|---|---|
| Was das Produkt ist und für wen | `overview.hih.md` im Projektverzeichnis, kurz, mit Platzhaltern | der Anfang |
| Was jeder Teil tut, seine Regeln und Grenzen | Kommentare mit `@hih`-Zeilen im Code | eine Seite pro Quelldatei, dazu „Rules and boundaries“ |
| Dasselbe für Dateien, die keine Kommentare enthalten können | `<file>.hih.md` neben der Datei | die Seite dieser Datei |
| API | OpenAPI-Dokument, das das Projekt **aus seinem Code erzeugt** | Abschnitt „API“ |
| Entscheidungen, die für den gesamten Code gelten | ADRs in `.hih/adl/`, von einem Menschen angenommen | „Decisions“, mit den Stellen im Code |
| Änderungen am Code | HIHs in `hih/` oder auf dem Server | „HIHs“, mit den Stellen im Code |

Der erste Absatz des Kommentars in der Hauptdatei jedes Teils (`lib.rs`, `__init__.py`, `index.ts` …) ist seine Zusammenfassung, dort gehört also hin, wofür der Teil da ist.

## 2. Inline oder Markdown?

**So viel wie möglich inline.** Was direkt am Code steht, wird zusammen mit dem Code gesehen und geändert. Ein Text an anderer Stelle entfernt sich mit der Zeit von ihm.

1. Der Code kann einen Kommentar enthalten: dort schreiben.
2. Die Sprache hat keine Kommentare oder keine Anbindung (JSON, Prolog, COBOL …), oder der Code darf nicht geändert werden (Altcode, generierter Code, Code von Dritten): `<file>.hih.md` daneben.
3. Es beschreibt die API: keins von beiden. Es gehört dorthin, wo der Generator des OpenAPI-Dokuments es liest, meist an die Route oder den Typ.
4. Es ist eine Entscheidung, die für mehr als eine Stelle gilt: ein ADR. Der Code verweist mit `@hih adr:` darauf.

Keine Architekturdokumente neben dem Code schreiben, die wiederholen, was der Code sagt.

## 3. Die allgemeine Beschreibung: `overview.hih.md`

Eine Datei im Projektverzeichnis (neben `.hih/`) eröffnet die Spezifikation. **Von Hand steht darin nur, was der Code nicht sagen kann:** was das Produkt ist, für wen, und was es bewusst nicht tut. Einige Absätze genügen. Alles andere kommt über Platzhalter aus den Kommentaren im Code, jeder in einer eigenen Zeile:

| Platzhalter | Fügt ein |
|---|---|
| `{{parts}}` | jeden Teil mit seiner Zusammenfassung |
| `{{parts \| Works with}}` | den Abschnitt „Works with“ aus dem Hauptkommentar jedes Teils, der einen hat |
| `{{shop.orders.Order}}`, `{{src/shop/orders.py}}` | den Kommentar eines Symbols, eines Moduls oder einer Datei |
| `{{shop.orders.Order \| States}}` | einen Abschnitt dieses Kommentars |

```markdown
# Shop

Ein Onlineshop für kleine Unternehmen, die auf Rechnung verkaufen. Er ist kein Marktplatz: Es gibt nur einen Verkäufer.

## Wie die Teile zusammenarbeiten

{{parts | Works with}}
```

Wie die Teile zusammenarbeiten, steht an jedem Teil selbst, dort, wo es sich ändert, im Kommentar seiner Hauptdatei:

```rust
//! Nimmt Bestellungen an und übergibt sie an das Lager.
//!
//! # Works with
//!
//! Fragt `stock`, bevor eine Bestellung angenommen wird, und informiert danach `billing`. Antwortet
//! `billing` nicht, bleibt die Bestellung angenommen und wird später abgerechnet.
//!
//! @hih intent: Niemand bezahlt für etwas, das wir nicht liefern können.
```

Der Titel des Abschnitts ist frei wählbar, muss aber an jedem Teil gleich sein. Ein Platzhalter, der nichts findet, oder ein ADR, den es nicht gibt, bricht `hih docs` mit Angabe der Zeile ab. So fällt ein umbenanntes Symbol auf; ob ein von Hand geschriebener Satz noch stimmt, fällt nicht auf, deshalb sollte es davon nur wenige geben. Die Datei enthält keine `@hih`-Zeilen.

## 4. `<file>.hih.md`

Beispiel: Das Wissen über `rules/class23.prolog` steht in `rules/class23.prolog.hih.md`.

```markdown
# class23.prolog

Die Regeln werden von oben nach unten gelesen, der erste Treffer gilt.

@hih intent: Ein Kunde bekommt immer den für ihn günstigsten Tarif.

## function: discount/3

@hih invariant: Der Rabatt liegt nie über 30 %
```

- Sie braucht ihre zugehörige Datei. Fehlt diese, ist das ein Fehler (HIH010) und der Text erscheint nicht. Die einzige Ausnahme ist `overview.hih.md` im Projektverzeichnis (Abschnitt 3).
- Sie gilt für Dateien ohne Sprachanbindung und für Dateien unter `sidecar.include` in `.hih/knowledge/config.yml`. Bei allen anderen Dateien gehört das Wissen inline in den Code; eine Sidecar-Datei ist dort ebenfalls HIH010.
- Der ganze Text erscheint in der lesbaren Spezifikation. Nur die `@hih`-Zeilen sind Einträge: Lint prüft sie, Suche und Server kennen sie. Regeln gehören deshalb in `@hih`-Zeilen, Erklärungen in den freien Text.
- `## <kind>: <symbol>` beginnt den Teil über ein Symbol. Text davor gehört zur Datei.

## 5. Gute Annotationen

Der Test: **Jemand kennt den Code nicht und liest nur die Spezifikation. Ist danach klar, wie sich das Produkt verhält?**

| Schlüssel | Sagt | Gut | Nutzlos |
|---|---|---|---|
| `intent` | warum es das gibt, worauf man sich verlassen kann | `Eine Bestellung wird nur angenommen, wenn jeder Artikel auf Lager ist, damit niemand für etwas bezahlt, das wir nicht liefern können.` | `Prüft die Bestellung.` |
| `invariant` | was immer gilt, was auch passiert | `Der Rabatt liegt nie über 30 %` | `Muss korrekt sein` |
| `boundary` | was dieser Teil nicht tun oder nicht wissen darf | `Schreibt nie den Schlüssel oder die Antwort des Anbieters ins Log` | `Macht nur seine Aufgabe` |
| `domain` | der Fachbegriff, für den es steht | `Vertrieb/Rahmenvertrag` | `Klasse` |
| `adr`, `hih` | aus welcher Entscheidung oder Änderung es stammt und wie sie sich hier zeigt | `ADR-0007 Liest nur über das Repository` | eine ID an Code, der nichts damit zu tun hat |

- **Das Verhalten beschreiben, nicht den Code.** Situation und Ergebnis nennen: Was passiert, wenn die Quelle nicht antwortet, wenn der Wert fehlt, wenn zwei es gleichzeitig tun? Zahlen, Grenzwerte und Standardwerte gehören hierher.
- **Jeder Text steht für sich allein.** `intent` wird auch ohne den Rest angezeigt, zum Beispiel in der Suche. Statt `Ordnet dann viele Befehle der Ebene 0 zu.` besser `Ohne ausgewählte Ebene wendet Adobe die meisten Befehle auf Ebene 0 an, und wir tun das auch.`
- **Den Namen nicht wiederholen.** `Eine Zeile der Tabelle` an `TableRow` hilft niemandem. Gibt es über den Namen hinaus nichts zu sagen, nichts schreiben. Wenige gute Annotationen sind besser als eine an jedem Symbol.
- **Text um die `@hih`-Zeilen herum** erscheint ebenfalls. Der erste Absatz sagt in einem Satz, was es ist; Einzelheiten folgen danach.

Beispiel:

```python
def retry_delay(attempt):
    """Wartezeit, bevor eine Quelle erneut gefragt wird.

    HIH:
        intent: Eine ausgefallene Quelle wird durch unsere Wiederholungen nicht überlastet, und ein
            Bild, das einmal fehlschlägt, erscheint trotzdem innerhalb einer Minute.
        invariant: Nie länger als 30 Sekunden, nie mehr als 5 Versuche
    """
```

## 6. API

**Pflicht:** Jedes Projekt mit einer API hat ein OpenAPI-Dokument (3.0 oder 3.1, JSON oder YAML), das **aus dem Code** erzeugt wird. Dafür einen vorhandenen Swagger- oder OpenAPI-Generator für das Framework verwenden und nur dann einen eigenen Befehl schreiben, wenn es keinen gibt. Niemand schreibt oder bearbeitet das Dokument von Hand. Ein Test oder Prüfskript erzeugt es neu und schlägt fehl, wenn die committete Datei abweicht.

- Das Dokument unter `openapi` in `.hih/config.yml` eintragen. Es erscheint dann als Abschnitt „API“, für alle, die die Spezifikation lesen. Ein Projekt ohne API trägt `openapi: []` ein; solange keins von beiden vorhanden ist, weist `hih docs` darauf hin.
- Eine Änderung der API ist erst fertig, wenn das Dokument neu erzeugt und committet ist.
- `info.title` und `info.description` sagen, wofür die API da ist. Jede Operation hat einen Tag, eine `summary`, eine `description` und ihre Fehlerantworten.
- Gemeinsam genutzte Typen stehen unter `components.schemas` und werden über `$ref` innerhalb desselben Dokuments verwendet.
- Derselbe Code ergibt denselben Text: feste Reihenfolge, keine Zeitangabe.

## 7. Ein Projekt einrichten

1. `hih init …` (siehe `hih init --help`, oder `/hih-init` in Claude Code).
2. In `.hih/config.yml` den Ordner der lesbaren Spezifikation festlegen und die OpenAPI-Dokumente eintragen, falls es eine API gibt:

   ```yaml
   docs_folder: docs             # default: hihSpec
   openapi:                      # without an API: openapi: []
   - docs/openapi/shop.json
   ```

3. `overview.hih.md` schreiben (Abschnitt 3). Ein Mensch sagt, was das Produkt ist und für wen; ein Agent fragt nach und erfindet es nicht.
4. Annotieren: zuerst die Hauptdatei jedes Pakets, dann das, worauf sich andere verlassen, dann die Regeln und Grenzen.
5. Die OpenAPI-Dokumente erzeugen, dann `hih docs` ausführen und das Ergebnis einmal mit dem Test aus Abschnitt 5 lesen.
6. Den Ordner committen. `hih docs --check` in das Prüfskript des Projekts aufnehmen. In GitLab erledigt das die Vorlage von hih-kit (`hih init --ci`).

| In Git | Nicht in Git |
|---|---|
| `docs_folder` mit den Markdown-Dateien, `overview.hih.md`, OpenAPI-Dokumente, `.hih/`, `hih/` | HTML-Seite (`.hih/build/`, wird automatisch ignoriert) |

Dateien, die `hih docs` erzeugt hat, werden nie von Hand bearbeitet; der nächste Lauf überschreibt sie. Eigene Texte im selben Ordner bleiben unberührt.

## 8. Bei jeder Änderung

1. Die Kommentare zusammen mit dem Code ändern, den sie beschreiben.
2. `hih lint`, bei geänderter API die OpenAPI-Dokumente erzeugen, dann `hih docs`.
3. Alles zusammen committen. `git diff` des Ordners zeigt, wie sich die Spezifikation ändert; zeigt es nichts, obwohl sich das Verhalten geändert hat, fehlt eine Annotation.

**Lesen:** `hih docs --open`, oder „Specification“ in `hih gui`. Beide erzeugen die Seite aus dem aktuellen Code, mit Suche und einer Liste der Lücken.
