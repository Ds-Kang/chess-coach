/**
 * The prompt lab: compares answers on the same position, changing only the provider/model.
 *
 * The LLM is called only when the button is pressed, never on mount, focus, tab switch, reconnect or retry. So the call
 * is never wrapped in `useQuery` / `useMutation` (automatic retries, refetch on focus) or called inside `useEffect`,
 * and the call count is shown on screen. The only call path is `POST /api/dev/llm/probe`, which the server refuses
 * without `confirm: true` (contract section 0).
 *
 * A cloud provider bills the API key per token; the server's provider choice (Settings page, else `.env`) is the
 * default.
 */

import { useState, type ReactNode } from 'react'

import { START_FEN } from '../lib/chess'
import { UX_BUDGET, formatMs } from '../lib/format'
import { DevBoard, ErrorBanner, Field, Panel, Tag, devJson, errorText } from './DevKit'
import { Button } from '../ui/Button'

const PROVIDERS = [
  { id: '', label: '(.env default)' },
  { id: 'ollama', label: 'ollama — local (default gemma4:e4b-it-qat)' },
  { id: 'anthropic', label: 'anthropic — needs an API key' },
  { id: 'groq', label: 'groq' },
  { id: 'openrouter', label: 'openrouter' },
  { id: 'gemini', label: 'gemini' },
  { id: 'lmstudio', label: 'lmstudio — local' },
  { id: 'llamacpp', label: 'llamacpp — local' },
  { id: 'openai_compat', label: 'openai_compat — needs base_url' },
]

type ProbeResponse = {
  ttft_ms?: number
  total_ms?: number
  chunks?: number
  text?: string
  partial_streaming?: boolean
  provider?: string
  model?: string
  /** Provider failure. The server puts it in a 200 body, so check it to tell it from an empty answer. */
  error?: string | null
  /** Not finished within budget_s, so the server stopped waiting; `text` is the partial answer. */
  budget_hit?: boolean
  verification?: { ok: boolean; issues: { kind: string; detail: string }[] }
  [k: string]: unknown
}

type Run = {
  id: number
  provider: string
  model: string
  ttft_ms: number | null
  total_ms: number | null
  chunks: number | null
  partial: boolean | null
  text: string
  error: string | null
  budgetHit: boolean
  verification: ProbeResponse['verification']
}

