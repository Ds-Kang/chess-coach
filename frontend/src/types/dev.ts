/** Response types for the developer page (`/dev`, only with CHESS_TUTOR_DEV=1). */

import type { FactSheet } from './factsheet'
import type { JobEvent } from './job'

/** Attached only by `GET /api/dev/factsheet`. */
type FactSheetLint = {
  ok: boolean
  issues: { kind: string; detail: string }[]
}

export type DevFactSheet = {
  factsheet: FactSheet
  lint: FactSheetLint
}

/** The backend's `EnginePool.stats()`; leased is `size - available`. Only `name` and `error` arrive when `stats()` fails. */
type DevPoolHealth = {
  name: string
  size: number
  available: number
  searches: number
  failures: number
  leases_waited: number
  engine_id: string
  threads: number
  hash_mb: number
  error?: string
}

export type DevHealth = {
  engine: {
    available: boolean
    pools?: DevPoolHealth[]
    /** Engine pids of all pools, not per pool. */
    pids?: number[]
    exe?: string
    engine_id?: string | null
    note?: string
  }
  llm: { provider: string | null; model: string | null }
  db: Record<string, unknown>
  procs: { stockfish: number | null }
  sim?: DevSim
}

/** Linear-interpolation quantiles (dev/perf.py); p95 is null below n=20 and p99 below n=100. */
type DevRouteStat = {
  route: string
  n: number
  p50: number | null
  p95: number | null
  p99: number | null
  max: number
  errors: number
}

export type DevPerf = {
  routes: DevRouteStat[]
  /** For streaming, `total_ms` and `ttfb_ms` differ greatly. */
  recent: { route: string; total_ms: number; ttfb_ms: number; status: number; at: number; streaming: boolean }[]
  /** The whole recorder, whatever the filter; `since` is Unix seconds. */
  totals: {
    requests: number
    buffered: number
    buffer_max: number
    routes: number
    errors: number
    since: number
    uptime_s: number
  }
  /**
   * Only with `route` or `min_total_ms`. `routes`/`requests`/`errors` follow `route` only (per-route aggregates);
   * `recent` counts the matching ring-buffer rows before `limit`.
   */
  filtered?: {
    route: string | null
    min_total_ms: number | null
    routes: number
    requests: number
    errors: number
    recent: number
  }
  percentile_method: string
}

/** One entry of `GET /api/dev/bench/artifacts`; `modified` is Unix seconds. */
export type DevBenchArtifactInfo = {
  name: string
  /** `docs` = docs/bench, `private` = private/bench (gitignored), `run` = data/dev/bench_runs. */
  source: 'docs' | 'private' | 'run'
  path: string
  size_bytes: number
  modified: number
}

export type DevBenchArtifacts = {
  artifacts: DevBenchArtifactInfo[]
}

/** `GET /api/dev/bench/artifacts?name=`; with `include_rows=false`, arrays over 12 fold into `{_rows_omitted, _sample}`. */
export type DevBenchArtifact = {
  name: string
  path: string
  size_bytes: number
  modified: number
  include_rows: boolean
  data: unknown
}

export type DevEngineSearchRequest = {
  fen: string
  threads?: number
  hash_mb?: number
  /** Send null in depth mode; omitted means the server's default 800k. */
  nodes?: number | null
  depth?: number | null
  time_s: number
  multipv?: number
  isolated?: boolean
}

/** `GET /api/dev/experiments`; `kinds` are those `POST` accepts. */
export type DevExperimentList = {
  jobs: Record<string, unknown>[]
  kinds: string[]
  bench_scripts: string[]
}

/** The job stream plus `log` (a line from the bench script). */
export type DevExperimentEvent =
  | JobEvent
  | { type: 'log'; data: { line: string; n?: number; kind?: string } }

type DevSimFakeLlm = {
  enabled: boolean
  recording?: string
  ttft_ms?: number
  gap_ms?: number
  chunk_chars?: number
  fail_after?: number
}

/** Server simulator state; the store starts at `{}`, so every field is optional. `fake_llm` is on when `fake_llm.enabled`. */
export type DevSim = {
  latency_ms?: number
  error_rate?: number
  error_status?: number
  seed?: number | null
  fake_llm?: DevSimFakeLlm
  active?: boolean
  updated_at?: number
  recordings?: string[]
}

/** `POST /api/dev/sim` body; only the knobs given change. */
export type DevSimPatch = {
  latency_ms?: number
  error_rate?: number
  error_status?: number
  seed?: number | null
  fake_llm?: boolean | Partial<DevSimFakeLlm>
}

/** `POST /api/dev/sim` response; the state is in `sim`. */
export type DevSimResponse = {
  sim: DevSim
  fake_llm_estimate?: Record<string, unknown>
  applied?: DevSimPatch
}
