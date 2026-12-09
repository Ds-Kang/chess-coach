# Contributing

## Workflow: issue → branch → PR → merge

**Every change goes through GitHub in this order.** Only trivial typo fixes may skip the issue (they still go through a
PR). Nothing is committed to `main` directly.

### 1. Open an issue

Describe the problem, the proposal and the acceptance criteria (the issue template asks for exactly these).
Label it (`enhancement`, `bug`, `documentation`, `accessibility`, …).

```bash
gh issue create --title "Import games by username" --label enhancement
```

### 2. Branch from an up-to-date `main`

Branch name: `<type>/<issue>-<short-slug>`. Types: `feat`, `fix`, `refactor`, `perf`, `docs`, `test`, `chore`.

```bash
git switch main && git pull --ff-only
git switch -c feat/12-lichess-import
```

Working on several branches at once: use a worktree instead of switching the main checkout.

```bash
git worktree add ../chess-coach-12 -b feat/12-lichess-import main
```

### 3. Commit

- Subject: `type(scope): summary`. The scope names the area, e.g. `engine`, `analysis`, `api`, `llm`, `ui`,
  `settings`, `style`, `i18n`, `docs`.
- Keep every commit green (tests pass at each commit) so `git bisect` stays usable.

### 4. Open a pull request

- The body links the issue with `Closes #N`, says what changed and why, and how it was verified
  (the PR template has the checklist).
- Keep the PR to one issue. Split unrelated changes into their own issue and PR.

```bash
git push -u origin feat/12-lichess-import
gh pr create --fill        # then edit the body per the template
```

### 5. Checks before merging

GitHub Actions (`.github/workflows/ci.yml`) runs three jobs on every pull request and on every push to `main`. A newer
push to a pull request cancels its older run; runs on `main` are never cancelled.

- `backend`: Python 3.11 on Linux, `pip install -r backend/requirements.txt`, then the unittest suite (with
  `frontend/node_modules` installed, so the TypeScript parity tests run instead of skipping).
- `backend (windows)`: the same suite on Windows, where the release exe runs.
- `frontend`: `npm ci`, `tsc`, `oxlint` (warnings do not fail it, errors do), `npm test`, `npm run build`.

A pull request that touches what the exe is built from (`packaging/`, the locale packs, `shared/openings/`, the
frozen-path code; the `paths` list in `release.yml`) also runs `windows build`, the release dry run.

Merge only when all checks are green (`gh pr checks <pr-number>`). Where branch protection is available, require the
`backend`, `backend (windows)` and `frontend` checks on `main` (no required reviews):

```bash
gh api -X PUT repos/{owner}/{repo}/branches/main/protection --input - <<'EOF'
{"required_status_checks": {"strict": false, "contexts": ["backend", "backend (windows)", "frontend"]},
 "enforce_admins": false, "required_pull_request_reviews": null, "restrictions": null}
EOF
```

Run the same commands locally before pushing:

```bash
cd backend  && python -m unittest discover -s tests -t .
cd frontend && npx tsc -p tsconfig.app.json --noEmit && npx oxlint && npm test && npm run build
```

Commands here assume bash. In PowerShell, use `A; if ($?) { B }` instead of `A && B`, and `$env:NAME = "value"` for
environment variables.

- Changed behaviour comes with tests in the same PR: backend `unittest` under `backend/tests/`, frontend vitest files
  next to the code (`src/**/*.test.ts(x)`). Frontend tests test what the user does and sees (Testing Library queries by
  role and label, `userEvent` for clicks and keys), not snapshots. Network calls go to `src/test/fakeApi.ts`
  (`fakeApi`, `json`, `sse`); an unmocked `fetch` fails the test, so nothing reaches the backend, Chess.com, Lichess
  or an LLM. `npm run test:watch` re-runs on save.
- Tests never need Stockfish, `data/`, `private/` or `.env`: CI has none of them.
- HTTP/SSE shape changed → update `docs/WEBAPP_CONTRACT.md` in the same PR.
- Behaviour, commands or environment variables changed → update `README.md` or `docs/CONFIGURATION.md`.
- User-visible change → add a line to `CHANGELOG.md` under the current version's section (the release notes are taken
  from it; the version stays `0.1.0` until the public launch).
- UI change → check the English screenshots and describe them in the PR. UI text states results only, never the app's
  internal rules, thresholds or caveats about how it judged.
- Bundled dependency changed → update `packaging/THIRD_PARTY_NOTICES.txt`. Data source or licence changed → update
  `docs/DATA_AND_LICENSES.md`.
