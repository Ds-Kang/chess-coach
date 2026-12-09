/**
 * The variation tree: "X instead" branches, each written as one compact line of moves (`5... Nf6 → 6. Nf3 → …`).
 * Every move is a button that puts the main board there. A line follows the moves being walked, then the first
 * continuation, so it always reads to its end.
 *
 * The way back to the game is always one click: `returnToGame()` (to the main-line move the variation replaced).
 *
 * "Delete" asks once more inside the row, since a one-press delete with no way back is too harsh. The button name says
 * which variation, like "delete Nf6 instead of 18... c6", because several identical "delete" buttons cannot be told
 * apart by a screen reader.
 */

import { useMemo, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { m } from '../i18n'
import { moveLabel } from '../lib/format'
import {
  selectCurrentId,
  selectNodes,
  selectOnMainline,
  selectPlyOffset,
  pathOf,
  useGameStore,
  type MoveNode,
  type NodeId,
} from '../store/gameStore'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/Feedback'
import { InlineConfirm } from '../ui/InlineConfirm'
import { Panel } from '../ui/Panel'

type VariationTreeProps = {
  /** At most how many sibling variations to show. */
  maxSiblings?: number
  /** [Back to the game]. Defaults to the store's `returnToGame` (the review page also restores the board view). */
  onReturnToGame?: () => void
}

const say = m.review.variations

type Branch = {
  /** The main-line node the branch comes off. */
  at: MoveNode
  /** First moves of the variations branching off there. */
  roots: MoveNode[]
}

export function VariationTree({ maxSiblings = 4, onReturnToGame }: VariationTreeProps): ReactNode {
  const nodes = useGameStore(selectNodes)
  const currentId = useGameStore(selectCurrentId)
  const onMainline = useGameStore(selectOnMainline)
  const goTo = useGameStore((s) => s.goTo)
  const returnToGame = useGameStore((s) => s.returnToGame)
  const dropNode = useGameStore((s) => s.dropNode)
  /** Move numbers use the absolute ply (for games starting at `[FEN]`). */
  const plyOffset = useGameStore(selectPlyOffset)
  const goBack = onReturnToGame ?? returnToGame
  /** The variation whose "delete" was pressed once (awaiting confirmation). */
  const [confirmId, setConfirmId] = useState<NodeId | null>(null)

  const askDrop = (id: NodeId) => {
    flushSync(() => setConfirmId(id))
    document.getElementById(`variation-keep-${id}`)?.focus()
  }
  const cancelDrop = (id: NodeId) => {
    flushSync(() => setConfirmId(null))
    const back = () => document.getElementById(`variation-drop-${id}`)?.focus()
    back()
    // If focus fell to the body as the confirm row disappeared (e.g. a redraw on key release), align once more a frame
    // later.
    window.requestAnimationFrame(() => {
      if (document.activeElement === document.body || document.activeElement === null) back()
    })
  }

  /** Path to the current node: a line follows it where it branches. */
  const pathSet = useMemo(() => new Set(pathOf(nodes, currentId)), [currentId, nodes])

  const branches: Branch[] = useMemo(() => {
    const out: Branch[] = []
    for (const node of Object.values(nodes)) {
      if (node.isMainline) continue
      const parent = node.parent ? nodes[node.parent] : null
      if (!parent || !parent.isMainline) continue
      const hit = out.find((b) => b.at.id === parent.id)
      if (hit) hit.roots.push(node)
      else out.push({ at: parent, roots: [node] })
    }
    out.sort((a, b) => a.at.ply - b.at.ply)
    for (const b of out) b.roots.sort((x, y) => x.san.localeCompare(y.san))
    return out
  }, [nodes])

  /** One variation from its first move to its end: the walked child where there is one, else the first. */
  const lineOf = (root: MoveNode): MoveNode[] => {
    const line = [root]
    for (let node = root; node.children.length > 0; ) {
      const next = node.children.find((id) => pathSet.has(id)) ?? node.children[0]
      node = nodes[next]
      if (!node) break
      line.push(node)
    }
    return line
  }

  if (branches.length === 0) {
    return (
      <Panel title={say.title} titleId="variation-tree-title" focusableTitle>
        <EmptyState>{say.empty}</EmptyState>
      </Panel>
    )
  }

  return (
    <Panel
      title={say.title}
      titleId="variation-tree-title"
      focusableTitle
      actions={
        !onMainline ? (
          <Button variant="quiet" onClick={() => goBack()}>
            {m.review.page.backToGame}
          </Button>
        ) : null
      }
    >
      <div className="panel-body panel-scroll">
        {branches.map((branch) => {
          const at = branch.at.ply === 0 ? null : moveLabel(branch.at.ply + plyOffset, branch.at.san)
          return (
            <div key={branch.at.id} className="variation-branch">
              <h3 className="text-sm text-muted">{say.at(at)}</h3>

              {branch.roots.slice(0, maxSiblings).map((root) => {
                const name = say.name(at, root.san)
                const confirming = confirmId === root.id
                return (
                  <div key={root.id} className="variation-row">
                    <span className="chip" aria-hidden="true">
                      {say.chip}
                    </span>
                    <ol className="line-moves" aria-label={name}>
                      {lineOf(root).map((node) => {
                        const label = moveLabel(node.ply + plyOffset, node.san)
                        return (
                          <li key={node.id}>
                            <button
                              type="button"
                              className="line-move"
                              aria-current={node.id === currentId ? 'true' : undefined}
                              aria-label={say.move(label)}
                              onClick={() => goTo(node.id)}
                            >
                              {label}
                            </button>
                          </li>
                        )
                      })}
                    </ol>
                    {confirming ? (
                      <InlineConfirm
                        as="span"
                        className="variation-confirm"
                        label={say.confirmLabel(name)}
                        text={say.confirmText}
                        confirmLabel={say.drop}
                        confirmName={say.dropName(name)}
                        onConfirm={() => {
                          flushSync(() => {
                            setConfirmId(null)
                            dropNode(root.id)
                          })
                          // The pressed button vanished with its row. Move focus to the panel title (so it does not
                          // fall to the body).
                          document.getElementById('variation-tree-title')?.focus()
                        }}
                        keepId={`variation-keep-${root.id}`}
                        keepLabel={say.keep}
                        onCancel={() => cancelDrop(root.id)}
                      />
                    ) : (
                      <Button
                        variant="quiet"
                        id={`variation-drop-${root.id}`}
                        aria-label={say.dropName(name)}
                        title={say.dropTitle}
                        onClick={() => askDrop(root.id)}
                      >
                        {say.drop}
                      </Button>
                    )}
                  </div>
                )
              })}

              {branch.roots.length > maxSiblings ? (
                <p className="text-sm text-faint" style={{ margin: 0 }}>
                  {say.more(branch.roots.length, maxSiblings)}
                </p>
              ) : null}
            </div>
          )
        })}
      </div>
    </Panel>
  )
}

export default VariationTree
