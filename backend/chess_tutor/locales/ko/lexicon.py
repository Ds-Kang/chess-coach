"""Korean verifier lexicon: the phrase patterns, word lists and problem texts (`detail`, one function per check) that
`llm/verify.py` uses to read a Korean answer; the check logic stays there. Particles come from this pack's `josa`.
Principle: when in doubt, don't flag; a warning on a correct statement is worse than missing a wrong one.
Regexes compile once at import; `tests/test_verify_golden.py` guards that no result changes."""
from __future__ import annotations

import re

import chess

from ..verify_tokens import SAN_RE
from .josa import josa

# Pieces and squares, tone

PIECE_WORDS = {"킹": chess.KING, "퀸": chess.QUEEN, "룩": chess.ROOK,
               "비숍": chess.BISHOP, "나이트": chess.KNIGHT, "폰": chess.PAWN}
PIECE_WORD_OF = {v: k for k, v in PIECE_WORDS.items()}

_PIECE_ALT = "|".join(PIECE_WORDS)
SQUARE_PIECE_RE = re.compile(rf"([a-h][1-8])\s*(?:의|에\s*있는|에\s*선|위의|위)?\s*({_PIECE_ALT})")
"""Only the square-first form (`f3 나이트`): the reverse (`나이트가 f7을`) more often means "aiming at f7" (measured: false positives)."""


STRONG_WORDS = (
    "큰 실수", "블런더", "블런더다", "치명적", "결정적 실수", "심각한", "최악",
    "패착", "던졌", "망했", "완전히 졌", "완전히 무너", "blunder",
)
"""Words not allowed when the difference is small; severity is carried by words, not colour."""

STRONG_ADVICE_RE = re.compile(
    r"블런더\s*(?:를)?\s*(?:체크|확인|점검|검사|검토)(?!\s*(?:됐|돼|되|된|결과))|블런더(?:를)?\s*(?:막|예방|줄이|줄일)"
    r"|blunder[\s-]*check(?:s|ed|ing|er|list)?(?!\s+(?:confirm|show|reveal|found|find|say)\w*)"
    r"|check(?:s|ed|ing)?\s+(?:(?:every|each|your|the)\s+(?:move\s+)?)?for\s+blunders?", re.IGNORECASE)
"""Advice about a habit, not a verdict, though it contains a strong word: `블런더 체크`, `블런더를 막으려면` ("to prevent
blunders"). Verdicts are not exempted: `블런더가 확인돼요` ("a blunder is confirmed") is strong, so `가` is not accepted
and `됐/돼/되/된/결과` after `확인`/`검토` rule out the habit reading."""

UNJUDGED_WORDS = ("실수", "나쁜 수", "좋은 수", "최선이 아니", "블런더")
"""In an already won or lost position (`unjudged`) the answer must not flatly call a move good or bad."""

NEGATED_AFTER_RE = re.compile(
    r"^\s*(?:(?:수준|정도|급|이라|라|인)\s*)?"
    r"(?:[가-힣]{1,4}(?:은|는|이|가|도)\s*)?"
    r"(?:은|는|이|가|도|까지는|까진|라고는?|이라고는?|로는?|으로는?)?\s*"
    r"(?:(?:보기|하기|말하기|단정하기|할\s*수)(?:는|도|가|엔)?\s*)?"
    r"(?:아니|아닙|아냐|없|어렵|힘들|않)")
"""Negation right after a strong word: "블런더는 아니다" ("not a blunder"), "실수라고 보기 어렵다". The window is narrow:
the `없` in "블런더라 되돌릴 수 없다" ("a blunder, so it can't be undone") is not a negation."""

NEGATED_BEFORE_RE = re.compile(r"(?!)")
"""Matches nothing: Korean negates after the word (`NEGATED_AFTER_RE`); English negates in front."""

MINIMIZING_RE = re.compile(
    r"괜찮은\s*수|무난한\s*수|좋은\s*수|나쁘지\s*않|문제\s*없|사소한|"
    r"차이[가는]\s*(?:아주\s*|매우\s*)?작|작은\s*차이|취향\s*차이|(?:큰|별)\s*차이[가는]?\s*없")
"""Expressions that play down a blunder or mistake; checked only in sentences about the played move."""

CONTRAST_AFTER_RE = re.compile(
    r"^\s*(?:(?:로|으로|인\s*줄|인\s*것|아|어|게)\s*)?"
    r"(?:처럼|같지만|같아도|보이지만|보여도|알았|착각|지만|으나|는데|듯)")
""""좋은 수처럼 보이지만" ("looks like a good move, but") is not playing it down."""


# Square words and moves said in words

SQUARE_WORD_RE = re.compile(r"([a-h][1-8])\s*(?:칸|파일|랭크|줄)")

SQUARE_PARTICLE_RE = re.compile(
    r"(?<![0-9A-Za-z])([a-h][1-8])(으로|로|을|를|에서|에게|에|의|까지|부터|와|과|쪽)")
"""A coordinate with a particle (`d3를 지키는` "guarding d3", `d5에`) is a square, not a move; subject/topic particles (`d4가 최선이다`) are excluded."""

MOVE_VERB_RE = re.compile(r"^\s*(?:두|둔|둬|뒀|놓|밀|민|전진|올리|올려|찌르|찔러)")
"""With one of these verbs after it a coordinate is a pawn move even with a particle: `d4를 두면` ("if you play d4")."""

PIECE_TO_RE = re.compile(r"(킹|퀸|룩|비숍|나이트)(?:을|를)\s*([a-h][1-8])(?:으로|로)")
"""A move said in words: `나이트를 c3으로 보내` ("send the knight to c3") = `Nc3`."""


# Roles and ownership

