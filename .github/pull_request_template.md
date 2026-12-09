Closes #

## What and why

<!-- What changed, and why. One issue per PR. -->

## How it was verified

- [ ] Backend: `cd backend && python -m unittest discover -s tests -t .`
- [ ] Frontend: `npx tsc -p tsconfig.app.json --noEmit`, `npx oxlint`, `npm test`, `npm run build`
- [ ] Tests added or updated for the changed behaviour (backend unittest / frontend vitest), or the reason none are needed is stated above
- [ ] CI is green (`backend`, `backend (windows)` and `frontend`; also `windows build` when the PR touches packaging)
- [ ] Manual check (describe what you ran and saw):
- [ ] UI change: English screenshots checked and described above

## Checklist

- [ ] New UI or server text added to the English pack (`frontend/src/i18n/en/`, `backend/chess_tutor/locales/en/`); a Korean translation is optional (missing ones show English)
- [ ] UI text states results only, never the app's internal rules, thresholds or caveats about how it judged
- [ ] `CHANGELOG.md` updated for user-visible changes (under the current version's section)
- [ ] `docs/WEBAPP_CONTRACT.md` updated if an HTTP/SSE shape changed
- [ ] `README.md` or `docs/CONFIGURATION.md` updated if behaviour, commands or env vars changed
- [ ] `docs/DATA_AND_LICENSES.md` updated if data sources or licences changed
- [ ] No personal data in tracked files (usernames, game URLs/IDs, own-game positions, local paths, machine specs)
- [ ] No new dependencies, or the reason is stated above; `packaging/THIRD_PARTY_NOTICES.txt` updated if a bundled dependency changed
