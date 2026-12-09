/**
 * The current game, ply and variation tree. Every node caches its `fen`, so stepping needs no server call or chess.js;
 * chess.js runs only when branching (`playMove`).
 */

import { create } from 'zustand'

import { moveUci, pliesBefore, START_FEN, uciSquares } from '../lib/chess'
import { neighbourMistake } from '../lib/mistakes'
import type { Color, GameDetail, San, SquarePair, Uci } from '../types'

/** The root is 'r', then 'n1', 'n2', ... */
export type NodeId = string

export type MoveNode = {
  id: NodeId
  parent: NodeId | null
  children: NodeId[]
  san: San
  uci: Uci
  /** The FEN after this move. The root holds the start position. */
  fen: string
  /** From 1. The root is 0. */
  ply: number
  /** True on the main line. False for branches the user made. */
  isMainline: boolean
}

const ROOT_ID: NodeId = 'r'

export type GameStoreState = {
  gameId: string | null
  detail: GameDetail | null
  /** Reference for scores and board orientation; null for someone else's game (`selectMyColor` then uses White). */
  myColor: Color | null

  nodes: Record<NodeId, MoveNode>
  rootId: NodeId
  currentId: NodeId
  nextSeq: number
  /** Main-line node ids, root excluded; kept in state so selectors return a stable reference. */
  mainlineIds: NodeId[]
  /** Display offset: a `[FEN]` game can start with Black or at move 20, so move numbers use `node.ply + plyOffset`. */
  plyOffset: number
  /** Ascending plies of my mistakes, filled by the review page so the n/p shortcuts and buttons share one list. */
  mistakePlies: number[]

  loadGame: (detail: GameDetail) => void
  reset: (startFen?: string) => void

  goTo: (id: NodeId) => void
  goToPly: (ply: number) => void
  next: () => void
  prev: () => void
  first: () => void
  last: () => void
  upSibling: () => void
  downSibling: () => void
  setMistakePlies: (plies: number[]) => void
  /** To my next (1) / previous (-1) mistake; false (and no move) at the end. */
  goToMistake: (dir: 1 | -1) => boolean

  /** Play a move from the current node, or go to the existing child. null if illegal. */
  playMove: (uci: Uci) => NodeId | null
  /** From a variation, go to the main-line move it replaced (`gameMoveOf`), else the branch point. */
  returnToGame: () => void
  /** Delete a node and everything below it. The main line is never deleted. */
  dropNode: (id: NodeId) => void

  /** Cache key and API `line` parameter: UCI moves after the nearest main-line ancestor, space-joined; '' on it. */
  lineKey: (id?: NodeId) => string
  /** Where to request the fact sheet: the main-line branch point's ply plus the moves after it. */
  factTarget: (id?: NodeId) => { gameId: string | null; ply: number; line: string }
  /** The inverse of `factTarget`: main-line ply + variation UCI -> that node's id. null if not in the tree. */
  nodeOfFactTarget: (ply: number, line: string) => NodeId | null
}

/** The main-line child sharing a parent with the variation's first move, else the branch point; null on the main line. */
export function gameMoveOf(nodes: Record<NodeId, MoveNode>, id: NodeId): NodeId | null {
  let cursor: NodeId | null = id
  let inVariation = false
  for (let guard = 0; guard < 4096; guard += 1) {
    if (cursor === null) break
    const node: MoveNode | undefined = nodes[cursor]
    if (!node) break
    if (node.isMainline) {
      if (!inVariation) return null
      return node.children.find((c) => nodes[c]?.isMainline) ?? node.id
    }
    inVariation = true
    cursor = node.parent
  }
  return null
}

function makeRoot(fen: string): MoveNode {
  return { id: ROOT_ID, parent: null, children: [], san: '', uci: '', fen, ply: 0, isMainline: true }
}

function emptyTree(fen: string) {
  return {
    nodes: { [ROOT_ID]: makeRoot(fen) } as Record<NodeId, MoveNode>,
    rootId: ROOT_ID,
    currentId: ROOT_ID,
    nextSeq: 1,
    mainlineIds: [] as NodeId[],
    plyOffset: pliesBefore(fen),
  }
}

function preferredChild(nodes: Record<NodeId, MoveNode>, node: MoveNode): NodeId | null {
  if (node.children.length === 0) return null
  const main = node.children.find((c) => nodes[c]?.isMainline)
  return main ?? node.children[0]
}

/** Mistake-navigation position: the ply on the main line, else the branch point's ply + 0.5. */
function mistakePosition(nodes: Record<NodeId, MoveNode>, id: NodeId): number {
  let cursor: NodeId | null = id
  for (let guard = 0; guard < 4096; guard += 1) {
    if (cursor === null) break
    const node: MoveNode | undefined = nodes[cursor]
    if (!node) break
    if (node.isMainline) return cursor === id ? node.ply : node.ply + 0.5
    cursor = node.parent
  }
  return 0
}

