/**
 * SAN tokens the streaming answer calls moves of the side not to move, so they get no chip before the server verifier's
 * `opponent_moves` arrives. Role words and side rules mirror `llm/verify.py` (`_role_issues`, `_side`) but catch wider:
 * when in doubt, no chip. The screen filters by the union of both, so the layout does not shift.
 */

const SAN = String.raw`(?<![0-9A-Za-z])(?<san>O-O-O|O-O|0-0-0|0-0|[KQRBN][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?|[a-h]x[a-h][1-8](?:=[QRBN])?[+#]?|[a-h][1-8](?:=[QRBN])?[+#]?)(?![0-9A-Za-z])`

type Side = 'mover' | 'opponent'

type RoleRule = {
  re: RegExp
  /** The side when there is no side word. */
  fallback: Side
}

// Korean (`locales/ko/lexicon.py`)
const KO_OWNER = String.raw`(?:(?<![가-힣])(?<owner>상대(?:방|편)?|내|나|제|저|당신)(?:의|가|이|는|은)?\s*)?`
const KO_BEST = String.raw`(?:최선(?:의\s*)?(?:수순|수)?|가장\s*좋은\s*수|제일\s*좋은\s*수)`
/** End of a role word after the token (as in the verifier's `OPPONENT_AFTER_RE`). */
const KO_ROLE_END = String.raw`(?:이?다|입니다|이?에요|예요|이?야|이?죠|이었|였|이고|이며|이지만|인\s|\s*[.!,)\]\n]|\s*$)`
const KO_RULES: RoleRule[] = [
  // `상대의 최선은 Rxf7+` ("the opponent's best is Rxf7+")
  { re: new RegExp(String.raw`${KO_OWNER}${KO_BEST}\s*(?:은|는|이|가|인)?\s*(?:바로\s*|단연\s*|역시\s*)?${SAN}`, 'g'), fallback: 'mover' },
  // `상대의 응수 Nf6` ("the opponent's reply Nf6"): the verifier skips this role, but a reply is always the opponent's
  { re: new RegExp(String.raw`${KO_OWNER}(?:최선(?:의)?\s*)?(?:응수|대응수|답수)\s*(?:은|는|이|가|인|로|으로)?\s*${SAN}`, 'g'), fallback: 'opponent' },
  // `상대가 노리는 수는 Bc4` ("the move the opponent is aiming for is Bc4"): wider than the verifier
  {
    re: new RegExp(String.raw`(?<![가-힣])(?<owner>상대(?:방|편)?)(?:가|이|는|은)\s*노리는\s*(?:수|것)\s*(?:은|는|이|가)?\s*${SAN}`, 'g'),
    fallback: 'opponent',
  },
  // `상대의 위협은 Nxe4` ("the opponent's threat is Nxe4")
  { re: new RegExp(String.raw`${KO_OWNER}(?:위협|노림수)(?:수)?\s*(?:은|는|이|가|인)?\s*${SAN}`, 'g'), fallback: 'opponent' },
  // `상대가 둔 수 Kc7` ("the move the opponent played, Kc7")
  {
    re: new RegExp(String.raw`(?:(?<![가-힣])(?<owner>상대(?:방|편)?|내|나|제|저|당신|네)(?:가|이|는|은)?\s*)?(?:실제로\s*|방금\s*|막\s*)?(?<![가-힣])둔\s*(?:수\s*(?:는|은|가|이|인)?\s*)?${SAN}`, 'g'),
    fallback: 'mover',
  },
  // `상대가 방금 Nc6을 둬서` ("because the opponent just played Nc6")
  {
    re: new RegExp(String.raw`(?<![가-힣])(?<owner>상대(?:방|편)?|내|나|제|저|당신|네)(?:가|이|는|은)(?![가-힣])\s*(?:(?:방금|막|직전에|먼저)\s*)?${SAN}\s*(?:을|를)\s*(?:둬서|뒀|두었|둔)`, 'g'),
    fallback: 'mover',
  },
  // `Bg5가 상대의 최선 응수예요` ("Bg5 is the opponent's best reply"): the role word comes after the token
  {
    re: new RegExp(
      // The role word must be followed by a copula or punctuation, else my move in "X는 상대의 위협을 막아요" is swallowed.
      String.raw`${SAN}\s*(?:이|가|은|는|도)?\s*(?<![가-힣])(?<owner>상대(?:방|편)?|내|나|제|당신)(?:의)?\s*(?:최선(?:의)?\s*(?:응수|대응수|수순|수)?|응수|대응수|위협|노림수|가장\s*좋은\s*(?:응수|수))${KO_ROLE_END}`,
      'g',
    ),
    fallback: 'opponent',
  },
]
/** The `Bb5가 최선이다` ("Bb5 is best") form; the side is `상대` within the 8 characters before the token. */
const KO_BEST_AFTER = new RegExp(
  String.raw`${SAN}\s*(?:이|가|은|는|도)?\s*(?:바로\s*|단연\s*|역시\s*)?${KO_BEST}(?:이?다|입니다|이?에요|이?야|이었|였|이고|이며|이지만|인\s|\s*[.!,)\]\n]|\s*$)`,
  'g',
)

