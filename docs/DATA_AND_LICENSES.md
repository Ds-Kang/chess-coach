# Data sources and licenses

## Data sources and terms

- **Chess.com PubAPI**: read-only, no login; monthly archives appear a few hours late. It sends no CORS headers, so the
  server fetches it, not the browser.
- **Lichess API**: the public game export, read-only.
- **Chess.com User Agreement, section 4(D) (AI clause)**: it bans using Chess.com content to train AI models, build
  datasets or build competing products, and its last sentence requires prior written authorization from Chess.com for
  "any other ... AI use ... involving our content". It makes no exception for a user's own games, so sending
  Chess.com games to the AI coach is not explicitly permitted by those terms. The coach calls an LLM only when you send
  a question, and sends the position and its engine facts only to the provider you picked in Settings (a local Ollama
  model by default). The app collects nothing and trains no model, and the repository holds no Chess.com games. You
  are responsible for following the terms of each platform you import from.
- **Chess.com look and feel**: the app marks moves with the standard `?!` / `?` / `??` glyphs and uses none of
  Chess.com's icons, board colours, pieces or sounds.
- **Lichess Terms of Service**: the services, API access and game databases included, may be used for personal or
  commercial purposes in your own applications, subject to the relevant licenses and to reasonable rate limits at
  Lichess's discretion; API abuse breaks the guidelines. There is no AI clause like Chess.com's 4(D).
- **Lichess API rules**: every request carries a User-Agent with a website URL, the application name or a contact
  email; one request at a time; after a 429, wait about a minute before retrying. The importer sends its app name and a
  contact, fetches serially, and after a 429 waits 60 s and retries once before stopping.
- **Lichess fair play**: only assistance during an ongoing game (engines, books, tablebases, advice) is forbidden;
  analysing finished games is fine, and the app never imports or analyses a game in progress.
- **Lichess source and assets**: the main server (lila) is AGPL-3.0-or-later. This project copies no Lichess code or
  assets (pieces, sounds, boards); the opening names and the game database exports it relies on are CC0.
- **Opening names**: the lichess [`chess-openings`](https://github.com/lichess-org/chess-openings) dataset (CC0 1.0),
  see [`shared/openings/README.md`](../shared/openings/README.md).
- **Sample games**: public game scores, see [`docs/samples/`](samples/README.md).

## Licenses

The project is GPL-3.0-or-later ([`LICENSE`](../LICENSE)). python-chess and Stockfish are GPL-3.0; the exe bundles
Stockfish, so distributing it carries GPL obligations, which is why the engine source is kept next to the engine
binary under `tools/stockfish/`. The opening data is CC0 1.0. The exe folder ships `LICENSE` and
[`THIRD_PARTY_NOTICES.txt`](../packaging/THIRD_PARTY_NOTICES.txt) next to `chess-tutor.exe`, and the licence texts of
the bundled Python packages in `_internal/licenses/`.

Release zips bundle the official Stockfish build pinned in [`packaging/stockfish.json`](../packaging/stockfish.json)
(URL and SHA-256) as that release ships it: the binary with its `Copying.txt` and the full `src/` of the tag. Each
GitHub Release also carries the source archive of the same Stockfish tag, so the source is offered from the same place
as the binary (GPL-3.0 section 6).
