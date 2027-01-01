# Contributing

Bug reports and pull requests are welcome, in English or German. For larger changes, please open an issue first.

```
git clone --recurse-submodules https://github.com/ocenox/hih-kit.git
cd hih-kit
python3 -m venv .venv && .venv/bin/pip install -e '.[dev,mcp]'
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python -m pytest -q
.venv/bin/hih conformance
```

- **Rules come from [hih-spec](https://github.com/ocenox/hih-spec).** If a rule is missing or wrong, change it there first, with a conformance case.
- A new language binding needs a parser under `src/hih_core/annotations/`, conformance cases in hih-spec and an entry in `docs/annotations.md` there.
- Code, messages and identifiers are in English. Documentation exists in English and German; if you change one, change the other too, or say in the pull request that the translation is missing.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/).

By contributing you agree that your contribution is published under the license of this repository (MIT, see `LICENSE`).
