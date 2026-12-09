/** Openings: score against the expected score per opening family, White and Black. */

import type { ReactNode } from 'react'

import { OPENING_COPY, openingWord } from '../../lib/styleCopy'
import type { StyleOpening, StyleReport } from '../../types'
import { RangeBar, RangeLegend, RangeScale } from './StyleCharts'
import { Section } from './StyleParts'

function OpeningList({ title, rows }: { title: string; rows: StyleOpening[] }): ReactNode {
  return (
    <div className="opening-col">
      <h3 className="opening-col-title">{title}</h3>
      {rows.length ? <RangeScale /> : null}
      {rows.length === 0 ? (
        <p className="metric-what">{OPENING_COPY.empty}</p>
      ) : (
        <ul className="opening-list">
          {rows.map((row) => {
            const word = openingWord(row)
            return (
              <li className="opening" key={row.family}>
                <div className="opening-top">
                  <span className="opening-name" lang="en">
                    {row.family}
                  </span>
                  <span className={`opening-word opening-word-${word.tone}`}>{word.text}</span>
                </div>
                <RangeBar score={row.score} ci={row.ci} expected={row.expected} />
                <p className="opening-nums num">
                  {OPENING_COPY.row(row.n, row.score, row.expected)}
                  <span className="visually-hidden">{OPENING_COPY.rangeSpoken(row.ci[0], row.ci[1])}</span>
                </p>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function OpeningsSection({ report }: { report: StyleReport }): ReactNode {
  return (
    <Section which="openings">
      <p className="style-lead">{OPENING_COPY.lead}</p>
      <RangeLegend
        score={OPENING_COPY.legendScore}
        expected={OPENING_COPY.legendExpected}
        range={OPENING_COPY.legendRange}
      />
      <div className="opening-columns">
        <OpeningList title={OPENING_COPY.white} rows={report.openings.white} />
        <OpeningList title={OPENING_COPY.black} rows={report.openings.black} />
      </div>
      <p className="style-note">{OPENING_COPY.names}</p>
    </Section>
  )
}