- Analysis, judgement or card changes → run `python -m chess_tutor.dev.invariants --db <copy> --json <file>` on a DB
  copy before and after, and put the counts in the PR. A blocking failure is a regression (`docs/INVARIANTS.md`).

### 6. Merge

- Default: **Squash and merge**, one commit per issue on `main`.
- Use **Rebase and merge** only when the branch deliberately holds separately verified commits worth keeping
  (for example a multi-package refactor where each commit is green on its own).
- Delete the branch after merging. `Closes #N` closes the issue.

```bash
gh pr merge <pr-number> --squash --delete-branch
git switch main && git pull --ff-only
git worktree remove ../chess-coach-12      # if you used a worktree
```

## Releasing

A release is a Windows zip on GitHub Releases, built by `.github/workflows/release.yml`. The version lives only in
`backend/chess_tutor/__init__.py` (`__version__`, plain `X.Y.Z`); the API, the importer User-Agent, the exe's version
resource (`chess-tutor.exe --version`) and the zip name read it. The version stays `0.1.0` until the public launch;
bump it from then on.

1. In a PR: bump `__version__` and add a `## X.Y.Z` section to `CHANGELOG.md` (it becomes the top of the release
   notes; `packaging/release_notes.md` adds the download and licence text). Merge it.
2. Tag the merge commit on `main` and push the tag:
   ```bash
   git switch main && git pull --ff-only
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```
3. The workflow fails if the tag is not `v` + `__version__`. Otherwise it builds the English exe with the Stockfish
   release pinned in `packaging/stockfish.json` (SHA-256 checked), runs `packaging/leak_check.py` on the build folder,
   and creates a **draft** release with `chess-tutor-X.Y.Z-windows-x64.zip`, the Stockfish source archive and
   `SHA256SUMS.txt`.
4. Download the zip from the draft, unzip it, start `chess-tutor.exe` and open a sample game. Then publish the draft
   by hand on GitHub. The workflow never publishes.

A dry run builds the same zip as a workflow artifact without a release: `gh workflow run release.yml --ref <branch>`
(pull requests that touch `packaging/` run it too). To move to a newer Stockfish, change the URLs and SHA-256 in
`packaging/stockfish.json` (`python packaging/fetch_stockfish.py --replace` fetches the pinned build into `tools/`).

## Ground rules

- **No personal data in tracked files.** Usernames, game URLs/IDs, positions taken from your own games, local paths,
  machine specs, account or subscription details, and dated notes or session logs go in `private/`. Which games are
  "mine" comes from `CHESS_TUTOR_USERNAME` and the accounts saved by the in-app importer, never from code.
- **Docs and code comments are in English.** Write docs in the present tense, without dates or change history. UI and
  coach text lives in the locale packs (`frontend/src/i18n/`, `backend/chess_tutor/locales/`);
  `backend/tests/test_comment_language.py` guards the backend and tooling.
- **A new text goes into the English pack.** English is the only complete, required pack; a translation (Korean or
  another pack) is optional and can follow later. Until then that language shows the English text
  ([`docs/I18N.md`](docs/I18N.md), "Partial packs").
- **No LLM calls in tests or automation.** The app calls an LLM only when the user asks a question; tests use fakes.
- **Engine lifecycle.** Create limits only through `build_limit` (always with `time=`), and when you own an
  `EnginePool`, call `pool.close()` before `loop.stop()`.
- **Finished games only.** Never import or analyse a game that is still in progress (fair-play rules of both
  Lichess and Chess.com).
- **No new dependencies without a reason in the PR.** The desktop exe bundles everything.
- **Styles.** Tokens live in `frontend/src/ui/tokens.css`, shared building blocks (buttons, chips, panels, banners)
  in `frontend/src/ui/`, and screen-specific rules in `frontend/src/styles/`, one file per area. All are imported in
  cascade order from `frontend/src/styles/index.css`; add a new file there rather than appending to an existing one.

## Private material (`private/`)

`private/` at the repo root is gitignored as a whole. It holds material derived from your own games (bench inputs with
FENs, test-set candidates) and personal notes. The bench scripts and `scripts/testset/pick_positions.py` read from and
write to it; `CHESS_TUTOR_PRIVATE_DIR` moves it. Only FEN-free summaries go in `docs/bench/`.

## Development servers

```bash
cd backend && python -m uvicorn chess_tutor.api.app:app --port 8000 --timeout-graceful-shutdown 3
cd frontend && npm run dev        # :5173, proxies /api to :8000
```

