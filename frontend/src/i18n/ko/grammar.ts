/**
 * Korean particle and number helpers (the rules exist only in Korean). A particle after a variable word is chosen by
 * how its last character is read aloud; the backend's `locales/ko/josa.py` follows the same rule.
 */

/** Word + 으로/로: '로' with no final consonant or ㄹ ('나이트로', '퀸으로'); square names go by the spoken digit. */
export function withRo(word: string): string {
  const last = word.trim().slice(-1)
  if (!last) return `${word}로`
  const code = last.charCodeAt(0)
  if (code >= 0xac00 && code <= 0xd7a3) {
    const jong = (code - 0xac00) % 28
    return jong === 0 || jong === 8 ? `${word}로` : `${word}으로`
  }
  // Digits read 영, 삼, 육 end in a non-ㄹ consonant -> 으로.
  if (/[036]/.test(last)) return `${word}으로`
  // Letters: only 엠 and 엔 take 으로.
  if (/[MNmn]/.test(last)) return `${word}으로`
  return `${word}로`
}

export function topicParticle(word: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00
  if (code < 0 || code > 11171) return '는'
  return code % 28 === 0 ? '는' : '은'
}

/** Subject particle '이'/'가' by the spoken last character: '%' and 'p' take '가', digits by their reading ('3판이'). */
export function subjectParticle(word: string): string {
  const last = word.charAt(word.length - 1)
  if (/[0-9]/.test(last)) return '013678'.includes(last) ? '이' : '가'
  const code = word.charCodeAt(word.length - 1) - 0xac00
  if (code < 0 || code > 11171) return '가'
  return code % 28 === 0 ? '가' : '이'
}

export function copula(word: string): string {
  return topicParticle(word) === '은' ? '이에요' : '예요'
}

export function count(n: number): string {
  return n.toLocaleString('ko-KR')
}

/** A non-zero value that rounds to 0 is '1% 미만'. */
export function share(value: number): string {
  const pct = Math.round(value * 100)
  if (pct === 0 && value > 0) return '1% 미만'
  return `${pct}%`
}

export function pts(value: number): string {
  const p = Math.round(value * 100)
  if (p === 0) return '0%p'
  return `${p > 0 ? '+' : '−'}${Math.abs(p)}%p`
}

export function ptsRange(ci: [number, number]): string {
  return `${pts(ci[0]).replace('%p', '')}~${pts(ci[1])}`
}

export function per100(value: number): string {
  return `100수당 ${value.toFixed(1)}번`
}

export function month(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

export function monthShort(d: Date): string {
  return `${String(d.getFullYear()).slice(2)}.${String(d.getMonth() + 1).padStart(2, '0')}`
}

export function range(lo: string, hi: string): string {
  return `${lo} ~ ${hi}`
}

export function duration(seconds: number): string {
  if (seconds < 60) return '1분 안에'
  return `약 ${Math.round(seconds / 60)}분`
}
