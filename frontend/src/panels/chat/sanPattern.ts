/** What a SAN token in a coach answer looks like. */

export const SAN_PATTERN = /(O-O-O|O-O|[KQRBN][a-h1-8]?x?[a-h][1-8]|[a-h]x?[a-h][1-8](?:=[QRBN])?|[a-h][1-8])[+#]?/g

/**
 * Whether the flagged word is a single move or square (`Kh8`, `Qa3`, `e4`). Longer words, such as material sentences,
 * are already quoted in the detail.
 */
export const SAN_TOKEN = new RegExp(`^(?:${SAN_PATTERN.source})$`)
