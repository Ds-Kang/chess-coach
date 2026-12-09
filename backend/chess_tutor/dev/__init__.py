"""Developer tools, used only with `CHESS_TUTOR_DEV=1`.

- `perf`: raw ASGI timing middleware, ring buffer and per-route aggregates
- `sim`: latency, error and fake-LLM injection for UX experiments
- `experiments`: the experiments and their jobs. The job surface, temporary pools, subprocesses, the LLM probe and
  exceptions live in `devjobs`, `temp_pools`, `subproc`, `llm_ttft` and `errors`, re-exported by `experiments`
- `factsheet_lint`: fact-sheet lint (contract section 5 invariants); the router returns it with the sheet

The router is `chess_tutor.api.dev`. With `settings.dev`, `api/app.py` mounts it at `/api/dev` and calls
`perf.install(app)`. On shutdown `experiments.shutdown_all()` runs before `Engines.close()` to clean up temporary
pools and bench subprocesses.

This package never calls the LLM except `experiments.llm_probe()`, which does nothing unless `confirm is True`.
"""