export const useGameStore = create<GameStoreState>((set, get) => ({
  gameId: null,
  detail: null,
  myColor: 'white',
  mistakePlies: [],
  ...emptyTree(START_FEN),

  loadGame: (detail) => {
    // The root is the server's start position, not the standard one, so `[FEN]` games show the right board at move 0.
    const startFen = detail.start_fen || START_FEN
    const nodes: Record<NodeId, MoveNode> = { [ROOT_ID]: makeRoot(startFen) }
    const mainlineIds: NodeId[] = []
    let parent = ROOT_ID
    let seq = 1

    for (const p of detail.plies) {
      const id = `n${seq}`
      seq += 1
      nodes[id] = {
        id,
        parent,
        children: [],
        san: p.san,
        uci: p.uci,
        fen: p.fen_after,
        ply: p.ply,
        isMainline: true,
      }
      nodes[parent].children.push(id)
      mainlineIds.push(id)
      parent = id
    }

    set({
      gameId: detail.id,
      detail,
      myColor: detail.my_color,
      nodes,
      rootId: ROOT_ID,
      currentId: ROOT_ID,
      nextSeq: seq,
      mainlineIds,
      plyOffset: pliesBefore(startFen),
    })
  },

  reset: (startFen = START_FEN) => {
    set({ gameId: null, detail: null, myColor: 'white', mistakePlies: [], ...emptyTree(startFen) })
  },

  goTo: (id) => {
    if (!get().nodes[id]) return
    set({ currentId: id })
  },

  goToPly: (ply) => {
    const { mainlineIds, nodes, rootId } = get()
    if (ply <= 0) {
      set({ currentId: rootId })
      return
    }
    const hit = mainlineIds.find((id) => nodes[id]?.ply === ply)
    if (hit) set({ currentId: hit })
  },

  next: () => {
    const { nodes, currentId } = get()
    const node = nodes[currentId]
    if (!node) return
    const child = preferredChild(nodes, node)
    if (child) set({ currentId: child })
  },

  prev: () => {
    const { nodes, currentId } = get()
    const parent = nodes[currentId]?.parent
    if (parent) set({ currentId: parent })
  },

  first: () => set({ currentId: get().rootId }),

  last: () => {
    const { nodes } = get()
    let id = get().currentId
    for (let guard = 0; guard < 2048; guard += 1) {
      const node = nodes[id]
      if (!node) break
      const child = preferredChild(nodes, node)
      if (!child) break
      id = child
    }
    set({ currentId: id })
  },

  upSibling: () => {
    const { nodes, currentId } = get()
    const node = nodes[currentId]
    if (!node?.parent) return
    const siblings = nodes[node.parent].children
    const i = siblings.indexOf(currentId)
    if (i > 0) set({ currentId: siblings[i - 1] })
  },

  downSibling: () => {
    const { nodes, currentId } = get()
    const node = nodes[currentId]
    if (!node?.parent) return
    const siblings = nodes[node.parent].children
    const i = siblings.indexOf(currentId)
    if (i >= 0 && i < siblings.length - 1) set({ currentId: siblings[i + 1] })
  },

  setMistakePlies: (plies) => {
    const prev = get().mistakePlies
    if (prev.length === plies.length && prev.every((p, i) => p === plies[i])) return
    set({ mistakePlies: plies })
  },

  goToMistake: (dir) => {
    const { nodes, currentId, mistakePlies } = get()
    const target = neighbourMistake(mistakePlies, mistakePosition(nodes, currentId), dir)
    if (target === null) return false
    get().goToPly(target)
    return true
  },

  playMove: (uci) => {
    const { nodes, currentId, nextSeq } = get()
    const node = nodes[currentId]
    if (!node) return null

    const existing = node.children.find((c) => nodes[c]?.uci === uci)
    if (existing) {
      set({ currentId: existing })
      return existing
    }

    // The only chess.js call; the FEN is cached in the new node.
    const applied = moveUci(node.fen, uci)
    if (!applied) return null

    const id = `n${nextSeq}`
    const child: MoveNode = {
      id,
      parent: currentId,
      children: [],
      san: applied.san,
      uci: applied.uci,
      fen: applied.fen,
      ply: node.ply + 1,
      isMainline: false,
    }
    set({
      nodes: {
        ...nodes,
        [id]: child,
        [currentId]: { ...node, children: [...node.children, id] },
      },
      currentId: id,
      nextSeq: nextSeq + 1,
    })
    return id
  },

  returnToGame: () => {
    const { nodes, currentId } = get()
    const target = gameMoveOf(nodes, currentId)
    if (target !== null) set({ currentId: target })
  },

  dropNode: (id) => {
    const { nodes, currentId, rootId } = get()
    const target = nodes[id]
    if (!target || target.isMainline || !target.parent) return

    const doomed = new Set<NodeId>()
    const stack = [id]
    while (stack.length) {
      const cur = stack.pop() as NodeId
      if (doomed.has(cur)) continue
      doomed.add(cur)
      for (const c of nodes[cur]?.children ?? []) stack.push(c)
    }

    const nextNodes: Record<NodeId, MoveNode> = {}
    for (const [k, v] of Object.entries(nodes)) {
      if (doomed.has(k)) continue
      nextNodes[k] = v.children.some((c) => doomed.has(c))
        ? { ...v, children: v.children.filter((c) => !doomed.has(c)) }
        : v
    }
    set({
      nodes: nextNodes,
      currentId: doomed.has(currentId) ? (target.parent ?? rootId) : currentId,
    })
  },

  lineKey: (id) => {
    const { nodes, currentId } = get()
    const chain: Uci[] = []
    let cursor: NodeId | null = id ?? currentId
    for (let guard = 0; guard < 4096; guard += 1) {
      if (cursor === null) break
      const node: MoveNode | undefined = nodes[cursor]
      if (!node || node.isMainline) break
      chain.push(node.uci)
      cursor = node.parent
    }
    return chain.reverse().join(' ')
  },

  factTarget: (id) => {
    const { nodes, currentId, gameId } = get()
    const target = id ?? currentId
    const line = get().lineKey(target)
    let cursor: NodeId | null = target
    for (let guard = 0; guard < 4096; guard += 1) {
      if (cursor === null) break
      const node: MoveNode | undefined = nodes[cursor]
      if (!node) break
      if (node.isMainline) return { gameId, ply: node.ply, line }
      cursor = node.parent
    }
    return { gameId, ply: 0, line }
  },

  nodeOfFactTarget: (ply, line) => {
    const { nodes, rootId, mainlineIds } = get()
    // Match by node ply, not array position.
    let id: NodeId | null = [rootId, ...mainlineIds].find((nodeId) => nodes[nodeId]?.ply === ply) ?? null
    for (const uci of line.split(/\s+/).filter(Boolean)) {
      if (id === null) return null
      const node: MoveNode | undefined = nodes[id]
      id = node?.children.find((child) => nodes[child]?.uci === uci) ?? null
    }
    return id
  },
}))

