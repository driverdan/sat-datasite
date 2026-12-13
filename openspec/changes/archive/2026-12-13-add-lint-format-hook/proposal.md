# Proposal

## Why

The repo has no linter, formatter or commit hook, and no CI, so nothing checks style or catches unused imports before a commit lands. Both people and coding agents commit here, and each formats by hand.

## What Changes

- Add ruff as the linter and formatter for Python, configured in `pyproject.toml` and pinned through `uv.lock`.
- Add a pre-commit hook, run by the `pre-commit` framework, that lints and formats staged Python files and blocks the commit when it changed or rejected something.
- Lay the hook config out so another file type (JavaScript, templates, Markdown, YAML) is added later as one more hook entry, with no change to how hooks are installed or run.
- Bring the existing code into line in one mechanical commit (21 files: 19 reformatted, 2 more touched by lint fixes alone) plus 4 small hand fixes, and record the mechanical commit in `.git-blame-ignore-revs`.
- Document the commands and the one-time hook install in the README and `AGENTS.md`.

Out of scope:

- Linting or formatting anything other than Python. `loop.js`, the vendored `htmx.min.js`, the Jinja templates and Markdown are left alone.
- CI. The hook is the only enforcement point, as today there is none.
- Type checking.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. This is developer tooling: no behaviour of the ingest process, the web app or the CLI changes, so the change sets `skip_specs: true` and has no spec delta.

## Impact

- `pyproject.toml`: `ruff` and `pre-commit` join the `dev` dependency group; new `[tool.ruff]` sections. `uv.lock` changes with them. The Docker image installs with `--no-dev`, so it is unaffected.
- New files: `.pre-commit-config.yaml`, `.git-blame-ignore-revs`.
- `src/` and `tests/`: formatting and import-order changes across 21 files, with no intended change in behaviour. The test suite is the check.
- `README.md`, `AGENTS.md`: new development notes.
- Each clone needs `uv run pre-commit install` once. Until then commits are unchecked. Git worktrees share the clone's hooks, so they are covered by the same install.
