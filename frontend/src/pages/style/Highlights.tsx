/** "At a glance": the clearest weaknesses and strengths, the biggest source of loss, fixed habits. */

import type { ReactNode } from 'react'

import {
  changeTitle,
  fmtValue,
  HIGHLIGHT_COPY,
  highlightCopy,
  isStale,
  latestScope,
  lossCauseCard,
  recentWord,
  METRIC_COPY,
  STYLE_SECTIONS,
  unitOf,
} from '../../lib/styleCopy'
import type { StyleReport } from '../../types'
import { HighlightCard, Section, ToneLabel } from './StyleParts'
import { beforeAfter } from './styleMetrics'

export function Highlights({ report }: { report: StyleReport }): ReactNode {
  const weak = report.highlights.filter((h) => h.verdict === 'weakness')
  const strong = report.highlights.filter((h) => h.verdict === 'strength')
  // "Biggest source of loss", not a peer comparison: one card in that spot if there are no weaknesses, otherwise below
  // them.
  const cause = lossCauseCard(report)
  // If "Doing well" is empty, show up to two 'fixed habits' from the period comparison there (findings only, when not
  // partial).
  const improved =
    strong.length === 0 && !report.partial
      ? report.changes.filter((c) => c.level === 'finding' && c.kind === 'improved').slice(0, 2)
      : []
  const scope = latestScope(report)
  const recent = recentWord(report)
  const nothing = weak.length === 0 && strong.length === 0 && !cause && improved.length === 0

  const card = (h: (typeof report.highlights)[number]) => {
    const copy = highlightCopy(h.key, h.verdict)
    const unit = unitOf(h.key)
    const prefix = unit === 'score' ? HIGHLIGHT_COPY.scorePrefix : ''
    const section = METRIC_COPY[h.key].section
    return (
      <HighlightCard key={h.key} kind={h.verdict} glyph={h.verdict === 'strength' ? '✓' : '!'} title={copy.title}>
        <p className="hl-sentence">{copy.sentence}</p>
        <p className="hl-nums num">
          {prefix}
          {HIGHLIGHT_COPY.me} <strong>{fmtValue(unit, h.value)}</strong> · {HIGHLIGHT_COPY.peers}{' '}
          {fmtValue(unit, h.opp_value)}
        </p>
        <a className="hl-link" href={`#${STYLE_SECTIONS[section].id}`}>
          {HIGHLIGHT_COPY.linkTo(section)}
        </a>
      </HighlightCard>
    )
  }

  return (
    <Section which="highlights">
      <p className="style-lead">{nothing ? HIGHLIGHT_COPY.nothing : HIGHLIGHT_COPY.intro}</p>
      {nothing ? null : (
        <div className="hl-columns">
          <div className="hl-column">
            <h3 className="hl-heading">
              <ToneLabel tone="weakness" glyph="!">
                {HIGHLIGHT_COPY.weaknessTitle}
              </ToneLabel>
            </h3>
            {weak.length || cause ? (
              <ul className="hl-list">
                {weak.map(card)}
                {cause ? (
                  <HighlightCard kind="cause" glyph="i" title={cause.title}>
                    <p className="hl-qualifier">{cause.qualifier}</p>
                    <p className="hl-nums">{cause.sentence}</p>
                    {cause.context.map((line) => (
                      <p className="hl-sentence" key={line}>
                        {line}
                      </p>
                    ))}
                    <p className="hl-links">
                      {cause.sections.map((section) => (
                        <a key={section} className="hl-link" href={`#${STYLE_SECTIONS[section].id}`}>
                          {HIGHLIGHT_COPY.linkTo(section)}
                        </a>
                      ))}
                    </p>
                  </HighlightCard>
                ) : null}
              </ul>
            ) : (
              <p className="hl-none">{HIGHLIGHT_COPY.noWeakness}</p>
            )}
          </div>
          <div className="hl-column">
            <h3 className="hl-heading">
              {improved.length ? (
                <ToneLabel tone="improved" glyph="↗">
                  {isStale(report) ? HIGHLIGHT_COPY.improvedTitleOld : HIGHLIGHT_COPY.improvedTitle}
                </ToneLabel>
              ) : (
                <ToneLabel tone="strength" glyph="✓">
                  {HIGHLIGHT_COPY.strengthTitle}
                </ToneLabel>
              )}
            </h3>
            {strong.length ? (
              <ul className="hl-list">{strong.map(card)}</ul>
            ) : improved.length ? (
              <>
                <p className="hl-qualifier hl-improved-note">{HIGHLIGHT_COPY.improvedNote}</p>
                <ul className="hl-list">
                  {improved.map((c) => (
                    <HighlightCard key={c.key} kind="improved" glyph="↗" title={changeTitle(c, scope)}>
                      <p className="hl-nums num">{beforeAfter(c, recent)}</p>
                      <a className="hl-link" href={`#${STYLE_SECTIONS.periods.id}`}>
                        {HIGHLIGHT_COPY.linkTo('periods')}
                      </a>
                    </HighlightCard>
                  ))}
                </ul>
              </>
            ) : (
              <p className="hl-none">{HIGHLIGHT_COPY.noStrength}</p>
            )}
          </div>
        </div>
      )}
    </Section>
  )
}