_SAN = SAN_RE.pattern
_OWNER = r"(?:(?<![가-힣])(?P<owner>상대(?:방|편)?|내|나|제|당신)(?:의)?\s*)?"
_BEST_HEAD = r"(?:최선(?:의\s*)?(?:수순|수)?|가장\s*좋은\s*수|제일\s*좋은\s*수)"

BEST_BEFORE_RE = re.compile(
    rf"{_OWNER}{_BEST_HEAD}\s*(?P<particle>은|는|이|가|인)?\s*(?:바로\s*|단연\s*|역시\s*)?(?P<san>{_SAN})")

BEST_AFTER_RE = re.compile(
    rf"(?P<san>{_SAN})\s*(?:이|가|은|는|도)?\s*(?:바로\s*|단연\s*|역시\s*)?{_BEST_HEAD}"
    r"(?:이?다|입니다|이?에요|이?야|이었|였|이고|이며|이지만|인\s|\s*[.!,)\]\n]|\s*$)")
"""`Bb5가 최선이다` ("Bb5 is best"). A predicate must follow: `최선이 아니다`, `최선에 가깝다`, `최선인지` are not claims."""

PLAYED_RE = re.compile(
    r"(?:(?<![가-힣])(?P<owner>상대(?:방|편)?|내|제|당신|네)(?:가|이)?\s*)?(?:실제로\s*)?"
    rf"(?<![가-힣])둔\s*(?P<su>수\s*(?:는|은|가|이|인)?\s*)?(?P<san>{_SAN})")

THREAT_RE = re.compile(
    rf"{_OWNER}(?:위협|노림수)(?:수)?\s*(?P<particle>은|는|이|가|인)?\s*(?P<san>{_SAN})")

OPPONENT_AFTER_RE = re.compile(
    rf"(?P<san>{_SAN})\s*(?:이|가|은|는|도)?\s*(?<![가-힣])(?P<owner>상대(?:방|편)?|내|나|제|당신)(?:의)?\s*"
    r"(?:최선(?:의)?\s*(?:응수|대응수|수순|수)?|응수|대응수|위협|노림수|가장\s*좋은\s*(?:응수|수))"
    r"(?:이?다|입니다|이?에요|예요|이?야|이?죠|이었|였|이고|이며|이지만|인\s|\s*[.!,)\]\n]|\s*$)")
"""The role word comes after the token (`Bg5가 상대의 최선 응수예요`): only collected as moves of the side not to move (`opponent_moves`)."""

PREVIOUS_RE = re.compile(
    r"(?<![가-힣])(?P<owner>상대(?:방|편)?|내|나|제|저|당신|네)(?:가|이|는|은)(?![가-힣])\s*"
    r"(?:(?:방금|막|조금\s*전에|바로\s*전에|직전에|먼저)\s*)?"
    rf"(?P<pre>(?<![가-힣])둔\s*(?:수\s*(?:는|은|가|이|인)?\s*)?)?(?P<san>{_SAN})"
    r"(?(pre)|\s*(?:을|를)\s*(?:둬서|뒀(?!다면|으면|더라면)|두었(?!다면|으면|더라면)|둔(?![다가-힣])|둔\s*(?:뒤|다음|후)))")
"""Who played a move already played (`내가 방금 Nc6을 둬서`); read only for the previous move; `두면`/`둬야` (hypothetical) are not."""

NOT_AFTER_RE = re.compile(r"^\s*(?:이|가|은|는)?\s*아니")
"""In `최선은 Bc4가 아니라 Bb5다` ("best is not Bc4 but Bb5") `Bc4` is not a claim."""

OBJECT_AFTER_RE = re.compile(r"^(?:을|를|에게|에서|에|의|와|과|보다)")
"""`최선수는 Rxf7을 막는다` ("the best move stops Rxf7"): here `Rxf7` is the object, not the best move."""

BARE_AS_SQUARE_RE = re.compile(
    rf"^\s*(?:칸|파일|랭크|줄|{_PIECE_ALT})|^(?:으로|로|을|를|에서|에게|에|의|까지|부터|와|과|쪽)")
"""In `최선은 e5 칸을 지키는 수다` ("best is the move guarding the e5 square") `e5` is a square, so the role is not checked."""

LATER_RE = re.compile(r"뒤(?![져지진처쳐질떨쪽편])|다음|후에|이후|이어|두면|뒀다면|둔다면|뒀으면|두었다면|하면|받으면|그러면")
"""`Bb5 a6 뒤 최선은 Ba4`: another position's best move, so the role is not checked. The `뒤` in `뒤져`/`뒤쪽` is not "after"."""

DISCOURSE_RE = re.compile(r"^\s*(?:(?:지금까지를|상황을)\s*)?정리하면|요약하면|(?:다시|쉽게|간단히)\s*말하면")
"""Discourse markers at sentence start (`정리하면` "to sum up", `요약하면`), removed before other-position words are searched;
any other `정리하면` is a condition (in chess usually "if you clear the pieces by exchanges")."""

OWNER_PIECE_RE = re.compile(
    rf"(?<![가-힣])(?P<owner>상대(?:방|편)?|내|나|제|당신)(?:의)?\s*"
    rf"(?:(?P<sq1>[a-h][1-8])\s*(?:의|에\s*있는|에\s*선|위의|위)?\s*(?P<p1>{_PIECE_ALT})"
    rf"|(?P<p2>{_PIECE_ALT})\s*\(\s*(?P<sq2>[a-h][1-8])\s*\))")
"""`상대의 f3 나이트` ("the opponent's f3 knight"), `내 폰(f7)`: forms that also say whose piece it is."""


# Piece names and material claims

