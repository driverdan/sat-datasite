# Tasks

Commits follow design D6. Make each one only with the user's go-ahead.

## 1. Ruff configuration

- [x] 1.1 Run `uv add --dev ruff pre-commit`. Verify `uv run ruff --version` and `uv run pre-commit --version` both print a version, and that the `uv.lock` diff only adds packages.
- [x] 1.2 Add `[tool.ruff]`, `[tool.ruff.lint]` and `[tool.ruff.format]` to `pyproject.toml` as in design D4. Verify `uv run ruff check --show-settings src/sat_datasite/cli.py` reports line length 100 and the selected rule families, that `uv run ruff check --statistics .` lists no `E501`, and, in a scratch copy of the repo, that `uv run ruff format --check .` ignores a Markdown file holding a badly formatted fenced Python block.
- [x] 1.3 Commit `pyproject.toml` and `uv.lock` (D6 commit 1). Verify `git show --stat` lists only those two files.

## 2. Bring the existing code into line

- [x] 2.1 Run the mechanical pass with no hand edits: `uv run ruff check --fix .` then `uv run ruff format .`. Expect about 21 changed files and 4 findings left. Verify `git status --short` shows only `.py` files changed, `uv run ruff format --check .` reports nothing to reformat, and `uv run pytest` passes.
- [x] 2.2 Commit the mechanical pass on its own (D6 commit 2) and note its hash. Do not amend, rebase or squash it afterwards. Verify `git show --stat` lists only `.py` files.
- [x] 2.3 Make the four hand fixes listed in design D6 (`UP031` and `SIM105` in `ingest.py`, `SIM117` in `tests/test_ingest_retention.py`, `SIM115` in `tests/test_retention.py`), plus any finding the pinned ruff version reports beyond them. Keep the `os.rmdir` comment in `ingest.py`. Verify `uv run ruff check .` exits 0 and `uv run pytest` passes.

## 3. Pre-commit hook

- [x] 3.1 Create `.pre-commit-config.yaml` with a `repo: local` Python block holding the two hooks of design D2 and D3 (`ruff check --fix`, then `ruff format`, both via `uv run --frozen`, with `language: system`, `types_or: [python, pyi]`, `require_serial: true` and `--force-exclude`), and a header comment describing the two ways to add a hook for another file type (design D5). Verify `uv run pre-commit validate-config` passes and `uv run pre-commit run --all-files` exits 0 with both hooks passed and one ruff report per hook.
- [x] 3.2 Add `.git-blame-ignore-revs` with the hash from 2.2 and a comment saying what it is. Verify on `src/sat_datasite/ingest.py` that `git blame --ignore-revs-file .git-blame-ignore-revs` attributes no line to that commit, where plain `git blame` attributes several.
- [x] 3.3 Exercise the hook in a scratch clone under the session scratch directory, not in this working tree. Clone, copy in the uncommitted files from 2.3, 3.1 and 3.2, then run `uv sync` and `uv run pre-commit install` there. Verify each case:
  - A staged Python file with an unused import and a badly formatted line: the commit is refused and the file is fixed on disk; after re-staging the commit succeeds.
  - A staged Markdown-only change: both hooks are skipped.
  - A commit from a new `git worktree` of the scratch clone, with no `.venv`: the hooks run and pass.
  - A file with a staged lint error and a further unstaged change: the commit is refused with the rollback warning described in design D3.

  Remove the scratch clone afterwards. First use creates `~/.cache/pre-commit/`; leave it.
- [x] 3.4 Ask the user whether to run `uv run pre-commit install` in this working tree, and run it if they agree. Verify `.git/hooks/pre-commit` exists, or record that the user declined.

## 4. Documentation

- [x] 4.1 Add a "Development" section to `README.md` covering: `uv sync`; the one-time `uv run pre-commit install`; `uv run pre-commit run --all-files`; using `uv run ruff`, not `uvx ruff`, so the locked version is used; what the hook does when it changes files (re-stage and commit again) and the partially staged case from design D3; that the hook needs `uv` on `PATH`; and `git config blame.ignoreRevsFile .git-blame-ignore-revs`, with the note that blame then fails on checkouts older than that file. Verify each command runs as written and `uv run pytest tests/test_readme.py` passes.
- [x] 4.2 Update `AGENTS.md`: add `uv run ruff check`, `uv run ruff format` and the whole-repo check to "Commands"; note that the commit hook fixes files and fails the commit, so changes must be re-staged, and that it also runs in worktrees; say where a hook for another file type goes. Verify the listed commands run as written.

## 5. Final check

- [x] 5.1 Verify `uv run pre-commit run --all-files` exits 0, `uv run pytest` passes, and `openspec validate add-lint-format-hook --strict` passes.
- [x] 5.2 Commit the hand fixes, `.pre-commit-config.yaml`, `.git-blame-ignore-revs` and the docs (D6 commit 3). Verify the commit goes through the installed hook if 3.4 installed it, and that `git status` is clean apart from the change directory if it is left uncommitted.
