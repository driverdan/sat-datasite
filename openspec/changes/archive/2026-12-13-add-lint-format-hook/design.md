# Design

## Context

See proposal.md for motivation. What shapes the approach:

- The project is uv-managed, Python 3.12, with dev tools in the `dev` dependency group. There is no CI and no hook of any kind.
- The Python code is 28 files, about 8.6k lines, written to roughly 100 columns: 485 lines exceed 88 columns, 31 exceed 100, and the longest is 133.
- A dry run with ruff 0.17.7 gave these numbers:

  | Check | Result |
  |---|---|
  | `ruff format`, line length 88 | 24 files change |
  | `ruff format`, line length 100 | 19 files change, about 420 changed lines |
  | `ruff format`, line length 120 | 21 files change |
  | `ruff check`, rules `E,F,I,B,UP,SIM` without `E501` | 28 findings, 24 auto-fixable |

  A full run of the plan in a scratch clone confirmed these, with two things the dry run did not show: `ruff check --fix` iterates, so it reports 39 findings with 35 fixed and 4 left; and the mechanical pass touches 21 files (328 insertions, 159 deletions), because lint fixes alone change `cli.py` and `config.py`.

- The user asked for ruff now, in a setup that extends to other file types later.

## Goals / Non-Goals

**Goals:**

- A commit containing Python that ruff would reformat or reject does not go through until it is fixed.
- One ruff version for the hook and for `uv run ruff`. `uvx ruff` and an editor's bundled ruff do not read `uv.lock`; the docs say to use `uv run ruff`.
- Adding a tool for another file type is one new entry in one file.
- One command checks the whole repo, for agents and for a future CI job.

**Non-Goals:**

- Enforcement that survives `git commit --no-verify` or a clone without the hook installed. That needs CI, which is out of scope.
- A lint check inside the pytest suite.
- Enabling ruff's stricter rule families (`PL`, `BLE`, `C4`, `FURB`, `RUF`). They can be added later, one family at a time.

## Decisions

### D1. Hook runner: the `pre-commit` framework

`.pre-commit-config.yaml` at the repo root, with `pre-commit` in the `dev` group so `uv sync` installs it. Each clone runs `uv run pre-commit install` once.

Why: it is the piece that makes the setup expandable. Each hook declares the file types it takes, the framework passes it only the staged files of that type, and it stashes unstaged changes so a partially staged file is checked as it will be committed.

Alternatives considered:

- A hand-written `.githooks/pre-commit` with `core.hooksPath`. No dependency, but file-type routing and partial staging would have to be written by hand, and each new tool means editing shell.
- `prek`, a faster drop-in that reads the same config. Not needed at this size; switching later costs nothing because the config file is the same.
- `lefthook`. A second config format with no advantage here.

### D2. Ruff runs as a `local` hook from the project environment

The hooks call `uv run --frozen ruff ...` with `language: system`, instead of using the `astral-sh/ruff-pre-commit` repository.

Why: `ruff-pre-commit` pins its own ruff in `.pre-commit-config.yaml`, separate from `uv.lock`. Two pins drift, and then the hook and `uv run ruff` disagree about formatting. A local hook leaves `uv.lock` as the only pin.

`--frozen` never rewrites `uv.lock`, and it syncs the environment to the lock when it is out of date. That matters because git worktrees share the clone's hooks: a commit from a new worktree, the normal case for a coding agent, has no `.venv` yet. Measured in a scratch clone, `--frozen` cost 14 ms in a synced tree and built a missing environment in 0.03–0.26 s from the warm uv cache, offline included. It also means a ruff bump takes effect on the next commit without a manual `uv sync`.

Alternative considered: `--no-sync`, to keep a commit from changing the environment at all. In a new worktree it failed with `Failed to spawn: ruff` and still left an empty `.venv` behind.

Alternative considered: `ruff-pre-commit`, which works without a project environment. That matters for repos whose contributors do not use the project's package manager; here everyone already runs `uv sync`.

### D3. Two hooks, lint before format

1. `ruff check --fix` on staged Python files.
2. `ruff format` on staged Python files.

Lint runs first because its fixes (import sorting, rewritten expressions) can leave code the formatter then needs to lay out. Both hooks take `types_or: [python, pyi]`, set `require_serial: true` (ruff parallelises itself; without it the framework splits the file list into several `uv run ruff` processes), and pass `--force-exclude` so ruff's own excludes apply to files named on the command line.

When a hook changes a file, the framework fails the commit and leaves the changes unstaged. The committer reviews, stages and commits again. Unsafe fixes are not applied.

