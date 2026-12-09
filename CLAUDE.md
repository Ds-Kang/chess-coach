# CLAUDE.md

Guidance for Claude Code sessions in this repository.

- **Read first:** `README.md` (setup, commands) and `CONTRIBUTING.md` (workflow, rules, pitfalls). API, SSE, database
  and fact-sheet shapes: `docs/WEBAPP_CONTRACT.md`; other design notes are in `docs/`.
- **Workflow:** follow [CONTRIBUTING.md](CONTRIBUTING.md). New features go issue → branch
  `<type>/<issue>-<slug>` → PR with `Closes #N` → merge after the local checks pass. Never commit to `main`
  directly. Use a git worktree when working on more than one branch at a time.
- **Checks:** `cd backend && python -m unittest discover -s tests -t .` and
  `cd frontend && npx tsc -p tsconfig.app.json --noEmit && npx oxlint && npm test && npm run build`.
  CI (`.github/workflows/ci.yml`) runs both on every PR; merge only when `gh pr checks` shows `backend`,
  `backend (windows)` and `frontend` green, plus `windows build` when it runs (GitHub does not enforce it).
  Changed behaviour gets tests (frontend: vitest `src/**/*.test.ts(x)`, network via `src/test/fakeApi.ts`).
- **Environment:** Python comes from the conda env `chess-tutor`; run backend commands from `backend/`
  (the package is not installed). On Windows, write multi-line Python to a file instead of inlining it in a shell
  heredoc (backslashes get mangled).
- **Rules:** no personal data in tracked files (use `private/`); docs in English; no LLM calls and no package
  installs unless the user asks; engine limits only via `build_limit`; close pools before stopping their loop;
  finished games only.
- **Personal or dated notes** (session logs, measurements on your own games, plans) go in `private/` (gitignored), never
  in tracked files. No dates, issue history or "used to" narration in docs or comments.
