# Opening names (book moves)

The files `a.tsv`–`e.tsv` in this folder are copied unchanged from the lichess
[`chess-openings`](https://github.com/lichess-org/chess-openings) dataset at commit
`a6189a30dc273ccb21fc2536a9a2fefd5592a67a`. Columns: `eco`, `name`, `pgn` (3,865 named lines).

**License:** the dataset is released under the
[CC0 1.0 Universal Public Domain Dedication](https://creativecommons.org/publicdomain/zero/1.0/)
(as stated in the dataset's README). Thanks to the lichess contributors who compiled it.

## How the app uses it

`backend/chess_tutor/analysis/book.py` reads the data offline (no network) and marks book moves: a move whose
position before and after are both on a named line, in a game that starts from the standard position. Book moves are
never labelled "inaccuracy"; book moves that lose a pawn or more keep their mistake/blunder label.

`book_index.tsv` is generated from the TSV files (parsing the SAN takes ~0.7 s, reading the index ~13 ms). It holds every
position key (first four FEN fields) reached along a line and the TSV row whose name the position gets. Rebuild it after
changing the TSV files:

```bash
python scripts/openings/build_book_index.py          # rebuild
python scripts/openings/build_book_index.py --check  # verify (exit code 0 if it matches)
```

If the index does not match the TSV files (its `@source_sha256` header), the app ignores it and parses the TSV files
instead, with a warning in the log.
