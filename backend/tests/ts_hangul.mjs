// Find **string literals** containing Hangul in frontend TS/TSX files. Comments are not counted.
// Read with the TypeScript parser in `frontend/node_modules` — nothing new is installed. Without it, `__skip` is emitted.
//
// Input (argv): paths relative to `frontend/src`, or absolute paths (test fixtures). Output (stdout, JSON): {path: [{line, kind, text}]}.
// Counted: strings, template pieces, JSX text, regex literals. Comments and JSX comments (`{/* … */}`) are not tokens, so they are left out.
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const SRC = path.join(REPO, 'frontend', 'src')
const require = createRequire(path.join(REPO, 'frontend', 'package.json'))

let ts
try {
  ts = require('typescript')
} catch (err) {
  process.stdout.write(JSON.stringify({ __skip: `typescript not found in frontend/node_modules (${err.code ?? err})` }))
  process.exit(0)
}

const HANGUL = /[ᄀ-ᇿ㄰-㆏가-힣]/

const out = {}
for (const rel of process.argv.slice(2)) {
  const file = path.isAbsolute(rel) ? rel : path.join(SRC, ...rel.split('/'))
  const text = readFileSync(file, 'utf8')
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, rel.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const hits = []
  const visit = (node) => {
    let value = null
    switch (node.kind) {
      case ts.SyntaxKind.StringLiteral:
      case ts.SyntaxKind.NoSubstitutionTemplateLiteral:
      case ts.SyntaxKind.TemplateHead:
      case ts.SyntaxKind.TemplateMiddle:
      case ts.SyntaxKind.TemplateTail:
      case ts.SyntaxKind.JsxText:
        value = node.text
        break
      case ts.SyntaxKind.RegularExpressionLiteral:
        value = node.getText(source)
        break
      default:
        break
    }
    if (value !== null && HANGUL.test(value)) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart(source))
      hits.push({ line: line + 1, kind: ts.SyntaxKind[node.kind], text: value.trim().slice(0, 80) })
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  out[rel] = hits
}
process.stdout.write(JSON.stringify(out))