export default function PromptLabTab(): ReactNode {
  const [fen, setFen] = useState('r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 6 5')
  const [question, setQuestion] = useState('What should I be aiming for in this position?')
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [sendPosition, setSendPosition] = useState(true)
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  /** Number of LLM calls this tab has made; rising without a button press is a bug. */
  const [callCount, setCallCount] = useState(0)

  /** The only place allowed to call the probe. */
  async function probe(): Promise<void> {
    setBusy(true)
    setError(null)
    setCallCount((n) => n + 1)
    const t0 = performance.now()
    try {
      // The probe body is {confirm, provider?, model?, system?, user?}. There are no fen/question fields: the question
      // goes in `user`, with the FEN appended.
      const body: Record<string, unknown> = { confirm: true }
      if (provider) body.provider = provider
      if (model.trim()) body.model = model.trim()
      const user = [question.trim(), sendPosition ? `Position (FEN): ${fen.trim()}` : '']
        .filter(Boolean)
        .join('\n\n')
      if (user) body.user = user
      const res = await devJson<ProbeResponse>('/dev/llm/probe', {
        method: 'POST',
        body: JSON.stringify(body),
      })
      const wall = performance.now() - t0
      setRuns((prev) => [
        {
          id: prev.length + 1,
          provider: res.provider || provider || '(default)',
          model: res.model || model.trim() || '(default)',
          ttft_ms: typeof res.ttft_ms === 'number' ? res.ttft_ms : null,
          total_ms: typeof res.total_ms === 'number' ? res.total_ms : Math.round(wall),
          chunks: typeof res.chunks === 'number' ? res.chunks : null,
          partial:
            typeof res.partial_streaming === 'boolean'
              ? res.partial_streaming
              : typeof res.chunks === 'number'
                ? res.chunks > 1
                : null,
          text: typeof res.text === 'string' ? res.text : '',
          error: typeof res.error === 'string' && res.error ? res.error : null,
          budgetHit: res.budget_hit === true,
          verification: res.verification,
        },
        ...prev,
      ])
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ display: 'grid', gap: 'var(--sp-4)' }}>
      <ErrorBanner error={error} />

      <p
        style={{
          background: 'var(--bg-sunken)',
          border: '1px solid var(--border)',
          borderRadius: 'var(--radius-control)',
          padding: 'var(--sp-2) var(--sp-3)',
          fontSize: 'var(--fs-sm)',
          margin: 0,
        }}
      >
        LLM calls this tab made in this session: <b>{callCount}</b>. Every one is a button click below — mount, focus and tab switches
        make<b> 0</b>. The fact panel, judgements and analysis are complete without the LLM, so the app works fully without this tab.
      </p>

      <div style={{ display: 'flex', gap: 'var(--sp-4)', flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <Panel title="Position" style={{ flex: '0 0 auto' }}>
          <DevBoard fen={fen} size={300} />
          <Field label="FEN">
            <input
              value={fen}
              onChange={(e) => setFen(e.target.value)}
              className="mono"
              spellCheck={false}
              style={{ width: 300 }}
            />
          </Field>
          <button type="button" className="btn-quiet" onClick={() => setFen(START_FEN)}>
            to the start position
          </button>
        </Panel>

        <Panel title="Call settings" style={{ flex: '1 1 340px' }}>
          <Field label="Question">
            <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} />
          </Field>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <Field label="provider">
              <select value={provider} onChange={(e) => setProvider(e.target.value)}>
                {PROVIDERS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="model (empty = provider default)">
              <input value={model} onChange={(e) => setModel(e.target.value)} className="mono" />
            </Field>
          </div>

          <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 'var(--fs-sm)' }}>
            <input
              type="checkbox"
              checked={sendPosition}
              onChange={(e) => setSendPosition(e.target.checked)}
            />
            also append the position (FEN) after the question
          </label>
          <p style={{ color: 'var(--text-faint)', fontSize: 'var(--fs-sm)', margin: '2px 0 0' }}>
            The probe body is <code className="mono">{'{confirm, provider?, model?, system?, user?}'}</code>. The question{' '}
            goes to <code className="mono">user</code>. Without a question or FEN the server uses its default question. Unknown fields are
            refused by the server with 422 before the LLM is called.
          </p>

          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 'var(--sp-3)' }}>
            <Button variant="primary" disabled={busy} onClick={() => void probe()}>
              Call
            </Button>
            {busy ? <Tag tone="warn">waiting for the answer — the first token can take several seconds</Tag> : null}
            {runs.length ? (
              <button type="button" className="btn-quiet" onClick={() => setRuns([])}>
                clear results
              </button>
            ) : null}
          </div>
        </Panel>
      </div>


      <Panel title={`Results: ${runs.length}`}>
        {!runs.length ? (
          <p className="empty-state">Nothing called yet. The button above is the only call path.</p>
        ) : (
          <>
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>provider</th>
                  <th>model</th>
                  <th>TTFT</th>
                  <th>Total</th>
                  <th>Chunks</th>
                  <th>Partial streaming</th>
                  <th>Verifier</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className="num">{r.id}</td>
                    <td className="mono">{r.provider}</td>
                    <td className="mono">{r.model}</td>
                    <td className="num">
                      {r.ttft_ms === null ? '—' : formatMs(r.ttft_ms)}
                      {r.ttft_ms !== null && r.ttft_ms > UX_BUDGET.llm_ttft_ms ? ' ' : null}
                      {r.ttft_ms !== null && r.ttft_ms > UX_BUDGET.llm_ttft_ms ? <Tag tone="warn">over budget</Tag> : null}
                    </td>
                    <td className="num">{r.total_ms === null ? '—' : formatMs(r.total_ms)}</td>
                    <td className="num">{r.chunks ?? '—'}</td>
                    <td>
                      {r.partial === null ? (
                        <Tag tone="muted">unknown</Tag>
                      ) : r.partial ? (
                        <Tag tone="good">arrives</Tag>
                      ) : (
                        <Tag tone="warn">one final block</Tag>
                      )}
                    </td>
                    <td>
                      {!r.verification ? (
                        <Tag tone="muted">not in the response</Tag>
                      ) : r.verification.ok ? (
                        <Tag tone="good">passed</Tag>
                      ) : (
                        <Tag tone="bad">{r.verification.issues.length} issues</Tag>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {runs.map((r) => (
              <div key={`t-${r.id}`} style={{ marginTop: 'var(--sp-3)' }}>
                <h4 style={{ fontSize: 'var(--fs-sm)', margin: '0 0 4px' }}>
                  #{r.id} {r.provider} · {r.model} · {r.text.length}자
                  {r.budgetHit ? ' ' : null}
                  {r.budgetHit ? <Tag tone="warn">budget time exceeded — partial answer</Tag> : null}
                  {r.error ? ' ' : null}
                  {r.error ? <Tag tone="bad">provider failed</Tag> : null}
                </h4>
                {r.error ? <p className="error-banner">{r.error}</p> : null}
                <p
                  style={{
                    background: 'var(--bg-sunken)',
                    padding: 'var(--sp-2) var(--sp-3)',
                    borderRadius: 'var(--radius-row)',
                    whiteSpace: 'pre-wrap',
                    margin: 0,
                  }}
                >
                  {r.text || '(empty response)'}
                </p>
                {r.verification && !r.verification.ok ? (
                  <ul style={{ fontSize: 'var(--fs-sm)', color: 'var(--sem-bad)' }}>
                    {r.verification.issues.map((issue, i) => (
                      <li key={i}>
                        <b>{issue.kind}</b> — {issue.detail}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ))}
          </>
        )}
        {error ? <p className="error-banner">{errorText(error)}</p> : null}
      </Panel>
    </div>
  )
}