/** Node ids from the root to `id`. */
export function pathOf(nodes: Record<NodeId, MoveNode>, id: NodeId): NodeId[] {
  const out: NodeId[] = []
  let cursor: NodeId | null = id
  for (let guard = 0; guard < 4096; guard += 1) {
    if (cursor === null) break
    const node: MoveNode | undefined = nodes[cursor]
    if (!node) break
    out.push(node.id)
    cursor = node.parent
  }
  return out.reverse()
}

/** Main-line nodes (root excluded). */
export function mainlineOf(nodes: Record<NodeId, MoveNode>, mainlineIds: readonly NodeId[]): MoveNode[] {
  return mainlineIds.map((id) => nodes[id]).filter(Boolean)
}

// Selectors must never return a new object or array (zustand v5 re-renders infinitely).

export const selectCurrentFen = (s: GameStoreState): string =>
  s.nodes[s.currentId]?.fen ?? START_FEN

export const selectCurrentPly = (s: GameStoreState): number => s.nodes[s.currentId]?.ply ?? 0

export const selectCurrentId = (s: GameStoreState): NodeId => s.currentId

/** UCI of the last move; undefined at the root. Take a square pair from `splitUciStable(uci)` in the consumer. */
export const selectLastMoveUci = (s: GameStoreState): string | undefined =>
  s.nodes[s.currentId]?.uci || undefined

const SPLIT_CACHE = new Map<string, SquarePair>()

/** Splits UCI into squares, returning one shared object per square pair so memoised mini boards do not redraw. */
export function splitUciStable(uci: string | undefined): SquarePair | undefined {
  const squares = uciSquares(uci)
  if (!squares) return undefined
  const key = squares.from + squares.to
  let hit = SPLIT_CACHE.get(key)
  if (!hit) {
    hit = squares
    SPLIT_CACHE.set(key, hit)
  }
  return hit
}

/**
 * Reference position of the fact sheet and chat (`board_before`): just before the current node's move (the root is
 * itself). The backend's `resolve_node` reads (ply, line) that way; `selectCurrentFen` would shift lines by one move.
 */
export const selectBeforeFen = (s: GameStoreState): string => {
  const node = s.nodes[s.currentId]
  if (!node) return START_FEN
  const parent = node.parent ? s.nodes[node.parent] : undefined
  return parent?.fen ?? node.fen
}

export const selectMainlineIds = (s: GameStoreState): NodeId[] => s.mainlineIds

export const selectNodes = (s: GameStoreState): Record<NodeId, MoveNode> => s.nodes

/** Point-of-view colour; White when the game isn't mine. */
export const selectMyColor = (s: GameStoreState): Color => s.myColor ?? 'white'

/** False means the screen says "from White's side". */
export const selectMyColorKnown = (s: GameStoreState): boolean => s.myColor !== null

export const selectPlyOffset = (s: GameStoreState): number => s.plyOffset

export const selectDetail = (s: GameStoreState): GameDetail | null => s.detail

/** Ply of my previous mistake, null if none. */
export const selectPrevMistakePly = (s: GameStoreState): number | null =>
  neighbourMistake(s.mistakePlies, mistakePosition(s.nodes, s.currentId), -1)

export const selectNextMistakePly = (s: GameStoreState): number | null =>
  neighbourMistake(s.mistakePlies, mistakePosition(s.nodes, s.currentId), 1)

export const selectOnMainline = (s: GameStoreState): boolean =>
  s.nodes[s.currentId]?.isMainline ?? true
