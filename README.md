<div align="center">

# <img src="frontend/public/favicon.svg" width="40" height="40" alt=""> Chess Coach

Chess Coach reviews your own finished games on your computer: engine judgement per move, and a coach that explains it.

[Download](#download) · [Quick start](#quick-start) · [Features](#features) · [Docs](docs/) · [Contributing](CONTRIBUTING.md)

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/review-dark.png">
  <img src="docs/images/review-light.png" alt="Review page of Tal – Larsen, Bled 1965, at Black's 18...Rf7 blunder: the fact card with the threats and Black's better move Bd8 on the left, the board with the best reply h4 as an arrow in the middle, and the move counts, the eval graph and the move list on the right.">
</picture>
<p align="center"><sub>A sample game from <code>docs/samples/</code> on the review page.</sub></p>

## How it works

Stockfish judges every move of a finished game. The coach explains only from a **fact sheet** built from the engine's
results, so it does not invent positions. Everything runs on your computer: no server, no account, no upload.

## Features

- **Import** by Lichess or Chess.com username (in the background, only new games next time), or paste a PGN.
- **Judgement** per move (`?!` / `?` / `??`) in pawn units, aware of opening theory and of decided positions; it
  runs by itself when you open a game.
- **Fact card** for every move: the opponent's best reply, verified tactics, weak squares, the better move.
- **Coach chat** that answers from the fact card and re-runs the engine for "what if I play this instead?".
- **Eval graph and play-style report** over your whole history (engine-free, with an optional engine deep check).
- **English** interface (a Korean build is made from source; untranslated text shows in English); any LLM provider, or
  none.

## Download

Windows 10/11 (x64): get `chess-tutor-<version>-windows-x64.zip` from
[Releases](https://github.com/Ds-Kang/chess-coach/releases), unzip it and run `chess-tutor.exe` (Stockfish is
included). The exe is not signed, so SmartScreen may stop it first: **More info → Run anyway**. Games and settings live
in `%LOCALAPPDATA%\chess-tutor`, not in the unzipped folder. The window uses WebView2, which Windows 10/11 already has.

## Quick start

```bash
git clone https://github.com/Ds-Kang/chess-coach && cd chess-coach
pip install -r backend/requirements.txt          # Python 3.11
cd frontend && npm install && npm run build && cd ..
cd backend && python -m chess_tutor.desktop      # run from backend/: the package is not installed
```

Put a Stockfish build in `tools/` first (`python packaging/fetch_stockfish.py` fetches the pinned one;
[engine lookup](docs/CONFIGURATION.md#engine)). To try it, paste a game
from [`docs/samples/`](docs/samples/) on the Games page. For the Korean UI, set `CHESS_TUTOR_LOCALE=ko` in `.env` and
`VITE_LOCALE=ko` in `frontend/.env.local` before building ([details](docs/I18N.md#running-in-korean)).

<details>
<summary>Build the desktop exe</summary>

```bash
python packaging/build_exe.py --npm        # builds the frontend first; --locale ko for Korean, --clean for a fresh build
```

Run `dist/chess-tutor/chess-tutor.exe`; closing its window stops the server and engines
([options](docs/CONFIGURATION.md#desktop-exe-options)).

</details>

> [!NOTE]
> **Finished games only.** Analysing a game in progress breaks the fair-play rules of Lichess and Chess.com, so the app
> never imports or analyses one.
>
> **Unofficial.** Not affiliated with or endorsed by Chess.com or Lichess. You are responsible for following the terms
> of the sites you import from ([data sources and terms](docs/DATA_AND_LICENSES.md)).

## Importing games

Type your Lichess and/or Chess.com username on the game list and press Import; saved accounts then check for new games
by themselves. Imported usernames and `CHESS_TUTOR_USERNAME` (comma-separated) count as "me", so the app knows your
colour in each game; without one, games are shown from White's side.

## AI coach (optional)

Chat first shows a template answer from the fact sheet, then asks the LLM you pick in **Settings**. The LLM is called
only for a question you send. A local Ollama model (the default provider) needs no key. Answers are AI output and can
be wrong: the fact sheet and the answer verifier reduce this, but do not remove it.

| Tier | Method | Key | Cost |
|---|---|---|---|
| 0 (always) | Template answer | none | none |
| 1 | Local Ollama model | none | free, runs on your computer |
| 2 | Claude API (your Anthropic API key) | required | billed per token by Anthropic |
| 3 | OpenAI-compatible API (OpenAI, Gemini, others) | required | billed per token by the provider |

## Configuration

The Settings page covers the coach, accounts, appearance and engine; `.env` and environment variables cover the rest:
data paths, engine lookup and the local-only Host check, all in [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md).

## Development

Dev servers, checks, workflow, repo layout and the design docs (HTTP/SSE/database contract, locale packs, analysis
notes) are in [CONTRIBUTING.md](CONTRIBUTING.md). The code keeps the short name `chess-tutor`: the Python package
`chess_tutor`, `chess-tutor.exe`, the `chess-tutor` data folder and the `CHESS_TUTOR_*` variables.

## Credits and license

Built on [Stockfish](https://stockfishchess.org/), [python-chess](https://github.com/niklasf/python-chess) and the
lichess [`chess-openings`](https://github.com/lichess-org/chess-openings) dataset (CC0 1.0). GPL-3.0-or-later
([`LICENSE`](LICENSE)); data sources, terms and bundling notes: [`docs/DATA_AND_LICENSES.md`](docs/DATA_AND_LICENSES.md).
