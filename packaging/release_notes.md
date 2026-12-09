{changes}

## Download (Windows 10/11, x64)

Download `{zip}`, unzip it and run `chess-tutor.exe`. The exe is not signed, so Windows SmartScreen may warn: choose **More info → Run anyway**. Games and settings are stored in `%LOCALAPPDATA%\chess-tutor`, not in the unzipped folder.

`{sums}` has the SHA-256 of every file here (`Get-FileHash <file>` in PowerShell).

## Licences and source

Chess Coach is GPL-3.0-or-later; its source is this release's tag (the "Source code" archives).

The zip bundles Stockfish {stockfish_version} (GPL-3.0) with its licence text and its complete source, as the official Stockfish release ships them (`tools/stockfish/Copying.txt`, `tools/stockfish/src/`). `{stockfish_source}` is the same source as the archive of the Stockfish tag `{stockfish_tag}` ({stockfish_source_url}).

The other bundled components and their licences are listed in `THIRD_PARTY_NOTICES.txt` next to the exe.