NAME_AFTER_RE = re.compile(
    rf"^\s*(?:{_PIECE_ALT})"
    r"|^(?:이|가|은|는|도|만|의)?\s*(?:갇|답답|묶|막혀|막힌|놀고|놀아|쉬고|잠자|서\s*있|있어|있는|있고|있지만"
    r"|활동|움직이지|못\s*움직|공격받|노려지|걸려|걸린|지키|지켜|보호)")
"""Words right after a token that mark it as a name: `Rd1이 갇혀 있어요` ("Rd1 is trapped"), `Rd1이 지키고 있어요`."""

NAME_BEFORE_RE = re.compile(
    r"(?:답답한|나쁜|갇힌|묶인|놀고\s*있는|쉬고\s*있는|활동이\s*적은|기물)\s*(?:건|것은|게|기물은|기물이|은|는|이|가|중)?\s*$")
"""Words before a token that mark it as a name: `가장 답답한 건 Rd1` ("the most cramped one is Rd1")."""

_PLACE_VERB = r"(?:두(?!\s*(?:칸|개|수|줄|번|가지|군데))|둬|둔|둘(?!\s*다)|뒀)"
"""`두다` ("to play a move"), not the number `두` ("two": 두 칸) and not `둘 다` ("both")."""

_MOVE_VERB = (rf"(?<![가-힣])(?:{_PLACE_VERB}|가(?:면|요|세요|서|고|야|는|기|자|려)|갈(?=\s|래|게)|간(?=다|\s)"
              r"|옮|이동|물러|침투|들어가)")
"""Verbs that move a piece. Not the `가` in `가장` or `나이트가`: it must start a word and be followed by an ending."""

MOVE_CONTEXT_RE = re.compile(
    rf"^(?:으로|로)(?:\s+|[^.!?\n,]{{0,14}}?\s){_MOVE_VERB}"
    rf"|^(?:을|를|은|는)?\s*{_PLACE_VERB}")
"""Words after a token that mark it as a move: `Rd1로 두면` ("if you play Rd1"), `Rd1을 두세요`. Read as a move even if
that piece already stands there (`illegal_move`). The instrumental `로` alone is not (`Rd1로 d파일을 지켜요`), nor are advice
endings on other verbs (`Rd1로 버티세요`): flagging a correct statement is worse than missing an invented move."""

MOVE_BEFORE_RE = re.compile(r"(?!)")
"""Matches nothing: Korean move words come after the token (`MOVE_CONTEXT_RE`); English puts the verb first."""

CAPTURE_AFTER_RO_RE = re.compile(
    rf"^(?:으로|로)\s+(?:상대(?:방|편)?(?:의)?\s+)?(?:(?P<sq>[a-h][1-8])\s*(?:의|에\s*있는|에\s*선)?\s*)?"
    rf"(?:(?P<piece>{_PIECE_ALT})|기물)?\s*(?:을|를)?\s*잡(?:으|아|을|는)")
"""A capture by a named piece (`Rd1로 d5 나이트를 잡으세요`, `Rd1로 잡으세요`), checked as the legal capture it describes (`_named_capture`)."""

CAPTURE_ATTACHED_RE = re.compile(r"[가-힣 ]{0,12}\(\s*|[가-힣 ]{0,12}?\s*[,:—–-]?\s*(?:즉|바로|곧)\s*")
"""What may stand between a capture phrase and a SAN that is certainly its move: a parenthesis right after the verb ending
(`잡아요(Qxb7)`) or `즉`/`바로`/`곧` ("namely": `잡아요, 즉 Qxa7`). Any other SAN is a compared move (`잡으면 Qxa7보다 나아요`).
A SAN right before `로/으로` (`Qxa7로 b7 폰을 잡아요`) is handled separately by the verifier."""

CAPTURE_NOT_THIS_RE = re.compile(r"\s*(?:은|는|이|가|을|를|과|와|도)?\s*(?:보다|대신|말고|나중|아니라|아니고|아닌)")
"""Words right after a SAN that make it a compared or postponed move (`Qxa7보다` "than Qxa7", `Qxa7 대신`)."""

PIECE_NAME_MISSING_TEXT = "{token}: {square}에 {piece} 없어요."

_SIDE = (r"(?<![가-힣])(?:내|나|제|저|상대(?:방|편)?|백(?!\s*랭크)|흑)(?:\s*(?:쪽|측))?"
         r"(?:가|이|는|은|의|도|에서는?)?(?![가-힣])")
"""Side words in material sentences (내가·제가·상대(방·편)의·백이·흑 쪽이). `백보다` (comparison), `백 랭크` and `내줘` are not side words."""

SIDE_RE = re.compile(_SIDE)

MATERIAL_SIDE_BEFORE_RE = re.compile(
    rf"(?P<side>{_SIDE})\s*(?:(?:지금|현재|아직|이미|여전히|결국|입장에서는?|기준으로는?|기준|에서\s*보면|보면"
    r"|(?:백|흑|상대(?:방|편)?|나|저)보다)\s*)*$")
"""A side attached right before the material word or number: `흑의 물량` ("Black's material"), `흑은 백보다 물량이`. A side
word earlier in the sentence that is not attached leaves it unclear whose claim it is, so it is not checked."""

_RO_NEUN = r"(?<!지금)(?<!현재)(?<!적)으로는|(?<!지금으)(?<!현재)(?<!적으)로는"
"""`Rxd5로는` ("with Rxd5"), `둔 수로는`: another move's position. Not `지금으로는`/`현재로는` ("as of now") or `전체적으로는`."""

