# Guide: writing the specification of a project

For humans and agents who work in a project with HIH. Print it in any project with `hih guide`. The exact rules are in hih-spec (`docs/method.md`, `docs/annotations.md`); this guide says what to do.

## 1. What the specification consists of

**The code is the specification.** Nobody maintains a separate document. `hih docs` collects what is written in the project and makes it readable:

| Part | Written in | Appears as |
|---|---|---|
| What the product is and for whom | `overview.hih.md` in the project directory, short, with placeholders | the beginning |
| What each part does, its rules and limits | comments with `@hih` lines in the code | one page per source file, plus "Rules and boundaries" |
| The same for files that cannot carry comments | `<file>.hih.md` next to the file | the page of that file |
| API | OpenAPI document that the project **generates from its code** | section "API" |
| Decisions that apply to all code | ADRs in `.hih/adl/`, accepted by a human | "Decisions", with the places in the code |
| Changes to the code | HIHs in `hih/` or on the server | "HIHs", with the places in the code |

The first paragraph of the comment in the main file of each part (`lib.rs`, `__init__.py`, `index.ts` …) is its summary, so say there what the part is for.

## 2. Inline or Markdown?

**As much as possible inline.** What stands directly at the code is seen and changed together with the code. A text somewhere else drifts away from it.

1. The code can carry a comment: write it there.
2. The language has no comments or no binding (JSON, Prolog, COBOL …), or the code must not be changed (legacy, generated, third-party): `<file>.hih.md` next to it.
3. It describes the API: neither. Put it where the generator of the OpenAPI document reads it, usually at the route or the type.
4. It is a decision that applies to more than one place: an ADR. The code refers to it with `@hih adr:`.

Do not write architecture documents beside the code that repeat what the code says.

## 3. The general description: `overview.hih.md`

One file in the project directory (next to `.hih/`) opens the specification. **By hand it says only what the code cannot say:** what the product is, for whom, and what it deliberately does not do. A few paragraphs are enough. Everything else comes from the comments in the code through placeholders, each on a line of its own:

| Placeholder | Inserts |
|---|---|
| `{{parts}}` | every part with its summary |
| `{{parts \| Works with}}` | the section "Works with" from the main comment of every part that has one |
| `{{shop.orders.Order}}`, `{{src/shop/orders.py}}` | the comment of a symbol, a module or a file |
| `{{shop.orders.Order \| States}}` | one section of that comment |

```markdown
# Shop

An online shop for small companies that sell on account. It is not a marketplace: there is one seller.

## How the parts work together

{{parts | Works with}}
```

How the parts work together is written at each part, where it changes, in the comment of its main file:

```rust
//! Accepts orders and hands them to the warehouse.
//!
//! # Works with
//!
//! Asks `stock` before it accepts an order, and tells `billing` afterwards. If `billing` does not
//! answer, the order stays accepted and is billed later.
//!
//! @hih intent: Nobody pays for something we cannot deliver.
```

The section title is free, but must be the same at every part. A placeholder that finds nothing, or an ADR that does not exist, stops `hih docs` with the line. So a renamed symbol is noticed; whether a sentence written by hand is still true is not, which is why there should be few of them. The file contains no `@hih` lines.

## 4. `<file>.hih.md`

Example: the knowledge about `rules/class23.prolog` is in `rules/class23.prolog.hih.md`.

```markdown
# class23.prolog

The rules are read from top to bottom, the first match wins.

@hih intent: A customer always gets the tariff that is cheapest for them.

## function: discount/3

@hih invariant: The discount is never above 30 %
```

- It needs its file. Without it, it is an error (HIH010) and does not appear. The only exception is `overview.hih.md` in the project directory (section 3).
- It applies to files without a language binding, and to files under `sidecar.include` in `.hih/knowledge/config.yml`. For all other files knowledge belongs inline; a sidecar file there is HIH010 too.
- The whole text appears in the readable specification. Only the `@hih` lines are records: lint checks them, search and server know them. Rules therefore belong in `@hih` lines, explanations in the free text.
- `## <kind>: <symbol>` starts the part about one symbol. Text before it belongs to the file.

