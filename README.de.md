# hih-kit

[English](README.md) · Deutsch

**Erst klären, dann bauen.** Mit hih-kit schreibt ein KI-Agent zuerst auf, was gebaut werden soll. Du prüfst diese Vorgabe, und erst danach schreibt ein zweiter Agent den Code.

![Ablauf in vier Schritten: klären, freigeben, bauen, abnehmen](docs/images/workflow-de.svg)

## Warum

KI-Agenten schreiben Code schneller, als Menschen ihn prüfen können. Missverständnisse fallen dann oft erst im fertigen Code auf.

- **Früher prüfen.** Die Vorgabe ist kurz, und ein Irrtum kostet dort einen Satz statt eines Umbaus.
- **Entscheidungen gelten weiter.** Architekturentscheidungen (ADRs) liegen im Repository. Agenten lesen sie und können neue vorschlagen, angenommen werden sie von Menschen.
- **Das Wissen bleibt am Code.** Absicht, Grenzen und Regeln stehen als Kommentar dort, wo sie gelten.

Die Methode heißt **Hybride Implementierungshypothese (HIH)**. Sie stammt von [HeptaMS](https://heptams.org), das Werkzeug von [OCENOX](https://ocenox.com).

## In drei Schritten starten

Du brauchst Python 3.12 oder neuer.

**1. Im Projekt installieren**

```
python3 -m venv .venv
.venv/bin/pip install "hih-kit[mcp] @ git+https://github.com/ocenox/hih-kit.git"
.venv/bin/hih init --claude-md
```

**2. Plugin in Claude Code einrichten**

```
/plugin marketplace add ocenox/hih-kit
/plugin install hih@hih-kit
```

**3. Die erste Anforderung klären lassen**

```
/hih:hih-require Kunden sollen Rechnungen als PDF herunterladen können
```

Der Agent stellt Rückfragen und legt dir die Vorgabe vor. Mit `/hih:hih-verify` gibst du sie frei, mit `/hih:hih-implement` wird sie umgesetzt.

## Der Code ist die Spezifikation

![Aus einem Kommentar im Code wird mit hih docs eine lesbare Spezifikation](docs/images/code-to-spec-de.svg)

Das funktioniert mit Python, PHP, TypeScript, JavaScript, Java, C#, C, C++, Go, Rust, Bash, SQL und Terraform. Wo kein Kommentar möglich ist, liegt eine kleine Markdown-Datei daneben.

## Was dazugehört

| Projekt | Inhalt |
|---|---|
| **hih-kit** | Kommandozeile, Prüfungen, MCP-Server und Plugin für Claude Code |
| [**hih-gui**](https://github.com/ocenox/hih-gui) | Oberfläche im Browser, um Vorgaben und ADRs zu lesen und zu entscheiden |
| [**hih-spec**](https://github.com/ocenox/hih-spec) | Methode, Datenformate und Regeln |

Alles läuft lokal in deinem Repository, ein Server ist nicht nötig.

## Weiterlesen

- [Leitfaden](docs/de/guide.md): gute Spezifikationen schreiben und ein Projekt einrichten
- [Referenz](docs/de/reference.md): alle Befehle, Prüfungen, CI und Server-Modus
- [Beispielprojekt](examples/greenfield-todo): eine kleine Anwendung mit Vorgabe, ADRs und Annotationen
- [Die Methode](https://github.com/ocenox/hih-spec/blob/main/docs/de/method.md)

## Lizenz

[MIT](LICENSE), © HEPTAMS LIMITED. HeptaMS™ und Hepta Management System™ sind Marken der Hoyerperium Limited; die Lizenz umfasst sie nicht.