_MATERIAL_LATER = rf"[^.!?\n:]{{0,16}}?(?:두면|하면|뒤에?는?|다음에?는?|후에?는?|수로는|{_RO_NEUN})"
_MATERIAL_FILL = r"(?:(?:(?:지금|현재)(?:으로는|로는|으로서는|로서는|은|는)?|아직|아직도|이미|여전히|결국)\s*)?"
"""Filler between the material word and the number; `현재로는`/`지금으로서는` ("as of now") are not other-position words (`_RO_NEUN`)."""
_NEG_AHEAD = r"(?![^.!?\n]*?(?:않|아니|아닙))"
"""Negation after the word up to the end of the sentence (`앞서지 않아요`, `손해는 아니에요`); missing beats a wrong warning."""
_LOSS_BALANCE = r"손해(?=\s*(?:예요|이에요|입니다|이야|이다|이고|이지만|[.,!?\n]|$))"
"""`손해` ("deficit") counts only as the board's material (`물량 2점 손해예요`), not `손해를 봐요` (a change)."""

NET_MATERIAL_RE = re.compile(
    r"물량(?:은|이|에서|에선|으로는|으로|상으로는|상)?\s*[:：]?\s*"
    rf"(?:(?P<later>{_MATERIAL_LATER})\s*)?{_MATERIAL_FILL}"
    rf"(?:(?P<side>{_SIDE})\s*)?{_MATERIAL_FILL}(?:약\s*|대략\s*)?(?<![\d.])(?P<n>\d+)\s*점\s*"
    r"(?:정도\s*|가량\s*|쯤\s*|차이로\s*|이나\s*|더\s*)?"
    rf"(?P<verb>앞서|앞선|앞섭|뒤져|뒤지|뒤진|유리|불리|많아|많습|많다|적어|적습|적다|{_LOSS_BALANCE}){_NEG_AHEAD}")
"""`물량은 내가 4점 앞서요`, `물량 4점 손해예요`, and the card table's `물량: 최선수를 두면 내가 3점 앞서요`. `물량 3점을
잃어요` ("lose 3 points of material", a change) is not matched."""

MORE_MATERIAL_RE = re.compile(rf"(?<![\d.])(?P<n>\d+)\s*점\s*(?:이나\s*)?더\s*(?P<verb>많은|적은)\s*물량{_NEG_AHEAD}")
"""`상대가 3점 더 많은 물량을 갖고 있어요` ("the opponent has 3 points more material"). The `5` of `1.5점` is not read."""

EVEN_MATERIAL_RE = re.compile(
    rf"물량(?:은|이|도)?\s*[:：]?\s*(?:(?P<later>{_MATERIAL_LATER})\s*)?(?:물량(?:은|이|도)\s*)?"
    rf"(?:서로\s*|완전히\s*|{_MATERIAL_FILL})(?:똑같|같|동등|대등){_NEG_AHEAD}")
"""`물량은 같아요` ("material is equal"), `물량 동등`. `같지 않아요` ("not equal") is not a claim."""

MATERIAL_LATER_RE = re.compile(
    rf"{LATER_RE.pattern}|후엔|수로는|{_RO_NEUN}|수순"
    r"|(?<![보려반국측정장화표방전단평체앞뒷옆])면(?=[\s,])|(?<!지금)(?<!아직)까지")
"""Other-position words before a material sentence: `LATER_RE` plus `둔 수로는`, conditional `(으)면` (`되찾으면` "if you
regain"; `보면` "looking at" is excluded) and `까지` (`Rxc7까지 가면`). With one the claim is compared with the boards along
the engine lines (not checked without lines). Excluded: `반면`, nouns ending in 면 (`국면`, `화면`), `DISCOURSE_RE`
markers, and the `까지` in `지금까지`/`아직까지` ("so far")."""

MATERIAL_NOW_RE = re.compile(r"지금|현재|(?<![가-힣])이\s*(?:포지션|국면|판)(?=에서|에선|에|은|는|의|\s)")
"""Words that tie a material claim to the current board: `지금`, `현재`, `이 포지션에서`. With one and no other-position word
the claim is compared only with the board before or after the played move (chat verifies the board before, the screen
shows the one after). Not tied when a SAN or capture word (`MATERIAL_ACTION_RE`) comes earlier in the sentence."""

MATERIAL_ACTION_RE = re.compile(r"잡|따내|따서|얻|빼앗|되찾|가져오|가져와|가져간|없애|없앤|처리")
"""Capture words before a material claim (`잡아` "take", `가져와서` "win", `없애서` "remove"): the claim is compared with all
three reference boards even with a "now" word, since the capture may be the best move's."""

MATERIAL_CHANGE_AFTER_RE = re.compile(r"^(?:게|지게|아지|아져|아졌|어지|어져|어졌)")
"""Change forms after the word: `같아져요` ("becomes equal"), `앞서게 돼요`: about the board after a move, not the current one."""

MATERIAL_HYPO_AFTER_RE = re.compile(r"^[가-힣]{0,3}(?:려면|야\s*(?:해|돼|합|된))")
"""Hypothetical or "must": `같아지려면` ("to become equal"), `앞서야 해요` ("must be ahead"): not claims."""

MATERIAL_HYPO_RE = re.compile(r"려면")
"""A hypothetical before the material claim in the same sentence (`이기려면 물량이 2점 앞서야 해요`): not a claim about the current board."""

MATERIAL_LOSS_RE = re.compile(r"잃|내주|내줘|내준|희생|바쳐|버리고|버려")
"""A word for losing a piece in the same sentence: the number may be a change (`비숍을 내줘서 물량에서 3점 손해예요`), so it is not checked."""

MATERIAL_UP = ("앞서", "앞선", "앞섭", "유리", "많아", "많습", "많다", "많은")
"""Verbs meaning material is **ahead**. The rest (`뒤져`, `손해`, `적은` …) mean behind."""

_COUNT_SIDE = (r"(?<![가-힣])(?P<side>내|나|제|저|상대(?:방|편)?|백(?!\s*랭크)|흑)(?:\s*(?:쪽|측))?"
               r"(?:가|이|는|은|도)(?![가-힣])")