Do not add `--reload` (it orphans engine processes). Keep `--timeout-graceful-shutdown 3`, or an open SSE stream
blocks shutdown and the second Ctrl+C skips cleanup. Environment variables and data paths:
[`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

## Repository layout

```
backend/chess_tutor/   analysis (engine, judgement, fact sheet) · card · locales · llm · api · jobs · importers · style
frontend/src/          React + Vite: pages, panels, board, i18n packs, DevKit
shared/                rules and palette read by both sides; opening data
packaging/  scripts/   PyInstaller build; book index and bench tools
docs/                  design notes, configuration, sample games, README images
```

Design docs: [`WEBAPP_CONTRACT.md`](docs/WEBAPP_CONTRACT.md) (HTTP, SSE, database, fact sheet),
[`I18N.md`](docs/I18N.md) (locale packs), [`INVARIANTS.md`](docs/INVARIANTS.md) (corpus checks),
[`PLAYSTYLE.md`](docs/PLAYSTYLE.md), [`TACTICS.md`](docs/TACTICS.md), [`POSITIONAL.md`](docs/POSITIONAL.md),
[`DATA_AND_LICENSES.md`](docs/DATA_AND_LICENSES.md).

## Developer tools

- `CHESS_TUTOR_DEV=1` on the backend mounts `/api/dev/*`; `VITE_DEV_TOOLS=1` on the frontend shows the DevKit page
  (health, engine lab, bench viewer, perf, fact-sheet and prompt labs, overlay gallery, a fake LLM).
- `python -m chess_tutor.dev.invariants` (from `backend/`): corpus checks on a DB copy, see `docs/INVARIANTS.md`.
- `python -m chess_tutor.dev.untranslated [--json]` (from `backend/`): what each backend locale pack leaves to English
  (message keys, card, lexicon). Informational; the frontend's list is printed by `src/i18n/packs.test.ts`.
- `python -m chess_tutor.dev.evals_cache report|prune --db <file>` (from `backend/`): size of the engine cache per
  engine id and budget key, read-only. `prune` deletes only rows the app can no longer read (budget keys no setting
  produces, engines it never runs, engine ids named with `--engine`). It is a dry run unless `--apply` is given, which
  first writes a full backup next to the DB; `--vacuum` then shrinks the file. The app never deletes cache rows.
  The report also counts suspect rows, whose stored nodes/depth show a truncated search or one of another mode under
  that budget key; `prune --suspect` drops them too, so they are searched again.
- `python scripts/dev/smoke_api.py [--chat]`: integration smoke test against a running server.
- `scripts/bench/`: engine IPC, engine build and fact-sheet cost benches; results in `docs/bench/`.
  `llm_compare.py` runs the coach prompt on a fixed position set per model and provider (speed, tokens, cost per
  answer for Claude API models, verifier violations, length cuts, GPU memory); every call is a real LLM request, the
  raw rows stay in `private/bench/` and only `--summary` goes in `docs/bench/`. It and `llm_smoke.py` use the API key
  saved on the Settings page (else `.env`), read only, from the settings folder of the checkout they run from (set
  `CHESS_TUTOR_DATA_ROOT` to read the exe's); `llm_smoke.py` writes to `private/bench/` unless `--out` says otherwise.
- `python scripts/openings/build_book_index.py [--check]`: rebuild or verify the opening book index.
- README screenshots (`docs/images/`): build the frontend with `VITE_LOCALE=en`, run the app with
  `CHESS_TUTOR_LOCALE=en` and `CHESS_TUTOR_DATA_ROOT` pointing at an empty folder, paste the games in `docs/samples/`, run their full analysis, then capture `/games/<id>?ply=<n>` on a mistake with a headless browser
  in light and dark (`chrome --headless=new --window-size=1440,1000 --screenshot=<file> <url>`, plus
  `--force-dark-mode` for dark). A window at least 1200 px wide shows the board, the fact card and the eval graph together.
  Never capture your own database: the images show only the sample games.

## Pitfalls

- **Graceful shutdown on Windows.** Git Bash `kill -INT` is not delivered as Ctrl+C to a Windows process, so a
  shutdown test done that way proves nothing. Test with Ctrl+C in a console window.
- **Forced kill outside Windows.** On Windows a job object ends the engines with the server. On macOS and Linux a
  forced kill (`kill -9`) can still leave engine processes behind.
- **Inline Python on Windows.** Write multi-line Python to a file instead of passing it through a shell heredoc;
  backslashes get mangled.
- **Measuring.** Time a small run before estimating a long one, and state the basis of the estimate. Long jobs print
  progress, save per item and carry a time cap. One observation is a hypothesis: re-check it before acting on it.