// English (`locales/en/lexicon.py`)
const EN_OWNER = String.raw`(?:(?:(?<![\w’'])(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])(?<owner>opponent(?:[’']s)?|[Yy]our|[Mm]y|[Oo]ur)[ \t]+)?`
const EN_RULES: RoleRule[] = [
  // "your opponent's best move is Rxf7+"
  {
    re: new RegExp(String.raw`${EN_OWNER}(?:[Tt]he[ \t]+|[Tt]his[ \t]+)?(?:engine[’']s[ \t]+)?(?:best|strongest|top)(?:[ \t]+(?:move|choice|option|line|continuation|try))?[ \t]*(?:is|was|would[ \t]+(?:have[ \t]+)?been|would[ \t]+be|:)?[ \t]*(?:(?:still|clearly|simply|probably|actually|just)[ \t]+)?${SAN}`, 'g'),
    fallback: 'mover',
  },
  // "the best reply is dxe4": a reply is always the other side's move
  {
    re: new RegExp(String.raw`${EN_OWNER}(?:[Tt]he[ \t]+)?(?:(?:best|strongest|only|main)[ \t]+)?(?:reply|response|answer|defen[cs]e)[ \t]*(?:is|was|would[ \t]+be|:|,)?[ \t]*(?:(?:still|now|really|probably)[ \t]+)?${SAN}`, 'g'),
    fallback: 'opponent',
  },
  // "your opponent's threat is Nxe4"
  {
    re: new RegExp(String.raw`${EN_OWNER}(?:[Tt]he[ \t]+|[Aa][ \t]+)?(?:(?:main|real|big|immediate|biggest)[ \t]+)?threat[ \t]*(?:is|was|:|,|of)?[ \t]*(?:(?:still|now|really)[ \t]+)?${SAN}`, 'g'),
    fallback: 'opponent',
  },
  // "your opponent played Kc7"
  {
    re: new RegExp(String.raw`(?<![\w’'])(?:(?:[Tt]he[ \t]+)?move[ \t]+)?(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<owner>opponent|[Yy]ou|I|[Ww]e|[Yy]our|[Mm]y)(?:[’']s)?[ \t]+(?:(?:actually|just|then|really|already)[ \t]+)?(?:played[ \t]+(?:(?:was|is)[ \t]+)?(?:the[ \t]+move[ \t]+)?|move(?:[ \t]+(?:was|is))?[ \t]*:?[ \t]+|answered[ \t]+with[ \t]+)(?<![-–])${SAN}`, 'g'),
    fallback: 'mover',
  },
  // "For your opponent, d4 is the best move"
  {
    re: new RegExp(String.raw`(?:[Ff]or[ \t]+)?(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])(?<owner>opponent(?:[’']s)?|you|[Yy]our|[Mm]y)[ \t]*,?[ \t]+(?<![-–])${SAN}[ \t]+(?:is|was|would[ \t]+(?:have[ \t]+)?been|would[ \t]+be|remains)[ \t]+(?:(?:still|clearly|simply|also|really)[ \t]+)?(?:the[ \t]+)?(?:engine[’']s[ \t]+)?(?:best|strongest|top)\b`, 'g'),
    fallback: 'mover',
  },
  // "your opponent threatens Bc4": wider than the verifier
  {
    re: new RegExp(String.raw`(?:(?:[Yy]our|[Tt]he)[ \t]+)(?<owner>opponent)[ \t]+(?:(?:now|then|also|really)[ \t]+)?(?:threatens|wants[ \t]+to[ \t]+play|can[ \t]+play|could[ \t]+play|will[ \t]+play|is[ \t]+threatening|plans)[ \t]+${SAN}`, 'g'),
    fallback: 'opponent',
  },
  // "Bg5 is your opponent's best reply": the role after the token
  {
    re: new RegExp(String.raw`(?<![-–])${SAN}[ \t]+(?:is|was|would[ \t]+be|remains)[ \t]+(?:(?:still|clearly|simply|also|really)[ \t]+)?(?:(?:[Yy]our|[Tt]he)[ \t]+(?=opponent))?(?<![\w’'])(?<owner>opponent|[Yy]our|[Mm]y)(?:[’']s)?[ \t]+(?:(?:best|strongest|top|main|only)[ \t]+)?(?:move|reply|response|answer|threat|idea|defen[cs]e|choice|try)\b`, 'g'),
    fallback: 'opponent',
  },
]