"""Side words for material claims without `물량`; a subject or topic particle must be attached (`백이`, `흑 쪽은`)."""

COUNT_NUMBERS = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4}
"""Pawn counts written as words (`폰 하나` "one pawn", `폰 두 개` "two pawns")."""

_COUNT_NOT_CLAIM = (r"(?!\s*(?:는지|은지|ㄴ지|을지|ㄹ지|는가|나요|을까|ㄹ까|려면))"
                    r"(?!(?:(?!서|(?<!다)고\s|지만|는데|[,.!?\n]).)*?(?:않|아니|아닙|어렵|어려|힘들|모르|없))")
"""Question forms (`앞서는지 확인해 보세요` "check whether you are ahead") and negation within the same clause (`앞서지
않아요`) make it not a claim. Negation is looked for only up to the next connective (`서`, `고`, `지만`, `는데`, comma):
`백이 9점 앞서서 질 수가 없어요` does not negate it. The quotative `다고` is not a connective."""

COUNT_MATERIAL_RE = re.compile(
    rf"{_COUNT_SIDE}\s*{_MATERIAL_FILL}(?P<approx>약\s*|대략\s*|거의\s*)?"
    rf"(?:(?<![\d.])(?P<n>\d+)\s*점(?![\d.])|폰(?:이|을)?\s*(?P<pawns>\d+|{'|'.join(COUNT_NUMBERS)})\s*(?:개)?)\s*"
    r"(?P<approx_after>정도\s*|가량\s*|쯤\s*)?(?:이나\s*|더\s*)?"
    rf"(?P<verb>앞서|앞선|앞섭|뒤져|뒤지|뒤진|많아|많습|많다|적어|적습|적다){_COUNT_NOT_CLAIM}")
"""A material claim without `물량`: side word + points or pawn count + ahead/behind/more/fewer (`지금 백이 4점 앞서요` "White
is 4 points up", `흑이 폰 하나 더 많아요`). The coach also states evals in points, so it is a `material_mismatch` only when
it matches neither the material nor that board's eval (|N − eval| < 1, `verify._count_evals`).
Skipped: no number or side word, eval/position words (`COUNT_EVAL_RE`) or a signed eval, decimals and approximations,
`유리`/`불리` without `물량`, questions and negation (`_COUNT_NOT_CLAIM`), wing words (`COUNT_WING_RE`) with a pawn count."""

COUNT_EVAL_RE = re.compile(r"평가|승률|점수|엔진|형세|판세|우세|하락|떨어|이길|이기|확률"
                           r"|위치\s*(?:상|적|로)|포지션\s*(?:상|적)|활동\s*(?:성|력|적)|자리\s*(?:상|로)|구조\s*(?:상|적)")
"""Words in a material-claim sentence (without `물량`) that make the points about the eval: `위치상`, `활동성`, `구조상`."""

COUNT_WING_RE = re.compile(r"퀸\s*사이드|킹\s*사이드|중앙|[a-h]\s*-?\s*파일|파일|쪽에서|날개|윙")
"""A wing or file in a pawn-count sentence: the count is for that wing, not the board (`퀸사이드에서는 백이 폰 하나 더 많아요`)."""

COUNT_WORDS = ("점", "폰")

PIECE_UNITS = {"나이트": "knight", "비숍": "bishop", "룩": "rook", "퀸": "queen", "기물": "minor",
               "퀄리티": "exchange", "익스체인지": "exchange"}
"""Unit words of piece-unit claims → unit keys; `기물` is one minor piece, `퀄리티` (the exchange) a rook for a minor piece.
Values: `verify.PIECE_UNIT_VALUE`."""

PIECE_COUNT_WORDS = tuple(PIECE_UNITS)

_PIECE_UNIT_ALT = "|".join(sorted(PIECE_UNITS, key=len, reverse=True))
_HAVE_FORM = r"(?:가지|가졌|갖|가진)"
_GAIN_BALANCE = r"이득(?=\s*(?:예요|이에요|입니다|이야|이다|이고|이지만|[.,!?\n]|$))"
"""`이득` ("gain") counts, like `손해`, only as the board's material (`퀄리티 하나 이득이에요`), not `이득을 봐요` (a change)."""

PIECE_CONTEXT_RE = re.compile(
    r"전개|공격|수비|방어|주변|근처|가까이|노리|노려|노린|겨냥|참여|참가|활동|활약|움직이|칸을\s*(?:두고|놓고)"
    r"|몰려|집중|느낌|셈이|효과적")
"""Words in a piece-unit claim's sentence that make it about pieces taking part in development, attack or defence, or a
feeling, not material: `전개에서 백이 기물 세 개 앞서요` ("White is three pieces ahead in development"). Only the claim's
clause (`CLAUSE_BREAK_RE`) is searched: `전개는 늦었지만 백이 기물 하나 앞서요` is checked."""

CLAUSE_BREAK_RE = re.compile(r"지만|는데|(?<=[가-힣])(?<!에)서\s|(?<=[가-힣])고\s|[,;:—–]")
"""Clause breaks for piece-unit claims: `지만`, `는데`, `서`/`고` plus a space (not `에서`), comma, colon, dashes."""

PIECE_COUNT_RE = re.compile(
    rf"{_COUNT_SIDE}\s*{_MATERIAL_FILL}"
    rf"(?P<unit>{_PIECE_UNIT_ALT})(?:이|가|을|를)?\s*(?<![\d.])(?P<n>\d+|{'|'.join(COUNT_NUMBERS)})\s*(?:개(?:를|가)?\s*)?"
    r"(?:이나\s*)?"
    rf"(?:(?P<up>(?:더\s*)?(?:앞서|앞선|앞섭|많아|많습|많다)|더\s*{_HAVE_FORM}|{_GAIN_BALANCE})"
    rf"|(?:더\s*)?(?:뒤져|뒤지|뒤진|적어|적습|적다)|덜\s*{_HAVE_FORM}|{_LOSS_BALANCE})"
    rf"{_COUNT_NOT_CLAIM}")
