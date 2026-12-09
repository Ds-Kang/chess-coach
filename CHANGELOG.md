# Changelog

One section per release, newest first. The release workflow puts the section of the tagged version at the top of the
release notes (`packaging/release.py notes`), so a tag without its section fails.

## 0.1.0

First public release of Chess Coach, a desktop app for Windows.

- Import finished games by Lichess or Chess.com username (later imports fetch only new games), or paste a PGN.
- Opening a game runs its full Stockfish analysis by itself.
- Move judgements (`?!` / `?` / `??`), aware of opening theory and decided positions, and each side's accuracy in
  the game list.
- Every game with known opening moves shows its opening in the game list, pasted games included; the theory badge
  marks the game's moves until it first leaves the opening book.
- The analysis card calls a move a threat only when its line wins material or mates, not for a free tempo.
- Hanging pieces, the best-versus-played comparison and the material row describe the board after the move, counted
  after an exchange ends rather than halfway through it; a move that lost nothing gets no comparison.
- A move that ends the game shows the result and its grade only; a forced move is never blamed for a draw, a missed
  mate is not "as good as the best move", and the card always shows the evals the eval graph shows.
- The move card and its summary say each fact once and only what matters: the grade the card shows, a principle only
  when it explains a mistake, no default lines; games that are not yours are told as White and Black.
- The move card names the best move in its header line, and the best line opens from it; the reply to the move is
  on the board, not written out, and moves are tried on the board directly, without a separate button.
- Material, the last move with its grade, check or checkmate and the clock sit in one small strip above the board,
  on phones too.
- A three-column review page: analysis and coach, the board, and the game info with the eval graph and the moves.
- Engine lines as one compact row of moves; a gear under the board holds the board settings.
- A play-style report over your games.
- An optional AI coach: a local Ollama model, the Claude API or an OpenAI-compatible API.
- English interface; other languages may be partial and show English where a translation is missing (a Korean build is
  made from source).
- A Windows 10/11 (x64) build with Stockfish included.