One limit: when a file has both staged and unstaged changes and a hook wants to fix it, the framework rolls the fix back ("Stashed changes conflicted with hook auto-fixes") and fails the commit with nothing fixed on disk. The way out is to stage or stash the rest of the file, or run `uv run ruff check --fix <file>` and `uv run ruff format <file>` by hand.

### D4. Ruff settings

```toml
[tool.ruff]
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "SIM"]
ignore = ["E501"]

[tool.ruff.format]
exclude = ["*.md"]
```

- `line-length = 100` matches how the code is already written and gives the smallest reformat.
- `E501` is ignored because the formatter owns line length. The lines it cannot wrap (long strings and comments) are not worth failing a commit over.
- The Python target version comes from `requires-python`, so it is not set again.
- The formatter excludes Markdown. This ruff version reformats fenced Python blocks in `.md` files when run as `ruff format .`, which the hook (Python files only) would never check. Excluding them keeps `ruff format .`, the hook and the whole-repo check in agreement, and keeps the README, `AGENTS.md` and archived openspec artifacts untouched.
- The rule set is pyflakes and pycodestyle errors, import sorting, bugbear, pyupgrade and simplify: the families that found real things in the dry run (unused imports, a file opened without a context manager) without demanding rewrites of working code.

### D5. Layout that extends to other file types

`.pre-commit-config.yaml` has one `repo: local` block per language, starting with Python, and a short header comment saying how to add one. A later addition is a new hook entry with its own `types` or `files` filter; nothing about installation, the commands or the docs' structure changes.

The header comment describes both routes:

- A tool that installs into the uv environment goes in as another `local` hook, pinned by `uv.lock` like ruff.
- A tool from another ecosystem (prettier or biome for JavaScript, for example) goes in as a remote `repo:` entry with its own `rev`. That is a second pin outside `uv.lock`, which is acceptable for a tool uv cannot install.

`uv run pre-commit run --all-files` is the documented whole-repo check. It runs every configured hook, so it stays correct as hooks are added.

### D6. Adoption in separate commits

1. Config and dependencies: `pyproject.toml`, `uv.lock`.
2. The mechanical pass only: `ruff check --fix` then `ruff format`, nothing edited by hand.
3. The hand fixes, the hook config, `.git-blame-ignore-revs` naming commit 2, and the docs.

Keeping commit 2 purely mechanical is what makes it safe to hide from blame and quick to review. `.git-blame-ignore-revs` must come after it, because it needs that commit's hash. Once that file exists, commit 2 must not be amended, rebased or squashed, or the hash goes stale.

The four hand fixes from the dry run:

| Location | Rule | Fix |
|---|---|---|
| `src/sat_datasite/ingest.py`, `busy_clause` | `UP031` | f-string instead of `%` formatting |
| `src/sat_datasite/ingest.py`, derivative directory cleanup | `SIM105` | `contextlib.suppress(OSError)`, keeping the comment |
| `tests/test_ingest_retention.py` | `SIM117` | one `with` for `caplog.at_level` and `pytest.raises` |
| `tests/test_retention.py`, `test_module_has_no_database_access` | `SIM115` | `Path(...).read_text()` |

## Risks / Trade-offs

- [A clone without `pre-commit install` commits unchecked code] → The README and `AGENTS.md` state the install step, and `uv run pre-commit run --all-files` catches drift on the next run. CI is the real fix and is out of scope.
- [An auto-fix changes behaviour] → Only safe fixes are applied, and the full test suite runs after the mechanical pass and again after the hand fixes.
- [The reformat makes `git blame` noisy] → `.git-blame-ignore-revs`. GitHub reads it automatically; a local clone needs `git config blame.ignoreRevsFile .git-blame-ignore-revs`, which the README states. With that set, `git blame` fails on a checkout from before the file existed; the README says so. Lines the mechanical commit added outright (a blank line from import sorting, for example) stay attributed to it.
- [An agent's commit fails because the hook reformatted files] → `AGENTS.md` tells agents to run the whole-repo check before committing and to re-stage after a hook changes files.
- [A commit from a git GUI or editor cannot find `uv`] → `uv` lives in `~/.local/bin`. A session without that on `PATH` fails the commit with `Executable uv not found`, which is clear and blocks nothing silently. Not tested against a real GUI.
- [The first Docker build after this change rebuilds the dependency layer] → `uv.lock` changes, so the cached layer is invalid once. The image content is the same.

## Migration Plan

Adoption is the commit sequence in D6. Rollback is deleting `.pre-commit-config.yaml` and running `uv run pre-commit uninstall`; the reformatted code can stay.