"""A material claim in piece units: side word + piece unit + count + ahead/behind/more/fewer (`백이 나이트 하나 더 많아요`,
`내가 퀄리티 하나 손해예요` "I am down the exchange"). The side word needs a subject or topic particle; no count, no read.
Read two ways, either passes: one more of that piece (`기물`: the minor-piece or non-pawn count difference; `퀄리티`: the
rook count difference = −the minor-piece one) or the material difference = count × value. No eval tolerance; other skip
rules are `COUNT_MATERIAL_RE`'s (piece claims after a line are not checked)."""

MATERIAL_EVEN_KO = "물량이 같아요"
MATERIAL_LEAD_KO = "{who} {n}점 {verb}"
MATERIAL_VERB_KO = ("앞서요", "뒤져요")
MATERIAL_WHO_KO = {"viewer": "내가", "opponent": "상대가", "white": "백이", "black": "흑이"}
MATERIAL_NOW_KO = "‘{phrase}’ — 이 포지션은 {say}."
MATERIAL_SHOWN_KO = "‘{phrase}’ — 화면의 판(둔 수 뒤)은 {say}."
MATERIAL_LINE_KO = "‘{phrase}’ — 엔진 수순 어디에서도 물량이 그렇지 않아요."
COUNT_UNIT_KO = {"pawn": "폰", "knight": "나이트", "bishop": "비숍", "rook": "룩", "queen": "퀸",
                 "minor": "기물(나이트·비숍)"}


# Tactic and weakness names

TACTIC_TERMS: tuple[tuple[str, re.Pattern, frozenset[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE), frozenset(motifs)) for label, pattern, motifs in (
        ("포크", r"(?<![가-힣A-Za-z])(?:포크|양수겸장|양득|fork(?:s|ed|ing)?\b)", ("fork",)),
        # "double attack" is true when the threat classification says so (`threats.classify_threat` fork).
        ("이중 공격", r"(?<![가-힣A-Za-z])(?:이중\s*공격|더블\s*어택|double\s+attack)", ("fork", "@double_attack")),
        ("핀", r"(?<![가-힣A-Za-z])(?:핀(?!트|란드|셋|잔|볼|홀|치|업|포인트)|pin(?:s|ned|ning)?\b)",
         ("pin", "pinned_defender", "@pins")),
        ("스큐어", r"(?<![가-힣A-Za-z])(?:스큐어|스큐워|꼬치|skewer(?:s|ed)?\b)", ("skewer",)),
        ("디스커버드", r"(?<![가-힣A-Za-z])(?:디스커버드|디스커버리|발견\s*(?:공격|체크)|discovered\b)",
         ("discovered_attack", "discovered_check")),
        ("더블 체크", r"(?:더블\s*체크|double\s*check)", ("@double_check",)),
        ("과부하", r"(?:과부하|overload(?:ed|ing)?\b)", ("overload",)),
        ("수비 기물 없애기", r"(?:수비\s*(?:기물|수)\s*(?:없애|제거)|removal\s+of\s+the\s+defender)",
         ("removal_of_defender",)),
        ("백랭크", r"(?:백\s*랭크|back[\s-]*rank)", ("back_rank_mate",)),
        ("갇힌 기물", r"(?:갇힌\s*(?:기물|비숍|나이트|룩|퀸)|trapped\b)", ("trapped",)),
        # Tactics this app does not measure: the fact sheet can never back them, so naming one is always unsupported.
        ("엑스레이", r"(?:엑스레이|x-?ray\b)", ()),
        ("데스페라도", r"(?:데스페라도|desperado\b)", ()),
    ))
"""Tactic names looked for in the answer → the motifs that back them. `@pins` is a pin on the current board,
`@double_check` the double-check reason. Mate and hanging pieces are not here (`tactics.hanging`)."""


NEGATED_TACTIC_RE = re.compile(
    r"^\s*(?:같은|비슷한|류의|따위의)?\s*(?:전술|수|건|것|공격|모양)?\s*(?:은|는|이|가|도)?\s*(?:아니|없|않)")
"""Negation right after a tactic name: "포크 같은 전술은 없어요" ("no tactic like a fork"). The window is narrow so it does
not reach the `없` in "포크로 막을 수가 없어요" ("can't be stopped because of the fork")."""


POSITIONAL_TERMS: tuple[tuple[str, re.Pattern, frozenset[str]], ...] = tuple(
    (label, re.compile(pattern, re.IGNORECASE), frozenset(kinds)) for label, pattern, kinds in (
        ("약한 폰", r"(?:고립(?:된)?|뒤처진|약한)\s*(?:[a-h][1-8]\s*)?폰|(?:isolated|backward|weak)\s+pawns?\b",
         ("weak_pawn",)),
        ("요충지", r"요충지|아웃\s*포스트|(?<![가-힣])구멍|outposts?\b", ("outpost_piece",)),
        ("7랭크", r"(?<![0-9])7\s*랭크|7th\s+rank|seventh\s+rank", ("rook_seventh",)),
        # Passed pawns also have a broad sheet fact (`features.now.pawns.passed`, the delta row); it counts as support.
        ("통과한 폰", r"통과한\s*(?:[a-h][1-8]\s*)?폰|통과\s*폰|패스트\s*폰|passed\s+pawns?\b", ("passed_pawn", "@passed")),
        ("킹 주변 약점",
         r"킹\s*(?:방패|실드|쉴드|주변|앞|옆)(?:\s*폰)?\s*(?:이|가|은|는|의|도|에|에는)?\s*(?:약|허술|무너|깨|약점|구멍|뚫)"
         r"|(?:pawn\s+shield|king\s+shelter)\s+(?:is\s+)?(?:weak|broken)",
         ("king_shelter",)),
    ))
