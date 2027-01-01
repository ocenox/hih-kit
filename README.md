# hih-kit

English · [Deutsch](README.de.md)

**Clarify first, then build.** With hih-kit, an AI agent first writes down what is to be built. You check this brief, and only then does a second agent write the code.

![Workflow in four steps: clarify, approve, build, accept](docs/images/workflow-en.svg)

## Why

AI agents write code faster than people can review it. Misunderstandings then often show up only in the finished code.

- **Check earlier.** The brief is short, and a mistake there costs one sentence instead of a rebuild.
- **Decisions stay in force.** Architecture decisions (ADRs) are in the repository. Agents read them and can propose new ones, but only people accept them.
- **Knowledge stays with the code.** Purpose, boundaries and rules are written as comments where they apply.

The method is called **Hybrid Implementation Hypothesis (HIH)**. It comes from [HeptaMS](https://heptams.org), the tool is made by [OCENOX](https://ocenox.com).

## Start in three steps

You need Python 3.12 or later.

**1. Install it in your project**

```
python3 -m venv .venv
.venv/bin/pip install "hih-kit[mcp] @ git+https://github.com/ocenox/hih-kit.git"
.venv/bin/hih init --claude-md
```

**2. Set up the plugin in Claude Code**

```
/plugin marketplace add ocenox/hih-kit
/plugin install hih@hih-kit
```

**3. Have the first requirement clarified**

```
/hih:hih-require Customers should be able to download invoices as PDF
```

The agent asks questions and presents the brief to you. You approve it with `/hih:hih-verify`, and `/hih:hih-implement` builds it.

## The code is the specification

![A comment in the code becomes a readable specification with hih docs](docs/images/code-to-spec-en.svg)

This works with Python, PHP, TypeScript, JavaScript, Java, C#, C, C++, Go, Rust, Bash, SQL and Terraform. Where no comment is possible, a small Markdown file sits next to the code.

## What belongs to it

| Project | Contents |
|---|---|
| **hih-kit** | Command line, checks, MCP server and plugin for Claude Code |
| [**hih-gui**](https://github.com/ocenox/hih-gui) | Interface in the browser to read and decide briefs and ADRs |
| [**hih-spec**](https://github.com/ocenox/hih-spec) | Method, data formats and rules |

Everything runs locally in your repository, no server is needed.

## Read on

- [Guide](docs/guide.md): write good specifications and set up a project
- [Reference](docs/reference.md): all commands, checks, CI and server mode
- [Example project](examples/greenfield-todo): a small application with briefs, ADRs and annotations
- [The method](https://github.com/ocenox/hih-spec/blob/main/docs/method.md)

## License

[MIT](LICENSE), © HEPTAMS LIMITED. HeptaMS™ and Hepta Management System™ are trademarks of Hoyerperium Limited; the license does not cover them.