## 5. Good annotations

The test: **someone who does not know the code reads only the specification. Do they then know how the product behaves?**

| Key | Says | Good | Useless |
|---|---|---|---|
| `intent` | why it exists, what someone can rely on | `An order is only accepted if every item is in stock, so nobody pays for something we cannot deliver.` | `Checks the order.` |
| `invariant` | what is always true, whatever happens | `The discount is never above 30 %` | `Must be correct` |
| `boundary` | what this part must not do or not know | `Never logs the key or the answer of the provider` | `Only does its job` |
| `domain` | the term of the business it stands for | `Sales/FrameworkAgreement` | `Class` |
| `adr`, `hih` | which decision or change it comes from, and how it shows here | `ADR-0007 Reads only through the repository` | an ID at code that has nothing to do with it |

- **Describe behavior, not the code.** Name the situation and the result: what happens if the source does not answer, if the value is missing, if two do it at the same time? Numbers, limits and defaults belong here.
- **Each text stands alone.** `intent` is also shown without the rest, for example in search. Instead of `Assigns many commands to layer 0 then.` write `Without a selected layer, Adobe applies most commands to layer 0, and so do we.`
- **Do not repeat the name.** `One line of the table` at `TableRow` helps nobody. If there is nothing to say beyond the name, write nothing. Fewer good annotations are better than one at every symbol.
- **Text around the `@hih` lines** appears too. The first paragraph says in one sentence what it is; details follow after it.

Example:

```python
def retry_delay(attempt):
    """Waiting time before a source is asked again.

    HIH:
        intent: A source that is down is not overloaded by our retries, and an image that
            fails once still appears within a minute.
        invariant: Never longer than 30 seconds, never more than 5 attempts
    """
```

## 6. API

**Mandatory:** every project with an API has an OpenAPI document (3.0 or 3.1, JSON or YAML) that is generated **from the code**. Use an existing Swagger or OpenAPI generator for the framework, and write a command of your own only if there is none. Nobody writes or edits the document by hand. A test or check script generates it again and fails if the committed file differs.

- Name it under `openapi` in `.hih/config.yml`. It then appears as the section "API", for everyone who reads the specification. A project without an API enters `openapi: []`; until one of the two is there, `hih docs` points it out.
- A change of the API is finished only when the document has been generated again and committed.
- `info.title` and `info.description` say what the API is for. Each operation has a tag, a `summary`, a `description` and its error answers.
- Shared types are under `components.schemas` and are used through `$ref` inside the same document.
- The same code gives the same text: fixed order, no time.

## 7. Setting up a project

1. `hih init …` (see `hih init --help`, or `/hih-init` in Claude Code).
2. Choose the folder of the readable specification and name the OpenAPI documents, if there is an API, in `.hih/config.yml`:

   ```yaml
   docs_folder: docs             # default: hihSpec
   openapi:                      # without an API: openapi: []
   - docs/openapi/shop.json
   ```

3. Write `overview.hih.md` (section 3). A human says what the product is and for whom; an agent asks and does not invent it.
4. Annotate: first the main file of each package, then what others rely on, then the rules and limits.
5. Generate the OpenAPI documents, then run `hih docs`, and read the result once with the test from section 5.
6. Commit the folder. Add `hih docs --check` to the check script of the project. In GitLab the template of hih-kit does it (`hih init --ci`).

| In Git | Not in Git |
|---|---|
| `docs_folder` with the Markdown files, `overview.hih.md`, OpenAPI documents, `.hih/`, `hih/` | HTML page (`.hih/build/`, ignored by itself) |

Files that `hih docs` generated are never edited by hand; the next run overwrites them. Texts of your own in the same folder are left alone.

## 8. With every change

1. Change the comments together with the code they describe.
2. `hih lint`, generate the OpenAPI documents if the API changed, then `hih docs`.
3. Commit all of it together. `git diff` of the folder shows how the specification changes; if it shows nothing although the behavior changed, an annotation is missing.

**Reading:** `hih docs --open`, or "Specification" in `hih gui`. Both build the page from the current code, with search and a list of gaps.