"""Weakness and outpost words → the `positional.items` kinds that back them; `@passed` is the sheet's broad passed-pawn fact."""

NEGATED_POSITIONAL_RE = re.compile(
    r"^\s*[가-힣]{0,3}\s*(?:(?:하나도|전혀|딱히|별로|거의|그리|크게|따로|특별히)\s*)?(?:지\s*)?(?:않|없|아니|아닙)")
"""Negation right after the word: "약한 폰은 없어요" ("there is no weak pawn"), "킹 주변이 약하지 않아요"."""

KING_HOLE_RE = re.compile(r"킹\s*(?:주변|앞|옆)[^.!?\n]{0,8}$")
""""킹 주변에 구멍" ("a hole near the king"): king-shelter talk, not an outpost."""


# Tone and numbers

UNJUDGED_META_RE = re.compile(
    r"^\s*(?:인지|이라고|라고|로|으로|,|와|과|이나|나|를|을)[^.!?\n]{0,12}?(?:판정|단정|평가|따지|말하|가리)")
""""실수인지는 따지지 않는다" ("whether it was a mistake is not judged") says no verdict is made; it is not a verdict."""

PERCENT_RES = (
    re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|％|퍼센트)\s*(?:p\b|포인트)"),
    re.compile(r"(?:승률|이길\s*확률|이길\s*가능성|승리\s*확률)[^.\n]{0,15}?(\d+(?:\.\d+)?)\s*(?:%|％|퍼센트)"),
    re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|％|퍼센트)\s*(?:(?:가량|정도|쯤|이나|나|만큼|넘게|가까이|이상|씩)\s*)?"
               r"(?:떨어|잃|손해|손실|하락|내려|깎|줄|낮아|차이|유리|불리|앞서|뒤져|올라)"),
    re.compile(r"(?:차이|하락\s*폭|하락|손해|손실)(?:는|은|가|이|도)?\s*(?:약|대략|거의|무려)?\s*"
               r"(\d+(?:\.\d+)?)\s*(?:%|％|퍼센트)"),
)
"""Evals stated as percentages: `61%p`, `승률 61%` ("win rate 61%"). The app has no win rates (evals are pawn-unit points)."""

PAWN_LOSS_RE = re.compile(
    r"(?<![A-Za-z\d.])(\d+(?:\.\d+)?)\s*(?P<unit>점|폰|개)?\s*(?:을|를|이|가)?\s*"
    r"(?:(?:가량|정도|쯤|만큼|넘게|가까이|이상|씩)\s*)?"
    r"(?:떨어|잃|손해|손실|하락|내려|깎|낮아)")
"""`1.5 떨어진다` ("drops 1.5"), `2점 손해` ("2 points lost"): how far the eval went down. With a unit (`점`/`폰`/`개`) it may
be material, so piece values and material differences are accepted too."""

SIGNED_SCORE_RE = re.compile(r"(?<![\w.])([+\-\u2212])\s?(\d+\.\d+)(?![\d.])")
"""`+1.5`, `−0.8`: eval values; only signed decimals. A Korean particle or ending may follow directly (`+0.6이다`)."""

LOSS_PAWN_RE = re.compile(
    r"(?:하락\s*폭|하락|손해|손실|평가\s*차이|점수\s*차이)(?:는|은|가|이|도)?\s*(?:약|대략|거의|무려)?\s*"
    r"(\d+(?:\.\d+)?)(?![\d.])(?!\s*(?:%|％|수|칸|번|개의|에서|으로|로|까지))")


# Words the checks look for

OPPONENT = "상대"
"""Stem of the opponent side words (`상대`, `상대방`, `상대편`); every other side word is the viewer."""

WHITE = "백"
BLACK = "흑"

SUBJECT_PARTICLES = ("은", "는", "이", "가")
"""Subject and topic particles; with an object after them (`최선수는 Rxf7을 막는다`) the move is not a role claim (`_claims`)."""

MOVE_PARTICLES = ("을", "를", "으로", "로")
"""Object and direction particles after a square; with a playing verb (`MOVE_VERB_RE`) it is a pawn move (`square_refs`)."""

PLAYED_MARKERS = ("둔 수", "이 수")
"""Words for the played move; a played-down blunder is looked for only after one (or the played SAN) (`_minimized`)."""

SOFT_HONESTY = ("차이가 작다", "단정하지 말")
"""Phrases in the honesty instruction (`honesty_text`, written by this pack's `core`) that signal "the difference is small"."""

MATERIAL_WORD = "물량"

MORE_WORD = "더"
EVEN_WORDS = ("같", "동등", "대등")

KING_HOLE_TERM = ("요충지", "구멍")
"""(weakness label, word): the "hole" in "a hole near the king" is king-shelter talk (`KING_HOLE_RE`, `_positional_issues`)."""

COUNTERFACTUAL_HINTS = ("대신", "두면", "뒀다면", "뒀으면", "했으면", "하면", "치면",
                        "어땠", "어때", "어떨", "갔으면", "놓으면")
"""Words that make a bare square in a question (`e4`) a move rather than a square mention (`api/chat` counterfactuals)."""


# Problem texts (`detail`), polite haeyo style

def illegal_move(token: str) -> str:
    return f"{josa(token, '은', '는')} 이 포지션에서 둘 수 없고 엔진 분석에도 없는 수예요."


def unsupported_move(token: str) -> str:
    return f"{josa(token, '은', '는')} 엔진 분석에 없는 수예요."


