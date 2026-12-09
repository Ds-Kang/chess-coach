# Configuration

The app reads `.env` at the repo root and the environment; a variable already set in the environment wins. The
Settings page wins over both for what it covers (coach provider, model, API keys, auto sync, appearance, engine).

## Where files live

| | Read-only files (`frontend/dist`, `tools/`) | Written data (DB, imported games) |
|---|---|---|
| From source | repo root | repo root (`data/tutor.db`) |
| exe | exe folder | `%LOCALAPPDATA%\chess-tutor` (Windows), `~/Library/Application Support/chess-tutor` (macOS), `$XDG_DATA_HOME/chess-tutor` or `~/.local/share/chess-tutor` (Linux) |

The exe folder is portable: games and the database live in the OS user data folder, not next to the exe, unless
`CHESS_TUTOR_DATA_ROOT` points there.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `CHESS_TUTOR_DATA_ROOT` | auto | Root for written data. Point it at the exe folder for a portable install |
| `CHESS_TUTOR_DB` | `data/tutor.db` | SQLite path, relative to the data root |
| `CHESS_TUTOR_CHAT_POOL` / `CHESS_TUTOR_BATCH_POOL` | 2 / 4 | Engines for chat and for batch work |
| `CHESS_TUTOR_HASH_MB` | 256 | Engine hash. Another size caches under its own engine id |
| `CHESS_TUTOR_USERNAME` | — | Your usernames, comma-separated, case-insensitive |
| `CHESS_TUTOR_LOCALE` | `en` | Language of server-rendered text: `en`, `ko`, or `keys` (prints keys, for tests). Set the UI to the same language with `VITE_LOCALE` |
| `CHESS_TUTOR_MODE` | auto | `dev` or `prod`; `prod` when `frontend/dist/index.html` exists |
| `LLM_PROVIDER` / `LLM_MODEL` | `ollama` / provider default | Coach provider when Settings has no choice |

Provider keys, Claude CLI options and the rest are in [`.env.example`](../.env.example). Developer flags
(`CHESS_TUTOR_DEV`, `VITE_DEV_TOOLS`) are in [CONTRIBUTING.md](../CONTRIBUTING.md#developer-tools).

## Desktop exe options

The exe serves on port 17630 (or a free port when that is taken) and opens an app window (the default browser when
pywebview is missing). Closing the window stops the server and the engines. Options: `--port N` (fixed port),
`--browser` (default browser instead of the app window), `--no-open` (neither), `--version`.

## Engine

The app looks for `tools/stockfish/stockfish/stockfish-windows-x86-64-universal.exe`, then for the first
`stockfish*.exe` under `tools/` by name, so keep one build there. Settings › Engine can point to your own UCI engine
instead; it applies on the next start, and the app falls back to the bundled engine if yours does not start. The
judgement thresholds are calibrated for Stockfish. Games judged with another engine (or another Hash size) keep their
judgements; the review page offers to judge them again with the current engine and never does it by itself.

## Coach provider

Pick the provider on the **Settings** page (Claude API, Gemini, OpenAI, local Ollama). **Test
connection** only lists the provider's models and uses no tokens. Without a choice there, `LLM_PROVIDER` /
`LLM_MODEL` decide, and the default is `ollama`. If the provider is not available, an error banner appears and the
template answer stays.

Claude is available only through the Claude API (`anthropic`) with your own API key. A Settings file or `LLM_PROVIDER`
that still names `claude_code` counts as no choice: Settings and the coach say the option was removed and point to
Claude (API key). A valid `LLM_PROVIDER` in `.env` is used meanwhile; without one, the coach has no provider until you
pick one.

The LLM is called only for a question you send. With `anthropic` (the Claude API, billed per token):

- it needs the optional SDK, `pip install anthropic==2.12.0` (the pinned line in `backend/requirements.txt`; the
  release exe bundles it), and a key typed on the Settings page, else `ANTHROPIC_API_KEY`, else an `ant auth login` profile;
- it never sends `temperature` (or any other sampling setting), whatever the caller asks for: the API rejects them on
  every model, so answers use the model's default sampling;
- thinking is off unless `ANTHROPIC_THINK=true`, because thinking counts against the answer's length cap. Claude Haiku
  5.5 and the other Claude 5 models think by default, so the request turns it off (`thinking: disabled`, or
  `between_tools` on Sonnet 5.5); Opus 5.5, Fable and Mythos cannot turn it off and run at `effort: low` instead.
  With `ANTHROPIC_THINK=true`, models with adaptive thinking stream a thinking summary as progress; older models
  (Haiku 4.5) answer without thinking.

## Local only

The server answers only when `Host` is `127.0.0.1`, `localhost` or `::1`, and rejects cross-site requests. There is
no authentication, so this is its gatekeeper.