/** Strips check/mate marks and turns `0-0` into `O-O` (the verifier's `_norm`). */
export function normalizeSan(raw: string): string {
  return raw
    .replace(/[+#!?]+$/, '')
    .replace('0-0-0', 'O-O-O')
    .replace('0-0', 'O-O')
}

function sideOf(owner: string | undefined, fallback: Side, moverIsViewer: boolean): Side {
  if (!owner) return fallback
  const opponentWord = owner.startsWith('상대') || owner.startsWith('opponent')
  if (opponentWord) return moverIsViewer ? 'opponent' : 'mover'
  return moverIsViewer ? 'mover' : 'opponent'
}

/** Normalised SAN tokens called opponent moves; legality is not checked. `moverIsViewer`: `context.mover_is_viewer`. */
export function opponentRoleTokens(text: string, moverIsViewer = true): Set<string> {
  const out = new Set<string>()
  if (!text) return out
  const hangul = /[가-힣]/.test(text)
  for (const rule of hangul ? [...KO_RULES, ...EN_RULES] : EN_RULES) {
    rule.re.lastIndex = 0
    for (const match of text.matchAll(rule.re)) {
      const san = match.groups?.san
      if (san && sideOf(match.groups?.owner, rule.fallback, moverIsViewer) === 'opponent') out.add(normalizeSan(san))
    }
  }
  if (hangul) {
    KO_BEST_AFTER.lastIndex = 0
    for (const match of text.matchAll(KO_BEST_AFTER)) {
      const san = match.groups?.san
      const at = match.index ?? 0
      const owner = text.slice(Math.max(0, at - 8), at).includes('상대') ? '상대' : undefined
      if (san && sideOf(owner, 'mover', moverIsViewer) === 'opponent') out.add(normalizeSan(san))
    }
  }
  return out
}

/** Sorted array for `backend/tests/test_opponent_roles_parity.py`, which calls it via Node. */
export function opponentRoleList(text: string, moverIsViewer = true): string[] {
  return [...opponentRoleTokens(text, moverIsViewer)].sort()
}
