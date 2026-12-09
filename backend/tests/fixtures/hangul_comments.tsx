// Fixture for `ts_hangul.mjs` (test_frontend_i18n.py): Hangul only in comments, never in a literal.
// 한 줄 주석: 스캐너가 세지 않는다.
/* 블록 주석: 이것도 세지 않는다. */
/**
 * JSDoc 주석: 마찬가지다.
 */
export function Sample({ label }: { label: string }) {
  const title = 'English only' // 줄 끝 주석
  return (
    <section aria-label={label}>
      {/* JSX 주석: 토큰이 아니라서 빠진다. */}
      <h2>{title}</h2>
      <p>Plain JSX text</p>
    </section>
  )
}