def spoken_move(phrase: str, token: str) -> str:
    """A move said in words (`나이트를 c3으로` "knight to c3") is not in the engine analysis."""
    return f"‘{phrase}’ — {josa(token, '은', '는')} 엔진 분석에 없는 수예요."


def piece_missing(square: str, piece_type: int) -> str:
    return f"{square}에 {josa(PIECE_WORD_OF[piece_type], '이', '가')} 없어요."


def piece_name_missing(token: str, square: str, piece_type: int) -> str:
    return PIECE_NAME_MISSING_TEXT.format(token=token, square=square, piece=josa(PIECE_WORD_OF[piece_type], "이", "가"))


def not_owner(square: str, piece_type: int, mine: bool) -> str:
    return f"{square} {josa(PIECE_WORD_OF[piece_type], '은', '는')} {'내' if mine else '상대'} 기물이 아니에요."


def not_best(token: str, top: str) -> str:
    return f"{josa(token, '은', '는')} 최선수가 아니에요. 엔진의 최선수는 {josa(top, '이에요', '예요')}."


def not_reply(token: str) -> str:
    return f"{josa(token, '은', '는')} 엔진이 본 상대의 응수가 아니에요."


def not_played(token: str, played: str) -> str:
    return f"{josa(token, '은', '는')} 둔 수가 아니에요. 둔 수는 {josa(played, '이에요', '예요')}."


def not_threat(token: str) -> str:
    return f"{josa(token, '은', '는')} 엔진이 본 상대의 위협이 아니에요."


def _material_say(diff: int, who: str) -> str:
    """Material difference (from `who`'s side) → haeyo sentence. `who` is a value of `MATERIAL_WHO_KO`."""
    if diff == 0:
        return MATERIAL_EVEN_KO
    return MATERIAL_LEAD_KO.format(who=who, n=abs(diff), verb=MATERIAL_VERB_KO[0 if diff > 0 else 1])


def material_now(phrase: str, diff: int, who: str) -> str:
    """The material claim differs from this board; `diff` is the actual difference from `who`'s side."""
    return MATERIAL_NOW_KO.format(phrase=phrase, say=_material_say(diff, MATERIAL_WHO_KO[who]))


def material_shown(phrase: str, diff: int, who: str) -> str:
    """A claim tied to "now" differs from the boards before and after the played move; `diff` is the board on screen's."""
    return MATERIAL_SHOWN_KO.format(phrase=phrase, say=_material_say(diff, MATERIAL_WHO_KO[who]))


def _count_say(diff: int, who: str, unit: str) -> str:
    name = COUNT_UNIT_KO[unit]
    if diff == 0:
        return f"{name} 수가 같아요"
    return f"{MATERIAL_WHO_KO[who]} {name} {abs(diff)}개 더 {'많아요' if diff > 0 else '적어요'}"


def count_now(phrase: str, diff: int, who: str, unit: str) -> str:
    """A pawn or piece count claim differs from this board, answered in the claim's unit; `diff` is from `who`'s side."""
    return MATERIAL_NOW_KO.format(phrase=phrase, say=_count_say(diff, who, unit))


def count_shown(phrase: str, diff: int, who: str, unit: str) -> str:
    """A count claim tied to "now" differs from both boards around the move; `diff` is the board on screen's."""
    return MATERIAL_SHOWN_KO.format(phrase=phrase, say=_count_say(diff, who, unit))


def previous_owner(token: str, mine: bool) -> str:
    """The answer attributes the previous move (`token`) to the wrong side; `mine`: the viewer actually played it."""
    return (f"{josa(token, '은', '는')} {'상대' if mine else '내'}가 둔 수가 아니에요. "
            f"{'내' if mine else '상대'}가 방금 둔 수예요.")


def named_capture(phrase: str, sans: list[str]) -> str:
    """A capture said with a piece name is not in the engine analysis; `sans` are the legal captures it could mean."""
    return f"‘{phrase}’ — 그 잡는 수({', '.join(sans)})는 엔진 분석에 없는 수예요."


def capture_disagrees(phrase: str, token: str, square: str, piece_type: int) -> str:
    """A capture and the square or piece it was said to take differ; `square`/`piece_type` are what it really takes."""
    return f"‘{phrase}’ — {josa(token, '이', '가')} 잡는 기물은 {square}의 {josa(PIECE_WORD_OF[piece_type], '이에요', '예요')}."


def material_line(phrase: str) -> str:
    return MATERIAL_LINE_KO.format(phrase=phrase)


def tone_strong(label: str, word: str) -> str:
    """A strong word was used though the grade is "small difference"; `label` is the grade's label."""
    return f"엔진 판정은 ‘{label}’인데 ‘{word}’라고 단정했어요."


def tone_unjudged(word: str) -> str:
    return f"엔진 분석에는 이 수의 판정이 없는데 ‘{word}’라고 말했어요."


def tone_minimized(label: str, phrase: str) -> str:
    return f"엔진 판정은 ‘{label}’인데 둔 수를 ‘{phrase}’라고 작게 말했어요."


def percent(phrase: str) -> str:
    return f"{phrase}: 승률(%)은 엔진 분석에 없는 숫자예요."


def drop_unknown(said: float, near: float) -> str:
    return f"평가 {said:g} 하락은 엔진 분석에 없는 값이에요. 가장 가까운 값은 {near:g}예요."


def score_unknown(phrase: str, near: float) -> str:
    return f"평가 {phrase}는 엔진 분석에 없는 값이에요. 가장 가까운 값은 {near:+g}예요."


def tactic_unsupported(label: str) -> str:
    return f"{josa(label, '은', '는')} 엔진 수순에서 확인된 전술이 아니에요."


def positional_unsupported(label: str) -> str:
    return f"{josa(label, '은', '는')} 이 판에서 확인된 약점·요충지가 아니에요."
